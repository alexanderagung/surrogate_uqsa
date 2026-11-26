"""HSIC (Hilbert-Schmidt Independence Criterion) global sensitivity
analysis via OpenTURNS.

Detects ANY statistical dependence between an input and the output --
linear, nonlinear, non-monotonic, whatever -- unlike Sobol (variance-based
only) or even PAWN/Delta (CDF/distribution-based but still limited to
specific statistics). Not available in SALib. Comes with a proper
significance test (asymptotic p-value per parameter), which none of the
other SA methods in this pipeline provide directly.
"""

import numpy as np
import openturns as ot


def run_hsic(X, y, param_names, estimator="U"):
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float).reshape(-1, 1)

    X_sample = ot.Sample(X)
    X_sample.setDescription(param_names)
    y_sample = ot.Sample(y)

    covariance_models = []
    for i in range(X.shape[1]):
        xi = X_sample.getMarginal(i)
        std = xi.computeStandardDeviation()[0]
        cov = ot.SquaredExponential(1)
        cov.setScale([std if std > 0 else 1.0])
        covariance_models.append(cov)

    y_std = y_sample.computeStandardDeviation()[0]
    cov_y = ot.SquaredExponential(1)
    cov_y.setScale([y_std if y_std > 0 else 1.0])
    covariance_models.append(cov_y)

    estimator_type = ot.HSICUStat() if estimator == "U" else ot.HSICVStat()
    hsic = ot.HSICEstimatorGlobalSensitivity(covariance_models, X_sample, y_sample, estimator_type)

    return {
        "parameter": list(param_names),
        "R2_HSIC": [float(v) for v in hsic.getR2HSICIndices()],
        "HSIC": [float(v) for v in hsic.getHSICIndices()],
        "p_value_asymptotic": [float(v) for v in hsic.getPValuesAsymptotic()],
    }
