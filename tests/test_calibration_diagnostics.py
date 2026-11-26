# Last updated: 2026-07-28 05:54:13 WIB

import unittest

import numpy as np
from scipy import stats

from surrogate.calibration_diagnostics import (
    combine_predictive_std,
    compute_calibration_diagnostics,
    evaluate_calibration_gate,
)
from surrogate.fit_gp import cross_validate_gp


class CalibrationDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.thresholds = {
            "min_samples": 30,
            "ks_alpha": 0.05,
            "max_ks_statistic": 0.10,
            "max_abs_z_mean": 0.15,
            "z_std_min": 0.80,
            "z_std_max": 1.25,
            "coverage_level": 0.95,
            "coverage_min": 0.90,
            "coverage_max": 0.98,
        }

    def _calibrated_sample(self, n=400):
        probabilities = (np.arange(n) + 0.5) / n
        z = stats.norm.ppf(probabilities)
        y_pred = np.zeros(n)
        sigma = np.ones(n)
        y_true = y_pred + sigma * z
        return y_true, y_pred, sigma

    def test_well_calibrated_quantiles_pass(self):
        y_true, y_pred, sigma = self._calibrated_sample()
        diagnostics, pointwise = compute_calibration_diagnostics(
            y_true, y_pred, sigma, fold_id=np.arange(len(y_true)) % 5
        )
        gate = evaluate_calibration_gate(diagnostics, self.thresholds)
        self.assertTrue(gate["passed"], gate)
        self.assertAlmostEqual(diagnostics["z_mean"], 0.0, places=12)
        self.assertEqual(len(pointwise["pit"]), len(y_true))
        self.assertEqual(diagnostics["fold_count"], 5)

    def test_overconfident_predictive_std_fails(self):
        y_true, y_pred, sigma = self._calibrated_sample()
        diagnostics, _ = compute_calibration_diagnostics(
            y_true, y_pred, sigma * 0.3
        )
        gate = evaluate_calibration_gate(diagnostics, self.thresholds)
        self.assertFalse(gate["passed"])
        self.assertGreater(diagnostics["z_std"], 3.0)

    def test_known_openmc_noise_is_added_in_quadrature(self):
        latent = np.array([3.0, 4.0])
        observation = np.array([4.0, 3.0])
        observed, total = combine_predictive_std(
            latent,
            observation,
            gp_std_includes_observation_noise=False,
        )
        np.testing.assert_allclose(observed, observation)
        np.testing.assert_allclose(total, np.array([5.0, 5.0]))

    def test_white_kernel_noise_is_not_double_counted(self):
        predictive = np.array([0.1, 0.2])
        observed, total = combine_predictive_std(
            predictive,
            gp_std_includes_observation_noise=True,
        )
        self.assertTrue(np.isnan(observed).all())
        np.testing.assert_allclose(total, predictive)

    def test_nonfinite_observation_fails_loudly(self):
        with self.assertRaises(ValueError):
            compute_calibration_diagnostics(
                np.array([1.0, np.nan]),
                np.array([1.0, 1.0]),
                np.array([0.1, 0.1]),
            )

    def test_missing_diagnostics_are_not_eligible(self):
        gate = evaluate_calibration_gate(None, self.thresholds)
        self.assertEqual(gate["status"], "not_available")
        self.assertFalse(gate["passed"])

    def test_cross_validate_gp_returns_total_oof_uncertainty(self):
        x = np.linspace(0.0, 1.0, 36)
        X = np.column_stack((x, x**2))
        y = np.sin(2.0 * np.pi * x)
        observation_std = np.full(len(y), 0.01)
        summary, prediction, details = cross_validate_gp(
            X,
            y,
            "synthetic",
            ["x", "x2"],
            noise=observation_std,
            k=3,
            n_restarts_optimizer=0,
            return_oof_details=True,
        )
        self.assertEqual(summary["n_splits"], 3)
        self.assertTrue(np.isfinite(prediction).all())
        self.assertTrue(np.isfinite(details["total_predictive_std"]).all())
        self.assertTrue(
            np.all(details["total_predictive_std"] >= observation_std)
        )
        self.assertEqual(set(details["fold_id"]), {1, 2, 3})


if __name__ == "__main__":
    unittest.main()
