# Last updated: 2026-09-11 21:32:02 WIB

import argparse
import inspect
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from surrogate.config import COMMON_PARAM_NAMES, POISON_TYPES, load_sampling_config

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ModuleNotFoundError:
    plt = None


DEFAULT_OUTPUTS = ["k_eff", "max_ppf", "pin_ppf", "axial_ppf", "total_ppf_fq"]
SCRIPT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_EXCLUDE = {
    "iteration",
    "sample_index",
    "sample_name",
    "sample_dir",
    "method",
    "status",
    "error",
    "statepoint_file",
    "k_eff_std",
    # OpenMC run settings/statistical exposure are provenance metadata, not
    # uncertain reactor inputs. Keep them out even when a legacy dataset has
    # no sampling_config.json and numeric-column inference is used.
    "generations_per_batch",
    "batches",
    "inactive",
    "particles",
    "active_histories",
    # Hybrid-LHS provenance. These columns identify the design and execution
    # slice; they are never physical uncertain inputs.
    "sampling_batch",
    "design_id",
    "design_mode",
    "design_seed",
    "poison_type",
}

PARAMETER_LABELS = {
    "pitch": "Pin pitch",
    "pin_pitch": "Pin pitch",
    "radius": "Fuel radius",
    "fuel_radius": "Fuel radius",
    "enrichment_a": "Enrichment A",
    "enrichment_b": "Enrichment B",
    "enrichment_c": "Enrichment C",
    "enr_a": "Enrichment A",
    "enr_b": "Enrichment B",
    "enr_c": "Enrichment C",
    "fuel_density": "Fuel density",
    "clad_density": "Clad density",
    "clad_thickness": "Clad thickness",
    "gap_thickness": "Gap thickness",
    "mod_temp": "Moderator temperature",
    "fuel_temp": "Fuel temperature",
    "water_pressure": "Coolant pressure",
    "poison_concentration": "Burnable-poison concentration",
    "max_ppf": "Max PPF (assembly)",
    "pin_ppf": "Max PPF (pin)",
    "axial_ppf": "Axial PPF",
    "total_ppf_fq": "Total peaking factor (F_q)",
}


def plotting_available():
    return plt is not None


def label(name):
    return PARAMETER_LABELS.get(name, name)


def sanitize_name(name):
    return str(name).replace("/", "_").replace("\\", "_").replace(" ", "_")


def boxplot_with_compatible_labels(axis, values, labels, **kwargs):
    """Call ``Axes.boxplot`` across Matplotlib 3.8 through 3.11+.

    Matplotlib 3.9 renamed ``labels`` to ``tick_labels`` and 3.11 removed
    the old keyword. The project requirements still support 3.8, so select
    the keyword exposed by the installed API instead of pinning either name.
    """
    parameters = inspect.signature(axis.boxplot).parameters
    label_keyword = "tick_labels" if "tick_labels" in parameters else "labels"
    return axis.boxplot(values, **{label_keyword: labels}, **kwargs)


def read_results(path):
    df = pd.read_csv(path)
    if "status" in df.columns:
        df = df[df["status"].astype(str).str.lower() == "success"].copy()

    for column in df.columns:
        converted = pd.to_numeric(df[column], errors="coerce")
        if converted.notna().sum() > 0:
            df[column] = converted

    return df


def infer_outputs(df, requested_outputs):
    outputs = [name for name in requested_outputs if name in df.columns]
    if outputs:
        return outputs

    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    return [name for name in DEFAULT_OUTPUTS if name in numeric_cols]


def infer_parameters(df, outputs, extra_exclude, parameter_names=None):
    exclude = set(DEFAULT_EXCLUDE)
    exclude.update(outputs)
    exclude.update(extra_exclude or [])

    if parameter_names is not None:
        # sampling_config.json is the primary whitelist. The explicit metadata
        # exclusion remains authoritative so malformed/legacy configuration
        # cannot accidentally promote OpenMC run settings to sampled inputs.
        selected = [name for name in parameter_names if name not in exclude]
        missing = [name for name in selected if name not in df.columns]
        if missing:
            raise KeyError(f"Parameter sampling tidak ditemukan dalam CSV: {missing}")
        return selected

    params = []
    for column in df.select_dtypes(include=[np.number]).columns:
        if column in exclude:
            continue
        params.append(column)
    return params


