# Last updated: 2026-09-11 21:32:02 WIB

"""Sparse Polynomial Chaos Expansion (PCE) surrogate.

Used as a cross-check against the GP surrogate, and because Sobol indices
can be read off directly (analytically) from the fitted expansion via
chaospy's Sens_m/Sens_t, without needing a separate large Saltelli sample.

Basis size grows fast with both dimension and order: total-degree basis
cardinality is C(d+order, order). Paper 1 has d=9 without poison and d=10
with gadolinia/erbia (fabrication parameters only -- mod_temp/fuel_temp/
water_pressure are fixed at nominal in reactor/run_lhs.py and reserved for the
depletion-coupled Paper 2 study, see config.py's module docstring). At
d=9/10 and order=2 give 55/66 terms, comfortably below N ~ 200 training
samples. Raising d=10 to order=3 gives 286 terms, so check CV rmse_mean/r2_mean
this produces (see train_surrogates.py) before trusting it, and don't raise
`order` further without either increasing N_train or explicitly verifying
CV accuracy stays acceptable.
"""

import chaospy as cp
import numpy as np
from sklearn.linear_model import LassoLarsCV
from sklearn.model_selection import KFold

from .config import legacy_sampling_config


def build_joint_distribution(param_names, sampling_config=None):
    config = sampling_config or legacy_sampling_config(param_names)
    dists = [
        cp.TruncNormal(
            lower=config["limits"][name][0],
            upper=config["limits"][name][1],
            mu=config["nominal"][name],
            sigma=config["std"][name],
        )
        for name in param_names
    ]
    return cp.J(*dists)


def fit_pce_surrogate(X, y, param_names, order=2, sampling_config=None):
    if len(y) < 2:
        raise ValueError("PCE memerlukan minimal dua sampel training.")
    joint = build_joint_distribution(param_names, sampling_config=sampling_config)
    expansion = cp.generate_expansion(order, joint)
    # chaospy expects samples as columns: shape (num_vars, num_samples).
    # fit_intercept=False: the expansion's constant term already acts as
    # the intercept, and chaospy.fit_regression requires this to be off.
    surrogate = cp.fit_regression(
        expansion,
        X.T,
        y,
        model=LassoLarsCV(cv=min(5, len(y)), fit_intercept=False),
    )
    return surrogate, joint


def predict_pce(surrogate, X):
    return cp.call(surrogate, X.T)


def sobol_indices_from_pce(surrogate, joint, param_names):
    """Returns (first_order, second_order):
    - first_order: {name: {"S1": ..., "ST": ...}}
    - second_order: {(name_i, name_j): S2} for i < j, from chaospy's
      Sens_m2 (a full symmetric (d, d) matrix; only the upper triangle is
      kept here to match SALib's convention in run_sobol.py).
    """
    names = param_names
    try:
        s1 = cp.Sens_m(surrogate, joint)
        st = cp.Sens_t(surrogate, joint)
        s2 = cp.Sens_m2(surrogate, joint)
    except TypeError as exc:
        # Hit during testing: numpoly's numpy.reshape(..., shape=...) call
        # inside cp.Sens_m/Sens_t/Sens_m2 only works with numpy versions
        # that accept `shape` as a reshape keyword. If this fires, pin a
        # numpy/numpoly/chaospy combination that's actually compatible
        # (check the currently installed `numpoly.__version__` against
        # what chaospy requires), or skip this function and compute Sobol
        # indices from the PCE the same way run_sobol.py does for the GP:
        # sample with SALib and call `predict_pce` on the samples.
        raise RuntimeError(
            "cp.Sens_m/Sens_t/Sens_m2 failed, likely a numpy/numpoly version "
            "mismatch (see comment above). Verify your numpy/numpoly/"
            "chaospy versions, or fall back to SALib + predict_pce()."
        ) from exc

    first_order = {name: {"S1": float(s1[i]), "ST": float(st[i])} for i, name in enumerate(names)}
    second_order = {
        (names[i], names[j]): float(s2[i, j])
        for i in range(len(names))
        for j in range(i + 1, len(names))
    }
    return first_order, second_order


def cross_validate_pce(
    X, y, param_names, order=2, k=5, random_state=0, sampling_config=None
):
    """Returns (summary, y_pred_oof) -- see cross_validate_gp for the
    out-of-fold prediction convention."""
    n_splits = min(k, len(X))
    kf = KFold(n_splits=n_splits, shuffle=True, random_state=random_state)

    y_pred_oof = np.full_like(y, np.nan, dtype=float)
    rmse_folds, r2_folds = [], []
    for train_idx, test_idx in kf.split(X):
        surrogate, _ = fit_pce_surrogate(
            X[train_idx], y[train_idx], param_names, order=order,
            sampling_config=sampling_config,
        )
        y_pred = predict_pce(surrogate, X[test_idx])
        y_pred_oof[test_idx] = y_pred

        resid = y[test_idx] - y_pred
        rmse_folds.append(float(np.sqrt(np.mean(resid**2))))

        ss_res = np.sum(resid**2)
        ss_tot = np.sum((y[test_idx] - np.mean(y[test_idx])) ** 2)
        r2_folds.append(float(1.0 - ss_res / ss_tot) if ss_tot > 0 else float("nan"))

    summary = {
        "order": order,
        "n_splits": n_splits,
        "rmse_mean": float(np.mean(rmse_folds)),
        "rmse_std": float(np.std(rmse_folds)),
        "r2_mean": float(np.mean(r2_folds)),
        "r2_std": float(np.std(r2_folds)),
    }
    return summary, y_pred_oof
