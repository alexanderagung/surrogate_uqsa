# Last updated: 2026-11-15 10:00:00 WIB
"""Olah statepoint OpenMC menjadi FTC, MTC, koefisien void, beta_eff, dan Lambda.

Definisi
--------
rho = (k - 1)/k,           sigma_rho = sigma_k / k^2         (combined k_eff OpenMC)
FTC = d rho / d T_fuel     (T_mod tetap)                    [pcm/K]
MTC = d rho / d T_mod      (suhu + densitas air pada P tetap; tanpa boron) [pcm/K]
VOID = d rho / d alpha     (alpha = % void pendingin = penurunan densitas air
                            pada suhu tetap; nominal alpha = 0)  [pcm/%void]
  - "beda pusat": (rho(x_max) - rho(x_min)) / (x_max - x_min)
  - "fit linear": kemiringan kuadrat terkecil berbobot 1/sigma^2 dari semua titik
  - FTC juga dilaporkan dengan model Doppler rho = a + b*sqrt(T),
    sehingga FTC(T0) = b / (2 sqrt(T0)).
beta_eff (IFP)  = ifp-beta-numerator / ifp-denominator
Lambda   (IFP)  = ifp-time-numerator / (ifp-denominator * k_eff)
beta_eff (prompt-k) = 1 - k_p / k            (k_p dari run create_delayed_neutrons=False)
beta (tak berbobot) = delayed-nu-fission / nu-fission
Lambda (tak berbobot, 1/v) = integral(phi/v) / integral(nu Sigma_f phi)
lambda_i = decay-rate_i / delayed-nu-fission_i

Ketidakpastian rasio tally dihitung dengan propagasi orde-1 yang menganggap
pembilang dan penyebut independen (sama seperti StatePoint.get_kinetics_parameters);
korelasi positif antar-skor membuat angka ini cenderung konservatif.

Contoh:
  python3 kinetics_parameters/analyze_kinetics.py --profile standard
  python3 kinetics_parameters/analyze_kinetics.py --campaign-root kinetics_parameters/runs/none_standard
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from kinetics_common import (  # noqa: E402
    DEFAULT_RUNS_ROOT, campaign_dir, latest_statepoint, load_config, run_settings,
)

PCM = 1.0e5


# ----------------------------------------------------------------------------
# Pembacaan statepoint
# ----------------------------------------------------------------------------
def _ratio(a, sa, b, sb):
    r = a / b
    return r, abs(r) * np.sqrt((sa / a) ** 2 + (sb / b) ** 2)


def _tally_scores(sp, name):
    try:
        t = sp.get_tally(name=name)
    except LookupError:
        return None
    out = {}
    for score in t.scores:
        m = t.get_values(scores=[score]).ravel()
        s = t.get_values(scores=[score], value="std_dev").ravel()
        out[score] = (m, s)
    return out


def read_case(case_dir: Path) -> dict:
    import openmc

    case_dir = Path(case_dir)
    sp_path = latest_statepoint(case_dir)
    if sp_path is None:
        raise FileNotFoundError(f"tidak ada statepoint di {case_dir}")
    manifest = json.loads((case_dir / "case_manifest.json").read_text())
    with openmc.StatePoint(sp_path) as sp:
        keff = sp.keff
        rec = {
            "name": manifest["case"]["name"],
            "role": manifest["case"]["role"],
            "fuel_temp": manifest["case"]["fuel_temp"],
            "mod_temp": manifest["case"]["mod_temp"],
            "void_pct": float(manifest["case"].get("void_pct", 0.0)),
            "statepoint": str(sp_path),
            "k": float(keff.nominal_value),
            "k_std": float(keff.std_dev),
            "n_inactive": int(sp.n_inactive),
            "n_batches": int(sp.n_batches),
            "gen_per_batch": int(sp.generations_per_batch),
            "n_particles": int(sp.n_particles),
            "k_generation": np.asarray(sp.k_generation),
            "entropy": np.asarray(sp.entropy) if sp.entropy is not None else None,
            "rates": _tally_scores(sp, "kinetics_rates"),
            "delayed_groups": _tally_scores(sp, "delayed_groups"),
            "ifp": _tally_scores(sp, "ifp_kinetics"),
            "ifp_groups": _tally_scores(sp, "ifp_beta_groups"),
            "manifest": manifest,
        }
        try:  # pembanding: helper bawaan OpenMC >= 0.15.1
            kp = sp.get_kinetics_parameters()
            rec["openmc_helper"] = {
                "generation_time": None if kp.generation_time is None else
                (kp.generation_time.nominal_value, kp.generation_time.std_dev),
                "beta_effective": None if kp.beta_effective is None else
                (float(np.ravel(kp.beta_effective)[0].nominal_value),
                 float(np.ravel(kp.beta_effective)[0].std_dev)),
            }
        except Exception:
            rec["openmc_helper"] = None
    rec["rho"] = (rec["k"] - 1.0) / rec["k"]
    rec["rho_std"] = rec["k_std"] / rec["k"] ** 2
    rec["entropy_check"] = entropy_check(rec)
    return rec


def entropy_check(rec: dict) -> dict:
    """Bandingkan entropi Shannon 20% generasi inactive terakhir vs generasi aktif."""
    H = rec["entropy"]
    if H is None or len(H) == 0:
        return {"status": "no_entropy"}
    n_inact_gen = rec["n_inactive"] * rec["gen_per_batch"]
    act = H[n_inact_gen:]
    tail = H[int(0.8 * n_inact_gen):n_inact_gen]
    if len(act) < 2 or len(tail) < 2:
        return {"status": "too_short"}
    # beda rata-rata dalam satuan std error gabungan
    z = (tail.mean() - act.mean()) / np.sqrt(tail.var(ddof=1) / len(tail)
                                            + act.var(ddof=1) / len(act))
    # drift linier entropi selama siklus aktif
    slope = np.polyfit(np.arange(len(act)), act, 1)[0]
    drift = slope * len(act) / act.std(ddof=1) if act.std(ddof=1) > 0 else 0.0
    ok = abs(z) < 3 and abs(drift) < 2
    return {"status": "ok" if ok else "check", "z_tail_vs_active": float(z),
            "active_drift_in_sd": float(drift),
            "H_active_mean": float(act.mean())}


# ----------------------------------------------------------------------------
# Koefisien reaktivitas
# ----------------------------------------------------------------------------
def _wls_slope(x, y, s):
    w = 1.0 / np.asarray(s) ** 2
    X = np.vstack([np.ones_like(x), x]).T
    cov = np.linalg.inv(X.T @ (w[:, None] * X))
    beta = cov @ (X.T @ (w * y))
    return beta, cov


def coefficient(points: pd.DataFrame, x_col: str, x0: float, unit: str,
                doppler_sqrt=False) -> dict:
    """Koefisien dρ/dx dari titik (x, ρ). Semua nilai dalam pcm per satuan x."""
    pts = points.sort_values(x_col)
    T = pts[x_col].to_numpy(float)
    r = pts["rho"].to_numpy(float)
    s = pts["rho_std"].to_numpy(float)
    out = {"variable": x_col, "unit": unit, "x_points": T.tolist(), "x0": x0,
           "n_points": len(T)}
    if len(T) < 2:
        out["status"] = "kurang_dari_2_titik"
        return out
    i0 = np.flatnonzero(np.isclose(T, x0))
    if i0.size:
        out["drho_vs_x0_pcm"] = ((r - r[i0[0]]) * PCM).tolist()
    d = (r[-1] - r[0]) / (T[-1] - T[0])
    sd = np.hypot(s[-1], s[0]) / (T[-1] - T[0])
    out["central"] = d * PCM
    out["central_std"] = sd * PCM
    beta, cov = _wls_slope(T, r, s)
    out["linear_fit"] = beta[1] * PCM
    out["linear_fit_std"] = np.sqrt(cov[1, 1]) * PCM
    out["linear_fit_intercept_rho"] = beta[0]
    if len(T) >= 3:
        resid = (r - (beta[0] + beta[1] * T)) / s
        out["linear_fit_chi2_per_dof"] = float(np.sum(resid ** 2) / (len(T) - 2))
    if len(T) >= 4:
        # rho = c0 + c1 (x - x0) + c2 (x - x0)^2  ->  drho/dx di x0 = c1
        dx = T - x0
        X = np.vstack([np.ones_like(dx), dx, dx ** 2]).T
        w = 1.0 / s ** 2
        cq = np.linalg.inv(X.T @ (w[:, None] * X))
        c = cq @ (X.T @ (w * r))
        out["quadratic_at_x0"] = c[1] * PCM
        out["quadratic_at_x0_std"] = np.sqrt(cq[1, 1]) * PCM
        out["quadratic_curvature_pcm_per_unit2"] = c[2] * PCM
        out["quadratic_curvature_std"] = np.sqrt(cq[2, 2]) * PCM
        out["quadratic_chi2_per_dof"] = float(
            np.sum(((r - X @ c) / s) ** 2) / (len(T) - 3))
    if doppler_sqrt:
        b, cb = _wls_slope(np.sqrt(T), r, s)
        out["sqrtT_fit_at_T0"] = b[1] / (2 * np.sqrt(x0)) * PCM
        out["sqrtT_fit_at_T0_std"] = np.sqrt(cb[1, 1]) / (2 * np.sqrt(x0)) * PCM
        # konstanta Doppler K_D = T * dρ/dT (pada T0, model √T)
        out["doppler_constant_KD_pcm"] = out["sqrtT_fit_at_T0"] * x0
    out["status"] = "ok"
    return out


# (kunci koefisien, role case, kolom x, satuan, label sumbu); x0 = nilai case nominal
COEFF_SPECS = (
    ("FTC", "ftc", "fuel_temp", "pcm/K", "Suhu bahan bakar T$_f$ (K)"),
    ("MTC", "mtc", "mod_temp", "pcm/K", "Suhu moderator T$_m$ (K)"),
    ("VOID", "void", "void_pct", "pcm/%void", "Fraksi void pendingin (%)"),
)


# ----------------------------------------------------------------------------
# Parameter kinetika
# ----------------------------------------------------------------------------
def kinetics(nominal: dict, prompt: dict | None) -> tuple[dict, pd.DataFrame]:
    res = {}
    k, sk = nominal["k"], nominal["k_std"]

    ifp = nominal["ifp"]
    if ifp:
        tn, stn = (v[0] for v in ifp["ifp-time-numerator"])
        bn, sbn = (v[0] for v in ifp["ifp-beta-numerator"])
        de, sde = (v[0] for v in ifp["ifp-denominator"])
        beta, sbeta = _ratio(bn, sbn, de, sde)
        lam_raw, slam_raw = _ratio(tn, stn, de, sde)
        Lam, sLam = _ratio(lam_raw, slam_raw, k, sk)
        res["beta_eff_ifp"] = beta
        res["beta_eff_ifp_std"] = sbeta
        res["Lambda_ifp_s"] = Lam
        res["Lambda_ifp_std_s"] = sLam
        res["ifp_n_generation"] = nominal["manifest"].get("ifp_n_generation")
    res["openmc_helper"] = nominal.get("openmc_helper")

    if prompt is not None:
        kp, skp = prompt["k"], prompt["k_std"]
        r, sr = _ratio(kp, skp, k, sk)
        res["beta_eff_prompt"] = 1.0 - r
        res["beta_eff_prompt_std"] = sr
        res["k_prompt"] = kp
        res["k_prompt_std"] = skp

    rates = nominal["rates"]
    if rates:
        nf, snf = (v[0] for v in rates["nu-fission"])
        dnf, sdnf = (v[0] for v in rates["delayed-nu-fission"])
        iv, siv = (v[0] for v in rates["inverse-velocity"])
        res["beta_unweighted"], res["beta_unweighted_std"] = _ratio(dnf, sdnf, nf, snf)
        res["Lambda_1overv_s"], res["Lambda_1overv_std_s"] = _ratio(iv, siv, nf, snf)

    groups = pd.DataFrame()
    dg = nominal["delayed_groups"]
    if dg and rates:
        dnf_i, sdnf_i = dg["delayed-nu-fission"]
        dec_i, sdec_i = dg["decay-rate"]
        beta_i, sbeta_i = _ratio(dnf_i, sdnf_i, nf, snf)
        lam_i, slam_i = _ratio(dec_i, sdec_i, dnf_i, sdnf_i)
        groups = pd.DataFrame({
            "group": np.arange(1, len(dnf_i) + 1),
            "beta_i_unweighted": beta_i, "beta_i_unweighted_std": sbeta_i,
            "lambda_i_per_s": lam_i, "lambda_i_std_per_s": slam_i,
        })
        if "beta_eff_ifp" in res:
            scale = res["beta_eff_ifp"] / res["beta_unweighted"]
            groups["beta_eff_i_scaled"] = groups["beta_i_unweighted"] * scale
            res["beta_eff_over_beta"] = scale
        if nominal.get("ifp_groups"):
            gi, sgi = nominal["ifp_groups"]["ifp-beta-numerator"]
            groups["beta_eff_i_ifp"], groups["beta_eff_i_ifp_std"] = _ratio(gi, sgi, de, sde)
        # konstanta peluruhan satu-grup: lambda = sum(beta_i) / sum(beta_i / lambda_i)
        w = groups["beta_i_unweighted"].to_numpy()
        li = groups["lambda_i_per_s"].to_numpy()
        res["lambda_1group_per_s"] = float(w.sum() / np.sum(w / li)) if np.all(li > 0) else None
    return res, groups


# ----------------------------------------------------------------------------
# Plot
# ----------------------------------------------------------------------------
def make_plots(recs: list[dict], coef: dict, out_dir: Path) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    paths = []
    df = pd.DataFrame([{k: r[k] for k in ("name", "role", "fuel_temp", "mod_temp",
                                          "void_pct", "rho", "rho_std")} for r in recs])
    nom = df[df.role == "nominal"]
    specs = [s for s in COEFF_SPECS if (df.role == s[1]).any()]
    fig, axes = plt.subplots(1, max(len(specs), 1), figsize=(5 * max(len(specs), 1), 4),
                             squeeze=False)
    for ax, (key, role, col, unit, label) in zip(axes[0], specs):
        pts = pd.concat([df[df.role == role], nom]).sort_values(col)
        ax.errorbar(pts[col], pts["rho"] * PCM, yerr=pts["rho_std"] * PCM,
                    fmt="o", capsize=3)
        c = coef.get(key, {})
        if c.get("status") == "ok":
            x = np.linspace(pts[col].min(), pts[col].max(), 50)
            b, _ = _wls_slope(pts[col].to_numpy(float), pts["rho"].to_numpy(float),
                              pts["rho_std"].to_numpy(float))
            ax.plot(x, (b[0] + b[1] * x) * PCM, "-", lw=1)
            ax.set_title(f"{key} = {c['linear_fit']:.2f} ± "
                         f"{c['linear_fit_std']:.2f} {unit}")
        ax.set_xlabel(label)
        ax.set_ylabel("ρ (pcm)")
        ax.grid(alpha=0.3)
    fig.tight_layout()
    p = out_dir / "reactivity_coefficients.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)

    fig, axes = plt.subplots(2, 1, figsize=(9, 6), sharex=True)
    for r in recs:
        axes[0].plot(r["k_generation"], lw=0.7, label=r["name"])
        if r["entropy"] is not None:
            axes[1].plot(r["entropy"], lw=0.7, label=r["name"])
    n_in = recs[0]["n_inactive"] * recs[0]["gen_per_batch"]
    for ax in axes:
        ax.axvline(n_in, color="k", ls="--", lw=0.8)
        ax.grid(alpha=0.3)
    axes[0].set_ylabel("k generasi")
    axes[1].set_ylabel("Entropi Shannon")
    axes[1].set_xlabel("Generasi")
    axes[0].legend(fontsize=7, ncol=3)
    fig.tight_layout()
    p = out_dir / "convergence_k_entropy.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    paths.append(p)
    return paths


# ----------------------------------------------------------------------------
# Orkestrasi
# ----------------------------------------------------------------------------
def analyze(campaign_root: Path, out_dir: Path | None = None, plots: bool = True) -> dict:
    campaign_root = Path(campaign_root)
    out_dir = Path(out_dir) if out_dir else campaign_root / "results"
    out_dir.mkdir(parents=True, exist_ok=True)

    recs, missing = [], []
    for cdir in sorted(p for p in campaign_root.iterdir() if (p / "case_manifest.json").exists()):
        try:
            recs.append(read_case(cdir))
        except FileNotFoundError:
            missing.append(cdir.name)
    if not recs:
        raise RuntimeError(f"tidak ada statepoint di {campaign_root}")
    by_role = {}
    for r in recs:
        by_role.setdefault(r["role"], []).append(r)
    if "nominal" not in by_role:
        raise RuntimeError("case nominal belum selesai")
    nominal = by_role["nominal"][0]

    table = pd.DataFrame([{
        "case": r["name"], "role": r["role"], "T_fuel_K": r["fuel_temp"],
        "T_mod_K": r["mod_temp"], "void_pct": r["void_pct"],
        "k_eff": r["k"], "k_std": r["k_std"],
        "rho_pcm": r["rho"] * PCM, "rho_std_pcm": r["rho_std"] * PCM,
        "drho_vs_nominal_pcm": (r["rho"] - nominal["rho"]) * PCM,
        "entropy_check": r["entropy_check"].get("status"),
        "active_histories": r["manifest"]["active_histories"],
    } for r in recs])
    table.to_csv(out_dir / "case_table.csv", index=False)

    df = pd.DataFrame([{k: r[k] for k in ("role", "fuel_temp", "mod_temp", "void_pct",
                                          "rho", "rho_std")} for r in recs])
    nom_df = df[df.role == "nominal"]
    coef = {}
    for key, role, col, unit, _ in COEFF_SPECS:
        if not (df.role == role).any():  # koefisien tidak diminta di campaign ini
            continue
        coef[key] = coefficient(pd.concat([df[df.role == role], nom_df]), col,
                                float(nominal[col]), unit, doppler_sqrt=(key == "FTC"))
    void_cases = [r for r in recs if r["role"] == "void"]
    if void_cases and "VOID" in coef:
        coef["VOID"]["void_region"] = (void_cases[0]["manifest"].get("void") or {}).get(
            "void_region")
    prompt = by_role.get("prompt", [None])[0]
    kin, groups = kinetics(nominal, prompt)
    if not groups.empty:
        groups.to_csv(out_dir / "delayed_groups.csv", index=False)

    summary = {
        "campaign_root": str(campaign_root),
        "reactor_type": nominal["manifest"]["reactor_type"],
        "run_settings": nominal["manifest"]["run_settings"],
        "active_histories_per_run": nominal["manifest"]["active_histories"],
        "production_active_histories": nominal["manifest"]["production_active_histories"],
        "nominal": {"T_fuel_K": nominal["fuel_temp"], "T_mod_K": nominal["mod_temp"],
                    "water_pressure_MPa": nominal["manifest"]["case"]["water_pressure"],
                    "k_eff": nominal["k"], "k_std": nominal["k_std"]},
        "coefficients": coef,
        "kinetics": kin,
        "entropy_checks": {r["name"]: r["entropy_check"] for r in recs},
        "missing_cases": missing,
    }
    (out_dir / "kinetics_summary.json").write_text(json.dumps(summary, indent=2, default=float))
    if plots:
        summary["plots"] = [str(p) for p in make_plots(recs, coef, out_dir)]
    summary["_table"] = table
    summary["_groups"] = groups
    return summary


def format_report(s: dict) -> str:
    c, k = s["coefficients"], s["kinetics"]
    L = [f"Campaign : {s['campaign_root']}",
         f"Reaktor  : {s['reactor_type']} | history aktif/run = "
         f"{s['active_histories_per_run']:,} (produksi {s['production_active_histories']:,})",
         f"k_eff nominal = {s['nominal']['k_eff']:.5f} ± {s['nominal']['k_std']:.5f}", ""]
    for key, x in c.items():
        if x.get("status") != "ok":
            L.append(f"{key}: {x.get('status')}")
            continue
        u = x["unit"]
        L.append(f"{key} beda pusat  = {x['central']:8.3f} ± "
                 f"{x['central_std']:.3f} {u}  (x = {x['x_points']})")
        L.append(f"{key} fit linear  = {x['linear_fit']:8.3f} ± "
                 f"{x['linear_fit_std']:.3f} {u}")
        if "sqrtT_fit_at_T0" in x:
            L.append(f"{key} model √T @T0 = {x['sqrtT_fit_at_T0']:8.3f} ± "
                     f"{x['sqrtT_fit_at_T0_std']:.3f} {u}")
        if "quadratic_at_x0" in x:
            L.append(f"{key} kuadratik @x0={x['x0']:g} = {x['quadratic_at_x0']:8.3f} ± "
                     f"{x['quadratic_at_x0_std']:.3f} {u}")
        if key == "VOID" and "drho_vs_x0_pcm" in x:
            pairs = ", ".join(f"{v:g}%: {d:+.0f}" for v, d in
                              zip(x["x_points"], x["drho_vs_x0_pcm"]) if v > 0)
            L.append(f"Δρ void (pcm, region={x.get('void_region')}) = {pairs}")
    L.append("")
    if "beta_eff_ifp" in k:
        L.append(f"beta_eff (IFP)      = {k['beta_eff_ifp'] * PCM:7.1f} ± "
                 f"{k['beta_eff_ifp_std'] * PCM:.1f} pcm")
    if "beta_eff_prompt" in k:
        L.append(f"beta_eff (1-kp/k)   = {k['beta_eff_prompt'] * PCM:7.1f} ± "
                 f"{k['beta_eff_prompt_std'] * PCM:.1f} pcm")
    if "beta_unweighted" in k:
        L.append(f"beta (tak berbobot) = {k['beta_unweighted'] * PCM:7.1f} ± "
                 f"{k['beta_unweighted_std'] * PCM:.1f} pcm")
    if "Lambda_ifp_s" in k:
        L.append(f"Lambda (IFP)        = {k['Lambda_ifp_s'] * 1e6:7.3f} ± "
                 f"{k['Lambda_ifp_std_s'] * 1e6:.3f} µs")
    if "Lambda_1overv_s" in k:
        L.append(f"Lambda (1/v, tak berbobot) = {k['Lambda_1overv_s'] * 1e6:7.3f} ± "
                 f"{k['Lambda_1overv_std_s'] * 1e6:.3f} µs")
    bad = [n for n, e in s["entropy_checks"].items() if e.get("status") != "ok"]
    L.append("")
    L.append("Cek entropi: semua ok" if not bad else f"Cek entropi perlu ditinjau: {bad}")
    if s["missing_cases"]:
        L.append(f"Case belum selesai: {s['missing_cases']}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--reactor-type", choices=["none", "gadolinia", "erbia"], default=None)
    ap.add_argument("--runs-root", type=Path, default=DEFAULT_RUNS_ROOT)
    ap.add_argument("--campaign-root", type=Path, default=None)
    ap.add_argument("--out-dir", type=Path, default=None)
    ap.add_argument("--no-plots", action="store_true")
    args = ap.parse_args(argv)

    if args.campaign_root is None:
        cfg = load_config(args.config)
        if args.reactor_type:
            cfg["reactor_type"] = args.reactor_type
        prof = run_settings(cfg, args.profile)
        args.campaign_root = campaign_dir(args.runs_root, cfg, prof["profile"])
    s = analyze(args.campaign_root, args.out_dir, plots=not args.no_plots)
    print(format_report(s))


if __name__ == "__main__":
    main()