def save_figure(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def zscore(values):
    values = np.asarray(values, dtype=float)
    std = np.std(values, ddof=1)
    if std == 0 or not np.isfinite(std):
        return np.zeros_like(values)
    return (values - np.mean(values)) / std


def uq_summary(df, outputs):
    records = []
    for output in outputs:
        y = pd.to_numeric(df[output], errors="coerce").dropna().to_numpy()
        if y.size == 0:
            continue
        std = np.std(y, ddof=1) if y.size > 1 else 0.0
        records.append(
            {
                "output": output,
                "n": y.size,
                "mean": np.mean(y),
                "std": std,
                "sem": std / np.sqrt(y.size) if y.size > 0 else np.nan,
                "cov_percent": 100.0 * std / abs(np.mean(y)) if np.mean(y) != 0 else np.nan,
                "min": np.min(y),
                "q025": np.quantile(y, 0.025),
                "q05": np.quantile(y, 0.05),
                "median": np.quantile(y, 0.50),
                "q95": np.quantile(y, 0.95),
                "q975": np.quantile(y, 0.975),
                "max": np.max(y),
            }
        )
    return pd.DataFrame(records)


def batch_uq_summary(df, outputs):
    if "sampling_batch" not in df.columns:
        return pd.DataFrame()
    records = []
    for batch, subset in df.groupby("sampling_batch", sort=False):
        summary = uq_summary(subset, outputs)
        if not summary.empty:
            summary.insert(0, "sampling_batch", str(batch))
            records.append(summary)
    return pd.concat(records, ignore_index=True) if records else pd.DataFrame()


def batch_spearman_summary(df, params, outputs):
    if "sampling_batch" not in df.columns:
        return pd.DataFrame()
    records = []
    for batch, subset in df.groupby("sampling_batch", sort=False):
        correlations = correlation_table(subset, params, outputs, method="spearman")
        if not correlations.empty:
            correlations.insert(0, "sampling_batch", str(batch))
            records.append(correlations)
    return pd.concat(records, ignore_index=True) if records else pd.DataFrame()


def parameter_summary(df, params):
    records = []
    for param in params:
        x = pd.to_numeric(df[param], errors="coerce").dropna().to_numpy()
        if x.size == 0:
            continue
        records.append(
            {
                "parameter": param,
                "n": x.size,
                "mean": np.mean(x),
                "std": np.std(x, ddof=1) if x.size > 1 else 0.0,
                "min": np.min(x),
                "q05": np.quantile(x, 0.05),
                "median": np.quantile(x, 0.50),
                "q95": np.quantile(x, 0.95),
                "max": np.max(x),
            }
        )
    return pd.DataFrame(records)


def correlation_table(df, params, outputs, method):
    records = []
    subset = df[params + outputs].apply(pd.to_numeric, errors="coerce").dropna()
    if subset.empty:
        return pd.DataFrame(records)

    corr = subset.corr(method=method)
    for output in outputs:
        for param in params:
            records.append(
                {
                    "output": output,
                    "parameter": param,
                    f"{method}_corr": corr.loc[param, output],
                    "abs_corr": abs(corr.loc[param, output]),
                }
            )
    return pd.DataFrame(records).sort_values(["output", "abs_corr"], ascending=[True, False])


def standardized_regression(df, params, outputs):
    records = []
    subset = df[params + outputs].apply(pd.to_numeric, errors="coerce").dropna()
    if len(subset) < len(params) + 2:
        return pd.DataFrame(records)

    x = np.column_stack([zscore(subset[param]) for param in params])
    x_design = np.column_stack([np.ones(len(subset)), x])

    for output in outputs:
        y = zscore(subset[output])
        beta, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_hat = x_design @ beta
        ss_res = np.sum((y - y_hat) ** 2)
        ss_tot = np.sum((y - np.mean(y)) ** 2)
        r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else np.nan

        for param, coef in zip(params, beta[1:]):
            records.append(
                {
                    "output": output,
                    "parameter": param,
                    "src": coef,
                    "abs_src": abs(coef),
                    "model_r2": r2,
                }
            )

    return pd.DataFrame(records).sort_values(["output", "abs_src"], ascending=[True, False])


def residual_from_others(target, others):
    if others.size == 0:
        return target - np.mean(target)

    design = np.column_stack([np.ones(len(target)), others])
    beta, *_ = np.linalg.lstsq(design, target, rcond=None)
    return target - design @ beta


def partial_rank_correlation(df, params, outputs):
    records = []
    subset = df[params + outputs].apply(pd.to_numeric, errors="coerce").dropna()
    if len(subset) < len(params) + 3:
        return pd.DataFrame(records)

    ranked = subset.rank(method="average")
    x_all = ranked[params].to_numpy(dtype=float)

    for output in outputs:
        y_all = ranked[output].to_numpy(dtype=float)
        for idx, param in enumerate(params):
            other_idx = [j for j in range(len(params)) if j != idx]
            x_target = x_all[:, idx]
            x_others = x_all[:, other_idx] if other_idx else np.empty((len(x_all), 0))
            x_res = residual_from_others(x_target, x_others)
            y_res = residual_from_others(y_all, x_others)
            if np.std(x_res, ddof=1) == 0 or np.std(y_res, ddof=1) == 0:
                prcc = np.nan
            else:
                prcc = np.corrcoef(x_res, y_res)[0, 1]
            records.append(
                {
                    "output": output,
                    "parameter": param,
                    "prcc": prcc,
                    "abs_prcc": abs(prcc) if np.isfinite(prcc) else np.nan,
                }
            )

    return pd.DataFrame(records).sort_values(["output", "abs_prcc"], ascending=[True, False])


def plot_output_histograms(df, outputs, plots_dir):
    if not plotting_available():
        return

    for output in outputs:
        y = pd.to_numeric(df[output], errors="coerce").dropna()
        if y.empty:
            continue

        fig, ax = plt.subplots(figsize=(7, 4.5))
        bins = min(30, max(6, int(np.sqrt(len(y)))))
        ax.hist(y, bins=bins, color="#4477AA", alpha=0.85)
        ax.axvline(y.mean(), color="black", linestyle="--", linewidth=1.2, label=f"mean={y.mean():.5g}")
        ax.axvline(y.quantile(0.05), color="#CC6677", linestyle=":", linewidth=1.1, label="5%-95%")
        ax.axvline(y.quantile(0.95), color="#CC6677", linestyle=":", linewidth=1.1)
        ax.set_xlabel(output)
        ax.set_ylabel("Count")
        ax.set_title(f"UQ distribution - {output}")
        ax.grid(axis="y", alpha=0.25)
        ax.legend()
        save_figure(fig, plots_dir / f"hist_{sanitize_name(output)}.png")


def plot_output_cdf(df, outputs, plots_dir):
    if not plotting_available():
        return

    for output in outputs:
        y = np.sort(pd.to_numeric(df[output], errors="coerce").dropna().to_numpy())
        if y.size == 0:
            continue
        cdf = np.arange(1, y.size + 1) / y.size

        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.plot(y, cdf, color="#228833", linewidth=1.8)
        ax.set_xlabel(output)
        ax.set_ylabel("Empirical CDF")
        ax.set_title(f"Empirical cumulative distribution - {output}")
        ax.grid(alpha=0.25)
        save_figure(fig, plots_dir / f"cdf_{sanitize_name(output)}.png")


def plot_batch_output_comparison(df, outputs, plots_dir):
    if not plotting_available() or "sampling_batch" not in df.columns:
        return
    batches = list(df["sampling_batch"].dropna().astype(str).unique())
    if len(batches) < 2:
        return
    for output in outputs:
        values = [
            pd.to_numeric(
                df.loc[df["sampling_batch"].astype(str) == batch, output], errors="coerce"
            ).dropna().to_numpy()
            for batch in batches
        ]
        if not all(len(item) for item in values):
            continue
        fig, axis = plt.subplots(figsize=(7, 4.5))
        boxplot_with_compatible_labels(
            axis,
            values,
            batches,
            showmeans=True,
        )
        axis.set_xlabel("Sampling batch")
        axis.set_ylabel(label(output))
        axis.set_title(f"Perbandingan distribusi antar-slice: {label(output)}")
        axis.grid(axis="y", alpha=0.25)
        save_figure(fig, plots_dir / f"batch_comparison_{sanitize_name(output)}.png")


def plot_scatter_grid(df, params, outputs, plots_dir):
    if not plotting_available():
        return

    n_cols = 2
    n_rows = int(np.ceil(len(params) / n_cols))
    for output in outputs:
        fig, axes = plt.subplots(n_rows, n_cols, figsize=(10, max(3.2, 2.8 * n_rows)))
        axes = np.atleast_1d(axes).reshape(-1)
        y = pd.to_numeric(df[output], errors="coerce")

        for ax, param in zip(axes, params):
            x = pd.to_numeric(df[param], errors="coerce")
            valid = x.notna() & y.notna()
            ax.scatter(x[valid], y[valid], s=24, color="#4477AA", alpha=0.75)
            if valid.sum() >= 2:
                coef = np.polyfit(x[valid], y[valid], deg=1)
                x_line = np.linspace(x[valid].min(), x[valid].max(), 50)
                ax.plot(x_line, coef[0] * x_line + coef[1], color="#CC6677", linewidth=1.2)
            ax.set_xlabel(label(param))
            ax.set_ylabel(output)
            ax.grid(alpha=0.2)

        for ax in axes[len(params):]:
            ax.axis("off")

        fig.suptitle(f"Input-output scatter - {output}", y=1.01, fontsize=12)
        save_figure(fig, plots_dir / f"scatter_grid_{sanitize_name(output)}.png")


def plot_tornado(table, value_column, outputs, plots_dir, prefix, title):
    if not plotting_available() or table.empty:
        return

    for output in outputs:
        sub = table[table["output"] == output].dropna(subset=[value_column]).copy()
        if sub.empty:
            continue
        sub = sub.sort_values(value_column)
        colors = ["#CC6677" if value < 0 else "#4477AA" for value in sub[value_column]]

        fig, ax = plt.subplots(figsize=(8, 5))
        ax.barh(np.arange(len(sub)), sub[value_column], color=colors, alpha=0.9)
        ax.set_yticks(np.arange(len(sub)))
        ax.set_yticklabels([label(p) for p in sub["parameter"]])
        ax.axvline(0.0, color="black", linewidth=0.8)
        ax.set_xlabel(value_column)
        ax.set_title(f"{title} - {output}")
        ax.grid(axis="x", alpha=0.25)
        save_figure(fig, plots_dir / f"{prefix}_{sanitize_name(output)}.png")


def plot_parameter_correlation_heatmap(df, params, plots_dir):
    if not plotting_available() or len(params) < 2:
        return

    subset = df[params].apply(pd.to_numeric, errors="coerce").dropna()
    if subset.empty:
        return
    corr = subset.corr(method="spearman")

    fig, ax = plt.subplots(figsize=(7, 6))
    im = ax.imshow(corr.values, cmap="coolwarm", vmin=-1.0, vmax=1.0)
    ax.set_xticks(np.arange(len(params)))
    ax.set_yticks(np.arange(len(params)))
    ax.set_xticklabels([label(p) for p in params], rotation=45, ha="right")
    ax.set_yticklabels([label(p) for p in params])
    ax.set_title("Input parameter Spearman correlation")
    fig.colorbar(im, ax=ax, label="Spearman rho")

    for i in range(len(params)):
        for j in range(len(params)):
            ax.text(j, i, f"{corr.iloc[i, j]:.2f}", ha="center", va="center", fontsize=7)

    save_figure(fig, plots_dir / "input_spearman_heatmap.png")


def strength_text(value):
    value = abs(value)
    if not np.isfinite(value):
        return "tidak tersedia"
    if value >= 0.8:
        return "sangat kuat"
    if value >= 0.6:
        return "kuat"
    if value >= 0.4:
        return "sedang"
    if value >= 0.2:
        return "lemah"
    return "sangat lemah"


def top_lines(table, value_column, output, top_n):
    if table.empty:
        return []
    sub = table[table["output"] == output].dropna(subset=[value_column]).copy()
    if sub.empty:
        return []
    sub["abs_value"] = sub[value_column].abs()
    sub = sub.sort_values("abs_value", ascending=False).head(top_n)
    lines = []
    for _, row in sub.iterrows():
        sign = "positif" if row[value_column] >= 0 else "negatif"
        lines.append(
            f"`{row['parameter']}` ({value_column}={row[value_column]:.4g}, {sign}, {strength_text(row[value_column])})"
        )
    return lines


def interpret_report(
    df,
    params,
    outputs,
    uq_df,
    param_df,
    pearson_df,
    spearman_df,
    src_df,
    prcc_df,
    results_csv,
    output_dir,
):
    lines = [
        "# LHS UQ Interpretation Report",
        "",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"Results CSV: `{results_csv}`",
        f"Analysis output: `{output_dir}`",
        "",
    ]

    if not plotting_available():
        lines.extend(
            [
                "> Warning: `matplotlib` tidak tersedia, jadi plot PNG tidak dibuat.",
                "> Install `matplotlib` pada environment Python yang digunakan untuk mengaktifkan plotting.",
                "",
            ]
        )

    lines.extend(
        [
            "## Dataset",
            f"- Jumlah sample valid: {len(df)}",
            f"- Parameter input terdeteksi: {', '.join(params)}",
            f"- Output terdeteksi: {', '.join(outputs)}",
            "",
            "## UQ Summary",
        ]
    )

    if uq_df.empty:
        lines.append("- Tidak ada output numerik yang dapat dianalisis.")
    else:
        for _, row in uq_df.iterrows():
            lines.append(
                f"- `{row['output']}`: mean={row['mean']:.6g}, std={row['std']:.6g}, "
                f"CoV={row['cov_percent']:.4g}%, median={row['median']:.6g}, "
                f"95% interval empiris=[{row['q025']:.6g}, {row['q975']:.6g}]."
            )

    if "k_eff_std" in df.columns and "k_eff" in outputs:
        k_eff_spread = pd.to_numeric(df["k_eff"], errors="coerce").std(ddof=1)
        k_eff_mc = pd.to_numeric(df["k_eff_std"], errors="coerce").mean()
        if pd.notna(k_eff_spread) and pd.notna(k_eff_mc) and k_eff_spread > 0:
            ratio = k_eff_mc / k_eff_spread
            lines.extend(
                [
                    "",
                    "## Monte Carlo Noise Check",
                    f"- Rata-rata `k_eff_std` = {k_eff_mc:.6g}; spread antar sample `k_eff` = {k_eff_spread:.6g}.",
                    f"- Rasio noise/spread = {ratio:.3g}.",
                ]
            )
            if ratio > 0.3:
                lines.append(
                    "- Catatan: noise Monte Carlo cukup besar dibanding variasi antar sample. Pertimbangkan menaikkan `particles` atau `batches`."
                )

    lines.extend(["", "## Sensitivity Diagnostics"])
    for output in outputs:
        lines.extend(["", f"### {output}"])

        spearman_top = top_lines(spearman_df, "spearman_corr", output, top_n=5)
        if spearman_top:
            lines.append("- Spearman ranking: " + ", ".join(spearman_top) + ".")

        src_top = top_lines(src_df, "src", output, top_n=5)
        if src_top:
            r2_values = src_df[src_df["output"] == output]["model_r2"].dropna()
            r2_text = f" Model linear R2={r2_values.iloc[0]:.4g}." if not r2_values.empty else ""
            lines.append("- Standardized regression coefficient: " + ", ".join(src_top) + "." + r2_text)

        prcc_top = top_lines(prcc_df, "prcc", output, top_n=5)
        if prcc_top:
            lines.append("- PRCC ranking: " + ", ".join(prcc_top) + ".")
        else:
            lines.append("- PRCC tidak dihitung, biasanya karena jumlah sample terlalu kecil terhadap jumlah parameter.")

        pearson_top = top_lines(pearson_df, "pearson_corr", output, top_n=3)
        if pearson_top:
            lines.append("- Pearson linear check: " + ", ".join(pearson_top) + ".")

    lines.extend(
        [
            "",
            "## Cara Membaca",
            "- Histogram dan CDF menunjukkan sebaran ketidakpastian output akibat variasi parameter LHS.",
            "- Spearman cocok untuk mendeteksi hubungan monotonik, tidak harus linear.",
            "- SRC menunjukkan pengaruh linear terstandarisasi. Nilai R2 tinggi berarti model linear cukup mewakili tren output.",
            "- PRCC menunjukkan korelasi monotonik parsial setelah efek parameter lain dikontrol. Ini sering berguna untuk LHS UQ.",
            "- Jika Spearman/PRCC besar tetapi SRC kecil, hubungan mungkin monotonik tetapi tidak linear.",
            "- Jika semua metrik kecil, output mungkin lemah terhadap parameter itu atau noise Monte Carlo masih besar.",
        ]
    )

    report_path = output_dir / "lhs_uq_interpretation_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def analyze(results_csv, output_dir, requested_outputs, extra_exclude):
    output_dir.mkdir(parents=True, exist_ok=True)
    plots_dir = output_dir / "plots"
    table_dir = output_dir / "tables"
    table_dir.mkdir(parents=True, exist_ok=True)

    df = read_results(results_csv)
    outputs = infer_outputs(df, requested_outputs)
    sampling_config = load_sampling_config(results_csv)
    if sampling_config is not None:
        parameter_names = sampling_config["parameter_names"]
    else:
        parameter_names = [name for name in COMMON_PARAM_NAMES if name in df.columns]
        poison = (
            pd.to_numeric(df["poison_concentration"], errors="coerce")
            if "poison_concentration" in df.columns else None
        )
        if poison is not None and poison.notna().sum() > 0 and poison.nunique() > 1:
            parameter_names.append("poison_concentration")
        print(
            "[PERINGATAN] sampling_config.json tidak ditemukan; parameter "
            "diambil dari whitelist kompatibilitas."
        )
    params = infer_parameters(
        df, outputs, extra_exclude, parameter_names=parameter_names
    )

    if not outputs:
        raise ValueError("No output columns found. Use --outputs to specify them.")
    if not params:
        raise ValueError("No numeric parameter columns found.")

    source_df = df
    working_cols = params + outputs
    if "k_eff_std" in df.columns:
        working_cols.append("k_eff_std")
    df = df[working_cols].apply(pd.to_numeric, errors="coerce").dropna(subset=params + outputs)
    if "sampling_batch" in source_df.columns:
        df["sampling_batch"] = source_df.loc[df.index, "sampling_batch"].astype(str)

    uq_df = uq_summary(df, outputs)
    batch_uq_df = batch_uq_summary(df, outputs)
    param_df = parameter_summary(df, params)
    pearson_df = correlation_table(df, params, outputs, method="pearson")
    spearman_df = correlation_table(df, params, outputs, method="spearman")
    src_df = standardized_regression(df, params, outputs)
    prcc_df = partial_rank_correlation(df, params, outputs)
    batch_spearman_df = batch_spearman_summary(df, params, outputs)

    uq_df.to_csv(table_dir / "uq_summary.csv", index=False, float_format="%.8g")
    batch_uq_df.to_csv(table_dir / "batch_uq_summary.csv", index=False, float_format="%.8g")
    param_df.to_csv(table_dir / "parameter_summary.csv", index=False, float_format="%.8g")
    pearson_df.to_csv(table_dir / "pearson_correlations.csv", index=False, float_format="%.8g")
    spearman_df.to_csv(table_dir / "spearman_correlations.csv", index=False, float_format="%.8g")
    src_df.to_csv(table_dir / "standardized_regression_coefficients.csv", index=False, float_format="%.8g")
    prcc_df.to_csv(table_dir / "partial_rank_correlations.csv", index=False, float_format="%.8g")
    batch_spearman_df.to_csv(table_dir / "batch_spearman_correlations.csv", index=False, float_format="%.8g")

    empirical_dir = plots_dir / "uq_empirical"
    plot_output_histograms(df, outputs, empirical_dir)
    plot_output_cdf(df, outputs, empirical_dir)
    plot_batch_output_comparison(df, outputs, empirical_dir)
    plot_scatter_grid(df, params, outputs, plots_dir / "scatter")
    plot_tornado(
        spearman_df, "spearman_corr", outputs,
        plots_dir / "sensitivity" / "spearman",
        "tornado_spearman", "Spearman correlation",
    )
    plot_tornado(
        src_df, "src", outputs, plots_dir / "sensitivity" / "src",
        "tornado_src", "Standardized regression coefficient",
    )
    plot_tornado(
        prcc_df, "prcc", outputs, plots_dir / "sensitivity" / "prcc",
        "tornado_prcc", "Partial rank correlation",
    )
    plot_parameter_correlation_heatmap(df, params, plots_dir / "design")

    report_path = interpret_report(
        df=df,
        params=params,
        outputs=outputs,
        uq_df=uq_df,
        param_df=param_df,
        pearson_df=pearson_df,
        spearman_df=spearman_df,
        src_df=src_df,
        prcc_df=prcc_df,
        results_csv=results_csv,
        output_dir=output_dir,
    )

    return report_path, plots_dir


def parse_args():
    parser = argparse.ArgumentParser(
        description="Analyze LHS UQ results from lhs_sensitivity_results.csv."
    )
    parser.add_argument(
        "--poison-type", choices=POISON_TYPES, default="none",
        help="Kasus reaktor untuk menentukan default CSV/folder analisis.",
    )
    parser.add_argument(
        "--results-csv",
        default=None,
        help="CSV LHS; default lhs_runs_<poison-type>/lhs_sensitivity_results.csv.",
    )
    parser.add_argument(
        "--output-dir",
        default=None,
        help="Analysis output directory. Default: <results_csv_dir>/lhs_analysis",
    )
    parser.add_argument(
        "--outputs",
        nargs="+",
        default=DEFAULT_OUTPUTS,
        help="Output columns to analyze.",
    )
    parser.add_argument(
        "--exclude",
        nargs="*",
        default=[],
        help="Additional numeric columns to exclude from input parameters.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])
    results_csv = (
        Path(args.results_csv).expanduser().resolve()
        if args.results_csv
        else SCRIPT_DIR / f"lhs_runs_{args.poison_type}" / "lhs_sensitivity_results.csv"
    )
    if not results_csv.exists():
        raise FileNotFoundError(f"Results CSV not found: {results_csv}")

    output_dir = Path(args.output_dir).resolve() if args.output_dir else results_csv.parent / "lhs_analysis"
    report_path, plots_dir = analyze(
        results_csv=results_csv,
        output_dir=output_dir,
        requested_outputs=args.outputs,
        extra_exclude=args.exclude,
    )

    print(f"[SUKSES] Report: {report_path}")
    print(f"[SUKSES] Plots : {plots_dir}")


if __name__ == "__main__":
    main()
