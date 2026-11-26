# Last updated: 2026-09-11 20:31:46 WIB

"""Run RBD-FAST, Delta, PAWN, and RSA sensitivity analysis -- SALib methods
beyond Morris/Sobol that work on an arbitrary (X, Y) sample instead of a
dedicated sampling design. See reuse_sample_sa.py for what each one
measures and why it's a useful complement to Morris/Sobol here.

Two sample sources (--source):
- surrogate (default): reuses
  uq_results_<poison-type>_mean_only/uq_propagation_{output}.csv if it exists
  (from run_uq_propagation.py), else generates a fresh large sample
  through the trained GP surrogate. Smooth, well-resolved results.
- raw: uses the actual OpenMC training data directly (lhs_runs_<poison-type>/*.csv).
  No surrogate involved, but N is small (~200), so treat results here as a
  rough independent cross-check rather than a precise ranking, especially
  for RSA/PAWN which need many samples per bin/conditioning interval.

Usage (from the project root):
    python -m surrogate.run_extra_sa
    python -m surrogate.run_extra_sa --source raw
    python -m surrogate.run_extra_sa --source surrogate --n-samples 20000
"""

import argparse
from functools import partial
from pathlib import Path

import joblib
import pandas as pd

from .config import NOISE_COLUMNS, POISON_TYPES, model_sampling_config, salib_problem
from .data import assess_dataset_quality, get_xy, load_dataset, preferred_results_csv
from .parallel import add_jobs_arg, add_outputs_arg, map_over_outputs, resolve_model_outputs
from .reuse_sample_sa import run_delta, run_pawn, run_rbd_fast, run_rsa
from .uq_propagation import propagate
from .uq_manifest import ensure_sa_compatible_uq

BASE_DIR = Path(__file__).resolve().parent.parent

def load_xy_raw(results_csv, output):
    """Returns (X, y, params, info_msg). Returns the info message instead of
    printing it so callers can surface it even from parallel workers, whose
    stdout loky does not forward to the parent console."""
    df, params = load_dataset(results_csv)
    X, y, _ = get_xy(df, output, params, noise_col=NOISE_COLUMNS.get(output))
    info = ""
    if len(y) < 100:
        info = (
            f"[PERINGATAN] Cuma {len(y)} sampel mentah OpenMC -- RSA dan PAWN "
            "butuh banyak sampel per bin/interval, perlakukan hasil sebagai "
            "cek kasar, bukan ranking presisi."
        )
    return X, y, params, df.attrs["sampling_config"], info


def load_xy_surrogate(
    output, models_dir, uq_dir, n_samples, seed, allow_epistemic_uq=False
):
    """Returns (X, y, params, info_msg) -- see load_xy_raw on why info is
    returned rather than printed."""
    surrogate = joblib.load(Path(models_dir) / f"gp_{output}.joblib")
    uq_path = Path(uq_dir) / f"uq_propagation_{output}.csv"
    if uq_path.exists():
        mode_info = ensure_sa_compatible_uq(
            uq_dir, allow_epistemic_uq=allow_epistemic_uq
        )
        df = pd.read_csv(uq_path)
        params = surrogate.param_names
        X = df[params].to_numpy()
        y = df[output].to_numpy()
        info = (
            f"{mode_info}\n[INFO] Pakai sampel yang sudah ada dari "
            f"{uq_path} (n={len(df)})"
        )
    else:
        params = surrogate.param_names
        X, y = propagate(surrogate, n=n_samples, seed=seed)
        info = f"[INFO] {uq_path} tidak ada -- generate {n_samples} sampel baru lewat surrogate."
    return X, y, params, model_sampling_config(surrogate), info


