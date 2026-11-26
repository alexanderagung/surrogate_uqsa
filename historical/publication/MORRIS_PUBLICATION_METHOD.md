<!-- Last updated: 2026-09-11 17:48:00 WIB -->

# Morris screening in the publication workflow

## Purpose and role

The publication workflow uses Sobol indices as the primary quantitative
global sensitivity analysis and Morris elementary effects as a screening and
cross-method robustness diagnostic. Morris does not replace Sobol.

For each parameter, the executed `morris_<QoI>.csv` contains:

- `mu`: signed mean elementary effect;
- `mu_star`: mean absolute elementary effect used for influence ranking;
- `mu_star_conf`: confidence interval estimate reported by SALib;
- `sigma`: dispersion of elementary effects, which may reflect nonlinearity,
  interactions, or both.

No publication text may interpret high `sigma` as interaction alone.

## Quality eligibility

The publication generators read Morris only for QoI admitted by the same
combined surrogate gate used for UQ and Sobol:

- default supporting QoI: `publication_status=accepted`;
- draft priority QoI (`k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, and
  `total_ppf_fq`) remains visible even when non-accepted, but is labelled
  `PROVISIONAL DRAFT`;
- optional exploratory output: `accepted` plus `conditional` when
  `--include-conditional` is explicitly supplied;
- rejected non-priority QoI are excluded. Provisional priority results cannot
  support confirmatory inference or reliability.

Morris is evaluated on the trained GP mean. It therefore inherits the GP
quality limitation and is not independent validation of an inaccurate
surrogate.

## Normalization and comparison

Raw `mu_star` is retained in individual-case tables. Cross-case plots use:

`normalized_mu_star = mu_star / sum(mu_star)`

For none–gadolinia and three-case comparisons, normalization is recomputed on
the shared fabrication parameters only. `poison_concentration` remains in the
complete tables but is not forced into a comparison with the `none` campaign,
where that parameter does not exist.

Raw or normalized Morris values must not be compared across different QoI as
if they had a common physical unit. Comparisons are made within the same QoI.

## Morris–Sobol agreement

For each eligible campaign/QoI pair, the generator joins Morris and Sobol by
parameter and reports:

- Spearman correlation between `mu_star` and total-order Sobol `ST`;
- the nominal Spearman p-value as descriptive information;
- top-three overlap count and Jaccard index;
- the leading Morris and Sobol parameters;
- whether both methods identify the same top-ranked parameter.

These are diagnostics of ranking robustness. Agreement strengthens parameter
prioritization; disagreement identifies a result requiring investigation and
does not by itself invalidate either method.

## Generated artifacts

Individual campaign bundles contain:

```text
tables/table_morris_screening.{csv,md,tex}
tables/table_morris_sobol_agreement.{csv,md,tex}
figures/supplementary/sensitivity/fig_morris_screening.{png,pdf}
```

Paper 1 none–gadolinia comparison contains:

```text
tables/sensitivity/table_two_case_morris.{csv,md,tex}
tables/sensitivity/table_two_case_morris_sobol_agreement.{csv,md,tex}
figures/main/sensitivity/fig_two_case_morris_sobol_agreement.{png,pdf}
figures/supplementary/sensitivity/fig_two_case_morris_common_parameters.{png,pdf}
```

Paper 2 three-case comparison contains:

```text
tables/table_three_case_morris.{csv,md,tex}
tables/table_three_case_morris_sobol_agreement.{csv,md,tex}
figures/supplementary/fig_three_case_morris_common_parameters.{png,pdf}
figures/supplementary/fig_three_case_morris_sobol_agreement.{png,pdf}
```

All figure captions and labels generated for publication are in English, PNG
files use publication DPI, and PDF files remain vector outputs.

## Reproduction

If `process_three_campaign_analysis.py --status` reports Morris `PASS` and all
expected `06_sa/results/morris_<QoI>.csv` files exist, OpenMC, GP training,
UQ, and Morris do not need to be rerun. Rebuild only the publication bundles
and Paper Context.

If Morris evidence is missing, inspect first:

```bash
python3 process_three_campaign_analysis.py --stage morris --resume --dry-run
```

Execute the stage only if the dry-run identifies missing or stale evidence.
