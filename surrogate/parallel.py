"""Shared helper for running an independent per-output computation across
OUTPUT_NAMES in parallel.

Why processes, not threads: the heavy per-output work in this pipeline is
either pure-Python under the GIL (chaospy symbolic Sobol, SALib estimators)
or already BLAS-threaded (GP fit/predict). Python threads can't speed up
the former (GIL) and don't add anything to the latter. The outputs are
fully independent (each loads its own model and writes its own files), so
we parallelize *across outputs* with processes (joblib's loky backend),
which sidesteps the GIL entirely. Speedup ceiling is min(n_outputs, cores).

When running >1 worker we pin each worker's inner BLAS thread pool to 1
thread: otherwise N worker processes each spawning T BLAS threads would
oversubscribe the CPU (N*T threads) and can end up slower than serial.

Worker functions must be picklable -- build them with functools.partial
over a module-level function, and have them do their own (independent)
file I/O while returning only small summaries (strings/dicts) for the
parent to print in order. Worker stdout is not forwarded by loky, so never
rely on print() inside a worker; return the text instead.
"""

import json
from pathlib import Path

from .config import OUTPUT_NAMES


def add_jobs_arg(parser):
    parser.add_argument(
        "-j", "--jobs", type=int, default=1,
        help="Number of output-level parallel worker processes (default 1 = serial, "
        "unchanged behavior). Use -1 for all CPU cores. Values above the number of "
        "outputs give no extra speedup.",
    )


def add_outputs_arg(parser):
    """Add a common optional output selector to a pipeline CLI."""
    parser.add_argument(
        "--outputs",
        nargs="+",
        choices=OUTPUT_NAMES,
        default=None,
        help=(
            "QoI yang diproses. Default: semua QoI yang tersedia "
            "(di CSV untuk training/raw, atau model yang ditemukan)."
        ),
    )


def resolve_model_outputs(models_dir, requested=None, prefix="gp"):
    """Select configured outputs with an existing serialized model."""
    models_dir = Path(models_dir)
    if requested is not None:
        candidates = list(requested)
    else:
        manifest_path = models_dir / "training_manifest.json"
        if manifest_path.is_file():
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if manifest.get("low_statistics_override"):
                print(
                    "[PERINGATAN] Model dilatih dengan --allow-low-statistics; "
                    "hasil hanya layak untuk smoke test pipeline."
                )
            candidates = [
                output for output in manifest.get("outputs", [])
                if output in OUTPUT_NAMES
            ]
        else:
            candidates = OUTPUT_NAMES
    present = [
        output
        for output in candidates
        if (models_dir / f"{prefix}_{output}.joblib").is_file()
    ]
    missing = [output for output in candidates if output not in present]
    if requested is not None and missing:
        raise FileNotFoundError(
            f"Model {prefix} untuk output berikut tidak ditemukan di {models_dir}: {missing}"
        )
    if not present:
        raise FileNotFoundError(
            f"Tidak ada model {prefix}_<output>.joblib yang cocok di {models_dir}."
        )
    if requested is None and missing:
        print(f"[INFO] Model {prefix} belum tersedia dan dilewati: {missing}")
    return present


def _run_limited(func, output):
    """Execute func(output) with inner BLAS threads pinned to 1 (see module
    docstring). threadpoolctl ships with scikit-learn so it's normally
    present; degrade gracefully if not."""
    try:
        from threadpoolctl import threadpool_limits

        with threadpool_limits(limits=1):
            return func(output)
    except ImportError:
        return func(output)


def map_over_outputs(func, outputs, n_jobs=1):
    """Apply func to each output, returning results in the same order as
    `outputs`. Serial when n_jobs == 1 (or a single output); otherwise runs
    in n_jobs worker processes via joblib's loky backend."""
    if n_jobs == 1 or len(outputs) <= 1:
        return [func(output) for output in outputs]

    from joblib import Parallel, delayed

    return Parallel(n_jobs=n_jobs, backend="loky")(
        delayed(_run_limited)(func, output) for output in outputs
    )
