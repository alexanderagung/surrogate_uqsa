# Last updated: 2026-09-11 21:32:02 WIB

"""Build traceable, publication-quality figures and tables from pipeline CSV/JSON.

This generator deliberately does not load serialized GP/PCE models. It reads
auditable tabular outputs so a paper bundle remains reproducible across Python
and library versions.
"""

from __future__ import annotations

import argparse
import json
import math
import textwrap
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

from reactor.simulation_config import OPENMC_RUN_SETTINGS, active_histories
from surrogate.uq_manifest import ensure_sa_compatible_uq

from .output_layout import update_paper_artifact_index
from .build_openmc_physics import build_openmc_physics_bundle
from .extra_sa_analysis import (
    EXTRA_METHODS,
    METHOD_LABELS,
    METHOD_ROLES,
    load_extra_sa_collection,
    method_consensus,
    raw_surrogate_agreement,
)
from .draft_scope import (
    annotate_quality_scope,
    label_provisional_outputs,
    priority_qoi,
    publication_stage,
)
from .morris_analysis import (
    load_morris_collection,
    load_sobol_collection,
    morris_sobol_agreement,
)
from .quality_gates import preferred_gp_quality
from .style import COLORS, DOUBLE_COLUMN_IN, apply_publication_style, save_publication_figure


def _config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _safe_name(name: str) -> str:
    return "".join(char if char.isalnum() or char in "_-" else "_" for char in name)


def _label(name: str, config: dict) -> str:
    return config.get("labels", {}).get(name, name.replace("_", " ").title())


def _find_table(directory: Path | None, name: str) -> Path | None:
    if directory is None:
        return None
    candidates = (directory / "tables" / name, directory / name)
    return next((path for path in candidates if path.exists()), None)


def _draft_selected(
    quality: pd.DataFrame, include_conditional: bool
) -> pd.DataFrame:
    """Pilih scope draft jika tersedia, dengan fallback kompatibilitas lama."""
    if "draft_included" in quality:
        return quality.loc[quality["draft_included"]]
    allowed = {"accepted", "conditional"} if include_conditional else {"accepted"}
    return quality.loc[quality["publication_status"].isin(allowed)]


def _attach_qoi_scope(data: pd.DataFrame, quality: pd.DataFrame) -> pd.DataFrame:
    if data.empty or "output" not in data:
        return data
    columns = [
        name for name in (
            "output", "priority_qoi", "draft_included", "inference_eligible",
            "provisional", "improvement_required", "publication_scope",
            "publication_status", "gate_reason",
        ) if name in quality
    ]
    # Status dari quality table bersifat authoritative; hindari suffix _x/_y
    # bila builder upstream sudah membawa beberapa kolom scope yang sama.
    base = data.drop(
        columns=[name for name in columns if name != "output" and name in data],
        errors="ignore",
    )
    return base.merge(
        quality[columns].drop_duplicates("output"),
        on="output", how="left", validate="many_to_one",
    )


def _write_table_formats(df: pd.DataFrame, base: Path, caption: str) -> list[Path]:
    base.parent.mkdir(parents=True, exist_ok=True)
    paths = [base.with_suffix(".csv"), base.with_suffix(".md"), base.with_suffix(".tex")]
    df.to_csv(paths[0], index=False, float_format="%.8g")
    display = df.copy()
    for column in display.select_dtypes(include=[np.number]).columns:
        display[column] = display[column].map(
            lambda value: "" if pd.isna(value) else f"{value:.6g}"
        )
    headers = [str(column).replace("|", "\\|") for column in display.columns]
    markdown = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in display.itertuples(index=False, name=None):
        markdown.append(
            "| " + " | ".join(str(value).replace("|", "\\|") for value in row) + " |"
        )
    paths[1].write_text(
        f"<!-- {caption} -->\n\n" + "\n".join(markdown) + "\n",
        encoding="utf-8",
    )
    paths[2].write_text(
        "% " + caption + "\n" + df.to_latex(index=False, escape=True, float_format="%.5g"),
        encoding="utf-8",
    )
    return paths


def build_cv_table(quality: pd.DataFrame, table_dir: Path) -> list[Path]:
    columns = [
        column for column in (
            "output", "r2_mean", "r2_std", "rmse_mean", "rmse_std",
            "mean_mc_noise_std", "rmse_over_mc_noise", "z_mean", "z_std",
            "ks_statistic", "ks_p_value_nominal", "coverage_95",
            "mean_nlpd", "mean_crps", "calibration_gate",
            "publication_status", "priority_qoi", "draft_included",
            "inference_eligible", "provisional", "improvement_required",
            "publication_scope", "global_reliability_eligible",
        )
        if column in quality.columns
    ]
    return _write_table_formats(
        quality[columns],
        table_dir / "table_surrogate_cv",
        "Cross-validation metrics and predeclared publication-quality gate.",
    )


