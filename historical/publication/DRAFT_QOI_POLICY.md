<!-- Last updated: 2026-09-11 17:48:00 WIB -->

# Draft priority-QoI policy

## Purpose

The manuscripts are still under development. Their primary scientific QoIs
are `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, and `total_ppf_fq`. The
machine-readable name `total_ppf_fq` denotes the total/separable PPF in the
dataset; the workflow does not introduce a second `total_ppf` column alias.
Omitting one of these quantities merely
because the current surrogate has not yet passed the declared quality gate
would hide the model-improvement target. Conversely, presenting it as an
accepted result would overstate the available evidence. The workflow therefore
separates draft visibility from inferential eligibility.

## Machine-readable states

- `priority_qoi`: the QoI belongs to the declared scientific priority set.
- `draft_included`: the result may appear in the working manuscript bundle.
- `inference_eligible`: the surrogate has `publication_status=accepted`.
- `provisional`: included in the draft but not inference-eligible.
- `improvement_required`: a priority QoI that still needs surrogate work.
- `global_reliability_eligible`: the stricter preflight used by reliability.

At the current `draft` stage, all available priority QoIs are included.
Accepted non-priority QoIs may be included as supporting evidence. A
non-priority conditional QoI requires the explicit `--include-conditional`
option. Rejected non-priority QoIs remain outside the publication figures.

## Required presentation

Every plot title for a non-accepted priority QoI contains
`[PROVISIONAL DRAFT]`. Tables and manifests retain the gate result and the
scope flags. Provisional numerical results may be used to diagnose the model,
plan new samples, compare candidate kernels, and prepare manuscript structure;
they must not be used for confirmatory claims, safety conclusions, or a
reliability estimate.

## Transition to the final manuscript

Before submission, each priority QoI must either:

1. pass the predeclared predictive-mean and calibration gates and be promoted
   to `inference_eligible`; or
2. remain explicitly reported as a limitation without confirmatory claims,
   with a documented author decision on whether it belongs in the final paper.

Changing `publication_status` manually is prohibited. Improve or retrain the
surrogate, regenerate OOF calibration evidence, rebuild publication bundles,
and regenerate paper context.
