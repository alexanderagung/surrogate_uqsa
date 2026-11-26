# Last updated: 2026-07-28 05:54:13 WIB

"""Structural reliability analysis (FORM/SORM/Subset Sampling) via
OpenTURNS: probability that a surrogate output crosses a safety/design
threshold, given the parameter tolerances.

REQUIRES an explicit --threshold -- there is no sensible default safety
limit to assume for k_eff or max_ppf. Use the actual design/regulatory
limit; this script will not guess one for you.

Usage (from the project root, after train_surrogates.py):
    python -m surrogate.run_reliability --output k_eff --threshold 1.55 --direction greater
    python -m surrogate.run_reliability --output max_ppf --threshold 2.0 --direction greater
"""

import argparse
import json
import math
from pathlib import Path

import joblib

from .config import OUTPUT_NAMES, POISON_TYPES

BASE_DIR = Path(__file__).resolve().parent.parent


def _quality_snapshot(row: dict) -> dict:
    keys = (
        "output",
        "r2_mean",
        "r2_gate",
        "calibration_gate",
        "publication_status",
        "global_reliability_eligible",
        "z_mean",
        "z_std",
        "ks_statistic",
        "ks_p_value_nominal",
        "coverage_95",
        "gate_reason",
    )
    snapshot = {}
    for key in keys:
        value = row.get(key)
        if hasattr(value, "item"):
            value = value.item()
        if isinstance(value, float) and not math.isfinite(value):
            value = None
        snapshot[key] = value
    return snapshot


