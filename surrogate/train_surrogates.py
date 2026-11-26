# Last updated: 2026-09-11 21:32:02 WIB

"""Fit GP (and optionally PCE) surrogates for every available physical QoI,
validate them with k-fold CV, and save the fitted models for UQ/SA.

Usage (from the project root):
    python -m surrogate.train_surrogates
    python -m surrogate.train_surrogates --with-pce --pce-order 3
    python -m surrogate.train_surrogates --with-pce -j -1   # parallel across available QoI
"""

import argparse
import json
from functools import partial
from pathlib import Path

import joblib
import pandas as pd

from .calibration_diagnostics import compute_calibration_diagnostics
from .config import NOISE_COLUMNS, POISON_TYPES
from .data import (
    assess_dataset_quality,
    get_xy,
    get_xy_with_metadata,
    load_dataset,
    preferred_results_csv,
)
from .fit_gp import cross_validate_gp, fit_gp_surrogate
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs

BASE_DIR = Path(__file__).resolve().parent.parent

# NOISE_COLUMNS now lives in config.py (single source of truth shared with
# run_extra_sa.py) -- only k_eff has a known per-sample MC noise column
# today. If reactor/run_lhs.py is extended to also record statistically rigorous
# per-sample noise for another QoI, add it there, not here.


def _process_output(
    output, df, params, sampling_config, models_dir, cv_dir, cv_folds, gp_restarts,
    with_pce, pce_order
):
    """Fit + validate + save surrogates for one output. Returns
    (console text, cv_report entries for this output) so the parent can
    print in order and merge the shared cv_report.json."""
    models_dir = Path(models_dir)
    cv_dir = Path(cv_dir)
    noise_col = NOISE_COLUMNS.get(output)
    X, y, noise, metadata = get_xy_with_metadata(
        df, output, params, noise_col=noise_col
    )
    msgs = [f"\n[INFO] Training {output}: {len(y)} sampel valid"]
    if len(y) < 20:
        msgs.append(
            f"[PERINGATAN] QoI {output} hanya memiliki {len(y)} sampel; "
            "hasil CV/surrogate belum layak dianggap stabil."
        )
    cv_entries = {}

    cv_result, y_pred_oof_gp, gp_oof = cross_validate_gp(
        X, y, output, params, noise=noise, k=cv_folds,
        n_restarts_optimizer=gp_restarts, input_config=sampling_config,
        return_oof_details=True,
    )
    calibration, calibration_points = compute_calibration_diagnostics(
        y,
        y_pred_oof_gp,
        gp_oof["total_predictive_std"],
        fold_id=gp_oof["fold_id"],
        uncertainty_definition=cv_result["predictive_std_definition"],
    )
    cv_result["calibration"] = calibration
    cv_entries[f"gp_{output}"] = cv_result
    msgs.append(f"\n[CV] GP - {output}: {json.dumps(cv_result, indent=2)}")

    cv_pred_df = metadata.copy()
    cv_pred_df["y_true"] = y
    cv_pred_df["gp_pred"] = y_pred_oof_gp
    cv_pred_df["gp_predictive_std"] = gp_oof["gp_predictive_std"]
    cv_pred_df["observation_std"] = gp_oof["observation_std"]
    cv_pred_df["total_predictive_std"] = gp_oof["total_predictive_std"]
    cv_pred_df["standardized_residual"] = calibration_points[
        "standardized_residual"
    ]
    cv_pred_df["pit"] = calibration_points["pit"]
    cv_pred_df["nlpd"] = calibration_points["nlpd"]
    cv_pred_df["crps"] = calibration_points["crps"]
    cv_pred_df["cv_fold"] = gp_oof["fold_id"]

    surrogate = fit_gp_surrogate(
        X, y, output, params, noise=noise, input_config=sampling_config,
        n_restarts_optimizer=gp_restarts,
    )
    model_path = models_dir / f"gp_{output}.joblib"
    joblib.dump(surrogate, model_path)
    msgs.append(f"[SUKSES] Model GP {output} disimpan -> {model_path}")

    if with_pce:
        if len(y) < 4:
            raise ValueError(
                f"QoI {output} hanya memiliki {len(y)} sampel; minimal empat "
                "diperlukan untuk CV PCE. Jalankan tanpa --with-pce dahulu."
            )
        try:
            from .fit_pce import cross_validate_pce, fit_pce_surrogate
        except ImportError as exc:
            raise RuntimeError(
                "--with-pce memerlukan chaospy/numpoly yang kompatibel dengan "
                "arsitektur Python/CPU saat ini."
            ) from exc

        pce_cv, y_pred_oof_pce = cross_validate_pce(
            X, y, params, order=pce_order, k=cv_folds,
            sampling_config=sampling_config,
        )
        cv_entries[f"pce_{output}"] = pce_cv
        msgs.append(f"[CV] PCE - {output}: {json.dumps(pce_cv, indent=2)}")
        cv_pred_df["pce_pred"] = y_pred_oof_pce

        pce_surrogate, pce_joint = fit_pce_surrogate(
            X, y, params, order=pce_order, sampling_config=sampling_config
        )
        pce_path = models_dir / f"pce_{output}.joblib"
        joblib.dump(
            {
                "surrogate": pce_surrogate,
                "joint": pce_joint,
                "order": pce_order,
                "params": params,
                "input_config": sampling_config,
            },
            pce_path,
        )
        msgs.append(f"[SUKSES] Model PCE {output} disimpan -> {pce_path}")

    cv_pred_path = cv_dir / f"cv_predictions_{output}.csv"
    cv_pred_df.to_csv(cv_pred_path, index=False, float_format="%.8g")
    msgs.append(f"[SUKSES] Prediksi out-of-fold CV disimpan -> {cv_pred_path}")
    calibration_path = cv_dir / f"calibration_{output}.json"
    calibration_path.write_text(
        json.dumps(calibration, indent=2) + "\n", encoding="utf-8"
    )
    msgs.append(
        f"[SUKSES] Diagnostik kalibrasi GP disimpan -> {calibration_path}"
    )

    return "\n".join(msgs), cv_entries


