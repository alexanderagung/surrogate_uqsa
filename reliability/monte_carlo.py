# Last updated: 2026-09-11 21:32:02 WIB
"""Screening iid Monte Carlo, margin, dan interval binomial eksak."""
from __future__ import annotations

import numpy as np
from scipy.stats import beta


def event_summary(y, threshold, direction="greater", confidence=0.95,
                  max_interval_width=None, target_pf=None):
    y = np.asarray(y, dtype=float).reshape(-1)
    if not y.size or not np.isfinite(y).all() or not np.isfinite(threshold):
        raise ValueError("Prediksi/threshold kosong atau nonfinite")
    if direction not in {"greater", "less"} or not 0 < confidence < 1:
        raise ValueError("Direction atau confidence tidak valid")
    margin = threshold - y if direction == "greater" else y - threshold
    failures, n = int(np.count_nonzero(margin < 0)), int(y.size)
    alpha = 1 - confidence
    lower = 0.0 if failures == 0 else float(beta.ppf(alpha / 2, failures, n - failures + 1))
    upper = 1.0 if failures == n else float(beta.ppf(1 - alpha / 2, failures + 1, n - failures))
    lower_one = 0.0 if failures == 0 else float(beta.ppf(alpha, failures, n - failures + 1))
    upper_one = 1.0 if failures == n else float(beta.ppf(confidence, failures + 1, n - failures))
    decision = "not_assessed_no_target_pf"
    if target_pf is not None:
        if not 0 < target_pf < 1:
            raise ValueError("target_pf harus di antara 0 dan 1")
        decision = ("meets_target_on_surrogate" if upper_one <= target_pf else
                    "exceeds_target_on_surrogate" if lower_one > target_pf else "inconclusive")
    if max_interval_width is not None and not 0 < max_interval_width < 1:
        raise ValueError("max_interval_width harus di antara 0 dan 1")
    return {
        "n": n, "failures": failures, "equal_to_threshold": int(np.count_nonzero(margin == 0)),
        "pf_estimate": failures / n, "confidence": confidence,
        "ci_two_sided": [lower, upper], "lower_one_sided": lower_one,
        "upper_one_sided": upper_one, "interval_method": "Clopper-Pearson",
        "event_status": "zero_observed" if failures == 0 else "all_observed" if failures == n else "mixed_observed",
        "boundary_existence": "not_determined",
        "precision_status": "not_requested" if max_interval_width is None else
                            "sufficient" if upper - lower <= max_interval_width else "insufficient",
        "engineering_decision": decision, "target_pf": target_pf,
        "margin_quantiles": dict(zip(["q01", "q05", "q50", "q95", "q99"],
                                     map(float, np.quantile(margin, [.01, .05, .5, .95, .99])))),
        "output_mean": float(np.mean(y)), "output_min": float(np.min(y)), "output_max": float(np.max(y)),
        "uncertainty_scope": "IID sampling error of the fixed GP predictive mean only; excludes surrogate error, nuclear-data error, and model discrepancy.",
    }


def predict_batched(model, x, batch_size=512):
    if batch_size < 1:
        raise ValueError("batch_size harus positif")
    values = []
    for start in range(0, len(x), batch_size):
        block = np.asarray(model.predict(x[start:start + batch_size]), dtype=float).reshape(-1)
        if block.size != len(x[start:start + batch_size]) or not np.isfinite(block).all():
            raise ValueError("Shape atau nilai prediksi GP tidak valid")
        values.append(block)
    return np.concatenate(values)
