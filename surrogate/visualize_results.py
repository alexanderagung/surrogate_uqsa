# Last updated: 2026-09-11 21:32:02 WIB

"""Visualize UQ and SA results produced by the rest of the surrogate
pipeline: CV accuracy diagnostics, propagated output uncertainty (UQ), and
Morris/Sobol sensitivity results (SA).

Reads whatever of the following already exist and skips gracefully (with a
printed note) if a given upstream step hasn't been run yet:
    surrogate_models_<poison-type>/cv_report.json
    surrogate_models_<poison-type>/cv_predictions_*.csv
    uq_results_<poison-type>_mean_only/uq_propagation_*.csv
    sa_results_<poison-type>/morris_*.csv
    sa_results_<poison-type>/sobol_*.csv / sobol_second_order_*.csv
    sa_results_<poison-type>/sobol_pce_*.csv / sobol_pce_second_order_*.csv
    sa_results_<poison-type>/rbd_fast_*.csv / delta_*.csv / pawn_*.csv / rsa_*.csv
    sa_results_<poison-type>/hsic_*.csv
    reliability_results_<poison-type>/reliability_*.json

Usage (from the project root, after running the scripts above):
    python -m surrogate.visualize_results
"""

import argparse
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ModuleNotFoundError:
    plt = None

from .config import OUTPUT_NAMES, POISON_TYPES
from .data import load_dataset, preferred_results_csv
from .parallel import add_outputs_arg

BASE_DIR = Path(__file__).resolve().parent.parent


def plotting_available():
    return plt is not None


def save_figure(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def _skip(msg):
    print(f"[LEWATI] {msg}")


def collect_validation_plots(validation_dir, destination):
    """Copy validation diagnostics into the central report tree."""
    validation_dir = Path(validation_dir)
    if not validation_dir.exists():
        _skip(
            f"{validation_dir} tidak ada -- learning curve/batch holdout "
            "belum dimasukkan ke report."
        )
        return []
    copied = []
    for source in sorted((validation_dir / "plots").rglob("*.png")):
        relative = source.relative_to(validation_dir / "plots")
        target = Path(destination) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied.append(target)
    return copied


# ---------------------------------------------------------------------------
# CV diagnostics (is the surrogate accurate enough to trust for UQ/SA?)
# ---------------------------------------------------------------------------

def plot_cv_parity(output, models_dir, plots_dir, cv_report):
    path = models_dir / f"cv_predictions_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan train_surrogates.py dulu untuk parity plot ({output}).")
        return
    df = pd.read_csv(path)

    fig, ax = plt.subplots(figsize=(6, 6))
    lims = [df["y_true"].min(), df["y_true"].max()]
    pad = 0.05 * (lims[1] - lims[0] if lims[1] > lims[0] else 1.0)
    lims = [lims[0] - pad, lims[1] + pad]
    ax.plot(lims, lims, color="black", linewidth=1, linestyle="--", label="1:1")

    r2_gp = cv_report.get(f"gp_{output}", {}).get("r2_mean")
    label_gp = f"GP (R2 CV={r2_gp:.4g})" if r2_gp is not None else "GP"
    ax.scatter(df["y_true"], df["gp_pred"], s=18, alpha=0.7, color="#4477AA", label=label_gp)

    if "pce_pred" in df.columns:
        r2_pce = cv_report.get(f"pce_{output}", {}).get("r2_mean")
        label_pce = f"PCE (R2 CV={r2_pce:.4g})" if r2_pce is not None else "PCE"
        ax.scatter(df["y_true"], df["pce_pred"], s=18, alpha=0.7, color="#CC6677", label=label_pce)

    ax.set_xlim(lims)
    ax.set_ylim(lims)
    ax.set_xlabel(f"{output} (OpenMC, aktual)")
    ax.set_ylabel(f"{output} (prediksi surrogate, out-of-fold CV)")
    ax.set_title(f"Parity plot -- {output}")
    ax.legend()
    ax.grid(alpha=0.25)
    save_figure(fig, plots_dir / f"cv_parity_{output}.png")
    print(f"[SUKSES] cv_parity_{output}.png")


# ---------------------------------------------------------------------------
# UQ: propagated output distribution
# ---------------------------------------------------------------------------

