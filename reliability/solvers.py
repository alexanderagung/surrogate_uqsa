# Last updated: 2026-09-11 21:32:02 WIB
"""Metode tambahan dibatasi budget dan tidak menghapus hasil Monte Carlo."""
from __future__ import annotations

import math
import numpy as np


def build_input_distribution(param_names, cfg):
    import openturns as ot
    distribution = ot.JointDistribution([
        ot.TruncatedNormal(cfg['nominal'][name], cfg['std'][name], *cfg['limits'][name])
        for name in param_names])
    distribution.setDescription(param_names)
    return distribution


def _build_solver(name, start, iterations, calls, tolerance):
    import openturns as ot
    solver = ot.Cobyla() if name == 'cobyla' else ot.AbdoRackwitz()
    solver.setStartingPoint(start)
    solver.setMaximumIterationNumber(iterations)
    solver.setMaximumCallsNumber(calls)
    solver.setMaximumConstraintError(tolerance)
    return solver


def run_method(name, model, criterion, settings, seed):
    import openturns as ot
    from surrogate.config import model_sampling_config

    calls = 0
    budget = settings["max_calls"]

    def evaluate(x):
        nonlocal calls
        calls += len(x)
        if calls > budget:
            raise RuntimeError(f"Budget evaluasi {budget} terlampaui")
        y = np.asarray(model.predict(np.asarray(x))).reshape(-1)
        if not np.isfinite(y).all():
            raise ValueError("Prediksi solver nonfinite")
        return y.reshape(-1, 1).tolist()

    ot.RandomGenerator.SetSeed(seed)
    dist = build_input_distribution(model.param_names, model_sampling_config(model))
    function = ot.PythonFunction(len(model.param_names), 1, func_sample=evaluate)
    rv = ot.CompositeRandomVector(function, ot.RandomVector(dist))
    event = ot.ThresholdEvent(rv, ot.Greater() if criterion["direction"] == "greater" else ot.Less(), criterion["threshold"])
    if name == "subset":
        algorithm = ot.SubsetSampling(event)
        algorithm.setMaximumOuterSampling(settings["max_iterations"])
        algorithm.setBlockSize(min(100, budget))
        algorithm.run()
        result = algorithm.getResult()
        values = {"pf": float(result.getProbabilityEstimate()),
                  "coefficient_of_variation": float(result.getCoefficientOfVariation())}
    else:
        solver = _build_solver(settings["solver"], dist.getMean(), settings["max_iterations"], budget, settings["constraint_error"])
        algorithm = (ot.FORM if name == "form" else ot.SORM)(solver, event)
        algorithm.run()
        result = algorithm.getResult()
        values = ({"pf": float(result.getEventProbability())} if name == "form" else
                  {"pf": float(result.getEventProbabilityBreitung()),
                   "approximation": "Breitung"})
    if not all(math.isfinite(v) for v in values.values() if isinstance(v, float)) or not 0 <= values["pf"] <= 1:
        raise ValueError("Hasil metode nonfinite atau probabilitas tidak valid")
    return {"status": "complete", "evaluations": calls, **values}


def safely_run(name, model, criterion, settings, seed):
    try:
        return run_method(name, model, criterion, settings, seed)
    except Exception as exc:
        # Exception tiap metode dicatat eksplisit, bukan diubah menjadi pf=0.
        return {"status": "failed", "error_type": type(exc).__name__, "error": str(exc)}
