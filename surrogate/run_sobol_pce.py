# Last updated: 2026-09-11 20:31:46 WIB

"""Sobol indices (first, total, and second order) from the PCE surrogate,
as a cross-check against run_sobol.py (which uses the GP surrogate).

Tries chaospy's analytic Sens_m/Sens_t/Sens_m2 first (exact, no extra
sampling needed). Falls back to the same Saltelli-sampling-on-surrogate
approach as run_sobol.py if that fails -- during development this happened
on an environment with a numpy/numpoly version mismatch (see fit_pce.py).
If the fallback triggers on your machine, fix the numpy/numpoly/chaospy
versions so the exact analytic route works instead.

Usage (from the project root, after `train_surrogates.py --with-pce`):
    python -m surrogate.run_sobol_pce
    python -m surrogate.run_sobol_pce -j -1   # parallelize across outputs (all cores)
"""

import argparse
from functools import partial
from pathlib import Path

import joblib
import pandas as pd
from SALib.analyze import sobol as sobol_analyze
from SALib.sample import sobol as sobol_sample

from .config import POISON_TYPES, salib_problem
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs

BASE_DIR = Path(__file__).resolve().parent.parent


def _sobol_via_salib_fallback(
    surrogate, params, sampling_config, n_base, seed
):
    from .fit_pce import predict_pce

    problem = salib_problem(params, sampling_config)
    X = sobol_sample.sample(problem, N=n_base, calc_second_order=True, seed=seed)
    y = predict_pce(surrogate, X)
    result = sobol_analyze.analyze(problem, y, calc_second_order=True, print_to_console=False, seed=seed)

    names = problem["names"]
    first_order = {
        name: {"S1": float(result["S1"][i]), "ST": float(result["ST"][i])}
        for i, name in enumerate(names)
    }
    second_order = {
        (names[i], names[j]): float(result["S2"][i, j])
        for i in range(len(names))
        for j in range(i + 1, len(names))
    }
    return first_order, second_order


def run_pce_sobol_for_output(output, models_dir, n_base_fallback, seed):
    try:
        from .fit_pce import sobol_indices_from_pce
    except ImportError as exc:
        raise RuntimeError(
            "Chaospy/numpoly tidak dapat dimuat. Periksa bahwa paket binary "
            "sesuai arsitektur Python/CPU sebelum menjalankan Sobol-PCE."
        ) from exc

    bundle = joblib.load(Path(models_dir) / f"pce_{output}.joblib")
    surrogate, joint, params = bundle["surrogate"], bundle["joint"], bundle["params"]
    sampling_config = bundle.get("input_config")

    try:
        first_order, second_order = sobol_indices_from_pce(surrogate, joint, params)
        method = "analytic (chaospy Sens_m/Sens_t/Sens_m2)"
    except RuntimeError as exc:
        print(f"[PERINGATAN] Rute analitik gagal ({exc}); pakai fallback Saltelli+SALib.")
        first_order, second_order = _sobol_via_salib_fallback(
            surrogate, params, sampling_config, n_base_fallback, seed
        )
        method = "Saltelli sampling + SALib (fallback)"

    df1 = pd.DataFrame(
        [{"parameter": name, "S1": v["S1"], "ST": v["ST"]} for name, v in first_order.items()]
    ).sort_values("ST", ascending=False, ignore_index=True)

    df2 = pd.DataFrame(
        [{"parameter_i": i, "parameter_j": j, "S2": v} for (i, j), v in second_order.items()]
    ).sort_values("S2", key=abs, ascending=False, ignore_index=True)

    return df1, df2, method


def _process_output(output, models_dir, output_dir, n_base_fallback, seed):
    df1, df2, method = run_pce_sobol_for_output(output, models_dir, n_base_fallback, seed)
    output_dir = Path(output_dir)
    msgs = []

    out_path1 = output_dir / f"sobol_pce_{output}.csv"
    df1.to_csv(out_path1, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] Sobol-PCE S1/ST ({output}, metode: {method}) -> {out_path1}")
    msgs.append(df1.to_string(index=False))

    out_path2 = output_dir / f"sobol_pce_second_order_{output}.csv"
    df2.to_csv(out_path2, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] Sobol-PCE S2 ({output}, metode: {method}) -> {out_path2}")
    msgs.append(df2.to_string(index=False))

    msgs.append(
        "Bandingkan tabel ini dengan sobol_{0}.csv / sobol_second_order_{0}.csv "
        "(dari GP, run_sobol.py) -- ranking S1/ST/S2 yang konsisten antar dua "
        "surrogate memperkuat kredibilitas hasil sensitivitas.".format(output)
    )
    return "\n".join(msgs)


def main():
    parser = argparse.ArgumentParser(description="Sobol sensitivity analysis on trained PCE surrogate.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--models-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-base-fallback", type=int, default=1024)
    parser.add_argument("--seed", type=int, default=0)
    add_jobs_arg(parser)
    add_outputs_arg(parser)
    args = parser.parse_args()
    # Update 2026-09-11 WIB: cegah penulisan melalui symlink artefak reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["output_dir"])
    args.models_dir = args.models_dir or str(BASE_DIR / f"surrogate_models_{args.poison_type}")
    args.output_dir = args.output_dir or str(BASE_DIR / f"sa_results_{args.poison_type}")

    outputs = resolve_model_outputs(args.models_dir, args.outputs, prefix="pce")

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    worker = partial(
        _process_output,
        models_dir=args.models_dir,
        output_dir=str(output_dir),
        n_base_fallback=args.n_base_fallback,
        seed=args.seed,
    )
    for text in map_over_outputs(worker, outputs, args.jobs):
        print(text)


if __name__ == "__main__":
    main()