def plot_uq_distribution(output, uq_dir, plots_dir, raw_series=None):
    path = uq_dir / f"uq_propagation_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_uq_propagation.py dulu untuk plot UQ ({output}).")
        return
    y = pd.read_csv(path, usecols=[output])[output].to_numpy()

    # Histogram + percentiles
    fig, ax = plt.subplots(figsize=(7, 4.5))
    bins = min(80, max(20, int(np.sqrt(len(y)))))
    ax.hist(y, bins=bins, density=True, color="#4477AA", alpha=0.75, label=f"Surrogate (n={len(y)})")
    if raw_series is not None and len(raw_series) > 1:
        ax.hist(
            raw_series, bins=min(20, max(6, int(np.sqrt(len(raw_series))))),
            density=True, color="#CC6677", alpha=0.45, label=f"Data OpenMC mentah (n={len(raw_series)})",
        )
    for q, style in [(0.025, ":"), (0.5, "--"), (0.975, ":")]:
        ax.axvline(np.quantile(y, q), color="black", linewidth=1.1, linestyle=style)
    ax.set_xlabel(output)
    ax.set_ylabel("Densitas")
    ax.set_title(f"Distribusi {output} hasil propagasi UQ lewat surrogate")
    ax.legend()
    ax.grid(axis="y", alpha=0.25)
    save_figure(fig, plots_dir / f"uq_histogram_{output}.png")
    print(f"[SUKSES] uq_histogram_{output}.png")

    # Empirical CDF
    y_sorted = np.sort(y)
    cdf = np.arange(1, len(y_sorted) + 1) / len(y_sorted)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.plot(y_sorted, cdf, color="#228833", linewidth=1.8)
    for q in (0.025, 0.05, 0.5, 0.95, 0.975):
        ax.axhline(q, color="gray", linewidth=0.6, linestyle=":")
    ax.set_xlabel(output)
    ax.set_ylabel("CDF empiris")
    ax.set_title(f"CDF {output} hasil propagasi UQ lewat surrogate")
    ax.grid(alpha=0.25)
    save_figure(fig, plots_dir / f"uq_cdf_{output}.png")
    print(f"[SUKSES] uq_cdf_{output}.png")


# ---------------------------------------------------------------------------
# SA: Morris screening
# ---------------------------------------------------------------------------

def plot_morris(output, sa_dir, plots_dir):
    path = sa_dir / f"morris_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_morris.py dulu ({output}).")
        return
    df = pd.read_csv(path)

    fig, ax = plt.subplots(figsize=(7, 6))
    ax.errorbar(
        df["mu_star"], df["sigma"], xerr=df["mu_star_conf"],
        fmt="o", color="#4477AA", ecolor="#4477AA", alpha=0.8, capsize=3,
    )
    # Stagger labels (left/right, multiple vertical rows) so points bunched
    # together near the origin -- typically the low-effect parameters --
    # don't render as one unreadable blob of overlapping text.
    order = df["mu_star"].to_numpy().argsort()
    for rank, i in enumerate(order):
        row = df.iloc[i]
        dx = 6 if rank % 2 == 0 else -6
        dy = 5 + 11 * (rank % 4)
        ax.annotate(
            row["parameter"], (row["mu_star"], row["sigma"]), fontsize=7.5,
            xytext=(dx, dy), textcoords="offset points",
            ha="left" if dx > 0 else "right",
        )

    max_val = max(df["mu_star"].max(), df["sigma"].max())
    ax.plot([0, max_val], [0, max_val], color="gray", linewidth=0.8, linestyle="--", label="sigma = mu*")
    ax.set_xlabel("mu* (rerata magnitudo efek -- pengaruh keseluruhan)")
    ax.set_ylabel("sigma (std efek -- nonlinearitas/interaksi)")
    ax.set_title(f"Morris plot -- {output}")
    ax.legend()
    ax.grid(alpha=0.25)
    save_figure(fig, plots_dir / f"morris_{output}.png")
    print(f"[SUKSES] morris_{output}.png")


# ---------------------------------------------------------------------------
# SA: Sobol S1/ST tornado + S2 heatmap + GP-vs-PCE comparison
# ---------------------------------------------------------------------------

