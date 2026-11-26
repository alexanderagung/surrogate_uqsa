# Last updated: 2026-09-11 17:48:00 WIB

# Multi-method sensitivity analysis for publication

## Declared analytical roles

The publication workflow uses Sobol indices as the primary quantitative global
sensitivity result. Complementary methods answer different questions:

- Morris screens elementary-effect magnitude and possible nonlinearity or
  interactions.
- Borgonovo's delta measures unconditional-to-conditional distribution change
  without reducing the response to its variance.
- PAWN measures conditional-to-unconditional CDF distance and is useful for
  skewed, multimodal, or tail-sensitive responses.
- RBD-FAST estimates first-order variance effects and cross-checks Sobol `S1`.
- regional sensitivity analysis (RSA) identifies parameters that distinguish
  output regions. The publication summary ranks a parameter by its maximum
  Cramer--von Mises statistic across percentile regions; the full binwise CSV
  remains the authoritative regional evidence.
- HSIC detects general statistical dependence, including nonlinear and
  nonmonotonic relationships. `R2_HSIC` is ranked and the asymptotic p-value is
  retained as a significance diagnostic.

No single method is described as universally superior, and an SA index does
not establish physical causality.

## Quality and scope gates

Publication generators include accepted supporting QoIs and retain `k_eff`,
`max_ppf`, `pin_ppf`, `axial_ppf`, and `total_ppf_fq` as priority QoIs while
the manuscript is a draft.
A priority QoI that is not accepted is labelled `PROVISIONAL DRAFT` and is
excluded from confirmatory inference and reliability. `--include-conditional`
remains an explicit opt-in for non-priority conditional QoIs.

Individual-case tables retain shared and poison-specific inputs. Cross-case
figures compare only shared parameters. Poison concentration remains available
in the detailed individual/campaign tables and must not be silently treated as
a common input for `none`--poison comparisons.

## Raw OpenMC--surrogate agreement

Delta, PAWN, RBD-FAST, RSA, and HSIC are available from both the 2,000-point
OpenMC sample and the larger GP-mean sample. Agreement is evaluated within the
same campaign, QoI, and method using:

- Spearman rank correlation;
- leading-parameter agreement;
- top-three overlap count and Jaccard index.

Disagreement is not automatically a method failure. It triggers examination of
Monte Carlo noise, finite-sample estimator uncertainty, surrogate error,
nonlinear/nonmonotonic structure, and the distinct estimand of each method.

## Cross-method consensus

Delta, PAWN, RBD-FAST, RSA, and HSIC have different numerical scales and must
not be averaged directly. Each method is first converted to a within-method
parameter percentile rank from zero to one. The reported consensus score is
the arithmetic mean of those percentile ranks. It is a robustness summary of
driver ordering, not a new physical sensitivity index.

For cross-case plots, ranks are recomputed over shared parameters before the
consensus is formed. Tables record `method_count` so incomplete evidence cannot
silently appear as a five-method consensus.

## Generated artifacts

Individual bundles contain:

- `table_extra_sa_indices.*`;
- `table_extra_sa_raw_surrogate_agreement.*`;
- `table_extra_sa_driver_consensus.*`;
- `fig_extra_sa_raw_surrogate_agreement.*`;
- `fig_extra_sa_driver_consensus.*`.

Paper 1 and Paper 2 comparison bundles add corresponding `two_case` and
`three_case` tables and figures. Sobol--Morris artifacts are retained as a
separate primary/screening comparison.

## Recommended manuscript placement

- Main text: Sobol total-order drivers and one compact multi-method consensus
  figure.
- Validation/methodology paper: raw--surrogate agreement heatmap.
- Supplementary material: complete method-specific indices, RSA regional
  details, confidence ranges, significance values, and all QoI panels.
