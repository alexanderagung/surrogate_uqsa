# Last updated: 2026-07-10 19:28:28 WIB

"""Structural reliability analysis (FORM/SORM + Subset Sampling
cross-check) for the trained GP surrogate, via OpenTURNS.

Unlike Sobol/Morris/PAWN/Delta/RSA (which ask "what drives the output's
variance/distribution"), this answers a different, safety-relevant
question: "what is the probability the output crosses a given safety or
design limit, given the parameter tolerances?" -- e.g. P(k_eff > k_limit)
or P(max_ppf > ppf_limit). SALib has no equivalent of this.

FORM (First Order Reliability Method) linearizes the limit-state surface
at the "design point" (most probable failure point, found by a
constrained optimization in standardized space) and gets Pf analytically
from the resulting Hasofer-Lind reliability index beta. SORM adds a
second-order (curvature) correction. Both are approximations that can be
inaccurate if the limit-state surface is strongly nonlinear -- Subset
Sampling (a variance-reduced Monte Carlo method, efficient for rare
events) is run alongside as a cross-check that doesn't assume linearity.

The design-point search is a constrained optimization over the GP
surrogate with numerically-approximated gradients (OpenTURNS falls back
to finite differences since PythonFunction has no analytic gradient).
That can need more iterations than OpenTURNS' defaults (100
iterations / 1000 evaluations / 1e-5 constraint tolerance) to land on the
limit-state surface precisely, especially for less-smooth surrogates
(e.g. max_ppf, which is a max() over 81 mesh cells and can have mild
kinks) -- hence the more generous defaults below, plus an automatic retry
with the other solver, plus a fallback to Subset-Sampling-only instead of
crashing outright if FORM/SORM still can't converge.
"""

import numpy as np
import openturns as ot

from .config import model_sampling_config


def build_input_distribution(param_names, sampling_config):
    marginals = [
        ot.TruncatedNormal(
            sampling_config["nominal"][name],
            sampling_config["std"][name],
            sampling_config["limits"][name][0],
            sampling_config["limits"][name][1],
        )
        for name in param_names
    ]
    dist = ot.JointDistribution(marginals)
    dist.setDescription(param_names)
    return dist


def wrap_surrogate_as_ot_function(surrogate):
    n_in = len(surrogate.param_names)

    def func_sample(X):
        X = np.array(X)
        y = surrogate.predict(X)
        return y.reshape(-1, 1).tolist()

    return ot.PythonFunction(n_in, 1, func_sample=func_sample)


def _build_solver(name, starting_point, max_iterations, max_calls, constraint_error):
    solver = ot.Cobyla() if name == "cobyla" else ot.AbdoRackwitz()
    solver.setStartingPoint(starting_point)
    solver.setMaximumIterationNumber(max_iterations)
    solver.setMaximumCallsNumber(max_calls)
    solver.setMaximumConstraintError(constraint_error)
    return solver


def _run_form_sorm_with_solver(event, solver):
    form_algo = ot.FORM(solver, event)
    form_algo.run()
    form_result = form_algo.getResult()

    sorm_algo = ot.SORM(solver, event)
    sorm_algo.run()
    sorm_result = sorm_algo.getResult()
    return form_result, sorm_result


def run_form_sorm(
    surrogate,
    threshold,
    direction="greater",
    solver_name="cobyla",
    subset_sampling=True,
    max_iterations=2000,
    max_calls=5000,
    constraint_error=1e-4,
    seed=0,
):
    """direction: "greater" -> failure = {G(X) > threshold}; "less" -> failure = {G(X) < threshold}."""
    ot.RandomGenerator.SetSeed(seed)
    param_names = surrogate.param_names
    sampling_config = model_sampling_config(surrogate)
    dist = build_input_distribution(param_names, sampling_config)
    function = wrap_surrogate_as_ot_function(surrogate)

    input_rv = ot.RandomVector(dist)
    output_rv = ot.CompositeRandomVector(function, input_rv)

    comparison = ot.Greater() if direction == "greater" else ot.Less()
    event = ot.ThresholdEvent(output_rv, comparison, threshold)

    other_solver_name = "abdo_rackwitz" if solver_name == "cobyla" else "cobyla"
    form_result = sorm_result = None
    form_sorm_error = None
    solver_used = solver_name
    for name in (solver_name, other_solver_name):
        solver = _build_solver(name, dist.getMean(), max_iterations, max_calls, constraint_error)
        try:
            form_result, sorm_result = _run_form_sorm_with_solver(event, solver)
            solver_used = name
            form_sorm_error = None
            break
        except RuntimeError as exc:
            form_sorm_error = str(exc)
            print(f"[PERINGATAN] Solver '{name}' gagal konvergen ({exc}); coba solver lain.")

    result = {
        "output": surrogate.output,
        "threshold": threshold,
        "direction": direction,
        "solver_used": solver_used if form_result is not None else None,
        "form_sorm_converged": form_result is not None,
    }

    if form_result is not None:
        importance = form_result.getImportanceFactors()
        importance_dict = dict(zip(list(importance.getDescription()), [float(v) for v in importance]))

        design_point_physical = [float(v) for v in form_result.getPhysicalSpaceDesignPoint()]
        design_point_standard = [float(v) for v in form_result.getStandardSpaceDesignPoint()]

        result.update(
            {
                "beta_hasofer_lind": float(form_result.getHasoferReliabilityIndex()),
                "pf_form": float(form_result.getEventProbability()),
                "pf_sorm_breitung": float(sorm_result.getEventProbabilityBreitung()),
                "pf_sorm_hohenbichler": float(sorm_result.getEventProbabilityHohenbichler()),
                "pf_sorm_tvedt": float(sorm_result.getEventProbabilityTvedt()),
                "importance_factors": importance_dict,
                "design_point_physical": dict(zip(param_names, design_point_physical)),
                "design_point_standard_space": dict(zip(param_names, design_point_standard)),
                "design_point_sigma_from_nominal": {
                    name: (
                        design_point_physical[i] - sampling_config["nominal"][name]
                    ) / sampling_config["std"][name]
                    for i, name in enumerate(param_names)
                },
            }
        )
    else:
        result["form_sorm_error"] = form_sorm_error
        print(
            "[PERINGATAN] FORM/SORM tidak konvergen dengan kedua solver -- lanjut hanya dengan "
            "Subset Sampling. Coba naikkan --max-iterations/--max-calls, atau perlonggar "
            "--constraint-error, kalau tetap butuh hasil FORM/SORM."
        )

    if subset_sampling:
        ss_algo = ot.SubsetSampling(event)
        ss_algo.run()
        ss_result = ss_algo.getResult()
        result["pf_subset_sampling"] = float(ss_result.getProbabilityEstimate())
        result["pf_subset_sampling_cov"] = float(ss_result.getCoefficientOfVariation())

    return result