def plot_sobol_tornado(output, sa_dir, plots_dir, prefix="sobol"):
    path = sa_dir / f"{prefix}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_sobol.py / run_sobol_pce.py dulu ({output}).")
        return
    df = pd.read_csv(path).sort_values("ST", ascending=True)

    fig, ax = plt.subplots(figsize=(8, max(3.5, 0.45 * len(df))))
    y_pos = np.arange(len(df))
    ax.barh(y_pos - 0.18, df["S1"], height=0.36, color="#4477AA", label="S1 (orde-pertama)")
    ax.barh(y_pos + 0.18, df["ST"], height=0.36, color="#CC6677", label="ST (total)")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(df["parameter"])
    ax.set_xlabel("Indeks Sobol")
    ax.set_title(f"Sobol S1 vs ST -- {output} ({prefix})")
    ax.legend()
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"{prefix}_tornado_{output}.png")
    print(f"[SUKSES] {prefix}_tornado_{output}.png")


def plot_sobol_second_order_heatmap(output, sa_dir, plots_dir, prefix="sobol"):
    path = sa_dir / f"{prefix}_second_order_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_sobol.py / run_sobol_pce.py dulu ({output}).")
        return
    df = pd.read_csv(path)
    names = sorted(set(df["parameter_i"]) | set(df["parameter_j"]))
    idx = {name: i for i, name in enumerate(names)}

    mat = np.full((len(names), len(names)), np.nan)
    for _, row in df.iterrows():
        i, j = idx[row["parameter_i"]], idx[row["parameter_j"]]
        mat[i, j] = row["S2"]
        mat[j, i] = row["S2"]

    fig, ax = plt.subplots(figsize=(7, 6))
    vmax = np.nanmax(np.abs(mat)) if np.any(~np.isnan(mat)) else 1.0
    im = ax.imshow(mat, cmap="coolwarm", vmin=-vmax, vmax=vmax)
    ax.set_xticks(np.arange(len(names)))
    ax.set_yticks(np.arange(len(names)))
    ax.set_xticklabels(names, rotation=45, ha="right")
    ax.set_yticklabels(names)
    ax.set_title(f"Sobol S2 (interaksi pasangan) -- {output} ({prefix})")
    fig.colorbar(im, ax=ax, label="S2")
    for i in range(len(names)):
        for j in range(len(names)):
            if not np.isnan(mat[i, j]):
                ax.text(j, i, f"{mat[i, j]:.3f}", ha="center", va="center", fontsize=7)
    save_figure(fig, plots_dir / f"{prefix}_second_order_heatmap_{output}.png")
    print(f"[SUKSES] {prefix}_second_order_heatmap_{output}.png")


def plot_gp_vs_pce_sobol(output, sa_dir, plots_dir):
    gp_path = sa_dir / f"sobol_{output}.csv"
    pce_path = sa_dir / f"sobol_pce_{output}.csv"
    if not gp_path.exists() or not pce_path.exists():
        _skip(f"Perlu {gp_path.name} dan {pce_path.name} untuk membandingkan GP vs PCE ({output}).")
        return
    gp = pd.read_csv(gp_path).set_index("parameter")
    pce = pd.read_csv(pce_path).set_index("parameter")
    names = [n for n in gp.index if n in pce.index]

    fig, ax = plt.subplots(figsize=(8, max(3.5, 0.45 * len(names))))
    y_pos = np.arange(len(names))
    ax.barh(y_pos - 0.18, gp.loc[names, "ST"], height=0.36, color="#4477AA", label="ST (GP)")
    ax.barh(y_pos + 0.18, pce.loc[names, "ST"], height=0.36, color="#DDCC77", label="ST (PCE)")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(names)
    ax.set_xlabel("Total-order Sobol index (ST)")
    ax.set_title(f"Cross-check GP vs PCE -- {output}")
    ax.legend()
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"sobol_gp_vs_pce_{output}.png")
    print(f"[SUKSES] sobol_gp_vs_pce_{output}.png")


# ---------------------------------------------------------------------------
# SA: RBD-FAST / Delta / PAWN / RSA (reuse_sample_sa.py, run_extra_sa.py)
# ---------------------------------------------------------------------------

def plot_rbd_fast(output, source, sa_dir, plots_dir):
    path = sa_dir / f"rbd_fast_{source}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_extra_sa.py --source {source} dulu ({output}).")
        return
    df = pd.read_csv(path).sort_values("S1", ascending=True)

    fig, ax = plt.subplots(figsize=(7, max(3.5, 0.4 * len(df))))
    ax.barh(df["parameter"], df["S1"], xerr=df["S1_conf"], color="#4477AA", alpha=0.85, capsize=3)
    ax.set_xlabel("RBD-FAST S1 (first-order, cross-check terhadap Sobol S1)")
    ax.set_title(f"RBD-FAST -- {output} ({source})")
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"rbd_fast_{source}_{output}.png")
    print(f"[SUKSES] rbd_fast_{source}_{output}.png")


