# Last updated: 2026-07-28 05:54:13 WIB

"""Gaussian Process (Kriging) surrogate for configured reactor-physics QoI.

Chosen over a plain polynomial/response-surface fit because:
- it handles the known heteroscedastic Monte Carlo noise per training
  point (k_eff_std from OpenMC) instead of treating every sample as exact;
- it gives a predictive uncertainty on top of the point estimate, which is
  needed to check the surrogate is accurate enough before trusting Morris/
  Sobol results computed on it;
- with N ~ 200 samples in 10 dimensions it does not require picking a
  polynomial degree up front the way PCE does.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
from sklearn.model_selection import KFold
from sklearn.preprocessing import StandardScaler

from .calibration_diagnostics import combine_predictive_std


@dataclass
class GPSurrogate:
    scaler: StandardScaler
    model: GaussianProcessRegressor
    output: str
    param_names: list
    input_config: dict | None = None

    def predict(self, X, return_std=False):
        Xn = self.scaler.transform(np.atleast_2d(X))
        return self.model.predict(Xn, return_std=return_std)


def _build_gp(n_features, homoscedastic_noise, n_restarts_optimizer=10):
    kernel = ConstantKernel(1.0, (1e-3, 1e3)) * Matern(
        length_scale=[1.0] * n_features,
        length_scale_bounds=(1e-2, 1e2),
        nu=2.5,
    )
    if homoscedastic_noise:
        # No known per-sample noise (e.g. max_ppf): let the GP estimate a
        # single noise level from the data instead.
        kernel = kernel + WhiteKernel(noise_level=1e-4, noise_level_bounds=(1e-12, 1e0))
    return GaussianProcessRegressor(
        kernel=kernel,
        normalize_y=True,
        n_restarts_optimizer=n_restarts_optimizer,
        random_state=0,
    )


def fit_gp_surrogate(
    X, y, output, param_names, noise=None, input_config=None,
    n_restarts_optimizer=10,
):
    scaler = StandardScaler().fit(X)
    Xn = scaler.transform(X)

    if noise is not None:
        # Known per-sample MC statistical noise (k_eff_std): pass it
        # as observation noise instead of a single WhiteKernel noise level.
        # GaussianProcessRegressor(normalize_y=True) fits in normalized-y
        # space, so alpha must be normalized by the training-y scale too;
        # passing the absolute k_eff variance directly would understate the
        # MC noise by roughly Var(y).
        model = _build_gp(X.shape[1], False, n_restarts_optimizer)
        y_scale = float(np.std(y))
        if y_scale <= 0.0:
            y_scale = 1.0
        model.alpha = (np.clip(noise, 1e-12, None) / y_scale) ** 2
    else:
        model = _build_gp(X.shape[1], True, n_restarts_optimizer)

    model.fit(Xn, y)
    return GPSurrogate(
        scaler=scaler,
        model=model,
        output=output,
        param_names=list(param_names),
        input_config=input_config,
    )


def cross_validate_gp(
    X, y, output, param_names, noise=None, k=5, random_state=0,
    n_restarts_optimizer=10, input_config=None, return_oof_details=False,
):
    """K-fold CV.

    Secara default fungsi tetap mengembalikan ``(summary, y_pred_oof)`` untuk
    kompatibilitas. Jika ``return_oof_details=True``, elemen ketiga berisi
    standard deviation OOF, noise observasi, standard deviation total, dan
    identitas fold untuk diagnostik kalibrasi.

    - summary: RMSE/R2 so accuracy can be compared against the MC noise
      level (mean of `noise`) before trusting the surrogate for SA.
    - y_pred_oof: out-of-fold predictions aligned to the input order (X, y),
      i.e. every point predicted by a model that did not see it during
      training -- used for parity plots in visualize_results.py.
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    noise = np.asarray(noise, dtype=float) if noise is not None else None
    n_splits = min(k, len(X))
    kf = KFold(n_splits=n_splits, shuffle=True, random_state=random_state)

    y_pred_oof = np.full_like(y, np.nan, dtype=float)
    gp_predictive_std_oof = np.full_like(y, np.nan, dtype=float)
    observation_std_oof = np.full_like(y, np.nan, dtype=float)
    total_predictive_std_oof = np.full_like(y, np.nan, dtype=float)
    fold_id = np.full(len(y), -1, dtype=int)
    rmse_folds, r2_folds = [], []
    for fold, (train_idx, test_idx) in enumerate(kf.split(X), start=1):
        noise_train = noise[train_idx] if noise is not None else None
        surrogate = fit_gp_surrogate(
            X[train_idx], y[train_idx], output, param_names,
            noise=noise_train, input_config=input_config,
            n_restarts_optimizer=n_restarts_optimizer,
        )
        y_pred, gp_std = surrogate.predict(X[test_idx], return_std=True)
        y_pred_oof[test_idx] = y_pred
        gp_predictive_std_oof[test_idx] = gp_std
        fold_id[test_idx] = fold

        if noise is not None:
            observation_std, total_std = combine_predictive_std(
                gp_std,
                noise[test_idx],
                gp_std_includes_observation_noise=False,
            )
        else:
            observation_std, total_std = combine_predictive_std(
                gp_std,
                gp_std_includes_observation_noise=True,
            )
        observation_std_oof[test_idx] = observation_std
        total_predictive_std_oof[test_idx] = total_std

        resid = y[test_idx] - y_pred
        rmse_folds.append(float(np.sqrt(np.mean(resid**2))))

        ss_res = np.sum(resid**2)
        ss_tot = np.sum((y[test_idx] - np.mean(y[test_idx])) ** 2)
        r2_folds.append(float(1.0 - ss_res / ss_tot) if ss_tot > 0 else float("nan"))

    result = {
        "output": output,
        "n_splits": n_splits,
        "rmse_mean": float(np.mean(rmse_folds)),
        "rmse_std": float(np.std(rmse_folds)),
        "r2_mean": float(np.mean(r2_folds)),
        "r2_std": float(np.std(r2_folds)),
    }
    if noise is not None:
        result["mean_mc_noise_std"] = float(np.mean(noise))
        result["rmse_over_mc_noise"] = result["rmse_mean"] / result["mean_mc_noise_std"]
        result["predictive_std_definition"] = (
            "sqrt(gp_latent_std^2 + known_openmc_observation_std^2)"
        )
    else:
        result["predictive_std_definition"] = (
            "gp_predictive_std including fitted WhiteKernel observation noise"
        )

    if not return_oof_details:
        return result, y_pred_oof
    return result, y_pred_oof, {
        "gp_predictive_std": gp_predictive_std_oof,
        "observation_std": observation_std_oof,
        "total_predictive_std": total_predictive_std_oof,
        "fold_id": fold_id,
        "gp_std_includes_observation_noise": noise is None,
    }
