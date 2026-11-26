# Last updated: 2026-07-29 11:30:00 WIB

"""Data konvergensi sumber OpenMC yang dapat diaudit dan diplot ulang."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from scipy.stats import theilslopes


SAMPLE_RE = re.compile(r"sample_(\d+)")
STATEPOINT_RE = re.compile(r"statepoint\.(\d+)\.h5$")


def json_safe(value):
    """Ubah NumPy/non-finite values menjadi struktur JSON yang valid."""

    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


@dataclass
class ConvergenceRecord:
    case: str
    iteration: int
    statepoint: Path
    frame: pd.DataFrame
    batch_frame: pd.DataFrame
    summary: dict


def file_sha256(path: str | Path) -> str:
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sample_iteration(path: str | Path) -> int:
    for part in reversed(Path(path).parts):
        match = SAMPLE_RE.search(part)
        if match:
            return int(match.group(1))
    return 0


def latest_statepoint(path: str | Path) -> Path:
    path = Path(path).expanduser().resolve()
    if path.is_file():
        return path
    candidates = list(path.glob("statepoint.*.h5"))
    if not candidates:
        raise FileNotFoundError(f"Statepoint tidak ditemukan di {path}")
    return max(
        candidates,
        key=lambda candidate: (
            int(match.group(1))
            if (match := STATEPOINT_RE.search(candidate.name))
            else -1
        ),
    )


def _scalar(handle: h5py.File, name: str, default=0):
    if name not in handle:
        return default
    value = handle[name][()]
    return value.item() if hasattr(value, "item") else value


def read_convergence(
    statepoint: str | Path,
    case: str,
    plateau_batches: int = 10,
) -> ConvergenceRecord:
    """Ekstrak raw generations, batch mean, dan Theil–Sen plateau slope."""

    path = latest_statepoint(statepoint)
    with h5py.File(path, "r") as handle:
        if "entropy" not in handle or "k_generation" not in handle:
            raise KeyError(f"Dataset entropy/k_generation tidak tersedia di {path}")
        entropy = np.asarray(handle["entropy"][:], dtype=float)
        k_generation = np.asarray(handle["k_generation"][:], dtype=float)
        generations_per_batch = int(_scalar(handle, "generations_per_batch", 1))
        n_batches = int(_scalar(handle, "n_batches", len(entropy)))
        n_inactive = int(_scalar(handle, "n_inactive", 0))
        n_particles = int(_scalar(handle, "n_particles", 0))
    if len(entropy) != len(k_generation):
        raise ValueError("Panjang entropy dan k_generation tidak sama.")

    iteration = sample_iteration(path)
    generation = np.arange(1, len(entropy) + 1, dtype=int)
    batch = (generation - 1) // generations_per_batch + 1
    inactive_end = n_inactive * generations_per_batch
    frame = pd.DataFrame(
        {
            "case": case,
            "iteration": iteration,
            "generation": generation,
            "batch": batch,
            "generation_in_batch": (generation - 1) % generations_per_batch + 1,
            "is_inactive": generation <= inactive_end,
            "entropy": entropy,
            "k_generation": k_generation,
        }
    )
    batch_frame = (
        frame.groupby(["case", "iteration", "batch", "is_inactive"], as_index=False)
        .agg(
            generation_mean=("generation", "mean"),
            generation_start=("generation", "min"),
            generation_end=("generation", "max"),
            entropy_mean=("entropy", "mean"),
            entropy_std=("entropy", "std"),
            k_generation_mean=("k_generation", "mean"),
            k_generation_std=("k_generation", "std"),
        )
    )
    plateau = batch_frame.loc[batch_frame["is_inactive"]].tail(plateau_batches)
    slope_values = {
        "entropy_slope_per_batch": np.nan,
        "entropy_slope_per_generation": np.nan,
        "entropy_slope_ci_low_per_batch": np.nan,
        "entropy_slope_ci_high_per_batch": np.nan,
        "entropy_plateau_mean": np.nan,
        "entropy_plateau_std": np.nan,
    }
    if len(plateau) >= 2:
        slope, _, low, high = theilslopes(
            plateau["entropy_mean"].to_numpy(float),
            plateau["batch"].to_numpy(float),
        )
        slope_values.update(
            {
                "entropy_slope_per_batch": float(slope),
                "entropy_slope_per_generation": float(
                    slope / generations_per_batch
                ),
                "entropy_slope_ci_low_per_batch": float(low),
                "entropy_slope_ci_high_per_batch": float(high),
                "entropy_plateau_mean": float(plateau["entropy_mean"].mean()),
                "entropy_plateau_std": float(
                    plateau["entropy_mean"].std(ddof=1)
                ),
            }
        )
    inactive_tail = batch_frame.loc[batch_frame["is_inactive"]].tail(5)
    active_head = batch_frame.loc[~batch_frame["is_inactive"]].head(5)
    transition_shift = (
        float(active_head["entropy_mean"].mean() - inactive_tail["entropy_mean"].mean())
        if not active_head.empty and not inactive_tail.empty
        else np.nan
    )
    summary = {
        "case": case,
        "iteration": iteration,
        "statepoint": str(path),
        "statepoint_sha256": file_sha256(path),
        "n_generations": int(len(frame)),
        "generations_per_batch": generations_per_batch,
        "n_batches": n_batches,
        "n_inactive": n_inactive,
        "inactive_end_generation": inactive_end,
        "n_particles": n_particles,
        "plateau_batches_requested": int(plateau_batches),
        "plateau_batches_used": int(len(plateau)),
        "inactive_active_entropy_shift": transition_shift,
        **slope_values,
    }
    return ConvergenceRecord(case, iteration, path, frame, batch_frame, summary)
