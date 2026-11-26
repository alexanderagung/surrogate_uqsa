# Last updated: 2026-09-11 21:32:02 WIB

"""Bangun bundle Paper 1 untuk demonstrasi perbandingan dua campaign.

Generator ini memisahkan dua estimand:

1. ``campaign_level``: setiap campaign mempertahankan distribusi inputnya;
2. ``matched_input``: kedua GP dievaluasi pada input fabrikasi bersama,
   sedangkan konsentrasi poison ditahan pada nilai nominal.

Teks gambar/tabel menggunakan bahasa Inggris untuk kebutuhan publikasi.
Interpretasi fisika bukan lingkup generator metodologi ini.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from surrogate.uq_manifest import ensure_sa_compatible_uq
from surrogate.uq_propagation import sample_inputs

from .build_publication import _label, _write_table_formats
from .build_three_case_comparison import (
    DEFAULT_CASE_LABELS,
    CasePaths,
    bootstrap_difference,
    cohens_d,
    describe_values,
    infer_case_paths,
    load_sampling_config,
    stable_seed,
)
from .output_layout import PAPER_1_TWO_CASE, update_paper_artifact_index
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
    load_sobol_collection,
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
from .style import (
    COLORS,
    DOUBLE_COLUMN_IN,
    apply_publication_style,
    save_publication_figure,
)

CASE_KEYS = ("none", "gadolinia", "erbia")
CASE_COLORS = {"a": COLORS[0], "b": COLORS[1]}


def _finite_values(values, description: str) -> np.ndarray:
    array = np.asarray(values, dtype=float).reshape(-1)
    if len(array) == 0 or not np.all(np.isfinite(array)):
        raise ValueError(
            f"{description} harus non-kosong dan seluruhnya finite."
        )
    return array


def _close(left, right) -> bool:
    try:
        return bool(
            np.allclose(
                np.asarray(left, dtype=float),
                np.asarray(right, dtype=float),
                rtol=1.0e-12,
                atol=1.0e-14,
            )
        )
    except (TypeError, ValueError):
        return left == right


def validate_shared_input_definitions(
    sampling_a: dict,
    sampling_b: dict,
    *,
    allow_mismatch: bool,
) -> tuple[list[str], list[dict]]:
    """Pastikan matched input memakai definisi distribusi yang dapat diaudit."""
    names_b = set(sampling_b["parameter_names"])
    common = [
        name
        for name in sampling_a["parameter_names"]
        if name in names_b and name != "poison_concentration"
    ]
    if not common:
        raise ValueError("Kedua campaign tidak mempunyai input fabrikasi bersama.")
    mismatches = []
    for name in common:
        for field in ("nominal", "std", "limits"):
            left = sampling_a.get(field, {}).get(name)
            right = sampling_b.get(field, {}).get(name)
            if not _close(left, right):
                mismatches.append(
                    {
                        "parameter": name,
                        "field": field,
                        "case_a": left,
                        "case_b": right,
                    }
                )
    if mismatches and not allow_mismatch:
        preview = "; ".join(
            f"{row['parameter']}.{row['field']}"
            for row in mismatches[:12]
        )
        raise ValueError(
            "Definisi shared-input berbeda antar-campaign: "
            f"{preview}. Matched-input dihentikan. Gunakan "
            "--allow-shared-input-mismatch hanya jika distribusi case A "
            "secara sengaja ditetapkan sebagai reference distribution."
        )
    return common, mismatches


def load_two_case_state(
    cases: dict[str, CasePaths],
    publication_config: dict,
) -> dict[str, dict]:
    state = {}
    for slot in ("a", "b"):
        case = cases[slot]
        sampling = load_sampling_config(case)
        quality = preferred_gp_quality(case.cv_dir, publication_config)
        uq_check = ensure_sa_compatible_uq(case.uq_dir)
        print(f"[{case.key}] {uq_check}")
        state[slot] = {
            "paths": case,
            "sampling": sampling,
            "quality": quality,
            "uq_mode_check": uq_check,
        }
    return state


def build_quality_table(
    state: dict[str, dict], selected_outputs: list[str],
    inference_outputs: list[str],
) -> pd.DataFrame:
    records = []
    columns = (
        "r2_mean",
        "r2_std",
        "rmse_mean",
        "rmse_std",
        "rmse_over_mc_noise",
        "z_mean",
        "z_std",
        "ks_statistic",
        "ks_p_value_nominal",
        "coverage_95",
        "calibration_gate",
        "publication_status",
        "priority_qoi",
        "draft_included",
        "inference_eligible",
        "provisional",
        "improvement_required",
        "publication_scope",
        "global_reliability_eligible",
        "gate_reason",
    )
    for slot in ("a", "b"):
        case = state[slot]["paths"]
        for row in state[slot]["quality"].itertuples():
            record = {
                "case": case.key,
                "label": case.label,
                "output": row.output,
                "two_case_draft_included": row.output in selected_outputs,
                "two_case_inference_eligible": row.output in inference_outputs,
            }
            record.update(
                {
                    column: getattr(row, column, np.nan)
                    for column in columns
                }
            )
            records.append(record)
    return pd.DataFrame(records)


def build_two_case_morris(
    state: dict[str, dict],
    outputs: list[str],
    common_parameters: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Gabungkan Morris dua kasus dan hitung agreement terhadap Sobol."""
    morris_frames = []
    sobol_frames = []
    for slot in ("a", "b"):
        case = state[slot]["paths"]
        morris_frames.append(
            load_morris_collection(
                case.sa_dir,
                outputs,
                case=case.key,
                common_parameters=common_parameters,
            )
        )
        sobol_frames.append(
            load_sobol_collection(
                case.sa_dir,
                outputs,
                case=case.key,
                common_parameters=common_parameters,
            )
        )
    morris = pd.concat(
        [frame for frame in morris_frames if not frame.empty], ignore_index=True
    ) if any(not frame.empty for frame in morris_frames) else pd.DataFrame()
    sobol = pd.concat(
        [frame for frame in sobol_frames if not frame.empty], ignore_index=True
    ) if any(not frame.empty for frame in sobol_frames) else pd.DataFrame()
    agreement, merged = morris_sobol_agreement(
        morris,
        sobol,
        group_columns=("case",),
        common_only=True,
        top_k=3,
    )
    return morris, agreement, merged


