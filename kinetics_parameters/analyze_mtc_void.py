# Last updated: 2026-11-15 10:00:00 WIB
"""Baca hasil campaign MTC + koefisien void di sekitar satu suhu moderator (default 582 K).

Memakai analyze_kinetics.analyze() lalu menyajikan ringkasan khusus MTC dan void:

MTC (pcm/K), dari titik T_m = 562/572/582/592/602 K:
  - kuadratik @T0 : kemiringan lokal di T0 dari fit rho = c0 + c1 dT + c2 dT^2
                    (DIREKOMENDASIKAN: densitas air nonlinier dekat T_sat = 615 K)
  - beda pusat ±10 K dan ±20 K, fit linear (rata-rata rentang)
Koefisien void (pcm/%void), dari 0/5/10 % pada T0:
  - fit linear dan Δρ setiap titik
Estimasi komponen densitas MTC = koef. void × (−d ln rho_w/dT × 100)  [pcm/K]
  Hanya indikasi: void hanya menyentuh pendingin teras dan tanpa efek S(α,β),
  sedangkan MTC mengubah seluruh air (termasuk reflektor) dan S(α,β).

Contoh:
  python3 kinetics_parameters/analyze_mtc_void.py                     # profil dari config
  python3 kinetics_parameters/analyze_mtc_void.py --profile smoke
  python3 kinetics_parameters/analyze_mtc_void.py --campaign-root kinetics_parameters/runs/none_Tm582_standard
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from iapws import IAPWS97

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import analyze_kinetics as ak  # noqa: E402
from kinetics_common import DEFAULT_RUNS_ROOT, campaign_dir, load_config, run_settings  # noqa: E402

PCM = ak.PCM
DEFAULT_CFG = HERE / "kinetics_config_Tm582.json"


def water_density(T: float, P: float) -> float:
    return IAPWS97(P=P, T=T).rho / 1000.0  # g/cc


def point_table(S: dict) -> pd.DataFrame:
    t = S["_table"]
    t = t[t.role.isin(["nominal", "mtc", "void"])].copy()
    P = S["nominal"]["water_pressure_MPa"]
    t["rho_water_core_g_cc"] = [
        water_density(Tm, P) * (1.0 - v / 100.0) for Tm, v in zip(t.T_mod_K, t.void_pct)]
    return t.sort_values(["role", "T_mod_K", "void_pct"]).reset_index(drop=True)


def central_pair(t: pd.DataFrame, T0: float, dT: float):
    lo = t[(t.role.isin(["mtc", "nominal"])) & np.isclose(t.T_mod_K, T0 - dT) & (t.void_pct == 0)]
    hi = t[(t.role.isin(["mtc", "nominal"])) & np.isclose(t.T_mod_K, T0 + dT) & (t.void_pct == 0)]
    if lo.empty or hi.empty:
        return None
    d = (hi.rho_pcm.iloc[0] - lo.rho_pcm.iloc[0]) / (2 * dT)
    s = np.hypot(hi.rho_std_pcm.iloc[0], lo.rho_std_pcm.iloc[0]) / (2 * dT)
    return float(d), float(s)


def summarize(S: dict) -> dict:
    t = point_table(S)
    nom = S["nominal"]
    T0, P = nom["T_mod_K"], nom["water_pressure_MPa"]
    mtc = S["coefficients"].get("MTC", {})
    void = S["coefficients"].get("VOID", {})

    out = {"T0_mod_K": T0, "T_fuel_K": nom["T_fuel_K"], "pressure_MPa": P,
           "k_eff_nominal": nom["k_eff"], "k_std_nominal": nom["k_std"],
           "rho_water_T0_g_cc": water_density(T0, P)}

    # turunan densitas air di T0 (beda pusat ±0,5 K)
    drho_w = (water_density(T0 + 0.5, P) - water_density(T0 - 0.5, P)) / 1.0
    out["drho_water_dT_g_cc_per_K"] = drho_w
    out["dlnrho_water_dT_pct_per_K"] = drho_w / out["rho_water_T0_g_cc"] * 100.0

    m = {"unit": "pcm/K"}
    for dT in (10.0, 20.0):
        cp = central_pair(t, T0, dT)
        if cp:
            m[f"central_pm{dT:g}K"], m[f"central_pm{dT:g}K_std"] = cp
    if mtc.get("status") == "ok":
        m["linear_fit"], m["linear_fit_std"] = mtc["linear_fit"], mtc["linear_fit_std"]
        m["linear_fit_chi2_per_dof"] = mtc.get("linear_fit_chi2_per_dof")
        if "quadratic_at_x0" in mtc:
            m["quadratic_at_T0"] = mtc["quadratic_at_x0"]
            m["quadratic_at_T0_std"] = mtc["quadratic_at_x0_std"]
            m["quadratic_chi2_per_dof"] = mtc.get("quadratic_chi2_per_dof")
            m["curvature_pcm_per_K2"] = mtc.get("quadratic_curvature_pcm_per_unit2")
            m["curvature_std"] = mtc.get("quadratic_curvature_std")
            m["recommended"], m["recommended_std"] = m["quadratic_at_T0"], m["quadratic_at_T0_std"]
            m["recommended_method"] = "kuadratik @T0"
        else:
            m["recommended"], m["recommended_std"] = m["linear_fit"], m["linear_fit_std"]
            m["recommended_method"] = "fit linear"
    out["MTC"] = m

    v = {"unit": "pcm/%void", "void_region": void.get("void_region")}
    if void.get("status") == "ok":
        v["linear_fit"], v["linear_fit_std"] = void["linear_fit"], void["linear_fit_std"]
        v["central"], v["central_std"] = void["central"], void["central_std"]
        v["points_pct"] = void["x_points"]
        v["drho_vs_0_pcm"] = void.get("drho_vs_x0_pcm")
        v["linear_fit_chi2_per_dof"] = void.get("linear_fit_chi2_per_dof")
        # koefisien per satuan densitas: 1 %void = 0,01 * rho_w(T0)
        v["per_density_pcm_per_g_cc"] = v["linear_fit"] * 100.0 / out["rho_water_T0_g_cc"]
        v["mtc_density_component_estimate_pcm_per_K"] = (
            v["linear_fit"] * (-out["dlnrho_water_dT_pct_per_K"]))
        v["mtc_density_component_estimate_std"] = abs(
            v["linear_fit_std"] * out["dlnrho_water_dT_pct_per_K"])
    out["VOID"] = v
    out["entropy_checks"] = S["entropy_checks"]
    out["missing_cases"] = S["missing_cases"]
    return out, t


def report(o: dict, t: pd.DataFrame) -> str:
    L = [f"Kondisi: T_mod0 = {o['T0_mod_K']:g} K, T_fuel = {o['T_fuel_K']:g} K, "
         f"P = {o['pressure_MPa']:g} MPa, rho_air = {o['rho_water_T0_g_cc']:.4f} g/cc "
         f"(d ln rho/dT = {o['dlnrho_water_dT_pct_per_K']:.3f} %/K)",
         f"k_eff nominal = {o['k_eff_nominal']:.5f} ± {o['k_std_nominal']:.5f}", "",
         "Titik:"]
    cols = ["case", "T_mod_K", "void_pct", "rho_water_core_g_cc", "k_eff", "k_std",
            "drho_vs_nominal_pcm", "rho_std_pcm", "entropy_check"]
    L.append(t[cols].to_string(index=False, float_format=lambda x: f"{x:.5g}"))
    m, v = o["MTC"], o["VOID"]
    L.append("")
    if "recommended" in m:
        L.append(f"MTC @ {o['T0_mod_K']:g} K = {m['recommended']:.2f} ± "
                 f"{m['recommended_std']:.2f} pcm/K   [{m['recommended_method']}]")
        for key, lab in (("central_pm10K", "beda pusat ±10 K"),
                         ("central_pm20K", "beda pusat ±20 K"),
                         ("linear_fit", "fit linear (rentang)")):
            if key in m:
                L.append(f"    {lab:22s}: {m[key]:8.2f} ± {m[key + '_std']:.2f} pcm/K")
        if "curvature_pcm_per_K2" in m:
            L.append(f"    kelengkungan d²ρ/dT²/2  : {m['curvature_pcm_per_K2']:.4f} ± "
                     f"{m['curvature_std']:.4f} pcm/K²  (χ²/dof kuadratik = "
                     f"{m['quadratic_chi2_per_dof']:.2f})")
    else:
        L.append("MTC: titik belum lengkap")
    if "linear_fit" in v:
        pairs = ", ".join(f"{p:g}%: {d:+.0f}" for p, d in
                          zip(v["points_pct"], v["drho_vs_0_pcm"] or []) if p > 0)
        L.append(f"Koef. void @ {o['T0_mod_K']:g} K = {v['linear_fit']:.1f} ± "
                 f"{v['linear_fit_std']:.1f} pcm/%void   [fit linear, region={v['void_region']}]")
        L.append(f"    beda 0–max            : {v['central']:.1f} ± {v['central_std']:.1f} pcm/%void")
        L.append(f"    Δρ (pcm)              : {pairs}")
        L.append(f"    per densitas          : {v['per_density_pcm_per_g_cc']:.0f} pcm/(g/cc)")
        L.append(f"    estimasi komponen densitas MTC (indikatif): "
                 f"{v['mtc_density_component_estimate_pcm_per_K']:.2f} ± "
                 f"{v['mtc_density_component_estimate_std']:.2f} pcm/K")
    else:
        L.append("Koef. void: titik belum lengkap")
    bad = [n for n, e in o["entropy_checks"].items() if e.get("status") != "ok"]
    L.append("")
    L.append("Cek entropi: semua ok" if not bad else f"Cek entropi perlu ditinjau: {bad}")
    if o["missing_cases"]:
        L.append(f"Case belum selesai: {o['missing_cases']}")
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=DEFAULT_CFG)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--runs-root", type=Path, default=DEFAULT_RUNS_ROOT)
    ap.add_argument("--campaign-root", type=Path, default=None)
    ap.add_argument("--no-plots", action="store_true")
    args = ap.parse_args(argv)

    if args.campaign_root is None:
        cfg = load_config(args.config)
        args.campaign_root = campaign_dir(args.runs_root, cfg, run_settings(cfg, args.profile)["profile"])
    S = ak.analyze(args.campaign_root, plots=not args.no_plots)
    o, t = summarize(S)
    out_dir = Path(args.campaign_root) / "results"
    t.to_csv(out_dir / "mtc_void_points.csv", index=False)
    (out_dir / "mtc_void_summary.json").write_text(json.dumps(o, indent=2, default=float))
    print(report(o, t))
    print(f"\nOutput: {out_dir}/mtc_void_summary.json, mtc_void_points.csv, "
          "reactivity_coefficients.png")


if __name__ == "__main__":
    main()