def plot_rbd_fast_vs_sobol(output, source, sa_dir, plots_dir):
    rbd_path = sa_dir / f"rbd_fast_{source}_{output}.csv"
    sobol_path = sa_dir / f"sobol_{output}.csv"
    if not rbd_path.exists() or not sobol_path.exists():
        _skip(f"Perlu {rbd_path.name} dan {sobol_path.name} untuk cross-check RBD-FAST vs Sobol ({output}).")
        return
    rbd = pd.read_csv(rbd_path).set_index("parameter")
    sobol = pd.read_csv(sobol_path).set_index("parameter")
    names = [n for n in sobol.sort_values("S1", ascending=False).index if n in rbd.index]

    fig, ax = plt.subplots(figsize=(8, max(3.5, 0.45 * len(names))))
    y_pos = np.arange(len(names))
    ax.barh(y_pos - 0.18, sobol.loc[names, "S1"], height=0.36, color="#4477AA", label="S1 (Sobol/Saltelli, GP)")
    ax.barh(y_pos + 0.18, rbd.loc[names, "S1"], height=0.36, color="#66CCEE", label="S1 (RBD-FAST)")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(names)
    ax.set_xlabel("First-order sensitivity index")
    ax.set_title(f"Cross-check estimator Sobol vs RBD-FAST -- {output}")
    ax.legend()
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"rbd_fast_vs_sobol_{source}_{output}.png")
    print(f"[SUKSES] rbd_fast_vs_sobol_{source}_{output}.png")


def plot_delta(output, source, sa_dir, plots_dir):
    path = sa_dir / f"delta_{source}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_extra_sa.py --source {source} dulu ({output}).")
        return
    df = pd.read_csv(path).sort_values("delta", ascending=True)

    fig, ax = plt.subplots(figsize=(8, max(3.5, 0.45 * len(df))))
    y_pos = np.arange(len(df))
    ax.barh(y_pos - 0.18, df["delta"], height=0.36, xerr=df["delta_conf"], color="#AA3377", label="delta (moment-independent)")
    ax.barh(y_pos + 0.18, df["S1"], height=0.36, color="#4477AA", label="S1 (variance, estimator Delta)")
    ax.set_yticks(y_pos)
    ax.set_yticklabels(df["parameter"])
    ax.set_xlabel("Indeks")
    ax.set_title(f"Delta moment-independent vs S1 -- {output} ({source})")
    ax.legend()
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"delta_{source}_{output}.png")
    print(f"[SUKSES] delta_{source}_{output}.png")


def plot_pawn(output, source, sa_dir, plots_dir):
    path = sa_dir / f"pawn_{source}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_extra_sa.py --source {source} dulu ({output}).")
        return
    df = pd.read_csv(path).sort_values("PAWN_median", ascending=True)

    fig, ax = plt.subplots(figsize=(7, max(3.5, 0.4 * len(df))))
    yerr = np.vstack(
        [
            (df["PAWN_median"] - df["PAWN_min"]).clip(lower=0),
            (df["PAWN_max"] - df["PAWN_median"]).clip(lower=0),
        ]
    )
    ax.barh(df["parameter"], df["PAWN_median"], color="#228833", alpha=0.85)
    ax.errorbar(
        df["PAWN_median"], np.arange(len(df)), xerr=yerr,
        fmt="none", ecolor="black", elinewidth=1, capsize=3,
    )
    ax.set_xlabel("PAWN index (median across conditioning intervals, whisker = min-max)")
    ax.set_title(f"PAWN -- {output} ({source})")
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"pawn_{source}_{output}.png")
    print(f"[SUKSES] pawn_{source}_{output}.png")


def plot_rsa(output, source, sa_dir, plots_dir):
    path = sa_dir / f"rsa_{source}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_extra_sa.py --source {source} dulu ({output}).")
        return
    df = pd.read_csv(path)
    params = df["parameter"].unique()

    fig, ax = plt.subplots(figsize=(8, 5))
    for name in params:
        sub = df[df["parameter"] == name].sort_values("y_percentile_bin_start")
        ax.plot(sub["y_percentile_bin_start"], sub["CvM"], marker="o", markersize=3, linewidth=1.3, label=name)
    ax.set_xlabel(f"Persentil {output} (bin)")
    ax.set_ylabel("Statistik Cramer-von Mises")
    ax.set_title(f"RSA (regional SA) -- {output} ({source})")
    ax.legend(fontsize=8, ncol=2)
    ax.grid(alpha=0.25)
    save_figure(fig, plots_dir / f"rsa_{source}_{output}.png")
    print(f"[SUKSES] rsa_{source}_{output}.png")


