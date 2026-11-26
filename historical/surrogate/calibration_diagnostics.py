# Last updated: 2026-07-28 05:54:13 WIB

"""Diagnostik kalibrasi probabilistik untuk surrogate Gaussian Process.

Modul ini memisahkan dua pertanyaan yang tidak dapat dijawab oleh R² saja:

1. apakah predictive mean GP akurat; dan
2. apakah predictive distribution GP mempunyai lebar dan bentuk yang sesuai.

Semua diagnostik dihitung dari prediksi out-of-fold (OOF). Untuk observasi
OpenMC yang mempunyai simpangan baku Monte Carlo per sampel, standard deviation
total harus memuat ketidakpastian latent GP dan ketidakpastian observasi:

    sigma_total² = sigma_gp_latent² + sigma_openmc².

P-value KS dilaporkan sebagai diagnostik nominal karena residual dari
multiple-fold cross-validation tidak sepenuhnya independen. Keputusan gate
karena itu juga memakai ukuran efek, bias z, dispersi z, dan empirical
coverage yang seluruh batasnya dapat dikonfigurasi.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np
from scipy import stats


DEFAULT_COVERAGE_LEVELS = (0.68, 0.90, 0.95, 0.99)


def _as_finite_1d(values, name: str, *, positive: bool = False) -> np.ndarray:
    array = np.asarray(values, dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} harus array satu dimensi; shape={array.shape}.")
    if len(array) == 0:
        raise ValueError(f"{name} tidak boleh kosong.")
    bad = ~np.isfinite(array)
    if positive:
        bad |= array <= 0.0
    if np.any(bad):
        indices = np.flatnonzero(bad)
        preview = indices[:20].tolist()
        suffix = "..." if len(indices) > len(preview) else ""
        condition = "finite dan >0" if positive else "finite"
        raise ValueError(
            f"{name} harus {condition}; indeks bermasalah={preview}{suffix}."
        )
    return array


def combine_predictive_std(
    gp_predictive_std,
    observation_std=None,
    *,
    gp_std_includes_observation_noise: bool,
) -> tuple[np.ndarray, np.ndarray]:
    """Kembalikan ``(observation_std, total_predictive_std)``.

    Jika GP memakai ``WhiteKernel``, standard deviation dari ``predict`` sudah
    merepresentasikan distribusi prediktif yang memuat noise kernel sehingga
    noise tidak boleh ditambahkan lagi. Jika noise heteroskedastik OpenMC
    diberikan melalui ``alpha``, ``observation_std`` pada titik uji ditambahkan
    secara kuadratur terhadap standard deviation latent GP.
    """
    gp_std = _as_finite_1d(
        gp_predictive_std, "gp_predictive_std", positive=True
    )
    if gp_std_includes_observation_noise:
        if observation_std is not None:
            supplied = _as_finite_1d(
                observation_std, "observation_std", positive=True
            )
            if len(supplied) != len(gp_std):
                raise ValueError(
                    "Panjang observation_std dan gp_predictive_std berbeda."
                )
            raise ValueError(
                "observation_std tidak boleh ditambahkan ketika "
                "gp_std_includes_observation_noise=True."
            )
        observation = np.full(len(gp_std), np.nan, dtype=float)
        return observation, gp_std.copy()

    if observation_std is None:
        raise ValueError(
            "observation_std wajib ketika predictive std GP belum memuat "
            "noise observasi."
        )
    observation = _as_finite_1d(
        observation_std, "observation_std", positive=True
    )
    if len(observation) != len(gp_std):
        raise ValueError(
            "Panjang observation_std dan gp_predictive_std berbeda."
        )
    return observation, np.sqrt(gp_std**2 + observation**2)


def _wilson_interval(
    successes: int, n: int, confidence: float = 0.95
) -> tuple[float, float]:
    if n <= 0:
        return float("nan"), float("nan")
    z_value = float(stats.norm.ppf(0.5 + confidence / 2.0))
    proportion = successes / n
    denominator = 1.0 + z_value**2 / n
    center = (proportion + z_value**2 / (2.0 * n)) / denominator
    half_width = (
        z_value
        * math.sqrt(
            proportion * (1.0 - proportion) / n
            + z_value**2 / (4.0 * n**2)
        )
        / denominator
    )
    return max(0.0, center - half_width), min(1.0, center + half_width)


def _normal_crps(z: np.ndarray, sigma: np.ndarray) -> np.ndarray:
    """CRPS untuk predictive distribution Gaussian."""
    return sigma * (
        z * (2.0 * stats.norm.cdf(z) - 1.0)
        + 2.0 * stats.norm.pdf(z)
        - 1.0 / math.sqrt(math.pi)
    )


def compute_calibration_diagnostics(
    y_true,
    y_pred_oof,
    sigma_total_oof,
    *,
    coverage_levels: Sequence[float] = DEFAULT_COVERAGE_LEVELS,
    confidence: float = 0.95,
    fold_id=None,
    uncertainty_definition: str = "unspecified",
) -> tuple[dict, dict[str, np.ndarray]]:
    """Hitung ringkasan dan data titik-per-titik kalibrasi OOF.

    KS menguji standardized residual terhadap N(0,1). PIT adalah transformasi
    ekuivalen ke Uniform(0,1). Shapiro-Wilk sengaja tidak dijadikan gate:
    uji tersebut memeriksa bentuk normalitas tetapi tidak secara khusus
    memastikan skala predictive uncertainty sama dengan satu.
    """
    y_true = _as_finite_1d(y_true, "y_true")
    y_pred = _as_finite_1d(y_pred_oof, "y_pred_oof")
    sigma = _as_finite_1d(
        sigma_total_oof, "sigma_total_oof", positive=True
    )
    if not (len(y_true) == len(y_pred) == len(sigma)):
        raise ValueError(
            "Panjang y_true, y_pred_oof, dan sigma_total_oof harus sama."
        )
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence harus berada di antara 0 dan 1.")

    levels = tuple(float(level) for level in coverage_levels)
    if not levels or any(not 0.0 < level < 1.0 for level in levels):
        raise ValueError("coverage_levels harus berisi nilai antara 0 dan 1.")

    folds = None
    if fold_id is not None:
        folds = np.asarray(fold_id)
        if folds.ndim != 1 or len(folds) != len(y_true):
            raise ValueError("fold_id harus satu dimensi dan sepanjang y_true.")

    residual = y_true - y_pred
    standardized = residual / sigma
    pit = stats.norm.cdf(standardized)
    ks_statistic, ks_p_value = stats.kstest(standardized, "norm")

    coverage = {}
    for level in levels:
        quantile = float(stats.norm.ppf((1.0 + level) / 2.0))
        covered = np.abs(standardized) <= quantile
        count = int(np.sum(covered))
        low, high = _wilson_interval(count, len(covered), confidence)
        key = f"{int(round(level * 100)):02d}"
        coverage[key] = {
            "nominal": level,
            "quantile": quantile,
            "count": count,
            "observed": float(np.mean(covered)),
            "wilson_confidence": confidence,
            "wilson_low": float(low),
            "wilson_high": float(high),
            "nominal_in_wilson_interval": bool(low <= level <= high),
        }

    nlpd = 0.5 * np.log(2.0 * math.pi * sigma**2) + 0.5 * standardized**2
    crps = _normal_crps(standardized, sigma)
    summary = {
        "schema_version": 1,
        "n": int(len(y_true)),
        "uncertainty_definition": str(uncertainty_definition),
        "z_mean": float(np.mean(standardized)),
        "z_std": (
            float(np.std(standardized, ddof=1))
            if len(standardized) > 1
            else float("nan")
        ),
        "z_median": float(np.median(standardized)),
        "ks_statistic": float(ks_statistic),
        "ks_p_value_nominal": float(ks_p_value),
        "ks_interpretation": (
            "Nominal one-sample KS p-value; OOF residual dependence means "
            "it must be interpreted with effect size and coverage."
        ),
        "mean_predictive_std": float(np.mean(sigma)),
        "mean_nlpd": float(np.mean(nlpd)),
        "mean_crps": float(np.mean(crps)),
        "coverage": coverage,
        "tail_counts": {
            "abs_z_gt_1_96": int(np.sum(np.abs(standardized) > 1.96)),
            "abs_z_gt_3": int(np.sum(np.abs(standardized) > 3.0)),
            "abs_z_max": float(np.max(np.abs(standardized))),
        },
        "fold_count": int(len(np.unique(folds))) if folds is not None else None,
    }
    pointwise = {
        "residual": residual,
        "standardized_residual": standardized,
        "pit": pit,
        "nlpd": nlpd,
        "crps": crps,
    }
    return summary, pointwise


def evaluate_calibration_gate(
    diagnostics: Mapping | None,
    thresholds: Mapping,
) -> dict:
    """Evaluasi gate komposit yang transparan dan dapat diaudit."""
    if not isinstance(diagnostics, Mapping) or not diagnostics:
        return {
            "status": "not_available",
            "passed": False,
            "criteria": {},
            "reason": "Calibration diagnostics are unavailable.",
        }

    required_coverage = int(
        round(float(thresholds.get("coverage_level", 0.95)) * 100)
    )
    coverage_key = f"{required_coverage:02d}"
    coverage = diagnostics.get("coverage", {}).get(coverage_key)
    if coverage is None:
        return {
            "status": "not_available",
            "passed": False,
            "criteria": {},
            "reason": f"Coverage diagnostic {coverage_key}% is unavailable.",
        }

    n = int(diagnostics.get("n", 0))
    z_mean = float(diagnostics.get("z_mean", np.nan))
    z_std = float(diagnostics.get("z_std", np.nan))
    ks_stat = float(diagnostics.get("ks_statistic", np.nan))
    ks_p = float(diagnostics.get("ks_p_value_nominal", np.nan))
    observed = float(coverage.get("observed", np.nan))

    criteria = {
        "minimum_samples": {
            "value": n,
            "threshold": int(thresholds.get("min_samples", 30)),
            "passed": n >= int(thresholds.get("min_samples", 30)),
        },
        "ks_not_rejected": {
            "value": ks_p,
            "threshold": float(thresholds.get("ks_alpha", 0.05)),
            "passed": (
                np.isfinite(ks_p)
                and ks_p >= float(thresholds.get("ks_alpha", 0.05))
            ),
        },
        "ks_effect_size": {
            "value": ks_stat,
            "threshold": float(
                thresholds.get("max_ks_statistic", 0.10)
            ),
            "passed": (
                np.isfinite(ks_stat)
                and ks_stat
                <= float(thresholds.get("max_ks_statistic", 0.10))
            ),
        },
        "z_bias": {
            "value": abs(z_mean),
            "threshold": float(thresholds.get("max_abs_z_mean", 0.15)),
            "passed": (
                np.isfinite(z_mean)
                and abs(z_mean)
                <= float(thresholds.get("max_abs_z_mean", 0.15))
            ),
        },
        "z_dispersion": {
            "value": z_std,
            "lower": float(thresholds.get("z_std_min", 0.80)),
            "upper": float(thresholds.get("z_std_max", 1.25)),
            "passed": (
                np.isfinite(z_std)
                and float(thresholds.get("z_std_min", 0.80))
                <= z_std
                <= float(thresholds.get("z_std_max", 1.25))
            ),
        },
        f"coverage_{coverage_key}": {
            "value": observed,
            "lower": float(thresholds.get("coverage_min", 0.90)),
            "upper": float(thresholds.get("coverage_max", 0.98)),
            "passed": (
                np.isfinite(observed)
                and float(thresholds.get("coverage_min", 0.90))
                <= observed
                <= float(thresholds.get("coverage_max", 0.98))
            ),
        },
    }
    passed = all(bool(item["passed"]) for item in criteria.values())
    failed = [name for name, item in criteria.items() if not item["passed"]]
    return {
        "status": "passed" if passed else "failed",
        "passed": bool(passed),
        "criteria": criteria,
        "reason": (
            "All predeclared calibration criteria passed."
            if passed
            else "Failed calibration criteria: " + ", ".join(failed) + "."
        ),
    }


def flatten_calibration_summary(diagnostics: Mapping) -> dict:
    """Ubah ringkasan nested menjadi kolom skalar untuk tabel audit."""
    coverage_95 = diagnostics.get("coverage", {}).get("95", {})
    tails = diagnostics.get("tail_counts", {})
    return {
        "calibration_n": diagnostics.get("n"),
        "z_mean": diagnostics.get("z_mean"),
        "z_std": diagnostics.get("z_std"),
        "ks_statistic": diagnostics.get("ks_statistic"),
        "ks_p_value_nominal": diagnostics.get("ks_p_value_nominal"),
        "coverage_95": coverage_95.get("observed"),
        "coverage_95_wilson_low": coverage_95.get("wilson_low"),
        "coverage_95_wilson_high": coverage_95.get("wilson_high"),
        "mean_nlpd": diagnostics.get("mean_nlpd"),
        "mean_crps": diagnostics.get("mean_crps"),
        "abs_z_max": tails.get("abs_z_max"),
    }
