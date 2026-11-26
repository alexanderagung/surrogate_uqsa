# Last updated: 2026-07-14 09:15:39 WIB
"""Construct auditable augmented and direct-sliced Latin hypercubes.

All Latin-hypercube properties are checked in probability space before the
uniform coordinates are transformed to the campaign's truncated-normal input
distributions.  The currently supported sliced design has two equal slices;
this is also the exact structure needed to augment an existing N/2-point LHS
to an N-point LHS without rerunning the original OpenMC cases.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from scipy.stats import qmc, spearmanr, truncnorm


METADATA_COLUMNS = [
    "iteration",
    "sampling_batch",
    "design_id",
    "design_mode",
    "design_seed",
    "poison_type",
]


def normalize_config(config: dict[str, Any]) -> dict[str, Any]:
    """Return a validated JSON-serializable sampling configuration."""
    required = ("parameter_names", "nominal", "limits", "std")
    missing = [key for key in required if key not in config]
    if missing:
        raise ValueError(f"Campaign config tidak memiliki key wajib: {missing}")

    result = dict(config)
    names = list(result["parameter_names"])
    if not names or len(names) != len(set(names)):
        raise ValueError("parameter_names harus tidak kosong dan unik")
    result["parameter_names"] = names
    result["poison_type"] = str(result.get("poison_type", "unspecified"))
    result["nominal"] = {name: float(result["nominal"][name]) for name in names}
    result["limits"] = {
        name: [float(value) for value in result["limits"][name]] for name in names
    }
    result["std"] = {name: float(result["std"][name]) for name in names}

    for name in names:
        lo, hi = result["limits"][name]
        nominal = result["nominal"][name]
        std = result["std"][name]
        if not lo < hi:
            raise ValueError(f"Bounds {name!r} tidak valid: {(lo, hi)}")
        if not lo <= nominal <= hi:
            raise ValueError(f"Nominal {name!r} berada di luar bounds")
        if not std > 0.0:
            raise ValueError(f"Standard deviation {name!r} harus positif")
    return result


def transform_uniform(uniform: np.ndarray, config: dict[str, Any]) -> np.ndarray:
    """Map U(0,1) coordinates to configured truncated-normal marginals."""
    config = normalize_config(config)
    uniform = np.asarray(uniform, dtype=float)
    names = config["parameter_names"]
    if uniform.ndim != 2 or uniform.shape[1] != len(names):
        raise ValueError(
            f"Uniform design berbentuk {uniform.shape}; diharapkan (*, {len(names)})"
        )
    physical = np.empty_like(uniform)
    for index, name in enumerate(names):
        lo, hi = config["limits"][name]
        mean = config["nominal"][name]
        std = config["std"][name]
        a, b = (lo - mean) / std, (hi - mean) / std
        physical[:, index] = truncnorm.ppf(
            uniform[:, index], a, b, loc=mean, scale=std
        )
    return physical


def _lhs_strata_violations(uniform: np.ndarray, n_strata: int) -> dict[str, int]:
    indices = np.floor(np.asarray(uniform) * n_strata).astype(int)
    indices = np.clip(indices, 0, n_strata - 1)
    result = {}
    for column in range(indices.shape[1]):
        counts = np.bincount(indices[:, column], minlength=n_strata)
        result[str(column)] = int(np.count_nonzero(counts != 1))
    return result


def design_metrics(uniform: np.ndarray) -> dict[str, Any]:
    """Compute deterministic space-filling diagnostics in probability space."""
    uniform = np.asarray(uniform, dtype=float)
    if len(uniform) < 2:
        raise ValueError("Minimal dua titik diperlukan untuk design metrics")
    spearman_result = spearmanr(uniform, axis=0)
    correlation = np.asarray(
        getattr(spearman_result, "statistic", spearman_result.correlation),
        dtype=float,
    )
    if correlation.ndim == 0:
        max_abs_correlation = 0.0
    else:
        off_diagonal = correlation - np.eye(correlation.shape[0])
        max_abs_correlation = float(np.nanmax(np.abs(off_diagonal)))
    distances, _ = cKDTree(uniform).query(uniform, k=2)
    nearest = distances[:, 1]
    return {
        "n": int(len(uniform)),
        "dimension": int(uniform.shape[1]),
        "centered_discrepancy": float(qmc.discrepancy(uniform, method="CD")),
        "max_abs_spearman": max_abs_correlation,
        "nearest_neighbor_min": float(np.min(nearest)),
        "nearest_neighbor_q05": float(np.quantile(nearest, 0.05)),
        "nearest_neighbor_median": float(np.median(nearest)),
    }


def _complementary_slice(
    base_uniform: np.ndarray,
    seed: int,
    candidates: int = 32,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Create the complementary half of a two-slice exact LHS.

    For every dimension, each old 1/n stratum is split into two 1/(2n)
    sub-strata.  The new coordinate occupies the sub-stratum not occupied by
    the old point. Random permutations across dimensions are searched to
    improve multidimensional space filling without changing the exact
    one-dimensional stratification.
    """
    base_uniform = np.asarray(base_uniform, dtype=float)
    n, dimension = base_uniform.shape
    if n < 2:
        raise ValueError("Augmentation memerlukan minimal dua base points")
    if candidates < 1:
        raise ValueError("candidates minimal 1")

    rng = np.random.default_rng(seed)
    coarse = np.floor(base_uniform * n).astype(int)
    coarse = np.clip(coarse, 0, n - 1)
    fine = np.floor(base_uniform * (2 * n)).astype(int)
    occupied_half = fine - 2 * coarse
    complementary_fine = 2 * coarse + (1 - occupied_half)
    pools = (complementary_fine + rng.random((n, dimension))) / (2 * n)

    best_uniform = None
    best_metrics = None
    best_score = None
    for candidate_index in range(candidates):
        proposal = np.empty_like(pools)
        proposal[:, 0] = pools[:, 0]
        for column in range(1, dimension):
            proposal[:, column] = pools[rng.permutation(n), column]
        combined = np.vstack([base_uniform, proposal])
        metrics = design_metrics(combined)
        score = (
            metrics["centered_discrepancy"]
            + 1.0e-2 * metrics["max_abs_spearman"]
            - 1.0e-3 * metrics["nearest_neighbor_q05"]
        )
        if best_score is None or score < best_score:
            best_uniform = proposal.copy()
            best_metrics = metrics
            best_score = score
            best_metrics["selected_candidate"] = candidate_index + 1
            best_metrics["candidate_score"] = float(score)
    return best_uniform, best_metrics


