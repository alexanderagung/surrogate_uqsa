# Last updated: 2026-07-10 19:33:03 WIB

"""Reactivity feedback coefficients (moderator temperature coefficient,
Doppler/fuel temperature coefficient) derived from the trained k_eff GP
surrogate.

Scope note: this module belongs to the Paper 2 (depletion-coupled) pipeline
-- it requires mod_temp and fuel_temp among the surrogate's trained inputs,
which Paper 1's fabrication-only configuration intentionally excludes. See
run_reactivity_coefficients.py's docstring.

Now that mod_temp and fuel_temp are surrogate inputs, dk_eff/dT is just a
local derivative of the surrogate -- no extra OpenMC runs needed. Computed
via central finite differences on the surrogate (simple and robust; avoids
hand-deriving the Matern kernel's analytic gradient).

These coefficients are a standard inherent-safety check in reactor physics:
a negative coefficient means a temperature rise reduces reactivity (negative
feedback, self-stabilizing); a positive coefficient is a safety concern.
Regulators typically expect the moderator temperature coefficient to stay
negative across the whole operating range, not just at the nominal point --
hence sweep_coefficient() below, not just a single point estimate.

Caveat: the finite difference here is taken on the GP *mean* prediction
only, and the underlying training data has no correlated/same-seed sampling
between perturbed points (each LHS training run is an independent OpenMC
seed) -- so this does not benefit from the MC-noise cancellation a
dedicated paired +/-dT run would give. Treat results near a sign change as
a screening signal, not a final safety qualification: cross-check with a
direct paired OpenMC run (same seed, +/-dT) at any suspicious point before
citing it as a safety claim.
"""

import numpy as np

from .config import model_sampling_config


def _point_array(param_names, sampling_config, overrides=None):
    overrides = overrides or {}
    return np.array([
        overrides.get(name, sampling_config["nominal"][name])
        for name in param_names
    ])


def finite_diff_derivative(surrogate, param_name, eval_point=None, rel_step=0.005):
    """d(surrogate output)/d(param_name) at eval_point (default: all params
    at nominal), via central finite differences. rel_step is the
    perturbation size as a fraction of the parameter's full LIMITS range."""
    param_names = surrogate.param_names
    sampling_config = model_sampling_config(surrogate)
    idx = param_names.index(param_name)
    x0 = (
        eval_point if eval_point is not None
        else _point_array(param_names, sampling_config)
    )

    lo, hi = sampling_config["limits"][param_name]
    h = rel_step * (hi - lo)

    x_plus = x0.copy()
    x_minus = x0.copy()
    x_plus[idx] += h
    x_minus[idx] -= h

    y_plus = surrogate.predict(x_plus.reshape(1, -1))[0]
    y_minus = surrogate.predict(x_minus.reshape(1, -1))[0]
    return float((y_plus - y_minus) / (2 * h))


def sweep_coefficient(surrogate, param_name, n_points=21, eval_point=None):
    """Evaluate k_eff (or whatever `surrogate` predicts) across param_name's
    full LIMITS range, holding every other parameter at eval_point (default:
    nominal). Returns a dict with the swept values, the surrogate output at
    each, and the *local* slope (numerical gradient of the curve) so a sign
    change across the range -- not just at the nominal point -- can be
    caught.
    """
    param_names = surrogate.param_names
    sampling_config = model_sampling_config(surrogate)
    idx = param_names.index(param_name)
    base = (
        eval_point if eval_point is not None
        else _point_array(param_names, sampling_config)
    )

    lo, hi = sampling_config["limits"][param_name]
    values = np.linspace(lo, hi, n_points)
    X = np.tile(base, (n_points, 1))
    X[:, idx] = values

    y = surrogate.predict(X)
    slope = np.gradient(y, values)

    return {
        "parameter": param_name,
        "values": values.tolist(),
        "output": y.tolist(),
        "local_slope": slope.tolist(),
        "sign_consistent": bool(np.all(slope <= 0) or np.all(slope >= 0)),
    }


def compute_reactivity_coefficients(surrogate, eval_point=None, n_sweep_points=21):
    """Point derivatives (at eval_point, default nominal) and full sweeps
    for the moderator temperature coefficient (MTC, d k_eff/d mod_temp) and
    the Doppler/fuel temperature coefficient (FTC, d k_eff/d fuel_temp)."""
    mtc_point = finite_diff_derivative(surrogate, "mod_temp", eval_point=eval_point)
    ftc_point = finite_diff_derivative(surrogate, "fuel_temp", eval_point=eval_point)

    mtc_sweep = sweep_coefficient(surrogate, "mod_temp", n_points=n_sweep_points, eval_point=eval_point)
    ftc_sweep = sweep_coefficient(surrogate, "fuel_temp", n_points=n_sweep_points, eval_point=eval_point)

    return {
        "mtc_per_K_at_nominal": mtc_point,
        "ftc_per_K_at_nominal": ftc_point,
        "mtc_negative_across_range": mtc_sweep["sign_consistent"] and mtc_sweep["local_slope"][0] <= 0,
        "ftc_negative_across_range": ftc_sweep["sign_consistent"] and ftc_sweep["local_slope"][0] <= 0,
        "mtc_sweep": mtc_sweep,
        "ftc_sweep": ftc_sweep,
    }
