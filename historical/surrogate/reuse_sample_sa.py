"""Sensitivity analysis methods that work on ANY given (X, Y) sample pair --
unlike Sobol (needs a Saltelli design) or Morris (needs an OAT trajectory
design), these can be computed from a plain random/LHS sample, including
the ~200 actual OpenMC training runs directly.

Because of that, run_extra_sa.py can run each of these in two modes:
- "raw": directly on the actual OpenMC training samples -- no surrogate
  involved at all, so zero risk of surrogate bias, but N is small (~200),
  so results are noisier (RSA and PAWN in particular want many samples per
  bin/conditioning interval to be reliable).
- "surrogate": on a large sample evaluated through the trained GP surrogate
  (reusing run_uq_propagation.py's output when available) -- much smoother
  and better resolved, but inherits whatever surrogate error exists.

Methods (all from SALib):
- RBD-FAST: first-order variance-based index, essentially a cheap
  Sobol-S1-equivalent estimated via Fourier analysis of the output ranked
  by each input column. Good cross-check against the Saltelli-based Sobol
  S1 already computed in run_sobol.py, from a completely different
  estimator.
- Delta (moment-independent / Borgonovo's delta): measures how much a
  parameter changes the *entire output distribution*, not just its
  variance -- catches shape/tail effects a pure variance-based index
  (Sobol, RBD-FAST) can miss.
- PAWN: CDF/Kolmogorov-Smirnov-based moment-independent index -- a more
  modern, distribution-free alternative to Delta, robust at low sample
  sizes and for skewed/multi-modal outputs.
- RSA (Regional SA / Monte Carlo filtering): splits the output into
  percentile bins and asks "which parameter's distribution differs most
  between this output region and the rest?". Directly answers
  safety-relevant questions like "what drives k_eff toward the high
  tail?", not just "what drives k_eff's variance?".
"""

from SALib.analyze import delta, pawn, rbd_fast, rsa


def run_rbd_fast(problem, X, y, seed=0):
    return rbd_fast.analyze(problem, X, y, seed=seed)


def run_delta(problem, X, y, seed=0, num_resamples=100):
    return delta.analyze(problem, X, y, seed=seed, num_resamples=num_resamples)


def run_pawn(problem, X, y, seed=0, s=10):
    return pawn.analyze(problem, X, y, S=s, seed=seed)


def run_rsa(problem, X, y, bins=10, target="Y"):
    return rsa.analyze(problem, X, y, bins=bins, target=target)