def plot_hsic(output, source, sa_dir, plots_dir):
    path = sa_dir / f"hsic_{source}_{output}.csv"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_hsic.py --source {source} dulu ({output}).")
        return
    df = pd.read_csv(path).sort_values("R2_HSIC", ascending=True)
    colors = ["#4477AA" if p < 0.05 else "#BBBBBB" for p in df["p_value_asymptotic"]]

    fig, ax = plt.subplots(figsize=(7, max(3.5, 0.4 * len(df))))
    ax.barh(df["parameter"], df["R2_HSIC"], color=colors)
    ax.set_xlabel("R2-HSIC (biru = signifikan p<0.05, abu-abu = tidak signifikan)")
    ax.set_title(f"HSIC -- {output} ({source})")
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"hsic_{source}_{output}.png")
    print(f"[SUKSES] hsic_{source}_{output}.png")


# ---------------------------------------------------------------------------
# Reactivity coefficients (MTC/Doppler, run_reactivity_coefficients.py)
# ---------------------------------------------------------------------------

def plot_reactivity_coefficients(reactivity_dir, plots_dir):
    path = reactivity_dir / "reactivity_coefficients.json"
    if not path.exists():
        _skip(f"{path} tidak ada -- jalankan run_reactivity_coefficients.py dulu.")
        return
    result = json.loads(path.read_text(encoding="utf-8"))

    labels = {"mod_temp": "Koefisien temperatur moderator (MTC)", "fuel_temp": "Koefisien Doppler (FTC)"}
    for key, sweep_key in [("mtc", "mtc_sweep"), ("ftc", "ftc_sweep")]:
        sweep = result[sweep_key]
        param = sweep["parameter"]

        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(7, 7), sharex=True)
        ax1.plot(sweep["values"], sweep["output"], marker="o", markersize=3, color="#4477AA")
        ax1.set_ylabel("k_eff")
        ax1.set_title(labels.get(param, param))
        ax1.grid(alpha=0.25)

        colors = ["#CC6677" if s > 0 else "#228833" for s in sweep["local_slope"]]
        ax2.bar(sweep["values"], sweep["local_slope"], width=(sweep["values"][1] - sweep["values"][0]) * 0.8, color=colors)
        ax2.axhline(0, color="black", linewidth=0.8)
        ax2.set_xlabel(param)
        ax2.set_ylabel("d(k_eff)/d(" + param + ")")
        ax2.grid(alpha=0.25)

        save_figure(fig, plots_dir / f"reactivity_{key}_{param}.png")
        print(f"[SUKSES] reactivity_{key}_{param}.png")


# ---------------------------------------------------------------------------
# Reliability MC-first; format historis hanya dibaca untuk kompatibilitas.
# ---------------------------------------------------------------------------