def build_openmc_settings_table(table_dir: Path) -> list[Path]:
    rows = [{"setting": key, "value": value} for key, value in OPENMC_RUN_SETTINGS.items()]
    rows.append({"setting": "active_histories", "value": active_histories()})
    return _write_table_formats(
        pd.DataFrame(rows),
        table_dir / "table_openmc_settings",
        "OpenMC production settings used for each sampled model.",
    )


def build_input_uncertainty_table(
    sampling_config_path: Path | None,
    models_dir: Path,
    config: dict,
    table_dir: Path,
) -> list[Path]:
    payload = None
    if sampling_config_path is not None and not sampling_config_path.exists():
        raise FileNotFoundError(f"sampling_config tidak ditemukan: {sampling_config_path}")
    if sampling_config_path is not None:
        payload = json.loads(sampling_config_path.read_text(encoding="utf-8"))
    else:
        manifest = models_dir / "training_manifest.json"
        if manifest.exists():
            payload = json.loads(manifest.read_text(encoding="utf-8")).get(
                "sampling_config"
            )
    if not payload:
        return []
    records = []
    for name in payload.get("parameter_names", []):
        limits = payload.get("limits", {}).get(name, [np.nan, np.nan])
        records.append(
            {
                "parameter": name,
                "label": _label(name, config),
                "distribution": "truncated normal",
                "nominal": payload.get("nominal", {}).get(name, np.nan),
                "standard_deviation": payload.get("std", {}).get(name, np.nan),
                "lower_bound": limits[0],
                "upper_bound": limits[1],
            }
        )
    return _write_table_formats(
        pd.DataFrame(records),
        table_dir / "table_input_uncertainty",
        "Uncertain input distributions used by LHS and surrogate propagation.",
    )


def build_parity_figure(
    cv_dir: Path, quality: pd.DataFrame, config: dict, output_dir: Path,
    include_conditional: bool,
) -> list[Path]:
    selected = _draft_selected(quality, include_conditional)
    selected = selected.head(int(config["figures"]["max_qoi_panels"]))
    available = [
        row for row in selected.itertuples()
        if (cv_dir / f"cv_predictions_{row.output}.csv").exists()
    ]
    if not available:
        return []
    ncols = min(3, len(available))
    nrows = math.ceil(len(available) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.35 * nrows), squeeze=False
    )
    for axis, row in zip(axes.flat, available):
        data = pd.read_csv(cv_dir / f"cv_predictions_{row.output}.csv")
        lo = min(data["y_true"].min(), data["gp_pred"].min())
        hi = max(data["y_true"].max(), data["gp_pred"].max())
        axis.plot([lo, hi], [lo, hi], "--", color="0.2", linewidth=1)
        axis.scatter(data["y_true"], data["gp_pred"], s=8, alpha=0.5, color=COLORS[0])
        axis.set_title(
            f"{_label(row.output, config)}\n"
            f"$R^2_{{CV}}$={row.r2_mean:.3f} ({row.publication_status})"
        )
        axis.set_xlabel("OpenMC")
        axis.set_ylabel("GP prediction")
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(available):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_cv_parity")