def _design_id(uniform: np.ndarray, config: dict[str, Any], mode: str) -> str:
    digest = hashlib.sha256()
    digest.update(np.ascontiguousarray(uniform, dtype=np.float64).tobytes())
    digest.update(json.dumps(normalize_config(config), sort_keys=True).encode("utf-8"))
    digest.update(mode.encode("utf-8"))
    return digest.hexdigest()[:16]


def _build_dataframe(
    slices: list[np.ndarray],
    batch_names: list[str],
    config: dict[str, Any],
    mode: str,
    seed: int,
) -> pd.DataFrame:
    uniform = np.vstack(slices)
    physical = transform_uniform(uniform, config)
    names = config["parameter_names"]
    design_id = _design_id(uniform, config, mode)
    batch = np.concatenate(
        [np.repeat(name, len(values)) for name, values in zip(batch_names, slices)]
    )
    data: dict[str, Any] = {
        "iteration": np.arange(1, len(uniform) + 1, dtype=int),
        "sampling_batch": batch,
        "design_id": design_id,
        "design_mode": mode,
        "design_seed": int(seed),
        "poison_type": config.get("poison_type", "unspecified"),
    }
    for column, name in enumerate(names):
        data[name] = physical[:, column]
    for column, name in enumerate(names):
        data[f"u_{name}"] = uniform[:, column]
    return pd.DataFrame(data)


