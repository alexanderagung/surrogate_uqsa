# Last updated: 2026-09-11 21:32:02 WIB

"""Monte Carlo uncertainty propagation through a trained surrogate.

surrogate/analyze_lhs.py summarizes the ~200 raw OpenMC training samples.
This instead propagates the truncnorm input distributions through the
(cheap) surrogate with many more samples, giving a much better resolved
output distribution and percentile estimates than 200 OpenMC runs alone
can support.
"""

import numpy as np
from scipy.stats import truncnorm

from .config import legacy_sampling_config, model_sampling_config


def sample_inputs(param_names, n, seed=0, sampling_config=None):
    """Sample `n` points from the truncnorm distribution of each parameter
    in `param_names`, using the same bounds/nominal/std as reactor/run_lhs.py."""
    rng = np.random.default_rng(seed)
    config = sampling_config or legacy_sampling_config(param_names)
    X = np.empty((n, len(param_names)))
    for i, name in enumerate(param_names):
        lo, hi = config["limits"][name]
        nominal = config["nominal"][name]
        std = config["std"][name]
        a = (lo - nominal) / std
        b = (hi - nominal) / std
        X[:, i] = truncnorm.rvs(
            a, b, loc=nominal, scale=std, size=n, random_state=rng
        )
    return X


def propagate(surrogate, n=20000, seed=0, include_surrogate_uncertainty=False):
    """Sample inputs and evaluate the surrogate.

    include_surrogate_uncertainty=True draws each output from
    N(mean, std) using the GP's own predictive std instead of just the
    mean prediction -- a more honest propagation that also reflects the
    surrogate's epistemic uncertainty, not just parameter uncertainty.
    Only meaningful for a GP surrogate (predict(..., return_std=True)).
    """
    X = sample_inputs(
        surrogate.param_names,
        n,
        seed=seed,
        sampling_config=model_sampling_config(surrogate),
    )
    if include_surrogate_uncertainty:
        mean, std = surrogate.predict(X, return_std=True)
        rng = np.random.default_rng(seed + 1)
        y = rng.normal(mean, std)
    else:
        y = surrogate.predict(X)
    return X, y