def plot_two_case_morris(
    morris: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    """Bandingkan normalized mu-star pada parameter bersama."""
    if morris.empty:
        return []
    common = morris.loc[morris["is_common_parameter"]].copy()
    outputs = list(common["output"].drop_duplicates())[
        : int(config["figures"]["max_qoi_panels"])
    ]
    if not outputs:
        return []
    case_keys = [state[slot]["paths"].key for slot in ("a", "b")]
    labels = {state[slot]["paths"].key: state[slot]["paths"].label for slot in ("a", "b")}
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.5 * nrows), squeeze=False
    )
    top_n = int(config["figures"]["top_parameters"])
    for axis, output in zip(axes.flat, outputs):
        rows = common.loc[common["output"] == output]
        top = (
            rows.groupby("parameter")["mu_star_normalized_common"]
            .max().sort_values(ascending=False).head(top_n).index.tolist()
        )
        positions = np.arange(len(top))
        width = 0.36
        for index, case in enumerate(case_keys):
            values = (
                rows.loc[rows["case"] == case]
                .set_index("parameter")
                .reindex(top)["mu_star_normalized_common"]
                .to_numpy(float)
            )
            axis.barh(
                positions + (index - 0.5) * width,
                values,
                height=width,
                color=CASE_COLORS[("a", "b")[index]],
                label=labels[case],
            )
        axis.set_yticks(positions)
        axis.set_yticklabels([_label(name, config) for name in top])
        axis.invert_yaxis()
        axis.set_xlabel(r"Normalized Morris $\mu^*$")
        axis.set_title(_label(output, config))
        axis.grid(axis="x", alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_morris_common_parameters"
    )


def plot_two_case_morris_sobol_agreement(
    merged: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    """Plot agreement normalized mu-star dan ST untuk Paper 1."""
    if merged.empty:
        return []
    data = merged.copy()
    denominator = data.groupby(["case", "output"])["ST"].transform("sum")
    data["ST_normalized_common"] = np.divide(
        data["ST"], denominator, out=np.full(len(data), np.nan), where=denominator > 0
    )
    outputs = list(data["output"].drop_duplicates())[
        : int(config["figures"]["max_qoi_panels"])
    ]
    case_by_slot = {slot: state[slot]["paths"].key for slot in ("a", "b")}
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.35 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        rows = data.loc[data["output"] == output]
        for slot in ("a", "b"):
            case = case_by_slot[slot]
            selected = rows.loc[rows["case"] == case]
            axis.scatter(
                selected["mu_star_normalized_common"],
                selected["ST_normalized_common"],
                s=22,
                alpha=0.8,
                color=CASE_COLORS[slot],
                label=state[slot]["paths"].label,
            )
        axis.plot([0, 1], [0, 1], "--", color="0.45", linewidth=1)
        axis.set_xlim(left=0)
        axis.set_ylim(bottom=0)
        axis.set_xlabel(r"Normalized Morris $\mu^*$")
        axis.set_ylabel(r"Normalized Sobol $S_T$")
        axis.set_title(_label(output, config))
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_morris_sobol_agreement"
    )