def main():
    parser = argparse.ArgumentParser(description="Train GP/PCE surrogates for available reactor-physics QoI.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument(
        "--results-csv", default=None,
        help="Default: lhs_runs_<poison-type>/lhs_sensitivity_results*.csv",
    )
    parser.add_argument(
        "--models-dir", default=None,
        help="Default: surrogate_models_<poison-type>",
    )
    parser.add_argument(
        "--cv-dir",
        default=None,
        help="Folder report/prediksi CV; default sama dengan --models-dir.",
    )
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument(
        "--gp-restarts", type=int, default=2,
        help="GP optimizer restarts per fit. Use 2 for initial N=2000 audit; raise for final fit.",
    )
    parser.add_argument(
        "--allow-low-statistics",
        action="store_true",
        help=(
            "Izinkan training pada dataset yang gagal pemeriksaan statistik. "
            "Gunakan hanya untuk smoke test pipeline, bukan hasil fisika."
        ),
    )
    parser.add_argument("--with-pce", action="store_true", help="Also fit and CV a PCE surrogate for comparison.")
    parser.add_argument(
        "--pce-order", type=int, default=2,
        help="Total-degree PCE order. Basis size is C(d+order, order): "
        "d=9 (none), order=2 -> 55 terms; d=10 (poison), order=2 -> 66 terms. "
        "Only raise the order if CV rmse_mean/r2_mean for the PCE "
        "surrogate stays acceptable at that order (see fit_pce.py docstring), "
        "otherwise increase N_train first.",
    )
    add_jobs_arg(parser)
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["models_dir","cv_dir"])
    if args.cv_folds < 2:
        parser.error("--cv-folds minimal 2")
    if args.gp_restarts < 0:
        parser.error("--gp-restarts tidak boleh negatif")

    runs_dir = BASE_DIR / f"lhs_runs_{args.poison_type}"
    results_csv = Path(
        args.results_csv or preferred_results_csv(runs_dir)
    )
    models_dir = Path(
        args.models_dir or BASE_DIR / f"surrogate_models_{args.poison_type}"
    )
    models_dir.mkdir(parents=True, exist_ok=True)
    cv_dir = Path(args.cv_dir) if args.cv_dir else models_dir
    cv_dir.mkdir(parents=True, exist_ok=True)

    df, params = load_dataset(results_csv, outputs=args.outputs)
    sampling_config = df.attrs["sampling_config"]
    if sampling_config["poison_type"] != args.poison_type:
        parser.error(
            f"--poison-type={args.poison_type} tidak cocok dengan dataset "
            f"({sampling_config['poison_type']})"
        )
    outputs = df.attrs["output_names"]
    print(f"[INFO] {len(df)} sampel valid dimuat dari {results_csv}")
    print(f"[INFO] Parameter yang dipakai untuk training: {params}")
    print(f"[INFO] QoI yang akan dilatih: {outputs}")

    if "direct_hot_channel_fq" in outputs and "hot_channel_rel_err_percent" in df.columns:
        hot_err = pd.to_numeric(df["hot_channel_rel_err_percent"], errors="coerce").dropna()
        if len(hot_err):
            print(
                "[INFO] Relative error hot channel: "
                f"median={hot_err.median():.2f}%, max={hot_err.max():.2f}%"
            )
            if hot_err.max() > 10.0:
                print(
                    "[PERINGATAN] Ada hot-channel tally dengan relative error >10%. "
                    "Pertimbangkan menambah histories atau mengurangi bin aksial "
                    "sebelum mempercayai surrogate direct_hot_channel_fq."
                )

    if {"neutron_production_to_loss", "k_eff"}.issubset(df.columns):
        balance = pd.to_numeric(df["neutron_production_to_loss"], errors="coerce")
        keff = pd.to_numeric(df["k_eff"], errors="coerce")
        relative_difference = ((balance - keff).abs() / keff.abs()).dropna()
        if len(relative_difference):
            print(
                "[INFO] Selisih neutron production/loss terhadap k_eff: "
                f"median={relative_difference.median():.2%}, "
                f"max={relative_difference.max():.2%}"
            )

    quality_issues = assess_dataset_quality(df, outputs)
    if quality_issues:
        print("[PERINGATAN] Dataset gagal pemeriksaan kesiapan surrogate:")
        for issue in quality_issues:
            print(f"  - {issue}")
        if not args.allow_low_statistics:
            parser.error(
                "Statistik OpenMC belum cukup untuk training ilmiah. "
                "Naikkan histories atau gunakan --allow-low-statistics hanya "
                "untuk menguji alur kode."
            )
    if len(df) < 20:
        print(
            "[PERINGATAN] Jumlah sampel masih sangat sedikit untuk melatih/"
            "memvalidasi surrogate secara andal. Tunggu reactor/run_lhs.py selesai "
            "lebih banyak iterasi sebelum mempercayai hasil di bawah ini."
        )

    worker = partial(
        _process_output,
        df=df,
        params=params,
        sampling_config=sampling_config,
        models_dir=str(models_dir),
        cv_dir=str(cv_dir),
        cv_folds=args.cv_folds,
        gp_restarts=args.gp_restarts,
        with_pce=args.with_pce,
        pce_order=args.pce_order,
    )
    results = map_over_outputs(worker, outputs, args.jobs)

    cv_report = {}
    for text, cv_entries in results:
        print(text)
        cv_report.update(cv_entries)

    report_path = cv_dir / "cv_report.json"
    report_path.write_text(json.dumps(cv_report, indent=2), encoding="utf-8")
    print(f"\n[SUKSES] Ringkasan CV disimpan -> {report_path}")

    sample_counts = {
        output: int(
            len(get_xy(df, output, params, noise_col=NOISE_COLUMNS.get(output))[1])
        )
        for output in outputs
    }
    manifest = {
        "schema_version": 2,
        "results_csv": str(results_csv.resolve()),
        "models_dir": str(models_dir.resolve()),
        "cv_dir": str(cv_dir.resolve()),
        "parameters": params,
        "sampling_config": sampling_config,
        "poison_type": sampling_config["poison_type"],
        "outputs": outputs,
        "sample_count_by_output": sample_counts,
        "cv_folds_requested": args.cv_folds,
        "gp_restarts": args.gp_restarts,
        "sampling_batch_counts": df.attrs.get("sampling_batch_counts", {}),
        "with_pce": args.with_pce,
        "pce_order": args.pce_order if args.with_pce else None,
        "low_statistics_override": bool(quality_issues and args.allow_low_statistics),
        "quality_issues": quality_issues,
        "calibration_diagnostics": {
            "enabled": True,
            "cv_report": str(report_path.resolve()),
            "pointwise_pattern": str(
                (cv_dir / "cv_predictions_<QoI>.csv").resolve()
            ),
            "summary_pattern": str(
                (cv_dir / "calibration_<QoI>.json").resolve()
            ),
        },
    }
    manifest_path = models_dir / "training_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[SUKSES] Manifest training disimpan -> {manifest_path}")
    print(
        "\nCatatan: bandingkan `rmse_mean` (dan `rmse_over_mc_noise` untuk k_eff) "
        "di atas sebelum lanjut ke Morris/Sobol. Jika rmse_over_mc_noise > 1, "
        "surrogate belum cukup akurat dibanding noise Monte Carlo OpenMC sendiri."
    )


if __name__ == "__main__":
    main()