def build_direct_sliced_design(
    config: dict[str, Any],
    total_samples: int,
    seed: int,
    slices: int = 2,
    candidates: int = 32,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build a two-slice design where each slice and their union are LHS."""
    config = normalize_config(config)
    if slices != 2:
        raise NotImplementedError("Versi ini mendukung tepat dua equal slices")
    if total_samples < 4 or total_samples % 2:
        raise ValueError("total_samples harus genap dan minimal 4")
    n_slice = total_samples // 2
    first = qmc.LatinHypercube(
        d=len(config["parameter_names"]), seed=seed
    ).random(n_slice)
    second, search = _complementary_slice(first, seed=seed + 1, candidates=candidates)
    frame = _build_dataframe(
        [first, second], ["slice_1", "slice_2"], config, "direct-sliced", seed
    )
    validation = validate_design_dataframe(frame, config)
    validation["candidate_search"] = search
    return frame, validation


def reconstruct_base_uniform(
    base_results: pd.DataFrame,
    config: dict[str, Any],
    base_seed: int,
    decimals: int = 5,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Reconstruct a SciPy randomized LHS and verify it against saved inputs."""
    config = normalize_config(config)
    names = config["parameter_names"]
    missing = [name for name in names if name not in base_results.columns]
    if missing:
        raise KeyError(f"Base CSV tidak memiliki parameter: {missing}")
    base = base_results.copy()
    if "iteration" in base.columns:
        base = base.sort_values("iteration")
        if base["iteration"].duplicated().any():
            raise ValueError("Base CSV memiliki iteration duplikat")
    base = base.reset_index(drop=True)
    uniform = qmc.LatinHypercube(d=len(names), seed=base_seed).random(len(base))
    reconstructed = transform_uniform(uniform, config)
    observed = base[names].apply(pd.to_numeric, errors="coerce").to_numpy(float)
    matches = np.isclose(
        np.round(reconstructed, decimals),
        np.round(observed, decimals),
        atol=0.5 * 10 ** (-decimals),
        rtol=0.0,
    ).all(axis=1)
    report = {
        "base_rows": int(len(base)),
        "matching_rows": int(matches.sum()),
        "mismatching_rows": int((~matches).sum()),
        "comparison_decimals": int(decimals),
        "base_seed": int(base_seed),
    }
    if not matches.all():
        bad = np.flatnonzero(~matches)[:10] + 1
        raise ValueError(
            "Rekonstruksi seed tidak cocok dengan base CSV pada iteration "
            f"{bad.tolist()}; augmentation dihentikan. Detail: {report}"
        )
    return uniform, report


def build_augmented_design(
    base_results: pd.DataFrame,
    config: dict[str, Any],
    total_samples: int,
    base_seed: int,
    augmentation_seed: int,
    candidates: int = 32,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Preserve an existing N/2 LHS and add its complementary N/2 slice."""
    config = normalize_config(config)
    if total_samples != 2 * len(base_results):
        raise ValueError(
            "Mode augment saat ini mensyaratkan total_samples = 2 * jumlah base rows"
        )
    first, reconstruction = reconstruct_base_uniform(
        base_results, config, base_seed=base_seed
    )
    second, search = _complementary_slice(
        first, seed=augmentation_seed, candidates=candidates
    )
    frame = _build_dataframe(
        [first, second],
        ["batch_1_original", "batch_2_augmented"],
        config,
        "augment",
        augmentation_seed,
    )
    validation = validate_design_dataframe(frame, config)
    validation["reconstruction"] = reconstruction
    validation["candidate_search"] = search
    return frame, validation


def validate_design_dataframe(
    design: pd.DataFrame,
    config: dict[str, Any],
) -> dict[str, Any]:
    """Validate strata, uniqueness, bounds, and space-filling diagnostics."""
    config = normalize_config(config)
    names = config["parameter_names"]
    uniform_columns = [f"u_{name}" for name in names]
    required = METADATA_COLUMNS + names + uniform_columns
    missing = [name for name in required if name not in design.columns]
    if missing:
        raise KeyError(f"Design tidak memiliki kolom wajib: {missing}")
    if design["iteration"].duplicated().any():
        raise ValueError("Design memiliki iteration duplikat")
    if design["design_id"].nunique() != 1:
        raise ValueError("Design harus memiliki tepat satu design_id")

    uniform = design[uniform_columns].to_numpy(float)
    physical = design[names].to_numpy(float)
    finite = bool(np.isfinite(uniform).all() and np.isfinite(physical).all())
    uniform_in_bounds = bool(((uniform > 0.0) & (uniform < 1.0)).all())
    physical_in_bounds = True
    for column, name in enumerate(names):
        lo, hi = config["limits"][name]
        physical_in_bounds &= bool(
            ((physical[:, column] >= lo) & (physical[:, column] <= hi)).all()
        )

    exact_duplicate_count = int(design.duplicated(subset=names).sum())
    rounded_duplicate_count = int(design[names].round(5).duplicated().sum())
    batches: dict[str, Any] = {}
    for batch_name, group in design.groupby("sampling_batch", sort=False):
        u = group[uniform_columns].to_numpy(float)
        violations = _lhs_strata_violations(u, len(u))
        batches[str(batch_name)] = {
            "strata_violations": violations,
            "total_strata_violations": int(sum(violations.values())),
            "metrics": design_metrics(u),
        }
    combined_violations = _lhs_strata_violations(uniform, len(uniform))
    report = {
        "validated": bool(
            finite
            and uniform_in_bounds
            and physical_in_bounds
            and exact_duplicate_count == 0
            and rounded_duplicate_count == 0
            and sum(combined_violations.values()) == 0
            and all(item["total_strata_violations"] == 0 for item in batches.values())
        ),
        "n": int(len(design)),
        "dimension": int(len(names)),
        "design_id": str(design["design_id"].iloc[0]),
        "finite": finite,
        "uniform_in_bounds": uniform_in_bounds,
        "physical_in_bounds": physical_in_bounds,
        "exact_duplicate_count": exact_duplicate_count,
        "rounded_5_duplicate_count": rounded_duplicate_count,
        "combined_strata_violations": combined_violations,
        "combined_total_strata_violations": int(sum(combined_violations.values())),
        "combined_metrics": design_metrics(uniform),
        "batches": batches,
    }
    if not report["validated"]:
        raise ValueError(f"Design gagal quality gates: {report}")
    return report