def plot_reliability(output, reliability_dir, plots_dir):
    path = reliability_dir / f"reliability_{output}.json"
    if not path.exists():
        _skip(f"{path} tidak ada -- gunakan python3 -m workflow reliability ({output}).")
        return
    result = json.loads(path.read_text(encoding="utf-8"))
    if result.get("schema_version") == 3:
        # Hasil MC-first tidak dibaca sebagai hasil FORM/SORM legacy.
        from publication.reliability_evidence import collect
        active = collect({result.get("case", "case"): reliability_dir.parent})
        if not any(row.get("output") == output and row.get("pf_estimate") is not None for row in active):
            _skip(f"MC-first {output}: {result.get('execution_status')}; tidak ada estimasi aktif yang valid")
            return
        mc = result["mc"]
        fig, ax = plt.subplots(figsize=(7, 4.5))
        ax.plot([mc["pf_estimate"]], [0], "o")
        ax.hlines(0, mc["lower_one_sided"], mc["upper_one_sided"])
        ax.set(xlabel="Exceedance probability (fixed GP mean)", yticks=[],
               title=f"{output}: MC screening, {mc['event_status']}")
        ax.set_xlim(-.03, 1.03)
        save_figure(fig, plots_dir / f"reliability_pf_{output}.png")
        return
    op = ">" if result["direction"] == "greater" else "<"
    event_label = f"{output} {op} {result['threshold']:g}"

    if not result.get("form_sorm_converged", True):
        _skip(f"FORM/SORM tidak konvergen untuk {output} (lihat form_sorm_error di {path.name}) -- cuma plot Pf yang dibuat, tanpa importance factor/design point.")

    # --- Pf comparison across methods ---
    pf_items = []
    if result.get("form_sorm_converged", True):
        pf_items.extend(
            [
                ("FORM", result["pf_form"], None),
                ("SORM (Breitung)", result["pf_sorm_breitung"], None),
                ("SORM (Hohenbichler)", result["pf_sorm_hohenbichler"], None),
                ("SORM (Tvedt)", result["pf_sorm_tvedt"], None),
            ]
        )
    if "pf_subset_sampling" in result:
        pf_items.append(("Subset Sampling", result["pf_subset_sampling"], result.get("pf_subset_sampling_cov")))

    if not pf_items:
        _skip(f"Tidak ada estimasi Pf sama sekali untuk {output} (FORM/SORM gagal, Subset Sampling tidak dijalankan).")
        return

    labels = [name for name, *_ in pf_items]
    values = [max(val, 1e-300) for _, val, _ in pf_items]  # guard against log(0)

    fig, ax = plt.subplots(figsize=(7, 4.5))
    ax.barh(labels, values, color="#CC6677")
    ax.set_xscale("log")
    ax.set_xlabel("Pf (skala log)")
    ax.set_title(f"Estimasi P(kegagalan) -- {event_label}")
    ax.grid(axis="x", which="both", alpha=0.25)
    save_figure(fig, plots_dir / f"reliability_pf_{output}.png")
    print(f"[SUKSES] reliability_pf_{output}.png")

    if not result.get("form_sorm_converged", True):
        return

    # --- Importance factors (alpha^2, sums to 1) ---
    imp = pd.Series(result["importance_factors"]).sort_values()
    fig, ax = plt.subplots(figsize=(7, max(3.5, 0.4 * len(imp))))
    ax.barh(imp.index, imp.values, color="#4477AA")
    ax.set_xlabel("Importance factor (alpha^2, total = 1)")
    ax.set_title(f"Kontribusi parameter ke beta -- {event_label}")
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"reliability_importance_{output}.png")
    print(f"[SUKSES] reliability_importance_{output}.png")

    # --- Design point, in sigma-from-nominal units ---
    sig = pd.Series(result["design_point_sigma_from_nominal"]).sort_values(key=abs)
    colors = ["#CC6677" if v < 0 else "#4477AA" for v in sig.values]
    fig, ax = plt.subplots(figsize=(7, max(3.5, 0.4 * len(sig))))
    ax.barh(sig.index, sig.values, color=colors)
    ax.axvline(0, color="black", linewidth=0.8)
    ax.set_xlabel("Design point (sigma dari nominal)")
    ax.set_title(f"Titik kegagalan paling mungkin -- {event_label}")
    ax.grid(axis="x", alpha=0.25)
    save_figure(fig, plots_dir / f"reliability_design_point_{output}.png")
    print(f"[SUKSES] reliability_design_point_{output}.png")


# ---------------------------------------------------------------------------
# Markdown report
# ---------------------------------------------------------------------------