def build_two_case_extra_sa(
    state: dict[str, dict],
    outputs: list[str],
    common_parameters: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Gabungkan triangulasi SA dua kasus pada parameter bersama."""
    frames = [
        load_extra_sa_collection(
            state[slot]["paths"].sa_dir,
            outputs,
            case=state[slot]["paths"].key,
            common_parameters=common_parameters,
        )
        for slot in ("a", "b")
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


def plot_two_case_extra_sa_agreement(
    agreement: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    """Tampilkan konsistensi ranking raw--surrogate untuk lima metode."""
    if agreement.empty:
        return []
    data = agreement.copy()
    labels = {state[slot]["paths"].key: state[slot]["paths"].label for slot in ("a", "b")}
    data["row"] = data.apply(
        lambda row: f"{labels[row['case']]} | {_label(row['output'], config)}", axis=1
    )
    rows = list(dict.fromkeys(data["row"]))
    matrix = data.pivot(
        index="row", columns="method", values="spearman_rho_raw_vs_surrogate"
    ).reindex(index=rows, columns=EXTRA_METHODS)
    fig, axis = plt.subplots(
        figsize=(DOUBLE_COLUMN_IN, max(2.4, 0.38 * len(matrix) + 1.25))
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
                      ha="center", va="center", fontsize=6.5)
    axis.set_title("Raw OpenMC--surrogate sensitivity-rank agreement")
    fig.colorbar(image, ax=axis, label="Spearman rank correlation")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_extra_sa_raw_surrogate_agreement"
    )


def plot_two_case_extra_sa_consensus(
    consensus: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    """Bandingkan konsensus lima metode pada parameter bersama."""
    if consensus.empty:
        return []
    outputs = list(consensus["output"].drop_duplicates())[
        : int(config["figures"]["max_qoi_panels"])
    ]
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.5 * nrows), squeeze=False
    )
    slots = ("a", "b")
    case_keys = [state[slot]["paths"].key for slot in slots]
    top_n = int(config["figures"]["top_parameters"])
    for axis, output in zip(axes.flat, outputs):
        rows = consensus.loc[consensus["output"] == output]
        top = (
            rows.groupby("parameter")["consensus_rank_score"]
            .mean().sort_values(ascending=False).head(top_n).index.tolist()
        )
        positions = np.arange(len(top))
        width = 0.36
        for index, (slot, case) in enumerate(zip(slots, case_keys)):
            values = (
                rows.loc[rows["case"] == case].set_index("parameter")
                .reindex(top)["consensus_rank_score"]
            )
            axis.barh(
                positions + (index - 0.5) * width, values, height=width,
                color=CASE_COLORS[slot], label=state[slot]["paths"].label,
            )
        axis.set_yticks(positions)
        axis.set_yticklabels([_label(name, config) for name in top])
        axis.invert_yaxis()
        axis.set_xlim(0, 1.05)
        axis.set_xlabel("Five-method percentile-rank consensus")
        axis.set_title(_label(output, config))
        axis.grid(axis="x", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    handles, labels = axes.flat[0].get_legend_handles_labels()
    fig.legend(
        handles, labels, loc="lower center", bbox_to_anchor=(0.5, -0.04),
        ncol=2, frameon=False,
    )
    return save_publication_figure(
        fig, output_dir / "fig_two_case_extra_sa_driver_consensus"
    )


def load_campaign_values(
    state: dict[str, dict], outputs: list[str]
) -> dict[str, dict[str, np.ndarray]]:
    arrays = {}
    for output in outputs:
        arrays[output] = {}
        for slot in ("a", "b"):
            path = (
                state[slot]["paths"].uq_dir
                / f"uq_propagation_{output}.csv"
            )
            if not path.is_file():
                raise FileNotFoundError(
                    f"UQ mean_only tidak ditemukan: {path}"
                )
            data = pd.read_csv(path, usecols=[output])
            arrays[output][slot] = _finite_values(
                pd.to_numeric(data[output], errors="coerce").to_numpy(),
                f"UQ {state[slot]['paths'].key}/{output}",
            )
    return arrays


def campaign_level_tables(
    arrays: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    *,
    resamples: int,
    max_points: int,
    seed: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries = []
    differences = []
    for output, per_case in arrays.items():
        for slot in ("a", "b"):
            case = state[slot]["paths"]
            summaries.append(
                {
                    "comparison_scope": "campaign_level",
                    "case": case.key,
                    "label": case.label,
                    "output": output,
                    **describe_values(per_case[slot]),
                }
            )
        a = per_case["a"]
        b = per_case["b"]
        case_a = state["a"]["paths"]
        case_b = state["b"]["paths"]
        differences.append(
            {
                "comparison_scope": "campaign_level",
                "output": output,
                "case_a": case_a.key,
                "case_b": case_b.key,
                "difference_definition": f"{case_b.label} - {case_a.label}",
                "mean_difference": float(np.mean(b) - np.mean(a)),
                "relative_mean_difference_percent": (
                    float(100.0 * (np.mean(b) - np.mean(a)) / abs(np.mean(a)))
                    if np.mean(a) != 0.0
                    else np.nan
                ),
                "median_difference": float(np.median(b) - np.median(a)),
                "cohens_d_descriptive": cohens_d(a, b),
                "bootstrap_interval_interpretation": (
                    "Finite propagated-sample Monte Carlo interval; it does "
                    "not include surrogate-training or model-form uncertainty."
                ),
                **bootstrap_difference(
                    a,
                    b,
                    resamples=resamples,
                    max_points=max_points,
                    seed=stable_seed(
                        seed, output, case_a.key, case_b.key
                    ),
                ),
            }
        )
    return pd.DataFrame(summaries), pd.DataFrame(differences)


def matched_input_predictions(
    state: dict[str, dict],
    outputs: list[str],
    *,
    n_samples: int,
    seed: int,
    allow_shared_input_mismatch: bool,
) -> tuple[dict[str, dict[str, np.ndarray]], dict]:
    sampling_a = state["a"]["sampling"]
    sampling_b = state["b"]["sampling"]
    common, mismatches = validate_shared_input_definitions(
        sampling_a,
        sampling_b,
        allow_mismatch=allow_shared_input_mismatch,
    )
    common_x = sample_inputs(
        common,
        n_samples,
        seed=seed,
        sampling_config=sampling_a,
    )
    common_columns = {
        name: common_x[:, index] for index, name in enumerate(common)
    }

    predictions = {}
    for output in outputs:
        predictions[output] = {}
        for slot in ("a", "b"):
            case = state[slot]["paths"]
            sampling = state[slot]["sampling"]
            model_path = case.models_dir / f"gp_{output}.joblib"
            if not model_path.is_file():
                raise FileNotFoundError(f"Model GP tidak ditemukan: {model_path}")
            surrogate = joblib.load(model_path)
            columns = []
            for name in surrogate.param_names:
                if name in common_columns:
                    columns.append(common_columns[name])
                elif name == "poison_concentration":
                    nominal = sampling.get("nominal", {}).get(name)
                    if nominal is None:
                        raise ValueError(
                            f"Nominal poison concentration tidak tersedia: {case.key}"
                        )
                    columns.append(np.full(n_samples, nominal, dtype=float))
                else:
                    raise ValueError(
                        f"Parameter model {case.key}/{output} tidak dapat "
                        f"dipetakan ke matched input: {name!r}."
                    )
            predictions[output][slot] = _finite_values(
                surrogate.predict(np.column_stack(columns)),
                f"prediksi matched-input {case.key}/{output}",
            )
    metadata = {
        "n_samples": int(n_samples),
        "seed": int(seed),
        "reference_distribution_case": state["a"]["paths"].key,
        "common_parameters_in_reference_order": common,
        "shared_input_definition_mismatches": mismatches,
        "shared_input_mismatch_override": bool(
            mismatches and allow_shared_input_mismatch
        ),
        "poison_concentration_mode": "nominal",
        "case_a_poison_concentration_wt_percent": sampling_a.get(
            "nominal", {}
        ).get("poison_concentration"),
        "case_b_poison_concentration_wt_percent": sampling_b.get(
            "nominal", {}
        ).get("poison_concentration"),
    }
    return predictions, metadata


def matched_input_tables(
    predictions: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries = []
    differences = []
    for output, per_case in predictions.items():
        for slot in ("a", "b"):
            case = state[slot]["paths"]
            summaries.append(
                {
                    "comparison_scope": "matched_input",
                    "case": case.key,
                    "label": case.label,
                    "output": output,
                    **describe_values(per_case[slot]),
                }
            )
        delta = _finite_values(
            per_case["b"] - per_case["a"], f"matched difference {output}"
        )
        case_a = state["a"]["paths"]
        case_b = state["b"]["paths"]
        differences.append(
            {
                "comparison_scope": "matched_input",
                "output": output,
                "case_a": case_a.key,
                "case_b": case_b.key,
                "difference_definition": f"{case_b.label} - {case_a.label}",
                "estimand": (
                    "Distribution of paired GP-mean differences over the "
                    "declared matched-input reference distribution."
                ),
                "fraction_of_matched_inputs_with_positive_difference": float(
                    np.mean(delta > 0.0)
                ),
                **{
                    f"difference_{key}": value
                    for key, value in describe_values(delta).items()
                },
            }
        )
    return pd.DataFrame(summaries), pd.DataFrame(differences)


def _panel_grid(outputs: list[str], height: float = 2.25):
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    return plt.subplots(
        nrows,
        ncols,
        figsize=(DOUBLE_COLUMN_IN, height * nrows),
        squeeze=False,
    )


def plot_campaign_cdf(
    arrays: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    outputs = list(arrays)
    fig, axes = _panel_grid(outputs)
    for axis, output in zip(axes.flat, outputs):
        for slot in ("a", "b"):
            values = np.sort(arrays[output][slot])
            cdf = np.arange(1, len(values) + 1) / len(values)
            axis.plot(
                values,
                cdf,
                color=CASE_COLORS[slot],
                label=state[slot]["paths"].label,
            )
        axis.set_title(_label(output, config))
        axis.set_xlabel(_label(output, config))
        axis.set_ylabel("Cumulative probability")
        axis.ticklabel_format(axis="x", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_campaign_cdf"
    )


def plot_campaign_intervals(
    summary: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    outputs = list(summary["output"].drop_duplicates())
    fig, axes = _panel_grid(outputs, height=2.15)
    order = [state[slot]["paths"].key for slot in ("a", "b")]
    for axis, output in zip(axes.flat, outputs):
        rows = summary.loc[summary["output"] == output].set_index("case").loc[order]
        mean = rows["mean"].to_numpy(float)
        xerr = np.vstack((mean - rows["q025"], rows["q975"] - mean))
        axis.errorbar(
            mean,
            np.arange(2),
            xerr=xerr,
            fmt="o",
            capsize=3,
            color="0.2",
            ecolor="0.35",
        )
        axis.set_yticks(np.arange(2))
        axis.set_yticklabels(
            [state[slot]["paths"].label for slot in ("a", "b")]
        )
        axis.set_title(_label(output, config))
        axis.set_xlabel("Mean and central 95% interval")
        axis.ticklabel_format(axis="x", style="plain", useOffset=False)
        axis.grid(axis="x", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_campaign_intervals"
    )


def plot_matched_differences(
    predictions: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    outputs = list(predictions)
    fig, axes = _panel_grid(outputs)
    difference_label = (
        f"{state['b']['paths'].label} - {state['a']['paths'].label}"
    )
    for axis, output in zip(axes.flat, outputs):
        delta = predictions[output]["b"] - predictions[output]["a"]
        axis.hist(
            delta,
            bins=45,
            density=True,
            color=COLORS[2],
            alpha=0.72,
            edgecolor="white",
        )
        axis.axvline(0.0, color="0.2", linestyle="--", linewidth=1)
        axis.axvline(
            np.median(delta), color=COLORS[1], linewidth=1.4, label="Median"
        )
        axis.set_title(_label(output, config))
        axis.set_xlabel(f"Paired GP-mean difference: {difference_label}")
        axis.set_ylabel("Density")
        axis.grid(alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_matched_differences"
    )


def plot_matched_scatter(
    predictions: dict[str, dict[str, np.ndarray]],
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    outputs = list(predictions)
    fig, axes = _panel_grid(outputs)
    for axis, output in zip(axes.flat, outputs):
        a = predictions[output]["a"]
        b = predictions[output]["b"]
        stride = max(1, len(a) // 5000)
        low = float(min(np.min(a), np.min(b)))
        high = float(max(np.max(a), np.max(b)))
        axis.plot([low, high], [low, high], "--", color="0.25", linewidth=1)
        axis.scatter(
            a[::stride],
            b[::stride],
            s=6,
            alpha=0.32,
            color=COLORS[0],
        )
        axis.set_title(_label(output, config))
        axis.set_xlabel(state["a"]["paths"].label)
        axis.set_ylabel(state["b"]["paths"].label)
        axis.ticklabel_format(style="plain", useOffset=False)
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_matched_scatter"
    )


def plot_quality_heatmap(
    quality: pd.DataFrame,
    state: dict[str, dict],
    config: dict,
    output_dir: Path,
) -> list[Path]:
    outputs = sorted(quality["output"].unique())
    keys = [state[slot]["paths"].key for slot in ("a", "b")]
    matrix = np.full((len(outputs), 2), np.nan)
    annotations = [["", ""] for _ in outputs]
    for i, output in enumerate(outputs):
        for j, key in enumerate(keys):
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
        figsize=(DOUBLE_COLUMN_IN, max(3.0, 0.38 * len(outputs)))
    )
    image = axis.imshow(matrix, cmap="RdYlGn", vmin=0, vmax=1, aspect="auto")
    axis.set_xticks(np.arange(2))
    axis.set_xticklabels(
        [state[slot]["paths"].label for slot in ("a", "b")]
    )
    axis.set_yticks(np.arange(len(outputs)))
    axis.set_yticklabels([_label(output, config) for output in outputs])
    axis.set_title("Cross-validated GP quality for the two-case demonstration")
    for i in range(len(outputs)):
        for j in range(2):
            axis.text(
                j, i, annotations[i][j], ha="center", va="center", fontsize=7
            )
    fig.colorbar(image, ax=axis, label="Cross-validated $R^2$")
    return save_publication_figure(
        fig, output_dir / "fig_two_case_quality_gate"
    )


def build_two_case_methodology(
    *,
    cases: dict[str, CasePaths],
    publication_config: dict,
    publication_config_path: str | Path,
    output_dir: str | Path,
    requested_outputs: list[str] | None = None,
    include_conditional: bool = False,
    matched_samples: int = 20_000,
    bootstrap_resamples: int = 1000,
    bootstrap_max_points: int = 5000,
    seed: int = 20260726,
    matched_seed: int | None = None,
    bootstrap_seed: int | None = None,
    allow_shared_input_mismatch: bool = False,
) -> dict:
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    apply_publication_style()
    matched_seed = seed if matched_seed is None else int(matched_seed)
    bootstrap_seed = seed if bootstrap_seed is None else int(bootstrap_seed)
    state = load_two_case_state(cases, publication_config)
    for slot in ("a", "b"):
        state[slot]["quality"] = annotate_quality_scope(
            state[slot]["quality"],
            publication_config,
            include_conditional=include_conditional,
        )
    qualities = [state[slot]["quality"] for slot in ("a", "b")]
    outputs = common_draft_outputs(
        qualities,
        publication_config,
    )
    if requested_outputs is not None:
        outputs = common_draft_outputs(
            qualities, publication_config, requested=requested_outputs
        )
    if not outputs:
        raise ValueError("Tidak ada QoI dalam scope draft kedua campaign.")
    inference_outputs = [
        output
        for output in common_inference_outputs(qualities)
        if output in outputs
    ]
    provisional_priority = provisional_priority_outputs(qualities, outputs)
    provisional_outputs = selected_provisional_outputs(qualities, outputs)
    display_config = label_provisional_outputs(
        publication_config, provisional_outputs
    )

    quality = build_quality_table(state, outputs, inference_outputs)
    campaign_arrays = load_campaign_values(state, outputs)
    campaign_summary, campaign_difference = campaign_level_tables(
        campaign_arrays,
        state,
        resamples=bootstrap_resamples,
        max_points=bootstrap_max_points,
        seed=bootstrap_seed,
    )
    predictions, matched_metadata = matched_input_predictions(
        state,
        outputs,
        n_samples=matched_samples,
        seed=matched_seed,
        allow_shared_input_mismatch=allow_shared_input_mismatch,
    )
    matched_summary, matched_difference = matched_input_tables(
        predictions, state
    )
    morris, morris_sobol_summary, morris_sobol_points = build_two_case_morris(
        state,
        outputs,
        matched_metadata["common_parameters_in_reference_order"],
    )
    extra_indices, extra_agreement, extra_consensus = build_two_case_extra_sa(
        state,
        outputs,
        matched_metadata["common_parameters_in_reference_order"],
    )

    artifacts = []
    artifacts += _write_table_formats(
        quality,
        output_dir / "tables" / "quality" / "table_two_case_quality",
        "Cross-validated GP quality and eligibility for the methodology demonstration.",
    )
    artifacts += _write_table_formats(
        attach_output_scope(
            campaign_summary,
            inference_outputs=inference_outputs,
            provisional_outputs=provisional_outputs,
        ),
        output_dir
        / "tables"
        / "campaign_level"
        / "table_two_case_campaign_uq",
        "Campaign-level UQ summary; each campaign retains its own input distribution.",
    )
    artifacts += _write_table_formats(
        attach_output_scope(
            campaign_difference,
            inference_outputs=inference_outputs,
            provisional_outputs=provisional_outputs,
        ),
        output_dir
        / "tables"
        / "campaign_level"
        / "table_two_case_campaign_difference",
        "Independent-distribution differences; bootstrap intervals quantify finite propagated-sample Monte Carlo error only.",
    )
    artifacts += _write_table_formats(
        attach_output_scope(
            matched_summary,
            inference_outputs=inference_outputs,
            provisional_outputs=provisional_outputs,
        ),
        output_dir
        / "tables"
        / "matched_input"
        / "table_two_case_matched_uq",
        "GP-mean summary on an identical matched-input reference sample.",
    )
    artifacts += _write_table_formats(
        attach_output_scope(
            matched_difference,
            inference_outputs=inference_outputs,
            provisional_outputs=provisional_outputs,
        ),
        output_dir
        / "tables"
        / "matched_input"
        / "table_two_case_matched_difference",
        "Paired GP-mean differences over the matched-input reference distribution.",
    )
    if not morris.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                morris,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            output_dir / "tables" / "sensitivity" / "table_two_case_morris",
            "Morris screening with shared and poison-specific parameters explicitly identified.",
        )
    if not morris_sobol_summary.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                morris_sobol_summary,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            output_dir
            / "tables"
            / "sensitivity"
            / "table_two_case_morris_sobol_agreement",
            "Rank agreement between Morris mu-star and Sobol total-order indices on shared parameters.",
        )
    if not extra_indices.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_indices,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            output_dir / "tables" / "sensitivity" / "table_two_case_extra_sa_indices",
            "Raw OpenMC and surrogate complementary sensitivity indices for two campaigns.",
        )
    if not extra_agreement.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_agreement,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            output_dir / "tables" / "sensitivity" / "table_two_case_extra_sa_agreement",
            "Raw OpenMC--surrogate ranking agreement for five complementary methods.",
        )
    if not extra_consensus.empty:
        artifacts += _write_table_formats(
            attach_output_scope(
                extra_consensus,
                inference_outputs=inference_outputs,
                provisional_outputs=provisional_outputs,
            ),
            output_dir / "tables" / "sensitivity" / "table_two_case_extra_sa_consensus",
            "Two-case driver consensus from within-method percentile ranks.",
        )
    artifacts += plot_campaign_cdf(
        campaign_arrays,
        state,
        display_config,
        output_dir / "figures" / "main" / "campaign_level",
    )
    artifacts += plot_campaign_intervals(
        campaign_summary,
        state,
        display_config,
        output_dir / "figures" / "main" / "campaign_level",
    )
    artifacts += plot_matched_differences(
        predictions,
        state,
        display_config,
        output_dir / "figures" / "main" / "matched_input",
    )
    artifacts += plot_matched_scatter(
        predictions,
        state,
        display_config,
        output_dir / "figures" / "supplementary" / "matched_input",
    )
    artifacts += plot_quality_heatmap(
        quality,
        state,
        display_config,
        output_dir / "figures" / "supplementary" / "quality",
    )
    artifacts += plot_two_case_morris(
        morris,
        state,
        display_config,
        output_dir / "figures" / "supplementary" / "sensitivity",
    )
    artifacts += plot_two_case_morris_sobol_agreement(
        morris_sobol_points,
        state,
        display_config,
        output_dir / "figures" / "main" / "sensitivity",
    )
    artifacts += plot_two_case_extra_sa_agreement(
        extra_agreement,
        state,
        display_config,
        output_dir / "figures" / "supplementary" / "sensitivity",
    )
    artifacts += plot_two_case_extra_sa_consensus(
        extra_consensus,
        state,
        display_config,
        output_dir / "figures" / "supplementary" / "sensitivity",
    )

    manifest = {
        "schema_version": 1,
        "paper": "paper_1_methodology",
        "bundle": output_dir.name,
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(
            timespec="seconds"
        ),
        "scientific_scope": (
            "Methodology demonstration only; no burnable-poison physical "
            "mechanism is inferred by this generator."
        ),
        "comparison_scopes": {
            "campaign_level": (
                "Each campaign retains its prescribed uncertainty distribution."
            ),
            "matched_input": (
                "Both GP means are evaluated on identical shared fabrication "
                "inputs; poison concentration is fixed at its nominal value."
            ),
        },
        "cases": {
            slot: {
                "key": state[slot]["paths"].key,
                "label": state[slot]["paths"].label,
                "campaign_root": str(state[slot]["paths"].campaign_root),
                "poison_type": state[slot]["sampling"]["poison_type"],
                "cv_dir": str(state[slot]["paths"].cv_dir),
                "models_dir": str(state[slot]["paths"].models_dir),
                "uq_dir": str(state[slot]["paths"].uq_dir),
                "uq_mode_check": state[slot]["uq_mode_check"],
            }
            for slot in ("a", "b")
        },
        "publication_config": str(Path(publication_config_path).resolve()),
        "include_conditional_qoi": bool(include_conditional),
        "publication_stage": publication_stage(publication_config),
        "priority_qoi": priority_qoi(publication_config),
        "draft_included_outputs": outputs,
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
        "matched_input_metadata": matched_metadata,
        "bootstrap": {
            "resamples": int(bootstrap_resamples),
            "max_points_per_case": int(bootstrap_max_points),
            "seed": int(bootstrap_seed),
            "interpretation": (
                "Finite propagated-sample Monte Carlo interval only; no "
                "surrogate-training or model-form uncertainty."
            ),
        },
        "artifacts": [
            str(path.relative_to(output_dir)) for path in artifacts
        ],
    }
    manifest_path = output_dir / "two_case_comparison_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    update_paper_artifact_index(output_dir)
    print(json.dumps(manifest, indent=2))
    return manifest


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case-a-root", required=True, type=Path)
    parser.add_argument("--case-b-root", required=True, type=Path)
    parser.add_argument("--case-a-key", choices=CASE_KEYS, default="none")
    parser.add_argument("--case-b-key", choices=CASE_KEYS, default="gadolinia")
    parser.add_argument("--case-a-label")
    parser.add_argument("--case-b-label")
    parser.add_argument("--outputs", nargs="+")
    parser.add_argument(
        "--output",
        dest="single_output",
        help="Alias kompatibilitas untuk satu QoI; gunakan --outputs untuk beberapa.",
    )
    parser.add_argument(
        "--publication-config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "config/publication.example.json",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--include-conditional", action="store_true")
    parser.add_argument("--matched-samples", type=int, default=20_000)
    parser.add_argument("--bootstrap-resamples", type=int, default=1000)
    parser.add_argument("--bootstrap-max-points", type=int, default=5000)
    parser.add_argument("--seed", type=int, default=20260726)
    parser.add_argument(
        "--matched-seed",
        type=int,
        help="Alias kompatibilitas; default mengikuti --seed.",
    )
    parser.add_argument(
        "--bootstrap-seed",
        type=int,
        help="Alias kompatibilitas; default mengikuti --seed.",
    )
    parser.add_argument(
        "--allow-shared-input-mismatch",
        action="store_true",
        help=(
            "Gunakan distribusi case A sebagai matched-input reference walau "
            "definisi parameter bersama berbeda. Mismatch dicatat di manifest."
        ),
    )
    args = parser.parse_args()
    if args.case_a_key == args.case_b_key:
        parser.error("--case-a-key dan --case-b-key harus berbeda.")
    if args.outputs and args.single_output:
        parser.error("Gunakan --output atau --outputs, bukan keduanya.")
    if args.matched_samples <= 0:
        parser.error("--matched-samples harus positif.")
    if args.bootstrap_resamples < 100:
        parser.error("--bootstrap-resamples minimal 100.")
    if args.bootstrap_max_points <= 10:
        parser.error("--bootstrap-max-points harus >10.")
    if args.output_dir is None:
        if (args.case_a_key, args.case_b_key) != ("none", "gadolinia"):
            parser.error(
                "--output-dir wajib untuk pasangan selain none–gadolinia."
            )
        args.output_dir = PAPER_1_TWO_CASE
    return args


def main():
    args = parse_args()
    cases = {
        "a": infer_case_paths(
            args.case_a_key,
            args.case_a_root,
            args.case_a_label or DEFAULT_CASE_LABELS[args.case_a_key],
        ),
        "b": infer_case_paths(
            args.case_b_key,
            args.case_b_root,
            args.case_b_label or DEFAULT_CASE_LABELS[args.case_b_key],
        ),
    }
    config = json.loads(
        args.publication_config.read_text(encoding="utf-8")
    )
    requested_outputs = (
        args.outputs
        if args.outputs is not None
        else ([args.single_output] if args.single_output else None)
    )
    build_two_case_methodology(
        cases=cases,
        publication_config=config,
        publication_config_path=args.publication_config,
        output_dir=args.output_dir,
        requested_outputs=requested_outputs,
        include_conditional=args.include_conditional,
        matched_samples=args.matched_samples,
        bootstrap_resamples=args.bootstrap_resamples,
        bootstrap_max_points=args.bootstrap_max_points,
        seed=args.seed,
        matched_seed=args.matched_seed,
        bootstrap_seed=args.bootstrap_seed,
        allow_shared_input_mismatch=args.allow_shared_input_mismatch,
    )


if __name__ == "__main__":
    main()
