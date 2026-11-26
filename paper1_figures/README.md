# Paper 1: figure and table → code map

Numbers follow the order of appearance in the manuscript. "Verified" means the published figure file
is byte-identical to the output of the generator listed; "inferred" means matched by caption and file
names only.

## Figures

| Fig. | Content | Generator | Inputs | Check |
|---|---|---|---|---|
| 1 | Quality-gated workflow flowchart | `fig1_workflow/make_flowchart_final_v2.py` | none (drawn) | inferred |
| 2 | Core loading pattern and fuel-assembly map | `notebooks/manual_openmc_model_validation.ipynb` (writes `Core_map.png`, `FA_map.png`); model in `reactor/base_model.py` | OpenMC model | inferred |
| 3 | Out-of-fold accuracy and learning curves (8 QoIs, reference) | `fig4_accuracy/figure_4_generator.ipynb` | historical `none_direct_n2000` campaign | verified |
| 4 | GP calibration diagnostics | `fig5_calibration/figure_5_generator.ipynb` | historical `none_direct_n2000` campaign | inferred (main panel file not archived next to its siblings) |
| 5 | Parameter rankings across sensitivity methods | `fig6_sensitivity/figure_6_generator.ipynb` | `publication_results/paper_1_methodology` outputs | verified |
| 6 | Propagated k_eff distributions, reference vs gadolinia | `fig7_propagated/figure_7_generator.ipynb` | historical campaigns + `02_two_case_none_gadolinia` | verified |
| 7 | Matched-input paired differences | `fig8_matched_input/figure_8_rev_generator.ipynb`; inputs rebuilt by `fig8_matched_input/reconstruct_matched_inputs.py` | historical campaigns | verified (PDF, as originally generated); regeneration tested, see below |
| 8 | Total-effect Sobol indices of k_eff, reference vs gadolinia | `fig9_sobol/figure_9_generator.ipynb` | historical campaigns | verified |

Not used in the current manuscript: sliced-LHS design figure and source-convergence (Shannon entropy)
figure (generators exist in the project archive but are not part of this release).

Upstream figure data (`publication_results/...`) are produced by `python3 -m workflow publish` (see
`publication/build_publication.py`, `build_two_case_methodology.py`, `build_three_case_comparison.py`).

### Regeneration test (Figure 7, `fig8_matched_input`)

The notebook was executed from scratch (all outputs deleted first) on a copy of the `Figure 8-rev` folder,
with matplotlib 3.10.6 (the archived figure used 3.4.2). All integrity assertions in the notebook passed
(source hashes, 20,000 unique pairs, historical statistics). Histogram, ECDF and reactivity tables are
byte-identical to the archived ones. The summary statistics and KDE agree to within 1e-13 (last-digit
float differences). The figure is visually identical; PNG/PDF are not byte-identical because of the
matplotlib version (about 1% of pixels differ, anti-aliasing and PDF font embedding).

### Workspace layout expected by the notebooks

The notebooks resolve paths relative to a workspace that contains the archived results under their
original folder names:

```
<workspace>/20260911-surrogate_flexBP_reliability_pub/publication_results/paper_1_latex/Figure N/
<workspace>/20260831-surrogate_flexBP_hybridLHS_calibrated_pub/campaign_results/<campaign>/
```

Both come from the Zenodo data archive. Run each notebook from `<workspace>`.

## Tables

| Table | Content | Code that produces / defines it | Data file | Check |
|---|---|---|---|---|
| 1 | Model specification (nominal) | `reactor/base_model.py`, `docs/REACTOR_MODEL.md` | `table_openmc_settings.*` | inferred; typeset by hand |
| 2 | Sampled inputs | `sampling/config.py`; `publication/build_publication.py` | `table_input_uncertainty.*` | inferred |
| 3 | Quantities of interest | `reactor/postprocess_statepoints.py`, `reactor/power_distribution.py` | — | inferred; typeset by hand |
| 4 | Quality-gate criteria | `config/publication.example.json` (`quality_gates`), `config/criteria.example.json` | — | inferred |
| 5 | OOF accuracy, GP vs PCE-2 | `publication/build_publication.py`; `fig4_accuracy/figure_4_generator.ipynb` | `table_surrogate_cv.*`, `figure_4_pooled_oof_metrics.csv` | inferred |
| 6 | Independent evaluation, 64 new designs | `experiments/surrogate_diagnostics/max_ppf/scripts/paired_publication.py` | its output tables | inferred |
| 7 | Quality-gate outcome, reference and gadolinia | `publication/build_two_case_methodology.py` | `table_two_case_quality.*`, `qoi_publication_gate.csv` | inferred |
| 8 | Propagated output spread (50,000 samples) | `surrogate/uq_propagation.py`, `surrogate/run_uq_propagation.py`; `publication/build_publication.py` | `table_uq_summary.*` | inferred |
| 9 | Raw–surrogate rank agreement | `fig6_sensitivity/figure_6_generator.ipynb`; `publication/extra_sa_analysis.py` | `figure_6_raw_surrogate_agreement.csv`, `table_extra_sa_raw_surrogate_agreement.*` | inferred |
| 10 | Matched-input paired differences | `publication/build_two_case_methodology.py`; `fig8_matched_input/` | `table_two_case_matched_difference.*` | inferred |

Reliability-screening tables (if cited in the text): `publication/reliability_evidence.py`,
`reliability/engine.py`.
