# Last updated: 2026-09-11 20:31:46 WIB

"""Run HSIC global sensitivity analysis (see hsic_analysis.py for what it
measures and why it complements Sobol/Morris/PAWN/Delta/RSA).

Same two sample sources as run_extra_sa.py (--source raw/surrogate).

Usage (from the project root):
    python -m surrogate.run_hsic
    python -m surrogate.run_hsic --source raw
"""

import argparse
from functools import partial
from pathlib import Path

import pandas as pd

from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs
from .run_extra_sa import load_xy_raw, load_xy_surrogate
from .data import assess_dataset_quality, load_dataset, preferred_results_csv
from .config import POISON_TYPES

BASE_DIR = Path(__file__).resolve().parent.parent


def _process_output(
    output, source, results_csv, models_dir, uq_dir, output_dir, n_samples,
    max_n, estimator, seed, allow_epistemic_uq
):
    try:
        from .hsic_analysis import run_hsic
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "HSIC memerlukan paket openturns. Instal requirements surrogate "
            "pada environment Python yang sedang digunakan."
        ) from exc

    if source == "raw":
        X, y, params, _, info = load_xy_raw(results_csv, output)
    else:
        X, y, params, _, info = load_xy_surrogate(
            output, models_dir, uq_dir, n_samples, seed, allow_epistemic_uq
        )

    msgs = []
    if info:
        msgs.append(info)

    if len(y) > max_n:
        rng_idx = pd.Series(range(len(y))).sample(max_n, random_state=seed).to_numpy()
        X, y = X[rng_idx], y[rng_idx]
        msgs.append(f"[INFO] Subsample ke {max_n} titik (HSIC O(n^2)) untuk {output}.")

    res = run_hsic(X, y, params, estimator=estimator)
    df = pd.DataFrame(res).sort_values("R2_HSIC", ascending=False, ignore_index=True)

    path = Path(output_dir) / f"hsic_{source}_{output}.csv"
    df.to_csv(path, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] HSIC ({output}, {source}) -> {path}")
    msgs.append(df.to_string(index=False))
    return "\n".join(msgs)


def main():
    parser = argparse.ArgumentParser(description="HSIC sensitivity analysis.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--source", choices=["raw", "surrogate"], default="surrogate")
    parser.add_argument("--results-csv", default=None, help="Used when --source raw.")
    parser.add_argument("--models-dir", default=None, help="Used when --source surrogate.")
    parser.add_argument("--uq-dir", default=None, help="Used when --source surrogate.")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-samples", type=int, default=20000, help="Used when --source surrogate and no uq_propagation_*.csv exists yet.")
    parser.add_argument(
        "--max-n", type=int, default=2000,
        help="HSIC's kernel computations scale O(n^2) -- subsample down to this many points if the source has more.",
    )
    parser.add_argument("--estimator", choices=["U", "V"], default="U")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--allow-epistemic-uq",
        action="store_true",
        help="Izinkan HSIC memakai sampel UQ stochastic yang mencakup GP uncertainty.",
    )
    parser.add_argument(
        "--allow-low-statistics",
        action="store_true",
        help="Izinkan HSIC raw hanya untuk smoke test meski tally tidak konvergen.",
    )
    add_jobs_arg(parser)
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])
    runs_dir = BASE_DIR / f"lhs_runs_{args.poison_type}"
    args.results_csv = args.results_csv or str(preferred_results_csv(runs_dir))
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{args.poison_type}")
    args.uq_dir = args.uq_dir or str(
        BASE_DIR / f"uq_results_{args.poison_type}_mean_only"
    )
    args.output_dir = args.output_dir or str(BASE_DIR / f"sa_results_{args.poison_type}")

    if args.source == "raw":
        selection_df, _ = load_dataset(args.results_csv, outputs=args.outputs)
        outputs = selection_df.attrs["output_names"]
        issues = assess_dataset_quality(selection_df, outputs)
        if issues and not args.allow_low_statistics:
            parser.error(
                "Dataset raw gagal pemeriksaan statistik: " + "; ".join(issues)
            )
    else:
        outputs = resolve_model_outputs(args.models_dir, args.outputs, prefix="gp")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    worker = partial(
        _process_output,
        source=args.source,
        results_csv=args.results_csv,
        models_dir=args.models_dir,
        uq_dir=args.uq_dir,
        output_dir=str(output_dir),
        n_samples=args.n_samples,
        max_n=args.max_n,
        estimator=args.estimator,
        seed=args.seed,
        allow_epistemic_uq=args.allow_epistemic_uq,
    )
    for text in map_over_outputs(worker, outputs, args.jobs):
        print(text)

    print(
        "\nCatatan: R2_HSIC dinormalisasi ke [0,1], mirip Sobol S1 tapi mendeteksi dependensi "
        "APAPUN (bukan cuma varians). p_value_asymptotic < 0.05 berarti dependensinya signifikan "
        "secara statistik, bukan kebetulan sampling."
    )


if __name__ == "__main__":
    main()