def _process_output(
    output, source, results_csv, models_dir, uq_dir, output_dir, n_samples,
    rsa_bins, pawn_s, seed, allow_epistemic_uq
):
    output_dir = Path(output_dir)
    if source == "raw":
        X, y, params, sampling_config, info = load_xy_raw(results_csv, output)
    else:
        X, y, params, sampling_config, info = load_xy_surrogate(
            output, models_dir, uq_dir, n_samples, seed, allow_epistemic_uq
        )

    problem = salib_problem(params, sampling_config)
    tag = source
    msgs = []
    if info:
        msgs.append(info)

    # --- RBD-FAST ---
    rbd = run_rbd_fast(problem, X, y, seed=seed)
    df_rbd = pd.DataFrame(
        {"parameter": problem["names"], "S1": rbd["S1"], "S1_conf": rbd["S1_conf"]}
    ).sort_values("S1", key=abs, ascending=False, ignore_index=True)
    path = output_dir / f"rbd_fast_{tag}_{output}.csv"
    df_rbd.to_csv(path, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] RBD-FAST ({output}, {tag}) -> {path}")
    msgs.append(df_rbd.to_string(index=False))

    # --- Delta ---
    delta_res = run_delta(problem, X, y, seed=seed)
    df_delta = pd.DataFrame(
        {
            "parameter": problem["names"],
            "delta": delta_res["delta"],
            "delta_conf": delta_res["delta_conf"],
            "S1": delta_res["S1"],
            "S1_conf": delta_res["S1_conf"],
        }
    ).sort_values("delta", ascending=False, ignore_index=True)
    path = output_dir / f"delta_{tag}_{output}.csv"
    df_delta.to_csv(path, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] Delta ({output}, {tag}) -> {path}")
    msgs.append(df_delta.to_string(index=False))

    # --- PAWN ---
    pawn_res = run_pawn(problem, X, y, seed=seed, s=pawn_s)
    df_pawn = pd.DataFrame(
        {
            "parameter": problem["names"],
            "PAWN_median": pawn_res["median"],
            "PAWN_mean": pawn_res["mean"],
            "PAWN_min": pawn_res["minimum"],
            "PAWN_max": pawn_res["maximum"],
            "PAWN_CV": pawn_res["CV"],
        }
    ).sort_values("PAWN_median", ascending=False, ignore_index=True)
    path = output_dir / f"pawn_{tag}_{output}.csv"
    df_pawn.to_csv(path, index=False, float_format="%.6g")
    msgs.append(f"\n[SUKSES] PAWN ({output}, {tag}) -> {path}")
    msgs.append(df_pawn.to_string(index=False))
    msgs.append(
        "Catatan PAWN: median adalah indeks yang biasa dilaporkan; CV besar berarti "
        "sensitivitas parameter itu berubah-ubah tergantung wilayah nilainya sendiri."
    )

    # --- RSA ---
    rsa_res = run_rsa(problem, X, y, bins=rsa_bins, target="Y")
    records = [
        {"parameter": name, "y_percentile_bin_start": b, "CvM": val}
        for name in problem["names"]
        for b, val in zip(rsa_res["bins"], rsa_res[name])
    ]
    df_rsa = pd.DataFrame(records)
    path = output_dir / f"rsa_{tag}_{output}.csv"
    df_rsa.to_csv(path, index=False, float_format="%.6g")
    n_nan = df_rsa["CvM"].isna().sum()
    msgs.append(f"\n[SUKSES] RSA ({output}, {tag}) -> {path}")
    if n_nan:
        msgs.append(f"[PERINGATAN] {n_nan}/{len(df_rsa)} sel RSA NaN (bin dengan sampel terlalu sedikit).")

    return "\n".join(msgs)


def main():
    parser = argparse.ArgumentParser(description="RBD-FAST / Delta / PAWN / RSA sensitivity analysis.")
    parser.add_argument("--poison-type", choices=POISON_TYPES, default="none")
    parser.add_argument("--source", choices=["raw", "surrogate"], default="surrogate")
    parser.add_argument("--results-csv", default=None, help="Used when --source raw.")
    parser.add_argument("--models-dir", default=None, help="Used when --source surrogate.")
    parser.add_argument("--uq-dir", default=None, help="Used when --source surrogate.")
    parser.add_argument("--output-dir", default=None)
    parser.add_argument("--n-samples", type=int, default=20000, help="Used when --source surrogate and no uq_propagation_*.csv exists yet.")
    parser.add_argument("--rsa-bins", type=int, default=10)
    parser.add_argument("--pawn-s", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--allow-epistemic-uq",
        action="store_true",
        help="Izinkan SA memakai sampel UQ stochastic yang mencakup GP uncertainty.",
    )
    parser.add_argument(
        "--allow-low-statistics",
        action="store_true",
        help="Izinkan analisis raw hanya untuk smoke test meski tally tidak konvergen.",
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
        rsa_bins=args.rsa_bins,
        pawn_s=args.pawn_s,
        seed=args.seed,
        allow_epistemic_uq=args.allow_epistemic_uq,
    )
    for text in map_over_outputs(worker, outputs, args.jobs):
        print(text)

    print(
        "\nCatatan: bandingkan hasil --source raw vs --source surrogate untuk parameter yang "
        "paling berpengaruh -- kalau rankingnya jauh berbeda, curigai bias surrogate."
    )


if __name__ == "__main__":
    main()
