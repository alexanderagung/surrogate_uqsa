# Last updated: 2026-09-11 21:32:02 WIB

"""Build an additional publication bundle comparing none/Gd/Er cases.

The individual per-case publication bundles remain authoritative. This module
adds two explicitly separated comparisons:

1. campaign-level: compares each case under its own prescribed uncertainty
   distribution;
2. matched-input: evaluates all three GP surrogates on the same nine common
   fabrication inputs, with poison concentration fixed at each poisoned
   case's nominal value.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from surrogate.uq_manifest import ensure_sa_compatible_uq
from surrogate.uq_propagation import sample_inputs

from .build_publication import _find_table, _label, _write_table_formats
from .output_layout import PAPER_2_THREE_CASE, update_paper_artifact_index
from .quality_gates import preferred_gp_quality
from .draft_scope import (
    annotate_quality_scope,
    attach_output_scope,
    common_draft_outputs,
    common_inference_outputs,
    label_provisional_outputs,
    priority_qoi,
    provisional_outputs as selected_provisional_outputs,
    provisional_priority_outputs,
    publication_stage,
)
from .morris_analysis import (
    load_morris_collection,
    morris_sobol_agreement,
)
from .extra_sa_analysis import (
    EXTRA_METHODS,
    METHOD_LABELS,
    METHOD_ROLES,
    load_extra_sa_collection,
    method_consensus,
    raw_surrogate_agreement,
)
from .style import COLORS, DOUBLE_COLUMN_IN, apply_publication_style, save_publication_figure

CASE_ORDER = ("none", "gadolinia", "erbia")
CASE_COLORS = dict(zip(CASE_ORDER, COLORS[:3]))
DEFAULT_CASE_LABELS = {
    "none": "No burnable poison",
    "gadolinia": "Gadolinia",
    "erbia": "Erbia",
}
PAIR_ORDER = (
    ("none", "gadolinia"),
    ("none", "erbia"),
    ("gadolinia", "erbia"),
)


@dataclass(frozen=True)
class CasePaths:
    key: str
    label: str
    campaign_root: Path
    results_csv: Path | None
    sampling_config: Path
    models_dir: Path
    cv_dir: Path
    validation_dir: Path
    uq_dir: Path
    sa_dir: Path
    reliability_dir: Path


def _resolved(value) -> Path:
    return Path(value).expanduser().resolve()


def _first_existing(*paths: Path) -> Path | None:
    return next((path for path in paths if path.exists()), None)


def infer_case_paths(key: str, root: str | Path, label: str | None = None) -> CasePaths:
    root = _resolved(root)
    runs_dir = root / "01_openmc" / "results"
    results_csv = _first_existing(
        runs_dir / "lhs_sensitivity_results_postprocessed.csv",
        runs_dir / "lhs_sensitivity_results.csv",
    )
    return CasePaths(
        key=key,
        label=label or DEFAULT_CASE_LABELS[key],
        campaign_root=root,
        results_csv=results_csv,
        sampling_config=runs_dir / "sampling_config.json",
        models_dir=root / "03_surrogate" / "models",
        cv_dir=root / "03_surrogate" / "cv",
        validation_dir=root / "04_validation",
        uq_dir=root / "05_uq" / "mean_only",
        sa_dir=root / "06_sa" / "results",
        reliability_dir=root / "07_reliability",
    )


def case_paths_from_spec(key: str, spec: dict) -> CasePaths:
    base = infer_case_paths(key, spec["campaign_root"], spec.get("label"))

    def override(name: str, current):
        return _resolved(spec[name]) if spec.get(name) else current

    return CasePaths(
        key=key,
        label=spec.get("label", base.label),
        campaign_root=base.campaign_root,
        results_csv=override("results_csv", base.results_csv),
        sampling_config=override("sampling_config", base.sampling_config),
        models_dir=override("models_dir", base.models_dir),
        cv_dir=override("cv_dir", base.cv_dir),
        validation_dir=override("validation_dir", base.validation_dir),
        uq_dir=override("uq_dir", base.uq_dir),
        sa_dir=override("sa_dir", base.sa_dir),
        reliability_dir=override("reliability_dir", base.reliability_dir),
    )


def resolve_cases(args) -> tuple[dict[str, CasePaths], dict]:
    if args.config is not None:
        payload = json.loads(args.config.read_text(encoding="utf-8"))
        if set(payload.get("cases", {})) != set(CASE_ORDER):
            raise ValueError(
                "Config comparison harus mempunyai tepat tiga kasus: "
                "none, gadolinia, erbia."
            )
        cases = {
            key: case_paths_from_spec(key, payload["cases"][key])
            for key in CASE_ORDER
        }
        return cases, payload

    roots = {
        "none": args.none_root,
        "gadolinia": args.gadolinia_root,
        "erbia": args.erbia_root,
    }
    missing = [key for key, value in roots.items() if value is None]
    if missing:
        raise ValueError(
            "Tanpa --config, ketiga campaign root wajib diberikan; kurang: "
            + ", ".join(missing)
        )
    return (
        {key: infer_case_paths(key, roots[key]) for key in CASE_ORDER},
        {
            "schema_version": 1,
            "comparison_id": "three_case_comparison",
            "reference_case": "none",
            "matched_input": {
                "n_samples": args.matched_samples,
                "seed": args.seed,
                "poison_concentration_mode": "nominal",
            },
            "bootstrap": {
                "resamples": args.bootstrap_resamples,
                "max_points_per_case": args.bootstrap_max_points,
                "seed": args.seed,
            },
        },
    )


def load_sampling_config(case: CasePaths) -> dict:
    if not case.sampling_config.is_file():
        raise FileNotFoundError(
            f"sampling_config kasus {case.key} tidak ditemukan: "
            f"{case.sampling_config}"
        )
    config = json.loads(case.sampling_config.read_text(encoding="utf-8"))
    actual = str(config.get("poison_type", "")).lower()
    if actual != case.key:
        raise ValueError(
            f"Kasus {case.key}: poison_type sampling_config={actual!r}"
        )
    return config


def load_case_state(
    cases: dict[str, CasePaths],
    publication_config: dict,
) -> dict[str, dict]:
    state = {}
    for key, case in cases.items():
        if not case.cv_dir.is_dir():
            raise FileNotFoundError(f"CV directory kasus {key}: {case.cv_dir}")
        if not case.models_dir.is_dir():
            raise FileNotFoundError(f"Models directory kasus {key}: {case.models_dir}")
        sampling = load_sampling_config(case)
        quality = preferred_gp_quality(case.cv_dir, publication_config)
        uq_check = ensure_sa_compatible_uq(case.uq_dir)
        print(f"[{key}] {uq_check}")
        state[key] = {
            "paths": case,
            "sampling": sampling,
            "quality": quality,
            "uq_mode_check": uq_check,
        }
    return state


def describe_values(values) -> dict:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if len(values) == 0:
        raise ValueError("Array perbandingan tidak mempunyai nilai finite.")
    return {
        "n": int(len(values)),
        "mean": float(np.mean(values)),
        "std": float(np.std(values, ddof=1)),
        "q025": float(np.quantile(values, 0.025)),
        "q05": float(np.quantile(values, 0.05)),
        "median": float(np.quantile(values, 0.5)),
        "q95": float(np.quantile(values, 0.95)),
        "q975": float(np.quantile(values, 0.975)),
    }


def stable_seed(seed: int, *parts: str) -> int:
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).digest()
    return (int(seed) + int.from_bytes(digest[:4], "little")) % (2**32)


def bootstrap_difference(
    values_a,
    values_b,
    *,
    resamples: int,
    max_points: int,
    seed: int,
) -> dict:
    """Bootstrap independent-sample differences as B minus A."""
    rng = np.random.default_rng(seed)
    a = np.asarray(values_a, dtype=float)
    b = np.asarray(values_b, dtype=float)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if len(a) == 0 or len(b) == 0:
        raise ValueError("Bootstrap memerlukan dua array non-kosong.")
    if len(a) > max_points:
        a = rng.choice(a, size=max_points, replace=False)
    if len(b) > max_points:
        b = rng.choice(b, size=max_points, replace=False)

    mean_diff = np.empty(resamples)
    median_diff = np.empty(resamples)
    batch_size = min(50, resamples)
    cursor = 0
    while cursor < resamples:
        count = min(batch_size, resamples - cursor)
        sample_a = a[rng.integers(0, len(a), size=(count, len(a)))]
        sample_b = b[rng.integers(0, len(b), size=(count, len(b)))]
        mean_diff[cursor:cursor + count] = (
            sample_b.mean(axis=1) - sample_a.mean(axis=1)
        )
        median_diff[cursor:cursor + count] = (
            np.median(sample_b, axis=1) - np.median(sample_a, axis=1)
        )
        cursor += count

    return {
        "mean_difference_ci95_low": float(np.quantile(mean_diff, 0.025)),
        "mean_difference_ci95_high": float(np.quantile(mean_diff, 0.975)),
        "median_difference_ci95_low": float(np.quantile(median_diff, 0.025)),
        "median_difference_ci95_high": float(np.quantile(median_diff, 0.975)),
        "bootstrap_resamples": int(resamples),
        "bootstrap_points_a": int(len(a)),
        "bootstrap_points_b": int(len(b)),
    }


def cohens_d(values_a, values_b) -> float:
    a = np.asarray(values_a, dtype=float)
    b = np.asarray(values_b, dtype=float)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if len(a) < 2 or len(b) < 2:
        return float("nan")
    variance = (
        (len(a) - 1) * np.var(a, ddof=1) + (len(b) - 1) * np.var(b, ddof=1)
    ) / (len(a) + len(b) - 2)
    return float((np.mean(b) - np.mean(a)) / np.sqrt(variance)) if variance > 0 else float("nan")


def build_case_overview(state: dict[str, dict]) -> pd.DataFrame:
    records = []
    for key in CASE_ORDER:
        case = state[key]["paths"]
        sampling = state[key]["sampling"]
        row_count = success_count = unique_iterations = np.nan
        if case.results_csv is not None and case.results_csv.is_file():
            header = pd.read_csv(case.results_csv, nrows=0).columns
            usecols = [
                name for name in ("iteration", "status")
                if name in header
            ]
            results = pd.read_csv(case.results_csv, usecols=usecols or None)
            row_count = len(results)
            unique_iterations = (
                results["iteration"].nunique()
                if "iteration" in results else np.nan
            )
            success_count = (
                int(results["status"].astype(str).str.strip().str.lower().eq("success").sum())
                if "status" in results else np.nan
            )
        records.append(
            {
                "case": key,
                "label": case.label,
                "poison_type": sampling["poison_type"],
                "parameter_count": len(sampling["parameter_names"]),
                "poison_concentration_nominal_wt_percent": (
                    sampling.get("nominal", {}).get("poison_concentration", 0.0)
                ),
                "results_rows": row_count,
                "unique_iterations": unique_iterations,
                "successful_iterations": success_count,
                "campaign_root": str(case.campaign_root),
                "results_csv": str(case.results_csv) if case.results_csv else "",
            }
        )
    return pd.DataFrame(records)


def build_quality_matrix(
    state: dict[str, dict],
    draft_outputs: list[str],
    inference_outputs: list[str],
) -> pd.DataFrame:
    records = []
    draft = set(draft_outputs)
    inference = set(inference_outputs)
    for key in CASE_ORDER:
        for row in state[key]["quality"].itertuples():
            records.append(
                {
                    "case": key,
                    "output": row.output,
                    "r2_mean": row.r2_mean,
                    "r2_std": getattr(row, "r2_std", np.nan),
                    "rmse_mean": getattr(row, "rmse_mean", np.nan),
                    "rmse_std": getattr(row, "rmse_std", np.nan),
                    "rmse_over_mc_noise": getattr(row, "rmse_over_mc_noise", np.nan),
                    "z_mean": getattr(row, "z_mean", np.nan),
                    "z_std": getattr(row, "z_std", np.nan),
                    "ks_statistic": getattr(row, "ks_statistic", np.nan),
                    "ks_p_value_nominal": getattr(
                        row, "ks_p_value_nominal", np.nan
                    ),
                    "coverage_95": getattr(row, "coverage_95", np.nan),
                    "calibration_gate": getattr(
                        row, "calibration_gate", "not_available"
                    ),
                    "publication_status": row.publication_status,
                    "priority_qoi": getattr(row, "priority_qoi", False),
                    "draft_included": getattr(row, "draft_included", False),
                    "inference_eligible": getattr(
                        row, "inference_eligible", False
                    ),
                    "provisional": getattr(row, "provisional", False),
                    "improvement_required": getattr(
                        row, "improvement_required", False
                    ),
                    "publication_scope": getattr(
                        row, "publication_scope", "excluded_by_quality_gate"
                    ),
                    "global_reliability_eligible": getattr(
                        row, "global_reliability_eligible", False
                    ),
                    "three_case_draft_included": row.output in draft,
                    "three_case_inference_eligible": row.output in inference,
                }
            )
    return pd.DataFrame(records)


def load_campaign_uq(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> tuple[list[str], dict[str, dict[str, np.ndarray]]]:
    available = []
    arrays: dict[str, dict[str, np.ndarray]] = {}
    for output in eligible_outputs:
        per_case = {}
        for key in CASE_ORDER:
            path = state[key]["paths"].uq_dir / f"uq_propagation_{output}.csv"
            if not path.is_file():
                break
            values = pd.to_numeric(
                pd.read_csv(path, usecols=[output])[output], errors="coerce"
            ).dropna().to_numpy()
            per_case[key] = values
        if len(per_case) == len(CASE_ORDER):
            available.append(output)
            arrays[output] = per_case
        else:
            print(f"[LEWATI] Campaign-level {output}: CSV UQ tidak lengkap.")
    return available, arrays


def campaign_tables(
    arrays: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    comparison_config: dict,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries = []
    differences = []
    boot = comparison_config.get("bootstrap", {})
    resamples = int(boot.get("resamples", 1000))
    max_points = int(boot.get("max_points_per_case", 5000))
    seed = int(boot.get("seed", 20260726))
    for output, per_case in arrays.items():
        for key in CASE_ORDER:
            summaries.append(
                {
                    "comparison_scope": "campaign_level",
                    "case": key,
                    "label": state[key]["paths"].label,
                    "output": output,
                    **describe_values(per_case[key]),
                }
            )
        for case_a, case_b in PAIR_ORDER:
            a, b = per_case[case_a], per_case[case_b]
            mean_a, mean_b = float(np.mean(a)), float(np.mean(b))
            median_a, median_b = float(np.median(a)), float(np.median(b))
            differences.append(
                {
                    "comparison_scope": "campaign_level",
                    "output": output,
                    "case_a": case_a,
                    "case_b": case_b,
                    "difference_definition": (
                        f"{state[case_b]['paths'].label} - "
                        f"{state[case_a]['paths'].label}"
                    ),
                    "mean_difference": mean_b - mean_a,
                    "relative_mean_difference_percent": (
                        100.0 * (mean_b - mean_a) / abs(mean_a)
                        if mean_a != 0 else np.nan
                    ),
                    "median_difference": median_b - median_a,
                    "cohens_d": cohens_d(a, b),
                    **bootstrap_difference(
                        a,
                        b,
                        resamples=resamples,
                        max_points=max_points,
                        seed=stable_seed(seed, output, case_a, case_b),
                    ),
                }
            )
    return pd.DataFrame(summaries), pd.DataFrame(differences)


def common_parameter_names(state: dict[str, dict]) -> list[str]:
    sets = [
        set(state[key]["sampling"]["parameter_names"])
        for key in CASE_ORDER
    ]
    common = set.intersection(*sets)
    return [
        name
        for name in state["none"]["sampling"]["parameter_names"]
        if name in common and name != "poison_concentration"
    ]


def matched_input_predictions(
    state: dict[str, dict],
    eligible_outputs: list[str],
    comparison_config: dict,
) -> tuple[list[str], dict[str, dict[str, np.ndarray]], dict]:
    matched = comparison_config.get("matched_input", {})
    n_samples = int(matched.get("n_samples", 20000))
    seed = int(matched.get("seed", 20260726))
    mode = matched.get("poison_concentration_mode", "nominal")
    if mode != "nominal":
        raise ValueError(
            "Saat ini matched_input.poison_concentration_mode harus 'nominal'."
        )
    common_params = common_parameter_names(state)
    if not common_params:
        raise ValueError("Tidak ada parameter fabrikasi bersama pada tiga kasus.")
    common_X = sample_inputs(
        common_params,
        n_samples,
        seed=seed,
        sampling_config=state["none"]["sampling"],
    )
    common_columns = {
        name: common_X[:, index]
        for index, name in enumerate(common_params)
    }

    available = []
    predictions: dict[str, dict[str, np.ndarray]] = {}
    for output in eligible_outputs:
        per_case = {}
        for key in CASE_ORDER:
            model_path = state[key]["paths"].models_dir / f"gp_{output}.joblib"
            if not model_path.is_file():
                break
            surrogate = joblib.load(model_path)
            columns = []
            for name in surrogate.param_names:
                if name in common_columns:
                    columns.append(common_columns[name])
                elif name == "poison_concentration" and key != "none":
                    nominal = state[key]["sampling"]["nominal"][name]
                    columns.append(np.full(n_samples, nominal, dtype=float))
                else:
                    raise ValueError(
                        f"Model {key}/{output} mempunyai parameter {name!r} "
                        "yang tidak dapat dipetakan ke matched-input."
                    )
            per_case[key] = np.asarray(
                surrogate.predict(np.column_stack(columns)), dtype=float
            )
        if len(per_case) == len(CASE_ORDER):
            available.append(output)
            predictions[output] = per_case
        else:
            print(f"[LEWATI] Matched-input {output}: model GP tidak lengkap.")
    metadata = {
        "n_samples": n_samples,
        "seed": seed,
        "common_parameters": common_params,
        "poison_concentration_mode": mode,
        "gadolinia_poison_concentration_wt_percent": state["gadolinia"]["sampling"]["nominal"]["poison_concentration"],
        "erbia_poison_concentration_wt_percent": state["erbia"]["sampling"]["nominal"]["poison_concentration"],
    }
    return available, predictions, metadata


def matched_tables(
    predictions: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries = []
    differences = []
    for output, per_case in predictions.items():
        for key in CASE_ORDER:
            summaries.append(
                {
                    "comparison_scope": "matched_input",
                    "case": key,
                    "label": state[key]["paths"].label,
                    "output": output,
                    **describe_values(per_case[key]),
                }
            )
        for case_a, case_b in PAIR_ORDER:
            delta = per_case[case_b] - per_case[case_a]
            differences.append(
                {
                    "comparison_scope": "matched_input",
                    "output": output,
                    "case_a": case_a,
                    "case_b": case_b,
                    "difference_definition": (
                        f"{state[case_b]['paths'].label} - "
                        f"{state[case_a]['paths'].label}"
                    ),
                    "probability_difference_greater_than_zero": float(np.mean(delta > 0)),
                    **{
                        f"difference_{key}": value
                        for key, value in describe_values(delta).items()
                    },
                }
            )
    return pd.DataFrame(summaries), pd.DataFrame(differences)


def combined_learning_curves(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> pd.DataFrame:
    frames = []
    for key in CASE_ORDER:
        path = _find_table(
            state[key]["paths"].validation_dir, "learning_curve_metrics.csv"
        )
        if path is None:
            continue
        data = pd.read_csv(path)
        data = data.loc[
            (data["model"] == "gp") & data["output"].isin(eligible_outputs)
        ].copy()
        data.insert(0, "case", key)
        frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def combined_sobol(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> pd.DataFrame:
    frames = []
    for key in CASE_ORDER:
        for output in eligible_outputs:
            path = state[key]["paths"].sa_dir / f"sobol_{output}.csv"
            if not path.is_file():
                continue
            data = pd.read_csv(path)
            data.insert(0, "output", output)
            data.insert(0, "case", key)
            data["is_common_parameter"] = data["parameter"].isin(
                common_parameter_names(state)
            )
            frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def combined_morris(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> pd.DataFrame:
    """Gabungkan Morris tiga campaign dengan normalisasi parameter bersama."""
    common = common_parameter_names(state)
    frames = [
        load_morris_collection(
            state[key]["paths"].sa_dir,
            eligible_outputs,
            case=key,
            common_parameters=common,
        )
        for key in CASE_ORDER
    ]
    available = [frame for frame in frames if not frame.empty]
    return pd.concat(available, ignore_index=True) if available else pd.DataFrame()


def combined_extra_sa(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Gabungkan lima metode SA tiga campaign pada parameter bersama."""
    common = common_parameter_names(state)
    frames = [
        load_extra_sa_collection(
            state[key]["paths"].sa_dir,
            eligible_outputs,
            case=key,
            common_parameters=common,
        )
        for key in CASE_ORDER
    ]
    available = [frame for frame in frames if not frame.empty]
    indices = pd.concat(available, ignore_index=True) if available else pd.DataFrame()
    agreement, _ = raw_surrogate_agreement(
        indices, group_columns=("case",), common_only=True, top_k=3
    )
    consensus = method_consensus(
        indices,
        source="surrogate",
        group_columns=("case",),
        common_only=True,
    )
    return indices, agreement, consensus


