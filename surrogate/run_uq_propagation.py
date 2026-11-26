# Last updated: 2026-09-11 21:32:02 WIB

"""Propagate parameter uncertainty through the trained GP surrogate and
summarize the resulting output distribution -- the actual "UQ" step that
having a cheap surrogate enables (thousands of evaluations instead of the
~200 OpenMC runs used for training).

Usage (from the project root, after train_surrogates.py):
    python -m surrogate.run_uq_propagation
    python -m surrogate.run_uq_propagation --n-samples 50000 --include-surrogate-uncertainty
"""

from __future__ import annotations

import argparse
import json
import math
from functools import partial
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .config import POISON_TYPES
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs
from .uq_propagation import propagate
from .uq_manifest import (
    guard_uq_output_dir,
    uq_mode,
    write_uq_manifest,
)

BASE_DIR = Path(__file__).resolve().parent.parent


def _quality_snapshot(row: dict) -> dict:
    """Ambil hanya field quality gate yang aman ditulis sebagai JSON."""
    keys = (
        "output",
        "r2_mean",
        "r2_gate",
        "calibration_gate",
        "publication_status",
        "probabilistic_uq_eligible",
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


def probabilistic_uq_quality_preflight(
    outputs: list[str],
    cv_dir: str | Path,
    quality_config_path: str | Path,
) -> dict:
    """Evaluasi kelayakan predictive distribution GP untuk UQ Mode B."""
    from publication.quality_gates import gp_quality_for_output

    cv_dir = Path(cv_dir)
    quality_config_path = Path(quality_config_path)
    quality_config = json.loads(
        quality_config_path.read_text(encoding="utf-8")
    )
    quality = {}
    failures = []
    for output in outputs:
        try:
            snapshot = _quality_snapshot(
                gp_quality_for_output(cv_dir, quality_config, output)
            )
            quality[output] = snapshot
            if not snapshot["probabilistic_uq_eligible"]:
                failures.append(
                    f"{output}: {snapshot.get('gate_reason')}"
                )
        except (FileNotFoundError, KeyError, ValueError) as exc:
            quality[output] = None
            failures.append(f"{output}: quality gate tidak tersedia/valid: {exc}")
    return {
        "cv_report": str((cv_dir / "cv_report.json").resolve()),
        "quality_config": str(quality_config_path.resolve()),
        "outputs": quality,
        "probabilistic_uq_gate_passed": not failures,
        "failures": failures,
        "scope_note": (
            "Gate ini menilai akurasi predictive mean dan kalibrasi marginal "
            "OOF. Gate bukan bukti kalibrasi ekor atau extrapolation."
        ),
    }


def summarize(y):
    return {
        "n": int(len(y)),
        "mean": float(np.mean(y)),
        "std": float(np.std(y, ddof=1)),
        "cov_percent": float(100.0 * np.std(y, ddof=1) / abs(np.mean(y))) if np.mean(y) != 0 else float("nan"),
        "min": float(np.min(y)),
        "q025": float(np.quantile(y, 0.025)),
        "q05": float(np.quantile(y, 0.05)),
        "median": float(np.quantile(y, 0.5)),
        "q95": float(np.quantile(y, 0.95)),
        "q975": float(np.quantile(y, 0.975)),
        "max": float(np.max(y)),
    }


def _process_output(output, models_dir, output_dir, n_samples, include_surrogate_uncertainty, seed):
    """Returns (console text, summary dict) so the parent can print in order
    and merge the per-output summaries into uq_summary.json."""
    surrogate = joblib.load(Path(models_dir) / f"gp_{output}.joblib")
    X, y = propagate(
        surrogate,
        n=n_samples,
        seed=seed,
        include_surrogate_uncertainty=include_surrogate_uncertainty,
    )

    df = pd.DataFrame(X, columns=surrogate.param_names)
    df[output] = y
    samples_path = Path(output_dir) / f"uq_propagation_{output}.csv"
    df.to_csv(samples_path, index=False, float_format="%.8g")

    summary = summarize(y)
    text = f"\n[SUKSES] Propagasi UQ ({output}, n={n_samples}) -> {samples_path}\n" + json.dumps(summary, indent=2)
    return text, summary


def main():
    parser = argparse.ArgumentParser(description="Propagate uncertainty through the trained GP surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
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
        default=str(BASE_DIR / "config" / "publication.example.json"),
        help="Konfigurasi R2 dan calibration gate untuk UQ Mode B.",
    )
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-samples", type=int, default=20000)
    parser.add_argument(
        "--include-surrogate-uncertainty",
        action="store_true",
        help="Draw each output from N(GP mean, GP std) instead of just the GP mean -- "
        "propagates surrogate epistemic uncertainty too, not just parameter uncertainty.",
    )
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--allow-mode-overwrite",
        action="store_true",
        help="Izinkan mengganti direktori UQ yang mode lamanya berbeda/tidak terverifikasi.",
    )
    parser.add_argument(
        "--allow-uncalibrated-gp-uncertainty",
        action="store_true",
        help=(
            "Override eksplisit bila UQ Mode B belum lolos accuracy dan "
            "calibration gate. Hanya untuk eksplorasi; status override "
            "disimpan dalam uq_manifest.json."
        ),
    )
    add_jobs_arg(parser)
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])

    args.models_dir = args.models_dir or str(
        BASE_DIR / f"surrogate_models_{args.poison_type}"
    )
    args.cv_dir = args.cv_dir or args.models_dir
    mode = uq_mode(args.include_surrogate_uncertainty)
    args.output_dir = args.output_dir or str(
        BASE_DIR / f"uq_results_{args.poison_type}_{mode}"
    )

    outputs = resolve_model_outputs(args.models_dir, args.outputs, prefix="gp")

    quality_preflight = None
    if args.include_surrogate_uncertainty:
        try:
            quality_preflight = probabilistic_uq_quality_preflight(
                outputs, args.cv_dir, args.quality_config
            )
        except (FileNotFoundError, json.JSONDecodeError, KeyError, ValueError) as exc:
            quality_preflight = {
                "cv_report": str(
                    (Path(args.cv_dir) / "cv_report.json").resolve()
                ),
                "quality_config": str(Path(args.quality_config).resolve()),
                "outputs": {},
                "probabilistic_uq_gate_passed": False,
                "failures": [f"Quality-gate preflight gagal: {exc}"],
            }
        failed = not quality_preflight["probabilistic_uq_gate_passed"]
        quality_preflight["override_used"] = bool(
            failed and args.allow_uncalibrated_gp_uncertainty
        )
        if failed and not args.allow_uncalibrated_gp_uncertainty:
            parser.error(
                "UQ dengan GP predictive uncertainty dihentikan karena "
                "quality gate gagal:\n- "
                + "\n- ".join(quality_preflight["failures"])
                + "\nPerbaiki/retrain surrogate, atau gunakan "
                "--allow-uncalibrated-gp-uncertainty hanya untuk analisis "
                "eksploratif yang diberi label jelas."
            )
        if failed:
            print(
                "[PERINGATAN] Override quality gate UQ Mode B:\n- "
                + "\n- ".join(quality_preflight["failures"])
            )
        else:
            print(
                "[SUKSES] Accuracy dan calibration gate UQ Mode B lulus "
                f"untuk {len(outputs)} QoI."
            )

    output_dir = guard_uq_output_dir(
        args.output_dir,
        args.include_surrogate_uncertainty,
        allow_mode_overwrite=args.allow_mode_overwrite,
    )
    manifest_path = write_uq_manifest(
        output_dir,
        poison_type=args.poison_type,
        models_dir=args.models_dir,
        outputs=outputs,
        n_samples=args.n_samples,
        seed=args.seed,
        include_surrogate_uncertainty=args.include_surrogate_uncertainty,
        status="running",
        quality_preflight=quality_preflight,
    )

    worker = partial(
        _process_output,
        models_dir=args.models_dir,
        output_dir=str(output_dir),
        n_samples=args.n_samples,
        include_surrogate_uncertainty=args.include_surrogate_uncertainty,
        seed=args.seed,
    )
    results = map_over_outputs(worker, outputs, args.jobs)

    summaries = {}
    for output, (text, summary) in zip(outputs, results):
        print(text)
        summaries[output] = summary

    summary_path = output_dir / "uq_summary.json"
    summary_path.write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    write_uq_manifest(
        output_dir,
        poison_type=args.poison_type,
        models_dir=args.models_dir,
        outputs=outputs,
        n_samples=args.n_samples,
        seed=args.seed,
        include_surrogate_uncertainty=args.include_surrogate_uncertainty,
        status="complete",
        quality_preflight=quality_preflight,
    )
    print(f"\n[SUKSES] Ringkasan UQ disimpan -> {summary_path}")
    print(f"[SUKSES] Mode/metadata UQ      -> {manifest_path}")


if __name__ == "__main__":
    main()
