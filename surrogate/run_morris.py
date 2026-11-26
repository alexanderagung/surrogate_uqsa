# Last updated: 2026-09-11 21:32:02 WIB

"""Morris elementary-effects screening evaluated on the trained GP
surrogate (cheap: thousands of surrogate evaluations, not OpenMC runs).

Usage (from the project root):
    python -m surrogate.run_morris
"""

import argparse
from functools import partial
from pathlib import Path

import joblib
import pandas as pd
from SALib.analyze import morris as morris_analyze
from SALib.sample import morris as morris_sample

from .config import POISON_TYPES, model_sampling_config, salib_problem
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs

BASE_DIR = Path(__file__).resolve().parent.parent


def run_morris_for_output(output, models_dir, n_trajectories, num_levels, seed):
    surrogate = joblib.load(Path(models_dir) / f"gp_{output}.joblib")
    # Use the parameters the surrogate was actually trained on, not the
    # full config.PARAM_NAMES list -- they can differ if the CSV came from
    # an older/different reactor/run_lhs.py that varied fewer parameters.
    problem = salib_problem(
        surrogate.param_names, model_sampling_config(surrogate)
    )

    X = morris_sample.sample(problem, N=n_trajectories, num_levels=num_levels, seed=seed)
    y = surrogate.predict(X)

    result = morris_analyze.analyze(
        problem, X, y, num_levels=num_levels, seed=seed, print_to_console=False
    )

    df = pd.DataFrame(
        {
            "parameter": problem["names"],
            "mu": result["mu"],
            "mu_star": result["mu_star"],
            "mu_star_conf": result["mu_star_conf"],
            "sigma": result["sigma"],
        }
    ).sort_values("mu_star", ascending=False, ignore_index=True)
    return df


def _process_output(output, models_dir, output_dir, trajectories, num_levels, seed):
    df = run_morris_for_output(output, models_dir, trajectories, num_levels, seed)
    out_path = Path(output_dir) / f"morris_{output}.csv"
    df.to_csv(out_path, index=False, float_format="%.6g")
    return f"\n[SUKSES] Morris ({output}) -> {out_path}\n" + df.to_string(index=False)


def main():
    parser = argparse.ArgumentParser(description="Morris screening on trained surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--models-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--trajectories", type=int, default=100, help="SALib Morris N (number of trajectories).")
    parser.add_argument("--num-levels", type=int, default=4)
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

    worker = partial(
        _process_output,
        models_dir=args.models_dir,
        output_dir=str(output_dir),
        trajectories=args.trajectories,
        num_levels=args.num_levels,
        seed=args.seed,
    )
    for text in map_over_outputs(worker, outputs, args.jobs):
        print(text)


if __name__ == "__main__":
    main()