def build_residual_figure(
    cv_dir: Path, quality: pd.DataFrame, config: dict, output_dir: Path
) -> list[Path]:
    selected = _draft_selected(quality, True).head(
        int(config["figures"]["max_qoi_panels"])
    )
    available = [
        row for row in selected.itertuples()
        if (cv_dir / f"cv_predictions_{row.output}.csv").exists()
    ]
    if not available:
        return []
    ncols = min(3, len(available))
    nrows = math.ceil(len(available) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, row in zip(axes.flat, available):
        data = pd.read_csv(cv_dir / f"cv_predictions_{row.output}.csv")
        residual = data["y_true"] - data["gp_pred"]
        axis.scatter(data["gp_pred"], residual, s=7, alpha=0.45, color=COLORS[0])
        axis.axhline(0, linestyle="--", color="0.2", linewidth=1)
        axis.set_title(_label(row.output, config))
        axis.set_xlabel("GP prediction")
        axis.set_ylabel("OpenMC − GP residual")
        axis.ticklabel_format(axis="both", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(available):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_cv_residuals")


def build_calibration_figures(
    cv_dir: Path, quality: pd.DataFrame, config: dict, output_dir: Path
) -> list[Path]:
    """Buat Q-Q, PIT, dan empirical-coverage plot per QoI."""
    artifacts: list[Path] = []
    max_panels = int(config["figures"]["max_qoi_panels"])
    for row in _draft_selected(quality, True).head(max_panels).itertuples():
        path = cv_dir / f"cv_predictions_{row.output}.csv"
        if not path.is_file():
            continue
        data = pd.read_csv(path)
        required = {"standardized_residual", "pit"}
        if not required.issubset(data.columns):
            continue
        z = pd.to_numeric(
            data["standardized_residual"], errors="coerce"
        ).dropna().to_numpy(float)
        pit = pd.to_numeric(data["pit"], errors="coerce").dropna().to_numpy(float)
        if len(z) < 3 or len(pit) < 3:
            continue

        fig, axes = plt.subplots(1, 3, figsize=(DOUBLE_COLUMN_IN, 2.35))
        probabilities = (np.arange(len(z)) + 0.5) / len(z)
        theoretical = stats.norm.ppf(probabilities)
        observed = np.sort(z)
        lo = min(theoretical.min(), observed.min())
        hi = max(theoretical.max(), observed.max())
        axes[0].plot([lo, hi], [lo, hi], "--", color="0.2", linewidth=1)
        axes[0].scatter(
            theoretical, observed, s=7, alpha=0.45, color=COLORS[0]
        )
        axes[0].set_xlabel("Standard-normal quantile")
        axes[0].set_ylabel("OOF standardized residual")
        axes[0].set_title("Normal Q–Q")

        pit_sorted = np.sort(pit)
        empirical = np.arange(1, len(pit_sorted) + 1) / len(pit_sorted)
        axes[1].plot([0, 1], [0, 1], "--", color="0.2", linewidth=1)
        axes[1].plot(pit_sorted, empirical, color=COLORS[0], linewidth=1.2)
        axes[1].set_xlabel("PIT")
        axes[1].set_ylabel("Empirical cumulative probability")
        axes[1].set_title("PIT calibration")

        levels = np.asarray([0.68, 0.90, 0.95, 0.99])
        quantiles = stats.norm.ppf((1.0 + levels) / 2.0)
        empirical_coverage = [
            float(np.mean(np.abs(z) <= quantile)) for quantile in quantiles
        ]
        axes[2].plot([0.65, 1.0], [0.65, 1.0], "--", color="0.2", linewidth=1)
        axes[2].plot(
            levels, empirical_coverage, "o-", color=COLORS[0], linewidth=1.2
        )
        axes[2].set_xlim(0.65, 1.0)
        axes[2].set_ylim(0.65, 1.0)
        axes[2].set_xlabel("Nominal central coverage")
        axes[2].set_ylabel("Empirical OOF coverage")
        axes[2].set_title("Interval coverage")

        for axis in axes:
            axis.grid(alpha=0.2)
        fig.suptitle(
            f"{_label(row.output, config)} — calibration: "
            f"{getattr(row, 'calibration_gate', 'not_available')}"
        )
        artifacts += save_publication_figure(
            fig,
            output_dir / f"fig_calibration_{_safe_name(row.output)}",
        )
    return artifacts


def build_quality_gate_figure(
    quality: pd.DataFrame, config: dict, output_dir: Path
) -> list[Path]:
    if quality.empty:
        return []
    rows = quality.sort_values("r2_mean", ascending=True)
    color_map = {
        "accepted": COLORS[2],
        "conditional": COLORS[4],
        "rejected": COLORS[1],
        "not_available": "0.6",
    }
    fig, axis = plt.subplots(
        figsize=(DOUBLE_COLUMN_IN, max(3.0, 0.32 * len(rows)))
    )
    axis.barh(
        [_label(name, config) for name in rows["output"]],
        rows["r2_mean"],
        color=[color_map.get(status, "0.6") for status in rows["publication_status"]],
    )
    accepted = float(config["quality_gates"]["accepted_r2_min"])
    conditional = float(config["quality_gates"]["conditional_r2_min"])
    axis.axvline(accepted, color=COLORS[2], linestyle="--", label="Accepted threshold")
    axis.axvline(
        conditional, color=COLORS[4], linestyle=":", label="Conditional threshold"
    )
    axis.set_xlabel("Cross-validated $R^2$")
    axis.set_title("Surrogate publication-quality gate")
    axis.grid(axis="x", alpha=0.2)
    axis.legend()
    return save_publication_figure(fig, output_dir / "fig_qoi_quality_gate")


def build_learning_curve_figure(
    validation_dir: Path | None, quality: pd.DataFrame, config: dict,
    output_dir: Path, include_conditional: bool,
) -> list[Path]:
    path = _find_table(validation_dir, "learning_curve_metrics.csv")
    if path is None:
        return []
    data = pd.read_csv(path)
    accepted = set(_draft_selected(quality, include_conditional)["output"])
    data = data.loc[(data["model"] == "gp") & data["output"].isin(accepted)]
    outputs = list(data["output"].drop_duplicates())[: int(config["figures"]["max_qoi_panels"])]
    if not outputs:
        return []
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        rows = data.loc[data["output"] == output].sort_values("n_train_total")
        axis.errorbar(
            rows["n_train_total"], rows["rmse_mean"],
            yerr=rows.get("rmse_std"), marker="o", capsize=2.5, color=COLORS[0],
        )
        if "mean_mc_noise_std" in rows and rows["mean_mc_noise_std"].notna().any():
            axis.plot(
                rows["n_train_total"], rows["mean_mc_noise_std"], "--",
                color=COLORS[1], label="Mean MC noise",
            )
            axis.legend()
        axis.set_title(_label(output, config))
        axis.set_xlabel("Training sample size")
        axis.set_ylabel("Cross-validated RMSE")
        axis.ticklabel_format(axis="y", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_learning_curves")


def build_holdout_figure(
    validation_dir: Path | None, quality: pd.DataFrame, config: dict,
    output_dir: Path,
) -> list[Path]:
    path = _find_table(validation_dir, "batch_holdout_metrics.csv")
    if path is None:
        return []
    data = pd.read_csv(path)
    selected = set(_draft_selected(quality, True)["output"])
    data = data.loc[(data["model"] == "gp") & data["output"].isin(selected)].copy()
    if data.empty:
        return []
    data["direction"] = data["train_batch"].astype(str) + "→" + data["test_batch"].astype(str)
    outputs = list(data["output"].drop_duplicates())[
        : int(config["figures"]["max_qoi_panels"])
    ]
    ncols = min(3, len(outputs))
    nrows = math.ceil(len(outputs) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, output in zip(axes.flat, outputs):
        rows = data.loc[data["output"] == output]
        axis.bar(rows["direction"], rows["normalized_rmse"], color=COLORS[: len(rows)])
        axis.set_title(_label(output, config))
        axis.set_xlabel("Train→test slice")
        axis.set_ylabel("Normalized RMSE")
        axis.grid(axis="y", alpha=0.2)
    for axis in axes.flat[len(outputs):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_directional_holdout")


def build_uq_figure(
    uq_dir: Path | None, quality: pd.DataFrame, config: dict, output_dir: Path,
    include_conditional: bool,
) -> tuple[list[Path], pd.DataFrame]:
    if uq_dir is None:
        return [], pd.DataFrame()
    selected = _draft_selected(quality, include_conditional)
    records, datasets = [], []
    for row in selected.itertuples():
        path = uq_dir / f"uq_propagation_{row.output}.csv"
        if not path.exists():
            continue
        values = pd.to_numeric(pd.read_csv(path, usecols=[row.output])[row.output], errors="coerce").dropna()
        records.append(
            {
                "output": row.output,
                "priority_qoi": getattr(row, "priority_qoi", False),
                "inference_eligible": getattr(row, "inference_eligible", False),
                "provisional": getattr(row, "provisional", False),
                "publication_status": row.publication_status,
                "n": len(values),
                "mean": values.mean(),
                "std": values.std(ddof=1),
                "q025": values.quantile(0.025),
                "median": values.median(),
                "q975": values.quantile(0.975),
            }
        )
        datasets.append((row.output, np.sort(values.to_numpy())))
        if len(datasets) >= int(config["figures"]["max_qoi_panels"]):
            break
    if not datasets:
        return [], pd.DataFrame(records)
    ncols = min(3, len(datasets))
    nrows = math.ceil(len(datasets) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.2 * nrows), squeeze=False
    )
    for axis, (output, values) in zip(axes.flat, datasets):
        cdf = np.arange(1, len(values) + 1) / len(values)
        axis.plot(values, cdf, color=COLORS[2])
        axis.set_title(_label(output, config))
        axis.set_xlabel(_label(output, config))
        axis.set_ylabel("Cumulative probability")
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(datasets):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_uq_cdf"), pd.DataFrame(records)


def build_sobol_figure(
    sa_dir: Path | None, quality: pd.DataFrame, config: dict, output_dir: Path,
    include_conditional: bool,
) -> tuple[list[Path], pd.DataFrame]:
    if sa_dir is None:
        return [], pd.DataFrame()
    selected = _draft_selected(quality, include_conditional)
    datasets, table_records = [], []
    for row in selected.itertuples():
        path = sa_dir / f"sobol_{row.output}.csv"
        if not path.exists():
            continue
        data = pd.read_csv(path).sort_values("ST", ascending=False).head(
            int(config["figures"]["top_parameters"])
        )
        datasets.append((row.output, data))
        for rank, item in enumerate(data.itertuples(), start=1):
            table_records.append(
                {
                    "output": row.output,
                    "priority_qoi": getattr(row, "priority_qoi", False),
                    "inference_eligible": getattr(row, "inference_eligible", False),
                    "provisional": getattr(row, "provisional", False),
                    "publication_status": row.publication_status,
                    "rank": rank,
                    "parameter": item.parameter,
                    "S1": item.S1,
                    "S1_conf": getattr(item, "S1_conf", np.nan),
                    "ST": item.ST,
                    "ST_conf": getattr(item, "ST_conf", np.nan),
                    "interaction_gap": item.ST - item.S1,
                }
            )
        if len(datasets) >= int(config["figures"]["max_qoi_panels"]):
            break
    if not datasets:
        return [], pd.DataFrame(table_records)
    ncols = min(3, len(datasets))
    nrows = math.ceil(len(datasets) / ncols)
    fig, axes = plt.subplots(
        nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.45 * nrows), squeeze=False
    )
    for axis, (output, data) in zip(axes.flat, datasets):
        positions = np.arange(len(data))
        axis.barh(positions + 0.18, data["ST"], height=0.34, color=COLORS[0], label="$S_T$")
        axis.barh(positions - 0.18, data["S1"], height=0.34, color=COLORS[4], label="$S_1$")
        axis.set_yticks(positions)
        axis.set_yticklabels([_label(name, config) for name in data["parameter"]])
        axis.invert_yaxis()
        axis.set_xlabel("Sobol index")
        axis.set_title(_label(output, config))
        axis.grid(axis="x", alpha=0.2)
        axis.legend()
    for axis in axes.flat[len(datasets):]:
        axis.axis("off")
    return save_publication_figure(fig, output_dir / "fig_sobol_main_effects"), pd.DataFrame(table_records)


def build_morris_outputs(
    sa_dir: Path | None,
    quality: pd.DataFrame,
    config: dict,
    output_dir: Path,
    include_conditional: bool,
) -> tuple[list[Path], pd.DataFrame, pd.DataFrame]:
    """Buat screening Morris dan cross-check ranking terhadap Sobol."""
    if sa_dir is None:
        return [], pd.DataFrame(), pd.DataFrame()
    outputs = _draft_selected(quality, include_conditional)["output"].astype(str).tolist()
    morris = load_morris_collection(sa_dir, outputs)
    if morris.empty:
        return [], morris, pd.DataFrame()
    sobol = load_sobol_collection(sa_dir, outputs)
    agreement, _ = morris_sobol_agreement(morris, sobol, top_k=3)

    panel_outputs = list(morris["output"].drop_duplicates())[
        : int(config["figures"]["max_qoi_panels"])
    ]
    ncols = min(3, len(panel_outputs))
    nrows = math.ceil(len(panel_outputs) / ncols)
    fig, axes = plt.subplots(
        nrows,
        ncols,
        figsize=(DOUBLE_COLUMN_IN, 2.4 * nrows),
        squeeze=False,
    )
    for axis, output in zip(axes.flat, panel_outputs):
        data = morris.loc[morris["output"] == output].copy()
        axis.errorbar(
            data["mu_star"],
            data["sigma"],
            xerr=data["mu_star_conf"],
            fmt="o",
            markersize=3.5,
            capsize=2,
            color=COLORS[0],
            ecolor="0.55",
            alpha=0.85,
        )
        maximum_mu_star = float(data["mu_star"].max())
        for row in data.head(2).itertuples():
            right_side = row.mu_star >= 0.7 * maximum_mu_star
            axis.annotate(
                _label(row.parameter, config),
                (row.mu_star, row.sigma),
                xytext=((-3 if right_side else 3), 4),
                textcoords="offset points",
                fontsize=6.5,
                ha="right" if right_side else "left",
            )
        axis.set_title(
            textwrap.fill(_label(output, config), width=24), fontsize=8.5
        )
        axis.set_xlabel(r"Morris $\mu^*$")
        axis.set_ylabel(r"Morris $\sigma$")
        axis.ticklabel_format(axis="both", style="plain", useOffset=False)
        axis.grid(alpha=0.2)
    for axis in axes.flat[len(panel_outputs):]:
        axis.axis("off")
    paths = save_publication_figure(
        fig, output_dir / "fig_morris_screening"
    )
    return paths, morris, agreement


def build_extra_sa_outputs(
    sa_dir: Path | None,
    quality: pd.DataFrame,
    config: dict,
    output_dir: Path,
    include_conditional: bool,
) -> tuple[list[Path], pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Buat triangulasi lima metode SA dan audit raw--surrogate."""
    if sa_dir is None:
        empty = pd.DataFrame()
        return [], empty, empty, empty
    outputs = _draft_selected(quality, include_conditional)["output"].astype(str).tolist()
    indices = load_extra_sa_collection(sa_dir, outputs)
    if indices.empty:
        empty = pd.DataFrame()
        return [], indices, empty, empty
    agreement, _ = raw_surrogate_agreement(indices, top_k=3)
    consensus_frames = []
    for source in ("raw", "surrogate"):
        frame = method_consensus(indices, source=source)
        if not frame.empty:
            frame.insert(2, "source", source)
            consensus_frames.append(frame)
    consensus = (
        pd.concat(consensus_frames, ignore_index=True)
        if consensus_frames
        else pd.DataFrame()
    )

    paths: list[Path] = []
    panel_outputs = outputs[: int(config["figures"]["max_qoi_panels"])]
    agreement_plot = agreement.loc[agreement["output"].isin(panel_outputs)]
    if not agreement_plot.empty:
        matrix = agreement_plot.pivot(
            index="output", columns="method", values="spearman_rho_raw_vs_surrogate"
        ).reindex(index=panel_outputs, columns=EXTRA_METHODS)
        fig, axis = plt.subplots(
            figsize=(DOUBLE_COLUMN_IN, max(2.1, 0.42 * len(matrix) + 1.2))
        )
        image = axis.imshow(matrix, aspect="auto", vmin=-1, vmax=1, cmap="coolwarm")
        axis.set_xticks(np.arange(len(matrix.columns)))
        axis.set_xticklabels([METHOD_LABELS[name] for name in matrix.columns])
        axis.set_yticks(np.arange(len(matrix.index)))
        axis.set_yticklabels([_label(name, config) for name in matrix.index])
        for row in range(matrix.shape[0]):
            for column in range(matrix.shape[1]):
                value = matrix.iloc[row, column]
                axis.text(
                    column, row, "--" if pd.isna(value) else f"{value:.2f}",
                    ha="center", va="center", fontsize=7,
                )
        axis.set_title("Raw OpenMC--surrogate sensitivity-rank agreement")
        fig.colorbar(image, ax=axis, label="Spearman rank correlation")
        paths += save_publication_figure(
            fig, output_dir / "fig_extra_sa_raw_surrogate_agreement"
        )

    if not consensus.empty and panel_outputs:
        ncols = min(3, len(panel_outputs))
        nrows = math.ceil(len(panel_outputs) / ncols)
        fig, axes = plt.subplots(
            nrows, ncols, figsize=(DOUBLE_COLUMN_IN, 2.45 * nrows), squeeze=False
        )
        top_n = int(config["figures"]["top_parameters"])
        for axis, output in zip(axes.flat, panel_outputs):
            rows = consensus.loc[consensus["output"] == output]
            top = (
                rows.loc[rows["source"] == "surrogate"]
                .nsmallest(top_n, "consensus_rank")["parameter"].tolist()
            )
            positions = np.arange(len(top))
            for offset, source, color in (
                (-0.17, "raw", COLORS[4]), (0.17, "surrogate", COLORS[0])
            ):
                values = (
                    rows.loc[rows["source"] == source]
                    .set_index("parameter").reindex(top)["consensus_rank_score"]
                )
                axis.barh(
                    positions + offset, values, height=0.32,
                    color=color, label=source.capitalize(),
                )
            axis.set_yticks(positions)
            axis.set_yticklabels([_label(name, config) for name in top])
            axis.invert_yaxis()
            axis.set_xlim(0, 1.05)
            axis.set_xlabel("Mean percentile-rank consensus")
            axis.set_title(textwrap.fill(_label(output, config), width=24))
            axis.grid(axis="x", alpha=0.2)
        for axis in axes.flat[len(panel_outputs):]:
            axis.axis("off")
        handles, labels = axes.flat[0].get_legend_handles_labels()
        fig.legend(
            handles, labels, loc="lower center", bbox_to_anchor=(0.5, -0.04),
            ncol=2, frameon=False,
        )
        paths += save_publication_figure(
            fig, output_dir / "fig_extra_sa_driver_consensus"
        )
    return paths, indices, agreement, consensus


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument(
        "--cv-dir", type=Path,
        help="Folder cv_report.json/cv_predictions_*.csv; defaults to models-dir.",
    )
    parser.add_argument("--validation-dir", type=Path)
    parser.add_argument(
        "--sampling-config",
        type=Path,
        help="sampling_config.json; defaults to sampling_config in training_manifest.json.",
    )
    parser.add_argument("--uq-dir", type=Path, help="Use the mean-only UQ directory for main UQ/SA reporting.")
    parser.add_argument("--sa-dir", type=Path)
    parser.add_argument(
        "--openmc-data-dir",
        type=Path,
        help=(
            "Folder tabel hasil reactor/extract_publication.py. Jika "
            "diberikan, generator menambah gambar OpenMC publication-ready."
        ),
    )
    parser.add_argument(
        "--case-label",
        choices=("none", "gadolinia", "erbia"),
        help="Identitas kasus untuk --openmc-data-dir.",
    )
    parser.add_argument(
        "--openmc-selection-basis",
        choices=("available-statepoint", "nominal-nearest", "matched-input", "bounding-case"),
        default="available-statepoint",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help=(
            "Folder bundle eksplisit. Gunakan struktur kanonik Paper 1 atau "
            "Paper 2 agar artifact index diperbarui otomatis."
        ),
    )
    parser.add_argument(
        "--config", type=Path,
        default=Path(__file__).resolve().parents[1] / "config/publication.example.json",
    )
    parser.add_argument("--include-conditional", action="store_true")
    parser.add_argument(
        "--allow-epistemic-uq",
        action="store_true",
        help=(
            "Izinkan bundle khusus memakai UQ with_gp_uncertainty. "
            "Default publikasi utama mewajibkan mean_only bila manifest tersedia."
        ),
    )
    args = parser.parse_args()
    if args.openmc_data_dir is not None and args.case_label is None:
        parser.error("--case-label wajib jika --openmc-data-dir digunakan.")

    config = _config(args.config)
    cv_dir = args.cv_dir or args.models_dir
    uq_mode_message = None
    if args.uq_dir is not None:
        uq_mode_message = ensure_sa_compatible_uq(
            args.uq_dir, allow_epistemic_uq=args.allow_epistemic_uq
        )
        print(uq_mode_message)
    apply_publication_style()
    figure_dir = args.output_dir / "figures" / "main"
    supplementary_dir = args.output_dir / "figures" / "supplementary"
    table_dir = args.output_dir / "tables"
    args.output_dir.mkdir(parents=True, exist_ok=True)

    quality = annotate_quality_scope(
        preferred_gp_quality(cv_dir, config),
        config,
        include_conditional=args.include_conditional,
    )
    provisional_outputs = quality.loc[
        quality["provisional"], "output"
    ].astype(str).tolist()
    provisional_priority = quality.loc[
        quality["provisional"] & quality["priority_qoi"], "output"
    ].astype(str).tolist()
    display_config = label_provisional_outputs(config, provisional_outputs)
    artifacts = []
    artifacts += build_openmc_settings_table(table_dir)
    artifacts += build_input_uncertainty_table(
        args.sampling_config, args.models_dir, display_config, table_dir
    )
    artifacts += build_cv_table(quality, table_dir)
    artifacts += build_parity_figure(
        cv_dir, quality, display_config, figure_dir, args.include_conditional
    )
    artifacts += build_learning_curve_figure(
        args.validation_dir, quality, display_config, figure_dir, args.include_conditional
    )
    artifacts += build_residual_figure(
        cv_dir, quality, display_config, supplementary_dir
    )
    artifacts += build_calibration_figures(
        cv_dir, quality, display_config, supplementary_dir
    )
    artifacts += build_quality_gate_figure(quality, display_config, supplementary_dir)
    artifacts += build_holdout_figure(
        args.validation_dir, quality, display_config, supplementary_dir
    )
    uq_paths, uq_table = build_uq_figure(
        args.uq_dir, quality, display_config, figure_dir, args.include_conditional
    )
    artifacts += uq_paths
    if not uq_table.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(uq_table, quality), table_dir / "table_uq_summary",
            "Input-uncertainty propagation summary using the GP predictive mean; provisional draft QoIs are explicitly flagged.",
        )
    sobol_paths, sobol_table = build_sobol_figure(
        args.sa_dir, quality, display_config, figure_dir, args.include_conditional
    )
    artifacts += sobol_paths
    if not sobol_table.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(sobol_table, quality), table_dir / "table_sobol_drivers",
            "Highest-ranked Sobol sensitivity drivers; provisional draft QoIs are explicitly flagged.",
        )
    morris_paths, morris_table, agreement_table = build_morris_outputs(
        args.sa_dir,
        quality,
        display_config,
        supplementary_dir / "sensitivity",
        args.include_conditional,
    )
    artifacts += morris_paths
    if not morris_table.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(morris_table, quality),
            table_dir / "table_morris_screening",
            "Morris elementary-effects screening for publication-qualified QoIs.",
        )
    if not agreement_table.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(agreement_table, quality),
            table_dir / "table_morris_sobol_agreement",
            "Rank agreement between Morris mu-star and total-order Sobol indices.",
        )
    extra_paths, extra_indices, extra_agreement, extra_consensus = (
        build_extra_sa_outputs(
            args.sa_dir,
            quality,
            display_config,
            supplementary_dir / "sensitivity",
            args.include_conditional,
        )
    )
    artifacts += extra_paths
    if not extra_indices.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(extra_indices, quality),
            table_dir / "table_extra_sa_indices",
            "Raw OpenMC and surrogate indices for five complementary sensitivity methods.",
        )
    if not extra_agreement.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(extra_agreement, quality),
            table_dir / "table_extra_sa_raw_surrogate_agreement",
            "Raw OpenMC--surrogate parameter-ranking agreement by sensitivity method.",
        )
    if not extra_consensus.empty:
        artifacts += _write_table_formats(
            _attach_qoi_scope(extra_consensus, quality),
            table_dir / "table_extra_sa_driver_consensus",
            "Cross-method driver consensus based on within-method percentile ranks.",
        )

    gate_path = table_dir / "qoi_publication_gate.csv"
    quality.drop(columns=["calibration"], errors="ignore").to_csv(
        gate_path, index=False
    )
    artifacts.append(gate_path)
    priority_status = quality.loc[
        quality["priority_qoi"],
        [
            "output", "publication_status", "gate_reason", "draft_included",
            "inference_eligible", "provisional", "improvement_required",
            "publication_scope", "global_reliability_eligible",
        ],
    ]
    if not priority_status.empty:
        artifacts += _write_table_formats(
            priority_status,
            table_dir / "provisional_priority_qoi" / "table_priority_qoi_status",
            "Draft-publication status of the five priority QoIs; provisional rows remain ineligible for confirmatory inference and reliability.",
        )
    manifest = {
        "schema_version": 2,
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds"),
        "inputs": {
            "models_dir": str(args.models_dir.resolve()),
            "cv_dir": str(cv_dir.resolve()),
            "validation_dir": str(args.validation_dir.resolve()) if args.validation_dir else None,
            "sampling_config": str(args.sampling_config.resolve()) if args.sampling_config else "from training_manifest.json",
            "uq_dir": str(args.uq_dir.resolve()) if args.uq_dir else None,
            "sa_dir": str(args.sa_dir.resolve()) if args.sa_dir else None,
            "openmc_data_dir": (
                str(args.openmc_data_dir.resolve())
                if args.openmc_data_dir
                else None
            ),
            "openmc_case_label": args.case_label,
            "openmc_selection_basis": args.openmc_selection_basis,
            "config": str(args.config.resolve()),
        },
        "quality_gate_counts": {
            str(key): int(value)
            for key, value in quality["publication_status"].value_counts().items()
        },
        "publication_stage": publication_stage(config),
        "priority_qoi": priority_qoi(config),
        "draft_included_outputs": quality.loc[
            quality["draft_included"], "output"
        ].astype(str).tolist(),
        "inference_eligible_outputs": quality.loc[
            quality["inference_eligible"], "output"
        ].astype(str).tolist(),
        "provisional_outputs": provisional_outputs,
        "provisional_priority_outputs": provisional_priority,
        "global_reliability_eligible_outputs": quality.loc[
            quality["global_reliability_eligible"], "output"
        ].tolist(),
        "include_conditional_qoi": bool(args.include_conditional),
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
            "morris_outputs": (
                sorted(morris_table["output"].unique().tolist())
                if not morris_table.empty
                else []
            ),
        },
        "uq_mode_check": uq_mode_message,
        "artifacts": [
            str(path.relative_to(args.output_dir)) for path in artifacts
        ],
    }
    manifest_path = args.output_dir / "publication_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if args.openmc_data_dir is not None:
        build_openmc_physics_bundle(
            {args.case_label: args.openmc_data_dir},
            args.output_dir,
            comparison_basis=args.openmc_selection_basis,
        )
    update_paper_artifact_index(args.output_dir)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
