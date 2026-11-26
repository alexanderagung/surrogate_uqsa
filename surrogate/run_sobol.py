# Last updated: 2026-09-11 21:32:02 WIB

"""Sobol variance-based sensitivity analysis evaluated on the trained GP
surrogate via Saltelli sampling (cheap on a surrogate; would be infeasible
directly on OpenMC, which is exactly why the surrogate exists).

Usage (from the project root):
    python -m surrogate.run_sobol
    python -m surrogate.run_sobol --n-base 2048   # check index convergence
"""

import argparse
from functools import partial
from pathlib import Path

import joblib
import pandas as pd
from SALib.analyze import sobol as sobol_analyze
from SALib.sample import sobol as sobol_sample

from .config import POISON_TYPES, model_sampling_config, salib_problem
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs

BASE_DIR = Path(__file__).resolve().parent.parent


def run_sobol_for_output(output, models_dir, n_base, calc_second_order, seed):
    surrogate = joblib.load(Path(models_dir) / f"gp_{output}.joblib")
    # Use the parameters the surrogate was actually trained on, not the
    # full config.PARAM_NAMES list -- they can differ if the CSV came from
    # an older/different reactor/run_lhs.py that varied fewer parameters.
    problem = salib_problem(
        surrogate.param_names, model_sampling_config(surrogate)
    )

    X = sobol_sample.sample(problem, N=n_base, calc_second_order=calc_second_order, seed=seed)
    y = surrogate.predict(X)

    result = sobol_analyze.analyze(
        problem, y, calc_second_order=calc_second_order, print_to_console=False, seed=seed
    )

    df = pd.DataFrame(
        {
            "parameter": problem["names"],
            "S1": result["S1"],
            "S1_conf": result["S1_conf"],
            "ST": result["ST"],
            "ST_conf": result["ST_conf"],
        }
    ).sort_values("ST", ascending=False, ignore_index=True)

    df2 = None
    if calc_second_order:
        names = problem["names"]
        records = [
            {
                "parameter_i": names[i],
                "parameter_j": names[j],
                "S2": result["S2"][i, j],
                "S2_conf": result["S2_conf"][i, j],
            }
            for i in range(len(names))
            for j in range(i + 1, len(names))
        ]
        df2 = pd.DataFrame(records).sort_values("S2", key=abs, ascending=False, ignore_index=True)

    return df, df2, result


def _process_output(output, models_dir, output_dir, n_base, calc_second_order, seed):
    """Compute + write files for one output; return the console text (loky
    workers can't print to the parent console)."""
    df, df2, _ = run_sobol_for_output(output, models_dir, n_base, calc_second_order, seed)
    output_dir = Path(output_dir)
    msgs = []

    out_path = output_dir / f"sobol_{output}.csv"
    df.to_csv(out_path, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] Sobol S1/ST ({output}) -> {out_path}")
    msgs.append(df.to_string(index=False))

    if df2 is not None:
        out_path2 = output_dir / f"sobol_second_order_{output}.csv"
        df2.to_csv(out_path2, index=False, float_format="%.6g")
        msgs.append(f"\n[SUKSES] Sobol S2 (interaksi pasangan parameter, {output}) -> {out_path2}")
        msgs.append(df2.to_string(index=False))
        msgs.append(
            "Catatan interpretasi S2: S1 + sum(S2 melibatkan parameter itu) + ... != ST secara "
            "umum kalau ada interaksi orde-3+; S2 besar berarti dua parameter itu berinteraksi "
            "(efeknya tidak bisa dijumlah terpisah dari S1 masing-masing)."
        )
    msgs.append(
        "Catatan: naikkan --n-base (mis. dua kali lipat) dan bandingkan S1/ST/S2 "
        "-- kalau hasilnya berubah signifikan, sample belum konvergen."
    )
    return "\n".join(msgs)


def main():
    parser = argparse.ArgumentParser(description="Sobol sensitivity analysis on trained surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--models-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument(
        "--n-base", type=int, default=1024,
        help="SALib Saltelli base sample size N (total evals = N*(2d+2) with second order).",
    )
    parser.add_argument("--no-second-order", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    add_jobs_arg(parser)
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{args.poison_type}")
    args.output_dir = args.output_dir or str(BASE_DIR / f"sa_results_{args.poison_type}")

    outputs = resolve_model_outputs(args.models_dir, args.outputs, prefix="gp")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    calc_second_order = not args.no_second_order

    worker = partial(
        _process_output,
        models_dir=args.models_dir,
        output_dir=str(output_dir),
        n_base=args.n_base,
        calc_second_order=calc_second_order,
        seed=args.seed,
    )
    for text in map_over_outputs(worker, outputs, args.jobs):
        print(text)


if __name__ == "__main__":
    main()
