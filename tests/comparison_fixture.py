# Last updated: 2026-09-11 21:32:02 WIB

"""Synthetic three-campaign fixture for publication comparison smoke tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from scipy import stats

from workflow.layout import initialize_campaign
from surrogate.config import COMMON_PARAM_NAMES, legacy_sampling_config
from surrogate.uq_manifest import write_uq_manifest


@dataclass
class LinearFixtureSurrogate:
    """Small deterministic, joblib-safe surrogate used only by tests."""

    param_names: list[str]
    coefficients: np.ndarray
    intercept: float

    def predict(self, X, return_std=False):
        values = self.intercept + np.asarray(X, dtype=float) @ self.coefficients
        if return_std:
            return values, np.full(len(values), 1.0e-4)
        return values


def _sampling_config(case: str) -> dict:
    names = list(COMMON_PARAM_NAMES)
    if case != "none":
        names.append("poison_concentration")
    config = legacy_sampling_config(
        names,
        poison_type=case,
        poison_nominal=10.0,
    )
    config["legacy_fallback"] = False
    return config


def create_three_case_fixture(root: str | Path) -> dict[str, Path]:
    """Create complete lightweight none/Gd/Er campaign roots."""
    root = Path(root)
    roots: dict[str, Path] = {}
    shifts = {"none": 0.0, "gadolinia": -0.025, "erbia": -0.015}
    rng = np.random.default_rng(20260726)
    outputs = ("k_eff", "max_ppf")

    for case in ("none", "gadolinia", "erbia"):
        campaign = root / case
        initialize_campaign(campaign, {"poison_type": case, "fixture": True})
        roots[case] = campaign
        results_dir = campaign / "01_openmc" / "results"
        models_dir = campaign / "03_surrogate" / "models"
        cv_dir = campaign / "03_surrogate" / "cv"
        validation_tables = campaign / "04_validation" / "tables"
        uq_dir = campaign / "05_uq" / "mean_only"
        sa_dir = campaign / "06_sa" / "results"
        reliability_dir = campaign / "07_reliability"

        sampling = _sampling_config(case)
        (results_dir / "sampling_config.json").write_text(
            json.dumps(sampling, indent=2) + "\n",
            encoding="utf-8",
        )
        pd.DataFrame(
            {
                "iteration": np.arange(1, 61),
                "status": "success",
                "k_eff": 1.05 + shifts[case] + rng.normal(0, 0.002, 60),
                "max_ppf": 1.65 - 2.0 * shifts[case] + rng.normal(0, 0.015, 60),
            }
        ).to_csv(results_dir / "lhs_sensitivity_results.csv", index=False)

        cv_report = {}
        for output in outputs:
            cv_report[f"gp_{output}"] = {
                "r2_mean": 0.97 if output == "k_eff" else 0.94,
                "r2_std": 0.01,
                "rmse_mean": 3.0e-4 if output == "k_eff" else 0.01,
                "rmse_std": 5.0e-5 if output == "k_eff" else 0.002,
                "rmse_over_mc_noise": 1.1 if output == "k_eff" else None,
                "calibration": {
                    "schema_version": 1,
                    "n": 60,
                    "uncertainty_definition": "synthetic fixture",
                    "z_mean": 0.01,
                    "z_std": 1.02,
                    "z_median": 0.0,
                    "ks_statistic": 0.05,
                    "ks_p_value_nominal": 0.90,
                    "mean_predictive_std": 1.0e-3,
                    "mean_nlpd": -4.0,
                    "mean_crps": 5.0e-4,
                    "coverage": {
                        "95": {
                            "nominal": 0.95,
                            "observed": 0.95,
                            "wilson_low": 0.86,
                            "wilson_high": 0.98,
                            "nominal_in_wilson_interval": True,
                        }
                    },
                    "tail_counts": {
                        "abs_z_gt_1_96": 3,
                        "abs_z_gt_3": 0,
                        "abs_z_max": 2.4,
                    },
                },
            }
        (cv_dir / "cv_report.json").write_text(
            json.dumps(cv_report, indent=2) + "\n",
            encoding="utf-8",
        )
        calibration_pit = (np.arange(60) + 0.5) / 60
        calibration_z = stats.norm.ppf(calibration_pit)
        for output in outputs:
            prediction = (
                1.05 + shifts[case] + rng.normal(0, 0.001, 60)
                if output == "k_eff"
                else 1.65 - 2.0 * shifts[case] + rng.normal(0, 0.01, 60)
            )
            total_std = 3.0e-4 if output == "k_eff" else 0.01
            pd.DataFrame(
                {
                    "y_true": prediction + total_std * calibration_z,
                    "gp_pred": prediction,
                    "total_predictive_std": total_std,
                    "standardized_residual": calibration_z,
                    "pit": calibration_pit,
                }
            ).to_csv(cv_dir / f"cv_predictions_{output}.csv", index=False)

        learning_rows = []
        for output in outputs:
            scale = 3.0e-4 if output == "k_eff" else 0.01
            for n_train in (200, 500, 1000, 1600):
                learning_rows.append(
                    {
                        "model": "gp",
                        "output": output,
                        "n_train_total": n_train,
                        "rmse_mean": scale * np.sqrt(1600 / n_train),
                        "rmse_std": 0.1 * scale,
                    }
                )
        pd.DataFrame(learning_rows).to_csv(
            validation_tables / "learning_curve_metrics.csv", index=False
        )

        n_uq = 400
        k_eff = 1.05 + shifts[case] + rng.normal(0, 0.003, n_uq)
        max_ppf = 1.65 - 2.0 * shifts[case] + rng.normal(0, 0.02, n_uq)
        pd.DataFrame({"k_eff": k_eff}).to_csv(
            uq_dir / "uq_propagation_k_eff.csv", index=False
        )
        pd.DataFrame({"max_ppf": max_ppf}).to_csv(
            uq_dir / "uq_propagation_max_ppf.csv", index=False
        )
        write_uq_manifest(
            uq_dir,
            poison_type=case,
            models_dir=models_dir,
            outputs=list(outputs),
            n_samples=n_uq,
            seed=20260726,
            include_surrogate_uncertainty=False,
            status="complete",
        )

        parameter_names = sampling["parameter_names"]
        base_sobol = np.linspace(0.25, 0.02, len(parameter_names))
        for output in outputs:
            pd.DataFrame(
                {
                    "parameter": parameter_names,
                    "S1": 0.75 * base_sobol,
                    "ST": base_sobol,
                }
            ).to_csv(sa_dir / f"sobol_{output}.csv", index=False)
            pd.DataFrame(
                {
                    "parameter": parameter_names,
                    "mu": np.linspace(0.20, 0.01, len(parameter_names)),
                    "mu_star": np.linspace(0.22, 0.02, len(parameter_names)),
                    "mu_star_conf": np.full(len(parameter_names), 0.01),
                    "sigma": np.linspace(0.08, 0.01, len(parameter_names)),
                }
            ).to_csv(sa_dir / f"morris_{output}.csv", index=False)
            for source, factor in (("raw", 0.96), ("surrogate", 1.0)):
                score = factor * base_sobol
                pd.DataFrame(
                    {
                        "parameter": parameter_names,
                        "delta": score,
                        "delta_conf": 0.05 * score,
                        "S1": 0.8 * score,
                        "S1_conf": 0.04 * score,
                    }
                ).to_csv(sa_dir / f"delta_{source}_{output}.csv", index=False)
                pd.DataFrame(
                    {
                        "parameter": parameter_names,
                        "PAWN_median": score,
                        "PAWN_mean": 1.02 * score,
                        "PAWN_min": 0.7 * score,
                        "PAWN_max": 1.3 * score,
                        "PAWN_CV": np.full(len(score), 0.2),
                    }
                ).to_csv(sa_dir / f"pawn_{source}_{output}.csv", index=False)
                pd.DataFrame(
                    {
                        "parameter": parameter_names,
                        "S1": score,
                        "S1_conf": 0.05 * score,
                    }
                ).to_csv(sa_dir / f"rbd_fast_{source}_{output}.csv", index=False)
                rsa_rows = []
                for parameter, value in zip(parameter_names, score):
                    for percentile in np.linspace(0.0, 0.9, 10):
                        rsa_rows.append(
                            {
                                "parameter": parameter,
                                "y_percentile_bin_start": percentile,
                                "CvM": value * (1.0 + percentile),
                            }
                        )
                pd.DataFrame(rsa_rows).to_csv(
                    sa_dir / f"rsa_{source}_{output}.csv", index=False
                )
                pd.DataFrame(
                    {
                        "parameter": parameter_names,
                        "R2_HSIC": score,
                        "HSIC": 0.1 * score,
                        "p_value_asymptotic": np.linspace(
                            0.001, 0.04, len(score)
                        ),
                    }
                ).to_csv(sa_dir / f"hsic_{source}_{output}.csv", index=False)

        reliability = {
            "output": "k_eff",
            "threshold": 1.0,
            "direction": "less",
            "form_sorm_converged": True,
            "beta_hasofer_lind": 3.0 + shifts[case],
            "pf_form": 1.35e-3,
            "pf_sorm_breitung": 1.40e-3,
            "pf_sorm_hohenbichler": 1.42e-3,
            "pf_sorm_tvedt": 1.38e-3,
            "pf_subset_sampling": 1.50e-3 * (1.0 - shifts[case]),
            "pf_subset_sampling_cov": 0.10,
        }
        (reliability_dir / "reliability_k_eff.json").write_text(
            json.dumps(reliability, indent=2) + "\n",
            encoding="utf-8",
        )

        for output in outputs:
            parameter_count = len(parameter_names)
            coefficients = np.linspace(
                1.0e-4, 2.0e-4, parameter_count, dtype=float
            )
            if output == "k_eff":
                intercept = 1.045 + shifts[case]
            else:
                coefficients *= 12.0
                intercept = 1.55 - 2.0 * shifts[case]
            joblib.dump(
                LinearFixtureSurrogate(
                    param_names=list(parameter_names),
                    coefficients=coefficients,
                    intercept=intercept,
                ),
                models_dir / f"gp_{output}.joblib",
            )

    return roots