def write_report(report_dir, plots_dir, generated):
    lines = [
        "# Laporan Visualisasi Surrogate UQ/SA",
        "",
        "## Plot yang berhasil dibuat",
        "",
    ]
    if generated:
        for name in generated:
            lines.append(f"- `plots/{name}`")
    else:
        lines.append("- (Tidak ada plot yang berhasil dibuat -- cek pesan [LEWATI] di atas dan jalankan tahap pipeline yang belum dijalankan.)")
    lines.extend(
        [
            "",
            "## Cara membaca",
            "- `cv_parity_*`: prediksi surrogate (out-of-fold CV) vs data OpenMC aktual. Titik dekat garis 1:1 = surrogate akurat.",
            "- `validation/learning_curve/*`: evolusi galat CV terhadap jumlah sampel; kurva menurun/plateau menunjukkan kecukupan data yang makin baik.",
            "- `validation/batch_holdout/*`: generalisasi antar-slice; degradasi besar dibanding shuffled CV mengindikasikan sensitivitas terhadap batch.",
            "- `validation/calibration_stability/*`: kestabilan mean/std standardized residual, KS D, dan empirical 95% coverage pada repeated CV.",
            "- `uq_histogram_*` / `uq_cdf_*`: distribusi output hasil propagasi ribuan sampel lewat surrogate (bukan cuma ~200 run OpenMC mentah).",
            "- `morris_*`: mu* besar = parameter berpengaruh besar; sigma besar (relatif ke mu*) = efeknya nonlinear/berinteraksi dengan parameter lain.",
            "- `sobol_tornado_*`: S1 = kontribusi individual parameter; ST = kontribusi total termasuk interaksi. ST >> S1 = parameter itu banyak berinteraksi.",
            "- `sobol_second_order_heatmap_*`: pasangan parameter dengan S2 besar (warna pekat) saling berinteraksi kuat.",
            "- `sobol_gp_vs_pce_*`: ranking yang konsisten antara GP dan PCE memperkuat kredibilitas hasil sensitivitas.",
            "- `rbd_fast_*` / `rbd_fast_vs_sobol_*`: S1 versi murah (estimator Fourier, bukan Saltelli) -- cek silang terhadap Sobol S1.",
            "- `delta_*`: delta (moment-independent) menangkap efek ke seluruh bentuk distribusi output, bukan cuma variansnya. Kalau ranking delta beda jauh dari S1/Sobol, parameter itu mengubah bentuk distribusi (skewness/tail) tanpa banyak mengubah varians.",
            "- `pawn_*`: indeks berbasis CDF (Kolmogorov-Smirnov), lebih tahan terhadap output yang miring/multi-modal dibanding metode berbasis varians.",
            "- `rsa_*`: per bin persentil output, parameter dengan statistik Cramer-von Mises besar = paling membedakan wilayah output itu dari wilayah lainnya. Berguna untuk pertanyaan spesifik seperti 'parameter apa yang paling mendorong k_eff ke ekor atas/bawah'.",
            "- Bandingkan plot `_surrogate_` vs `_raw_` (kalau keduanya ada) -- ranking yang konsisten antara data OpenMC mentah dan surrogate memperkuat kredibilitas hasil.",
            "- `hsic_*`: mendeteksi dependensi apa pun (bukan cuma varians/CDF) -- bar abu-abu (p>=0.05) berarti dependensinya tidak signifikan secara statistik.",
            "- `reliability_pf_*`: probabilitas pelanggaran criterion pada fixed GP mean. Interval MC tidak mencakup seluruh ketidakpastian model/reaktor. Perbedaan metode opsional perlu diagnosis; jangan otomatis menganggap salah satu metode benar.",
            "- `reliability_importance_*`: parameter dengan alpha^2 besar paling menentukan reliability index (beta) -- ini SA versi reliability, bukan versi varians.",
            "- `reliability_design_point_*`: pada skenario kegagalan paling mungkin, parameter mana yang paling menyimpang dari nominal (dalam satuan sigma) -- ini 'skenario kegagalan tipikal' dalam bahasa fisis, bukan cuma angka probabilitas.",
            "- `reactivity_mtc_*` / `reactivity_ftc_*`: kurva k_eff vs mod_temp/fuel_temp (atas) dan slope lokalnya (bawah). Slope harus negatif di seluruh rentang untuk keselamatan inheren -- bar merah (slope positif) di titik mana pun layak diperiksa lebih lanjut.",
        ]
    )
    report_path = report_dir / "visualization_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main():
    parser = argparse.ArgumentParser(description="Visualize UQ and SA results from the surrogate pipeline.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--models-dir", default=None)
    parser.add_argument(
        "--cv-dir",
        default=None,
        help="Folder cv_report.json/cv_predictions_*.csv; default models-dir.",
    )
    parser.add_argument("--sa-dir", default=None)
    parser.add_argument("--uq-dir", default=None)
    parser.add_argument("--raw-results-csv", default=None)
    parser.add_argument("--report-dir", default=None)
    parser.add_argument("--reliability-dir", default=None)
    parser.add_argument("--reactivity-dir", default=None)
    parser.add_argument(
        "--validation-dir",
        default=None,
        help="Folder keluaran validate_augmentation; plot disalin ke report/plots/validation.",
    )
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["report_dir"])

    suffix = args.poison_type
    runs_dir = BASE_DIR / f"lhs_runs_{suffix}"
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{suffix}")
    args.cv_dir = args.cv_dir or args.models_dir
    args.sa_dir = args.sa_dir or str(BASE_DIR / f"sa_results_{suffix}")
    args.uq_dir = args.uq_dir or str(BASE_DIR / f"uq_results_{suffix}_mean_only")
    args.raw_results_csv = args.raw_results_csv or str(preferred_results_csv(runs_dir))
    args.report_dir = args.report_dir or str(BASE_DIR / f"report_{suffix}")
    args.reliability_dir = args.reliability_dir or str(
        BASE_DIR / f"reliability_results_{suffix}"
    )
    args.reactivity_dir = args.reactivity_dir or str(
        BASE_DIR / f"reactivity_results_{suffix}"
    )
    args.validation_dir = args.validation_dir or str(
        BASE_DIR / f"augmentation_validation_{suffix}"
    )

    if not plotting_available():
        print("[PERINGATAN] matplotlib tidak tersedia -- tidak ada plot yang bisa dibuat.")
        return

    models_dir = Path(args.models_dir)
    cv_dir = Path(args.cv_dir)
    sa_dir = Path(args.sa_dir)
    uq_dir = Path(args.uq_dir)
    report_dir = Path(args.report_dir)
    reliability_dir = Path(args.reliability_dir)
    reactivity_dir = Path(args.reactivity_dir)
    plots_dir = report_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    plot_reactivity_coefficients(reactivity_dir, plots_dir / "reactivity")
    collect_validation_plots(args.validation_dir, plots_dir / "validation")

    cv_report = {}
    cv_report_path = cv_dir / "cv_report.json"
    if cv_report_path.exists():
        cv_report = json.loads(cv_report_path.read_text(encoding="utf-8"))
    else:
        _skip(f"{cv_report_path} tidak ada -- R2 CV tidak akan ditampilkan di parity plot.")

    raw_df, raw_params = None, None
    raw_csv = Path(args.raw_results_csv)
    if raw_csv.exists():
        raw_df, raw_params = load_dataset(raw_csv)
    else:
        _skip(f"{raw_csv} tidak ada -- histogram UQ tidak akan dibandingkan dengan data OpenMC mentah.")

    if args.outputs is not None:
        outputs = args.outputs
    else:
        outputs = [
            output
            for output in OUTPUT_NAMES
            if (models_dir / f"gp_{output}.joblib").exists()
            or (raw_df is not None and output in raw_df.columns)
        ]
    if not outputs:
        _skip("Tidak ada QoI dari CSV mentah atau model GP yang dapat divisualisasikan.")

    for output in outputs:
        plot_cv_parity(
            output, cv_dir, plots_dir / "surrogate" / "cv_parity", cv_report
        )

        raw_series = raw_df[output] if raw_df is not None and output in raw_df.columns else None
        plot_uq_distribution(
            output, uq_dir, plots_dir / "uq" / "distributions",
            raw_series=raw_series,
        )

        plot_morris(output, sa_dir, plots_dir / "sa" / "morris")

        plot_sobol_tornado(
            output, sa_dir, plots_dir / "sa" / "sobol_gp", prefix="sobol"
        )
        plot_sobol_second_order_heatmap(
            output, sa_dir, plots_dir / "sa" / "sobol_gp", prefix="sobol"
        )

        plot_sobol_tornado(
            output, sa_dir, plots_dir / "sa" / "sobol_pce", prefix="sobol_pce"
        )
        plot_sobol_second_order_heatmap(
            output, sa_dir, plots_dir / "sa" / "sobol_pce", prefix="sobol_pce"
        )

        plot_gp_vs_pce_sobol(output, sa_dir, plots_dir / "sa" / "cross_checks")

        for source in ("surrogate", "raw"):
            extra_dir = plots_dir / "sa" / "extra" / source
            plot_rbd_fast(output, source, sa_dir, extra_dir)
            plot_rbd_fast_vs_sobol(output, source, sa_dir, extra_dir)
            plot_delta(output, source, sa_dir, extra_dir)
            plot_pawn(output, source, sa_dir, extra_dir)
            plot_rsa(output, source, sa_dir, extra_dir)
            plot_hsic(output, source, sa_dir, extra_dir)

        plot_reliability(output, reliability_dir, plots_dir / "reliability")

    generated = sorted(
        p.relative_to(plots_dir).as_posix() for p in plots_dir.rglob("*.png")
    )
    report_path = write_report(report_dir, plots_dir, generated)
    print(f"\n[SUKSES] {len(generated)} plot dibuat di -> {plots_dir}")
    print(f"[SUKSES] Laporan -> {report_path}")


if __name__ == "__main__":
    main()