def main():
    parser = argparse.ArgumentParser(description="FORM/SORM reliability analysis on the trained GP surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--output", required=True, choices=OUTPUT_NAMES)
    parser.add_argument(
        "--threshold", required=True, type=float,
        help="The actual safety/design limit for --output. No default -- supply the real value.",
    )
    parser.add_argument(
        "--direction", choices=["greater", "less"], default="greater",
        help="'greater': failure = {output > threshold} (default). 'less': failure = {output < threshold}.",
    )
    parser.add_argument(
        "--solver", choices=["cobyla", "abdo_rackwitz"], default="cobyla",
        help="Tried first; if it fails to converge, the other solver is retried automatically.",
    )
    parser.add_argument("--max-iterations", type=int, default=2000, help="Optimizer iteration budget for the design-point search.")
    parser.add_argument("--max-calls", type=int, default=5000, help="Optimizer function-call budget for the design-point search.")
    parser.add_argument(
        "--constraint-error", type=float, default=1e-4,
        help="How close the found design point must land to the limit-state surface. "
        "Raise this (e.g. 1e-3) if FORM/SORM still fail to converge after raising the budgets above.",
    )
    parser.add_argument("--models-dir", default=None)
    parser.add_argument(
        "--cv-dir",
        default=None,
        help=(
            "Folder cv_report.json. Default sama dengan --models-dir; pada "
            "struktur campaign gunakan 03_surrogate/cv."
        ),
    )
    parser.add_argument(
        "--quality-config",
        default=str(BASE_DIR / "publication" / "publication_config.json"),
        help="Konfigurasi R2 dan calibration gate.",
    )
    parser.add_argument("--output-dir", default=None)
    parser.add_argument(
        "--allow-unvalidated-surrogate",
        action="store_true",
        help=(
            "Override eksplisit bila GP belum lolos global reliability gate. "
            "Status override disimpan dalam JSON; jangan gunakan untuk hasil "
            "keselamatan/publikasi tanpa justifikasi tertulis."
        ),
    )
    parser.add_argument("--no-subset-sampling", action="store_true", help="Skip the Subset Sampling cross-check (faster).")
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{args.poison_type}")
    args.cv_dir = args.cv_dir or args.models_dir
    args.output_dir = args.output_dir or str(BASE_DIR / f"reliability_results_{args.poison_type}")

    quality_config_path = Path(args.quality_config)
    cv_report_path = Path(args.cv_dir) / "cv_report.json"
    quality_snapshot = None
    preflight_reason = None
    try:
        from publication.quality_gates import gp_quality_for_output

        quality_config = json.loads(
            quality_config_path.read_text(encoding="utf-8")
        )
        quality_snapshot = _quality_snapshot(
            gp_quality_for_output(args.cv_dir, quality_config, args.output)
        )
        if not quality_snapshot["global_reliability_eligible"]:
            preflight_reason = quality_snapshot["gate_reason"]
    except (FileNotFoundError, KeyError, ValueError) as exc:
        preflight_reason = (
            f"Quality-gate preflight tidak tersedia/valid: {exc}; "
            f"cv_report={cv_report_path}, config={quality_config_path}."
        )

    if preflight_reason and not args.allow_unvalidated_surrogate:
        parser.error(
            preflight_reason
            + " Reliability dihentikan. Perbaiki/retrain surrogate atau "
            "gunakan --allow-unvalidated-surrogate hanya untuk eksplorasi "
            "dengan justifikasi tertulis."
        )
    if preflight_reason:
        print(f"[PERINGATAN] Override reliability quality gate: {preflight_reason}")
    else:
        print(
            "[SUKSES] Global reliability quality gate lulus: "
            f"{args.output}, cv={cv_report_path}"
        )

    try:
        from .reliability_analysis import run_form_sorm
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Reliability analysis memerlukan paket openturns. Instal "
            "requirements surrogate pada environment Python yang digunakan."
        ) from exc

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    surrogate = joblib.load(Path(args.models_dir) / f"gp_{args.output}.joblib")

    result = run_form_sorm(
        surrogate,
        args.threshold,
        direction=args.direction,
        solver_name=args.solver,
        subset_sampling=not args.no_subset_sampling,
        max_iterations=args.max_iterations,
        max_calls=args.max_calls,
        constraint_error=args.constraint_error,
        seed=args.seed,
    )
    result["surrogate_quality_preflight"] = {
        "cv_report": str(cv_report_path.resolve()),
        "quality_config": str(quality_config_path.resolve()),
        "quality": quality_snapshot,
        "global_gate_passed": preflight_reason is None,
        "override_used": bool(
            preflight_reason and args.allow_unvalidated_surrogate
        ),
        "override_reason": preflight_reason,
        "scope_note": (
            "This is a global OOF accuracy/calibration gate. Final safety "
            "interpretation still requires threshold-specific validation "
            "near the limit-state surface."
        ),
    }

    path = output_dir / f"reliability_{args.output}.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")

    op = ">" if args.direction == "greater" else "<"
    print(f"\n[SUKSES] Reliability analysis ({args.output} {op} {args.threshold}) -> {path}")
    print(json.dumps(result, indent=2))

    if result["form_sorm_converged"]:
        print(
            "\nCatatan: FORM/SORM adalah aproksimasi analitik (linierisasi limit-state di sekitar "
            "design point). Bandingkan pf_form/pf_sorm_* dengan pf_subset_sampling (Monte Carlo "
            "bertarget, tidak berasumsi linier) -- kalau jauh berbeda, permukaan limit-state cukup "
            "nonlinear dan Subset Sampling lebih dipercaya daripada FORM murni.\n"
            "design_point_sigma_from_nominal menunjukkan, pada titik kegagalan paling mungkin, "
            "seberapa jauh (dalam satuan sigma) tiap parameter dari nominalnya -- parameter dengan "
            "nilai sigma besar adalah yang paling 'bertanggung jawab' atas skenario kegagalan itu."
        )
    else:
        print(
            "\n[PERINGATAN] FORM/SORM tidak konvergen -- hanya pf_subset_sampling yang tersedia "
            "di hasil ini. Coba naikkan --max-iterations/--max-calls atau --constraint-error."
        )


if __name__ == "__main__":
    main()