def combined_reliability(
    state: dict[str, dict],
    eligible_outputs: list[str],
) -> pd.DataFrame:
    records = []
    for key in CASE_ORDER:
        for path in sorted(state[key]["paths"].reliability_dir.glob("reliability_*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            # MC-first mempunyai tabel/bounds sendiri di reliability_evidence.py.
            # Jangan memasukkannya ke visualisasi legacy FORM/Subset berbasis log.
            if payload.get("schema_version") == 3 or path.name == "reliability_run_manifest.json":
                continue
            if payload.get("output") not in eligible_outputs:
                continue
            records.append(
                {
                    "case": key,
                    "output": payload.get("output"),
                    "threshold": payload.get("threshold"),
                    "direction": payload.get("direction"),
                    "form_sorm_converged": payload.get("form_sorm_converged"),
                    "beta_hasofer_lind": payload.get("beta_hasofer_lind"),
                    "pf_form": payload.get("pf_form"),
                    "pf_sorm_breitung": payload.get("pf_sorm_breitung"),
                    "pf_sorm_hohenbichler": payload.get("pf_sorm_hohenbichler"),
                    "pf_sorm_tvedt": payload.get("pf_sorm_tvedt"),
                    "pf_subset_sampling": payload.get("pf_subset_sampling"),
                    "pf_subset_sampling_cov": payload.get("pf_subset_sampling_cov"),
                    "source_file": str(path),
                }
            )
    return pd.DataFrame(records)


def plot_campaign_cdf(
    arrays: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = list(arrays)[:max_panels]
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.25 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        for key in CASE_ORDER:
            values = np.sort(arrays[output][key])
            cdf = np.arange(1, len(values) + 1) / len(values)
            axis.plot(
                values, cdf, color=CASE_COLORS[key],
                label=state[key]["paths"].label,
            )
        axis.set_title(_label(output, publication_config))
        axis.set_xlabel(_label(output, publication_config))
        axis.set_ylabel("Cumulative probability")
        axis.ticklabel_format(axis="x", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_campaign_cdf"
    )


def plot_campaign_intervals(
    summary: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = (
        list(summary["output"].drop_duplicates())[:max_panels]
        if not summary.empty else []
    )
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.15 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        rows = summary.loc[summary["output"] == output].set_index("case").loc[list(CASE_ORDER)]
        y = np.arange(len(rows))
        mean = rows["mean"].to_numpy(float)
        xerr = np.vstack((mean - rows["q025"], rows["q975"] - mean))
        axis.errorbar(
            mean, y, xerr=xerr, fmt="o", capsize=3, color="0.2", ecolor="0.35"
        )
        axis.set_yticks(y)
        axis.set_yticklabels([state[key]["paths"].label for key in CASE_ORDER])
        axis.set_title(_label(output, publication_config))
        axis.set_xlabel("Mean and central 95% interval")
        axis.ticklabel_format(axis="x", style="plain", useOffset=False)
        axis.grid(axis="x", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_campaign_intervals"
    )


def plot_cv_heatmap(
    quality: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    if quality.empty:
        return []
    outputs = sorted(quality["output"].unique())
    matrix = np.full((len(outputs), len(CASE_ORDER)), np.nan)
    annotations = [["" for _ in CASE_ORDER] for _ in outputs]
    for i, output in enumerate(outputs):
        for j, key in enumerate(CASE_ORDER):
            rows = quality.loc[
                (quality["output"] == output) & (quality["case"] == key)
            ]
            if rows.empty:
                continue
            row = rows.iloc[0]
            matrix[i, j] = row["r2_mean"]
            annotations[i][j] = (
                f"{row['r2_mean']:.2f}\n{row['publication_status']}"
            )
    fig, axis = plt.subplots(
        figsize=(DOUBLE_COLUMN_IN, max(3.2, 0.38 * len(outputs)))
    )
    image = axis.imshow(matrix, cmap="RdYlGn", vmin=0, vmax=1, aspect="auto")
    axis.set_xticks(np.arange(len(CASE_ORDER)))
    axis.set_xticklabels([state[key]["paths"].label for key in CASE_ORDER])
    axis.set_yticks(np.arange(len(outputs)))
    axis.set_yticklabels([_label(output, publication_config) for output in outputs])
    axis.set_title("Cross-validated GP quality across reactor cases")
    for i in range(len(outputs)):
        for j in range(len(CASE_ORDER)):
            axis.text(j, i, annotations[i][j], ha="center", va="center", fontsize=7)
    fig.colorbar(image, ax=axis, label="Cross-validated $R^2$")
    return save_publication_figure(fig, output_dir / "fig_three_case_cv_heatmap")


def plot_learning_comparison(
    learning: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = (
        list(learning["output"].drop_duplicates())[:max_panels]
        if not learning.empty else []
    )
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        for key in CASE_ORDER:
            rows = learning.loc[
                (learning["output"] == output) & (learning["case"] == key)
            ].sort_values("n_train_total")
            if rows.empty:
                continue
            axis.plot(
                rows["n_train_total"], rows["rmse_mean"], marker="o",
                color=CASE_COLORS[key], label=state[key]["paths"].label,
            )
        axis.set_title(_label(output, publication_config))
        axis.set_xlabel("Training sample size")
        axis.set_ylabel("Cross-validated RMSE")
        axis.ticklabel_format(axis="y", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_learning_curves"
    )


def plot_sobol_comparison(
    sobol: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    common = sobol.loc[sobol["is_common_parameter"]].copy()
    outputs = list(common["output"].drop_duplicates()) if not common.empty else []
    if not outputs:
        return []
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = outputs[:max_panels]
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.55 * nrows), squeeze=False
    )
    top_n = int(publication_config["figures"]["top_parameters"])
    for axis, output in zip(axes.flat, outputs):
        rows = common.loc[common["output"] == output]
        top = (
            rows.groupby("parameter")["ST"].max()
            .sort_values(ascending=False).head(top_n).index.tolist()
        )
        positions = np.arange(len(top))
        width = 0.24
        for offset, key in enumerate(CASE_ORDER):
            values = (
                rows.loc[rows["case"] == key].set_index("parameter")
                .reindex(top)["ST"].to_numpy(float)
            )
            axis.barh(
                positions + (offset - 1) * width,
                values,
                height=width,
                color=CASE_COLORS[key],
                label=state[key]["paths"].label,
            )
        axis.set_yticks(positions)
        axis.set_yticklabels([_label(name, publication_config) for name in top])
        axis.invert_yaxis()
        axis.set_xlabel("Total-order Sobol index")
        axis.set_title(_label(output, publication_config))
        axis.grid(axis="x", alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_sobol_common_parameters"
    )


def plot_morris_comparison(
    morris: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    """Bandingkan normalized Morris mu-star untuk parameter bersama."""
    if morris.empty:
        return []
    common = morris.loc[morris["is_common_parameter"]].copy()
    outputs = list(common["output"].drop_duplicates())[
        : int(publication_config["figures"]["max_qoi_panels"])
    ]
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.55 * nrows), squeeze=False
    )
    top_n = int(publication_config["figures"]["top_parameters"])
    for axis, output in zip(axes.flat, outputs):
        rows = common.loc[common["output"] == output]
        top = (
            rows.groupby("parameter")["mu_star_normalized_common"]
            .max().sort_values(ascending=False).head(top_n).index.tolist()
        )
        positions = np.arange(len(top))
        width = 0.24
        for offset, key in enumerate(CASE_ORDER):
            values = (
                rows.loc[rows["case"] == key]
                .set_index("parameter")
                .reindex(top)["mu_star_normalized_common"]
                .to_numpy(float)
            )
            axis.barh(
                positions + (offset - 1) * width,
                values,
                height=width,
                color=CASE_COLORS[key],
                label=state[key]["paths"].label,
            )
        axis.set_yticks(positions)
        axis.set_yticklabels(
            [_label(name, publication_config) for name in top]
        )
        axis.invert_yaxis()
        axis.set_xlabel(r"Normalized Morris $\mu^*$")
        axis.set_title(_label(output, publication_config))
        axis.grid(axis="x", alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_morris_common_parameters"
    )


def plot_morris_sobol_agreement(
    agreement: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    """Tampilkan korelasi ranking Morris-Sobol sebagai heatmap."""
    if agreement.empty:
        return []
    outputs = list(agreement["output"].drop_duplicates())
    matrix = np.full((len(outputs), len(CASE_ORDER)), np.nan)
    annotations = [["" for _ in CASE_ORDER] for _ in outputs]
    for row_index, output in enumerate(outputs):
        for column_index, key in enumerate(CASE_ORDER):
            rows = agreement.loc[
                (agreement["output"] == output) & (agreement["case"] == key)
            ]
            if rows.empty:
                continue
            rho = float(rows.iloc[0]["spearman_rho_mu_star_vs_ST"])
            matrix[row_index, column_index] = rho
            annotations[row_index][column_index] = f"{rho:.2f}"
    fig, axis = plt.subplots(
        figsize=(DOUBLE_COLUMN_IN, max(2.8, 0.42 * len(outputs)))
    )
    image = axis.imshow(matrix, cmap="RdYlGn", vmin=-1, vmax=1, aspect="auto")
    axis.set_xticks(np.arange(len(CASE_ORDER)))
    axis.set_xticklabels([state[key]["paths"].label for key in CASE_ORDER])
    axis.set_yticks(np.arange(len(outputs)))
    axis.set_yticklabels(
        [_label(output, publication_config) for output in outputs]
    )
    axis.set_title("Morris-Sobol rank agreement on shared parameters")
    for row_index in range(len(outputs)):
        for column_index in range(len(CASE_ORDER)):
            axis.text(
                column_index,
                row_index,
                annotations[row_index][column_index],
                ha="center",
                va="center",
                fontsize=7,
            )
    fig.colorbar(image, ax=axis, label="Spearman rank correlation")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_morris_sobol_agreement"
    )


def plot_extra_sa_agreement(
    agreement: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    """Tampilkan korelasi ranking raw--surrogate untuk lima metode."""
    if agreement.empty:
        return []
    data = agreement.copy()
    data["row"] = data.apply(
        lambda row: (
            f"{state[row['case']]['paths'].label} | "
            f"{_label(row['output'], publication_config)}"
        ),
        axis=1,
    )
    rows = list(dict.fromkeys(data["row"]))
    matrix = data.pivot(
        index="row", columns="method", values="spearman_rho_raw_vs_surrogate"
    ).reindex(index=rows, columns=EXTRA_METHODS)
    fig, axis = plt.subplots(
        figsize=(DOUBLE_COLUMN_IN, max(2.6, 0.36 * len(matrix) + 1.3))
    )
    image = axis.imshow(matrix, aspect="auto", vmin=-1, vmax=1, cmap="coolwarm")
    axis.set_xticks(np.arange(len(matrix.columns)))
    axis.set_xticklabels([METHOD_LABELS[name] for name in matrix.columns])
    axis.set_yticks(np.arange(len(matrix.index)))
    axis.set_yticklabels(matrix.index)
    for row in range(matrix.shape[0]):
        for column in range(matrix.shape[1]):
            value = matrix.iloc[row, column]
            axis.text(column, row, "--" if pd.isna(value) else f"{value:.2f}",
                      ha="center", va="center", fontsize=6.3)
    axis.set_title("Raw OpenMC--surrogate sensitivity-rank agreement")
    fig.colorbar(image, ax=axis, label="Spearman rank correlation")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_extra_sa_raw_surrogate_agreement"
    )


def plot_extra_sa_consensus(
    consensus: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    """Bandingkan konsensus ranking lima metode antar-campaign."""
    if consensus.empty:
        return []
    outputs = list(consensus["output"].drop_duplicates())[
        : int(publication_config["figures"]["max_qoi_panels"])
    ]
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.55 * nrows), squeeze=False
    )
    top_n = int(publication_config["figures"]["top_parameters"])
    for axis, output in zip(axes.flat, outputs):
        rows = consensus.loc[consensus["output"] == output]
        top = (
            rows.groupby("parameter")["consensus_rank_score"]
            .mean().sort_values(ascending=False).head(top_n).index.tolist()
        )
        positions = np.arange(len(top))
        width = 0.24
        for offset, key in enumerate(CASE_ORDER):
            values = (
                rows.loc[rows["case"] == key].set_index("parameter")
                .reindex(top)["consensus_rank_score"]
            )
            axis.barh(
                positions + (offset - 1) * width, values, height=width,
                color=CASE_COLORS[key], label=state[key]["paths"].label,
            )
        axis.set_yticks(positions)
        axis.set_yticklabels([_label(name, publication_config) for name in top])
        axis.invert_yaxis()
        axis.set_xlim(0, 1.05)
        axis.set_xlabel("Five-method percentile-rank consensus")
        axis.set_title(_label(output, publication_config))
        axis.grid(axis="x", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(
        handles, labels, loc="lower center", bbox_to_anchor=(0.5, -0.04),
        ncol=3, frameon=False,
    )
    return save_publication_figure(
        fig, output_dir / "fig_three_case_extra_sa_driver_consensus"
    )


def plot_matched_differences(
    differences: pd.DataFrame,
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = (
        list(differences["output"].drop_duplicates())[:max_panels]
        if not differences.empty else []
    )
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        rows = differences.loc[differences["output"] == output]
        y = np.arange(len(rows))
        median = rows["difference_median"].to_numpy(float)
        xerr = np.vstack(
            (
                median - rows["difference_q025"].to_numpy(float),
                rows["difference_q975"].to_numpy(float) - median,
            )
        )
        axis.errorbar(median, y, xerr=xerr, fmt="o", capsize=3, color="0.2")
        axis.axvline(0, linestyle="--", color=COLORS[1], linewidth=1)
        axis.set_yticks(y)
        axis.set_yticklabels(rows["difference_definition"])
        axis.set_title(_label(output, publication_config))
        axis.set_xlabel("Paired median difference and central 95% interval")
        axis.ticklabel_format(axis="x", style="plain", useOffset=False)
        axis.grid(axis="x", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_matched_differences"
    )


def plot_matched_scatter(
    predictions: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    max_panels = int(publication_config["figures"]["max_qoi_panels"])
    outputs = list(predictions)[:max_panels]
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.25 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        reference = predictions[output]["none"]
        for key in ("gadolinia", "erbia"):
            values = predictions[output][key]
            axis.scatter(
                reference, values, s=6, alpha=0.25,
                color=CASE_COLORS[key], label=state[key]["paths"].label,
            )
        lo = min(
            np.min(reference),
            np.min(predictions[output]["gadolinia"]),
            np.min(predictions[output]["erbia"]),
        )
        hi = max(
            np.max(reference),
            np.max(predictions[output]["gadolinia"]),
            np.max(predictions[output]["erbia"]),
        )
        axis.plot([lo, hi], [lo, hi], "--", color="0.2", linewidth=1)
        axis.set_title(_label(output, publication_config))
        axis.set_xlabel("No-poison GP prediction")
        axis.set_ylabel("Poisoned-case GP prediction")
        axis.ticklabel_format(axis="both", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_matched_scatter"
    )


def plot_reliability_comparison(
    reliability: pd.DataFrame,
    state: dict[str, dict],
    publication_config: dict,
    output_dir: Path,
) -> list[Path]:
    comparable = []
    if reliability.empty:
        return []
    for output, rows in reliability.groupby("output"):
        if set(rows["case"]) != set(CASE_ORDER):
            continue
        if rows["threshold"].nunique(dropna=False) != 1 or rows["direction"].nunique(dropna=False) != 1:
            print(f"[LEWATI] Reliability {output}: threshold/direction tidak sama.")
            continue
        comparable.append((output, rows.set_index("case").loc[list(CASE_ORDER)]))
    if not comparable:
        return []
    ncols = min(3, len(comparable))
    nrows = math.ceil(len(comparable) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, (output, rows) in zip(axes.flat, comparable):
        pf = rows["pf_subset_sampling"].where(
            rows["pf_subset_sampling"].notna(), rows["pf_form"]
        ).to_numpy(float)
        cov = rows["pf_subset_sampling_cov"].fillna(0).to_numpy(float)
        positive_pf = np.where(np.isfinite(pf) & (pf > 0), pf, np.nan)
        if np.isnan(positive_pf).all():
            print(f"[LEWATI] Reliability {output}: semua Pf <= 0/tidak finite.")
            axis.axis("off")
            continue
        plot_pf = np.where(
            np.isfinite(positive_pf), positive_pf, np.nanmin(positive_pf) / 10
        )
        axis.errorbar(
            np.arange(3), plot_pf, yerr=1.96 * plot_pf * cov,
            fmt="o", capsize=3, color="0.2",
        )
        axis.set_xticks(np.arange(3))
        axis.set_xticklabels(
            [state[key]["paths"].label for key in CASE_ORDER],
            rotation=20, ha="right",
        )
        axis.set_ylabel("Failure probability")
        axis.set_title(
            f"{_label(output, publication_config)}\n"
            f"{rows.iloc[0]['direction']} {rows.iloc[0]['threshold']}"
        )
        axis.set_yscale("log")
        axis.grid(axis="y", alpha=0.2)
    for axis in axes.flat[len(comparable):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_three_case_reliability"
    )


def build_comparison(
    *,
    cases: dict[str, CasePaths],
    comparison_config: dict,
    publication_config: dict,
    output_dir: Path,
    include_conditional: bool,
    requested_outputs: list[str] | None,
    skip_matched_input: bool,
) -> dict:
    apply_publication_style()
    output_dir.mkdir(parents=True, exist_ok=True)
    tables_dir = output_dir / "tables"
    campaign_figures = output_dir / "figures" / "campaign_level"
    matched_figures = output_dir / "figures" / "matched_input"
    supplementary_figures = output_dir / "figures" / "supplementary"

    state = load_case_state(cases, publication_config)
    for key in CASE_ORDER:
        state[key]["quality"] = annotate_quality_scope(
            state[key]["quality"],
            publication_config,
            include_conditional=include_conditional,
        )
    qualities = [state[key]["quality"] for key in CASE_ORDER]
    draft_outputs = common_draft_outputs(
        qualities, publication_config, requested=requested_outputs
    )
    if not draft_outputs:
        raise ValueError("Tidak ada QoI dalam scope draft ketiga campaign.")
    inference_outputs = [
        output
        for output in common_inference_outputs(qualities)
        if output in draft_outputs
    ]
    provisional_priority = provisional_priority_outputs(qualities, draft_outputs)
    provisional_outputs = selected_provisional_outputs(qualities, draft_outputs)
    display_config = label_provisional_outputs(
        publication_config, provisional_outputs
    )
    artifacts: list[Path] = []

    overview = build_case_overview(state)
    artifacts += _write_table_formats(
        overview,
        tables_dir / "table_three_case_overview",
        "Campaign provenance and sample counts for the three reactor cases.",
    )
    quality = build_quality_matrix(state, draft_outputs, inference_outputs)
    artifacts += _write_table_formats(
        quality,
        tables_dir / "table_three_case_qoi_quality",
        "Cross-validated GP quality and three-case comparison eligibility.",
    )
    artifacts += plot_cv_heatmap(
        quality, state, display_config, supplementary_figures
    )

    campaign_outputs, campaign_arrays = load_campaign_uq(state, draft_outputs)
    campaign_summary, campaign_differences = campaign_tables(
        campaign_arrays, state, comparison_config
    )
    if not campaign_summary.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                campaign_summary,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_campaign_uq",
            "Campaign-level UQ summary; each case retains its own input distribution.",
        )
        artifacts += _write_table_formats(
            attach_output_scope(
                campaign_differences,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_campaign_differences",
            "Independent-distribution pairwise differences with bootstrap intervals.",
        )
        artifacts += plot_campaign_cdf(
            campaign_arrays, state, display_config, campaign_figures
        )
        artifacts += plot_campaign_intervals(
            campaign_summary, state, display_config, campaign_figures
        )

    learning = combined_learning_curves(state, draft_outputs)
    if not learning.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                learning,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_learning_curves",
            "Learning-curve metrics for all three cases.",
        )
        artifacts += plot_learning_comparison(
            learning, state, display_config, supplementary_figures
        )

    sobol = combined_sobol(state, draft_outputs)
    if not sobol.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                sobol,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_sobol",
            "Sobol indices; common parameters and poison-specific parameters are explicitly flagged.",
        )
        artifacts += plot_sobol_comparison(
            sobol, state, display_config, campaign_figures
        )

    morris = combined_morris(state, draft_outputs)
    morris_sobol_summary, _ = morris_sobol_agreement(
        morris,
        sobol,
        group_columns=("case",),
        common_only=True,
        top_k=3,
    )
    if not morris.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                morris,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_morris",
            "Morris screening; shared and poison-specific parameters are explicitly flagged.",
        )
        artifacts += plot_morris_comparison(
            morris, state, display_config, supplementary_figures
        )
    if not morris_sobol_summary.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                morris_sobol_summary,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_morris_sobol_agreement",
            "Rank agreement between Morris mu-star and Sobol total-order indices on shared parameters.",
        )
        artifacts += plot_morris_sobol_agreement(
            morris_sobol_summary,
            state,
            display_config,
            supplementary_figures,
        )

    extra_indices, extra_agreement, extra_consensus = combined_extra_sa(
        state, draft_outputs
    )
    if not extra_indices.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_indices,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_extra_sa_indices",
            "Raw OpenMC and surrogate complementary sensitivity indices for three campaigns.",
        )
    if not extra_agreement.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_agreement,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_extra_sa_agreement",
            "Raw OpenMC--surrogate ranking agreement for five complementary methods.",
        )
        artifacts += plot_extra_sa_agreement(
            extra_agreement, state, display_config, supplementary_figures
        )
    if not extra_consensus.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_consensus,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_extra_sa_consensus",
            "Three-case driver consensus from within-method percentile ranks.",
        )
        artifacts += plot_extra_sa_consensus(
            extra_consensus, state, display_config, supplementary_figures
        )

    # Reliability tetap dibatasi pada QoI yang benar-benar lolos gate.
    reliability = combined_reliability(state, inference_outputs)
    if not reliability.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                reliability,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            tables_dir / "table_three_case_reliability",
            "Reliability comparison; only identical thresholds/directions are directly comparable.",
        )
        artifacts += plot_reliability_comparison(
            reliability, state, display_config, campaign_figures
        )

    matched_outputs = []
    matched_metadata = None
    if not skip_matched_input:
        matched_outputs, predictions, matched_metadata = matched_input_predictions(
            state, draft_outputs, comparison_config
        )
        matched_summary, matched_differences = matched_tables(predictions, state)
        if not matched_summary.empty:
            artifacts += _write_table_formats(
                attach_output_scope(
                    matched_summary,
                    inference_outputs=inference_outputs,
                    provisional_outputs=provisional_outputs,
                ),
                tables_dir / "table_three_case_matched_uq",
                "Matched-input GP summary on shared fabrication inputs and nominal poison concentration.",
            )
            artifacts += _write_table_formats(
                attach_output_scope(
                    matched_differences,
                    inference_outputs=inference_outputs,
                    provisional_outputs=provisional_outputs,
                ),
                tables_dir / "table_three_case_matched_differences",
                "Paired GP differences on the identical common-input sample.",
            )
            artifacts += plot_matched_differences(
                matched_differences, display_config, matched_figures
            )
            artifacts += plot_matched_scatter(
                predictions, state, display_config, matched_figures
            )

    manifest = {
        "schema_version": 2,
        "comparison_id": comparison_config.get(
            "comparison_id", "three_case_comparison"
        ),
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(
            timespec="seconds"
        ),
        "comparison_scopes": {
            "campaign_level": (
                "Each case retains its own prescribed uncertainty distribution."
            ),
            "matched_input": (
                "All GP models use identical common fabrication inputs; "
                "Gd/Er concentration is fixed at its nominal value."
            ),
        },
        "cases": {
            key: {
                "label": state[key]["paths"].label,
                "campaign_root": str(state[key]["paths"].campaign_root),
                "poison_type": state[key]["sampling"]["poison_type"],
                "uq_mode_check": state[key]["uq_mode_check"],
            }
            for key in CASE_ORDER
        },
        "include_conditional_qoi": bool(include_conditional),
        "publication_stage": publication_stage(publication_config),
        "priority_qoi": priority_qoi(publication_config),
        "draft_included_outputs": draft_outputs,
        "quality_eligible_outputs": inference_outputs,
        "inference_eligible_outputs": inference_outputs,
        "provisional_outputs": provisional_outputs,
        "provisional_priority_outputs": provisional_priority,
        "sensitivity_methods": {
            "primary": "Sobol",
            "screening_and_cross_check": "Morris",
            "triangulation": {
                name: METHOD_ROLES[name] for name in EXTRA_METHODS
            },
            "extra_sa_outputs": (
                sorted(extra_indices["output"].unique().tolist())
                if not extra_indices.empty else []
            ),
            "raw_surrogate_cross_check": True,
            "comparison_basis": "shared_parameters",
            "morris_outputs": (
                sorted(morris["output"].unique().tolist())
                if not morris.empty
                else []
            ),
        },
        "campaign_level_outputs": campaign_outputs,
        "matched_input_outputs": matched_outputs,
        "matched_input_metadata": matched_metadata,
        "artifacts": [
            str(path.relative_to(output_dir)) for path in artifacts
        ],
    }
    manifest_path = output_dir / "three_case_comparison_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    update_paper_artifact_index(output_dir)
    print(json.dumps(manifest, indent=2))
    return manifest


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_argument_group("case source")
    source.add_argument("--config", type=Path)
    source.add_argument("--none-root", type=Path)
    source.add_argument("--gadolinia-root", type=Path)
    source.add_argument("--erbia-root", type=Path)
    parser.add_argument(
        "--publication-config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "config/publication.example.json",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PAPER_2_THREE_CASE,
    )
    parser.add_argument("--outputs", nargs="+", default=None)
    parser.add_argument("--include-conditional", action="store_true")
    parser.add_argument("--skip-matched-input", action="store_true")
    parser.add_argument("--matched-samples", type=int, default=20000)
    parser.add_argument("--bootstrap-resamples", type=int, default=1000)
    parser.add_argument("--bootstrap-max-points", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=20260726)
    args = parser.parse_args()
    if args.config is not None and any(
        value is not None
        for value in (args.none_root, args.gadolinia_root, args.erbia_root)
    ):
        parser.error("Gunakan --config atau tiga --*-root, bukan keduanya.")
    if args.matched_samples <= 0:
        parser.error("--matched-samples harus positif")
    if args.bootstrap_resamples < 100:
        parser.error("--bootstrap-resamples minimal 100")
    if args.bootstrap_max_points <= 10:
        parser.error("--bootstrap-max-points harus >10")
    return args


def main():
    args = parse_args()
    cases, comparison_config = resolve_cases(args)
    publication_config = json.loads(
        args.publication_config.read_text(encoding="utf-8")
    )
    build_comparison(
        cases=cases,
        comparison_config=comparison_config,
        publication_config=publication_config,
        output_dir=args.output_dir.resolve(),
        include_conditional=args.include_conditional,
        requested_outputs=args.outputs,
        skip_matched_input=args.skip_matched_input,
    )


if __name__ == "__main__":
    main()
