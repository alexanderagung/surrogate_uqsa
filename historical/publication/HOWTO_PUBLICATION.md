<!-- Last updated: 2026-09-11 18:28:00 WIB -->
<!-- Documentation revision: 2026-09-11-02 -->

# HOWTO: publication bundle (English)

This directory produces English, journal-oriented figures and tables without
loading serialized GP/PCE objects. The authoritative inputs are CSV and JSON
files from the analysis pipeline.

## 1. Preconditions

Complete and inspect, in this order:

1. OpenMC dataset integrity (all intended iterations, no duplicate iteration,
   failed rows resolved or explicitly documented).
2. surrogate training, out-of-fold cross-validation, and GP calibration
   diagnostics;
3. directional slice holdout, repeated CV, and learning curves;
4. mean-only UQ for aleatory/input uncertainty;
5. SA using the same mean-only GP mapping;
6. reliability analysis, if a defensible limit state exists.

Do not promote a rejected QoI to a confirmatory main-paper conclusion. During
the draft stage, a rejected priority QoI may remain visible only with the
automatic `PROVISIONAL DRAFT` label. A weak surrogate is a model-quality
finding and an improvement target; use direct OpenMC confirmation, better
tally statistics, a revised QoI, more data, or an improved emulator.

Git `source_commit` metadata is optional. Its absence is not a numerical
validity issue, quality-gate failure, critical audit finding, or publication
blocker. When available it improves exact source-version traceability; when
absent, numerical assessment continues to rely on archived OpenMC inputs,
sampling configuration, integrity checks, executed settings, and analysis
manifests.

The canonical publication-output separation is:

```text
publication/output/
├── paper_1_methodology/
│   ├── 01_reference_none/
│   └── 02_two_case_none_gadolinia/
└── paper_2_application/
    ├── 01_individual_cases/{none,gadolinia,erbia}/
    └── 02_three_case_comparison/
```

Each paper root receives a checksum-bearing artifact index.

### 1.1 Select the data topology before running generators

Use exactly one of these options:

- **distributed/exchange**: analysis artifacts remain on three servers.
  Build each individual bundle, run `campaign_exchange.py pack/verify` on
  every source server, transfer the three archives, and run `assemble`;
- **centralized/direct**: all three campaign trees already reside on one
  server. Skip archive/assembly entirely and read `campaign_results/`
  directly.

Normalize both options to the following root variables. For an assembled
exchange:

```bash
export NONE_ROOT="$PWD/combined_campaigns/cases/none/campaign"
export GD_ROOT="$PWD/combined_campaigns/cases/gadolinia/campaign"
export ER_ROOT="$PWD/combined_campaigns/cases/erbia/campaign"
```

For a centralized server:

```bash
export NONE_ROOT="$PWD/campaign_results/none_direct_n2000"
export GD_ROOT="$PWD/campaign_results/gadolinia_10wt_direct_n2000"
export ER_ROOT="$PWD/campaign_results/erbia_10wt_direct_n2000"
```

Exported variables exist only in the active shell and must be set again after
the terminal closes or crashes. New centralized initialization now creates
`campaign_manifest.json` automatically. For an older tree that lacks it, run
this once:

```bash
python3 initialize_centralized_campaigns.py --root campaign_results
```

This only updates structure/metadata; it does not run OpenMC.

After these variables are defined, the Paper 1, Paper 2, reactor-physics,
and paper-context commands are identical for both options. Reliability that
is `FAILED` or unavailable may be omitted temporarily from the publication
bundle; disclose that status and do not replace it with an override. The
complete transfer and one-block centralized commands are in Section 13 of
the main README.

## 2. Generate an individual bundle

From the project root:

```bash
MODELS="$GD_ROOT/03_surrogate/models"
CV="$GD_ROOT/03_surrogate/cv"
VALIDATION="$GD_ROOT/04_validation"
UQ_MEAN="$GD_ROOT/05_uq/mean_only"
SA="$GD_ROOT/06_sa/results"
SAMPLING="$GD_ROOT/01_openmc/results/sampling_config.json"
PUB=publication/output/paper_2_application/01_individual_cases/gadolinia

python -m publication.build_publication \
  --models-dir "$MODELS" \
  --cv-dir "$CV" \
  --validation-dir "$VALIDATION" \
  --sampling-config "$SAMPLING" \
  --uq-dir "$UQ_MEAN" \
  --sa-dir "$SA" \
  --output-dir "$PUB"
```

The current manuscript stage is `draft`. Therefore `k_eff`, `max_ppf`,
`pin_ppf`, `axial_ppf`, and `total_ppf_fq` are retained as priority QoIs even
if one has not yet passed the accepted gate. Such results are automatically
labelled `PROVISIONAL DRAFT`;
they may guide model improvement but must not support confirmatory inference
or reliability. Add `--include-conditional` only for non-priority conditional
QoIs when the manuscript explicitly explains their exploratory status.

For the existing legacy-style folders, explicit paths are also accepted:

```bash
python -m publication.build_publication \
  --models-dir surrogate_models_gadolinia_10wt_direct_sliced_n2000 \
  --validation-dir augmentation_validation_gadolinia_10wt_direct_sliced_n2000 \
  --uq-dir uq_results_gadolinia_10wt_direct_sliced_n2000 \
  --sa-dir sa_results_gadolinia_10wt_direct_sliced_n2000 \
  --output-dir publication/output/paper_2_application/01_individual_cases/gadolinia_legacy_import \
  --include-conditional
```

## 3. Outputs

- `figures/main/*`: CV parity, learning curve, UQ CDF, and Sobol figures.
- `figures/supplementary/*`: CV residuals, Q–Q/PIT/coverage calibration,
  complete QoI quality gate, and directional slice-holdout diagnostics.
- every figure is exported as a 600-dpi PNG and vector PDF.
- `tables/*.csv`: authoritative, machine-readable values.
- `tables/*.md`: convenient review tables.
- `tables/*.tex`: manuscript-ready LaTeX tables.
- `tables/qoi_publication_gate.csv`: complete accept/conditional/reject audit.
- `tables/provisional_priority_qoi/table_priority_qoi_status.*`: explicit
  priority-QoI draft, inference, and improvement status.
- `publication_manifest.json`: input provenance and exact artifact inventory.

The generator creates CV parity, learning-curve, UQ CDF, Sobol, residual,
Q–Q/PIT/coverage calibration, quality-gate, and directional-holdout figures
when their upstream data are present. It also writes OpenMC settings, input
distributions, CV/calibration, UQ, and Sobol tables. Missing upstream results
are skipped and remain visible by their absence from the manifest.

## 4. Quality gates

Default GP gates are declared in `publication_config.json`:

- accepted: cross-validated R² >= 0.90 and the calibration gate passes;
- conditional: 0.60 <= cross-validated R² < 0.90, or accepted R² with
  failed/unavailable calibration;
- rejected: cross-validated R² < 0.60.

The default calibration gate requires at least 30 OOF residuals, nominal KS
`p >= 0.05`, KS `D <= 0.10`, `|mean(z)| <= 0.15`,
`0.80 <= std(z) <= 1.25`, and empirical 95% coverage between 90–98%.
The KS p-value is not interpreted alone because multiple-fold CV residuals
can be correlated. Also inspect effect size, Q–Q, PIT, coverage, NLPD, CRPS,
directional holdout, and repeated CV.

These are transparent workflow gates, not universal regulatory criteria.
Modify them only with a written scientific rationale and retain the modified
configuration with the manuscript archive.

Also inspect RMSE, RMSE/Monte-Carlo-noise, residual structure, directional
slice holdout, learning-curve plateau, and GP/PCE sensitivity agreement. R²
alone is not sufficient.

Draft visibility and inferential eligibility are deliberately separate:
`draft_included=true` keeps a priority QoI in the working paper;
`inference_eligible=true` requires accepted status; and `provisional=true`
requires visible labelling and further surrogate improvement. Reliability
continues to require `global_reliability_eligible=true`.

Pass `--cv-dir` to `run_reliability` when models and CV outputs are stored in
different directories. The runner blocks QoIs without
`global_reliability_eligible=true`. The complete method is documented in
`CALIBRATION_METHOD.md`.

## 5. Main-paper versus supplementary material

Recommended main paper:

1. reactor/core and uncertainty-input table;
2. compact surrogate validation table;
3. multi-panel CV parity for accepted QoIs and visibly provisional priority QoIs;
4. learning curves and/or directional slice holdout;
5. UQ CDF/interval figures for accepted and visibly provisional priority QoIs;
6. Sobol S1/ST figure with confidence intervals reported in the table;
7. for Paper 1, Morris–Sobol and five-method raw–surrogate rank-agreement
   diagnostics;
8. reliability curve/table only when the limit state is physically justified.

Recommended supplementary information:

- complete QoI quality-gate table, including rejected QoIs;
- residual, Q–Q/PIT/coverage calibration, and repeated-CV distributions;
- second-order Sobol heatmaps;
- per-campaign Morris screening and normalized three-case `mu_star`
  comparison;
- complete Delta, PAWN, RBD-FAST, RSA, HSIC, and raw-versus-surrogate tables;
- convergence, batch stability, and OpenMC tally-uncertainty diagnostics;
- full sampling configuration and software versions.

## 6. UQ wording

Use precise language:

- `mean_only`: uncertain inputs propagated through the GP predictive mean.
  This is the default dataset for SA and the primary physical UQ result.
- `with_gp_uncertainty`: input uncertainty plus GP predictive uncertainty.
  Report separately as an emulator-uncertainty sensitivity check.

Never place both modes in the same output directory. The UQ runner creates
`uq_manifest.json` and rejects accidental cross-mode overwrite.
Mode `with_gp_uncertainty` additionally requires every selected QoI to pass
the accepted-R² and calibration gates. Supply `--cv-dir
<campaign>/03_surrogate/cv`; any exploratory
`--allow-uncalibrated-gp-uncertainty` override is recorded in the manifest
and does not make the result publication-eligible.
The publication generator also rejects `with_gp_uncertainty` as its main UQ
input. `--allow-epistemic-uq` exists only for an explicitly labeled,
separate emulator-uncertainty bundle.

## 7. Final submission checks

Before submission:

1. verify units and English labels;
2. open every PDF and inspect fonts, clipping, legends, and color contrast;
3. confirm manuscript numbers match the CSV tables, not values copied from plots;
4. archive the design manifest, results CSV checksum, sampling configuration,
   CV report, UQ manifest, SA seeds, reliability threshold, and publication
   manifest;
5. state all exclusions and failed OpenMC samples;
6. confirm that no rejected QoI supports a principal conclusion.

## 8. Paper 1 methodology bundles

### 8.1 Build the one-case `none` reference bundle

Run the individual generator against the production `none` campaign:

```bash
python -m publication.build_publication \
  --models-dir "$NONE_ROOT/03_surrogate/models" \
  --cv-dir "$NONE_ROOT/03_surrogate/cv" \
  --validation-dir "$NONE_ROOT/04_validation" \
  --sampling-config "$NONE_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$NONE_ROOT/05_uq/mean_only" \
  --sa-dir "$NONE_ROOT/06_sa/results" \
  --output-dir publication/output/paper_1_methodology/01_reference_none
```

### 8.2 Build the `none`–gadolinia methodology demonstration

```bash
python -m publication.build_two_case_methodology \
  --case-a-root "$NONE_ROOT" \
  --case-b-root "$GD_ROOT" \
  --case-a-key none \
  --case-b-key gadolinia \
  --output-dir publication/output/paper_1_methodology/02_two_case_none_gadolinia
```

`python illustrate_two_case_comparison.py` remains a compatibility entry
point and delegates to the same implementation.

The generator uses accepted supporting QoIs plus the five priority draft QoIs
available in both campaigns. It verifies the mean-only UQ manifests, preserves
the reference campaign's parameter order, and rejects mismatched shared-input
definitions unless an explicit recorded override is supplied. Non-accepted
priority panels are provisional. It exports English 600-dpi PNG/vector PDF
figures, CSV/Markdown/LaTeX tables, and
`two_case_comparison_manifest.json`.

The campaign-level bootstrap interval quantifies finite propagated-sample
Monte Carlo error. It does not include surrogate-training, calibration, or
model-form uncertainty. The matched-input positive-difference fraction is
defined over the declared shared-input reference distribution and is not a
posterior model probability.

## 9. Paper 2 three-case application comparison

The individual `none`, gadolinia, and erbia bundles remain required. The
comparison generator adds a separate bundle and never replaces them.

Scientific interpretation is split into two scopes:

- `campaign_level`: every case retains its own prescribed uncertainty
  distribution. The no-poison case has nine uncertain inputs; gadolinia and
  erbia have ten.
- `matched_input`: all GP models are evaluated at the same nine fabrication
  inputs. Poison concentration is fixed at the nominal value for gadolinia
  and erbia. This scope better isolates the effect of burnable-poison type.

The three-case bundle uses accepted supporting QoIs plus the five priority
draft QoIs available in all cases. Non-accepted priority panels are labelled
provisional and remain outside reliability. `--include-conditional` for other
QoIs must be explicitly justified.

### 9.1 Generate each individual case first

Run `publication.build_publication` separately for `none`, gadolinia, and
erbia, using different output directories:

```bash
python -m publication.build_publication \
  --models-dir "$NONE_ROOT/03_surrogate/models" \
  --cv-dir "$NONE_ROOT/03_surrogate/cv" \
  --validation-dir "$NONE_ROOT/04_validation" \
  --sampling-config "$NONE_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$NONE_ROOT/05_uq/mean_only" \
  --sa-dir "$NONE_ROOT/06_sa/results" \
  --output-dir publication/output/paper_2_application/01_individual_cases/none

python -m publication.build_publication \
  --models-dir "$GD_ROOT/03_surrogate/models" \
  --cv-dir "$GD_ROOT/03_surrogate/cv" \
  --validation-dir "$GD_ROOT/04_validation" \
  --sampling-config "$GD_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$GD_ROOT/05_uq/mean_only" \
  --sa-dir "$GD_ROOT/06_sa/results" \
  --output-dir publication/output/paper_2_application/01_individual_cases/gadolinia

python -m publication.build_publication \
  --models-dir "$ER_ROOT/03_surrogate/models" \
  --cv-dir "$ER_ROOT/03_surrogate/cv" \
  --validation-dir "$ER_ROOT/04_validation" \
  --sampling-config "$ER_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$ER_ROOT/05_uq/mean_only" \
  --sa-dir "$ER_ROOT/06_sa/results" \
  --output-dir publication/output/paper_2_application/01_individual_cases/erbia
```

### 9.2 Generate the comparison directly from campaign roots

```bash
python -m publication.build_three_case_comparison \
  --none-root "$NONE_ROOT" \
  --gadolinia-root "$GD_ROOT" \
  --erbia-root "$ER_ROOT" \
  --output-dir publication/output/paper_2_application/02_three_case_comparison
```

Useful options:

```text
--outputs k_eff leakage_total_per_source
--matched-samples 50000
--bootstrap-resamples 2000
--include-conditional
--skip-matched-input
```

### 9.3 Generate the comparison from a configuration file

Copy and edit the example without modifying the template:

```bash
cp publication/three_case_comparison_config.example.json \
  publication/three_case_comparison_config.json

python -m publication.build_three_case_comparison \
  --config publication/three_case_comparison_config.json \
  --output-dir publication/output/paper_2_application/02_three_case_comparison
```

Relative campaign paths in the JSON are interpreted from the project root
when the command is run from the project root.

### 9.4 Comparison outputs

The additional bundle contains:

- campaign-level UQ summary and pairwise mean/median differences;
- bootstrap 95% intervals and Cohen's d for independent-distribution
  differences;
- matched-input paired summaries and probability that each difference is
  greater than zero;
- three-case CV quality matrix;
- learning-curve and Sobol comparisons;
- complete Morris tables, normalized shared-parameter `mu_star`, and
  Morris–Sobol ranking agreement;
- raw and surrogate Delta, PAWN, RBD-FAST, RSA, and HSIC tables;
- raw–surrogate rank-agreement heatmaps and five-method percentile-rank
  consensus;
- reliability comparison only when threshold and failure direction are
  identical;
- campaign-level CDF and interval figures;
- matched-input difference and scatter figures;
- `three_case_comparison_manifest.json`.

Sobol plots compare only the nine common parameters. The complete Sobol table
retains `poison_concentration` for gadolinia and erbia and flags whether each
parameter is common.
The same scope rule applies to Morris tables; raw `mu_star` is never compared
across different QoIs. See `MORRIS_PUBLICATION_METHOD.md` for the full method.
See `MULTIMETHOD_SA_PUBLICATION.md` for the complementary-method
triangulation; indices on different numerical scales are never averaged
directly.

## 10. Build a source-grounded paper context

After defining the three roots from either Option 1 or Option 2, build a
compact methodology package for the two manuscript projects:

```bash
: "${NONE_ROOT:?NONE_ROOT is not defined}"
: "${GD_ROOT:?GD_ROOT is not defined}"
: "${ER_ROOT:?ER_ROOT is not defined}"
test -f "$NONE_ROOT/campaign_manifest.json"
test -f "$GD_ROOT/campaign_manifest.json"
test -f "$ER_ROOT/campaign_manifest.json"
```

```bash
python -m publication.build_paper_context \
  --none-root "$NONE_ROOT" \
  --gadolinia-root "$GD_ROOT" \
  --erbia-root "$ER_ROOT" \
  --output-dir publication/paper_context
```

The default preflight requires each campaign to contain its canonical
manifest, sampling configuration, OpenMC result CSV, CV report, and
`05_uq/mean_only/uq_manifest.json`. Poison identities and UQ mode must agree
with their command-line slots. Use `--allow-incomplete` only to create an
early working package; every omission is retained as a warning or
`needs_confirmation`.

The output is:

```text
publication/paper_context/
├── common/
├── paper_1_methodology/
├── paper_2_application/
├── README.md
└── context_manifest.json
```

For manuscript project 1, upload `common/`, `paper_1_methodology/`, the context
README, and manifest. For Project 2, upload `common/`,
`paper_2_application/`, the README, and manifest. Review
`CLAIM_EVIDENCE_MATRIX.csv` before drafting; no `needs_confirmation` row may
be used as a factual claim until the author resolves it.

The inventory contains paths and SHA-256 values for concrete source and
campaign evidence. The package intentionally excludes OpenMC statepoints and
model binaries. The complete extraction, preflight, status, and
reproducibility method is documented in `PAPER_CONTEXT_METHOD.md`.
`common/SENSITIVITY_ANALYSIS.md` summarizes Morris and Sobol evidence for
accepted supporting QoIs and visibly provisional priority QoIs, including
rank correlation and top-three overlap.

## 11. OpenMC reactor-physics and convergence figures

### 11.1 Select representative states

Run this where the three complete campaign CSV files are available:

```bash
python select_openmc_publication_samples.py \
  --case none="$NONE_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --case gadolinia="$GD_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --case erbia="$ER_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --mode nominal-nearest \
  --output openmc_sample_selection_nominal_nearest.json
```

`nominal-nearest` minimizes standardized distance to the nominal input of
each campaign. Use `--mode matched-input` only if the campaigns were designed
with common points; the command fails explicitly when no exact shared input
exists. `--mode bounding --qoi <name> --direction min|max` is reserved for
clearly labelled bounding-state diagnostics.

### 11.2 Extract compact tables from the selected statepoints

For the distributed option, run the extractor on each OpenMC source server
and transfer the compact data to the final machine. For the centralized
option, run all three extractors on the same server. Read `sample_name` from
the selection JSON and run, for example:

```bash
python extract_openmc_publication_data.py \
  --case none \
  --sample-dir "$NONE_ROOT/01_openmc/results/<selected_sample_name>" \
  --output-dir openmc_publication_data/nominal_nearest/none
```

Repeat for gadolinia and erbia. Under the distributed option, transfer the
entire `openmc_publication_data/` directory to the final machine. Each case directory
must include `openmc_publication_data_manifest.json` plus the generated CSV
files. The manifest carries the statepoint SHA-256; no full statepoint is
needed locally after this step.

### 11.3 Add individual, two-case, and three-case figures

For an individual bundle, append the following options to
`publication.build_publication`:

```bash
  --openmc-data-dir openmc_publication_data/nominal_nearest/none \
  --case-label none \
  --openmc-selection-basis nominal-nearest
```

For Paper 1, add the two-case reactor-physics bundle after running
`publication.build_two_case_methodology`:

```bash
python -m publication.build_openmc_physics \
  --case-data none=openmc_publication_data/nominal_nearest/none \
  --case-data gadolinia=openmc_publication_data/nominal_nearest/gadolinia \
  --comparison-basis nominal-nearest \
  --output-dir publication/output/paper_1_methodology/02_two_case_none_gadolinia
```

For Paper 2:

```bash
python -m publication.build_openmc_physics \
  --case-data none=openmc_publication_data/nominal_nearest/none \
  --case-data gadolinia=openmc_publication_data/nominal_nearest/gadolinia \
  --case-data erbia=openmc_publication_data/nominal_nearest/erbia \
  --comparison-basis nominal-nearest \
  --output-dir publication/output/paper_2_application/02_three_case_comparison
```

The main figures cover Shannon entropy and generation-wise multiplication
factor, pin/axial power, neutron spectrum, neutron balance, and leakage.
Group-flux and pin diagnostics are supplementary. Solid trend curves are
batch means; the vertical boundary is read dynamically from each statepoint;
the plateau indicator is a Theil–Sen slope over the final inactive batch
means. PNG is 600 dpi and every figure also has vector PDF. Captions and the
selected-state table explicitly record the comparison basis. See
`../OPENMC_PUBLICATION_METHOD.md`.

## 12. Bilingual documentation maintenance

This English file and `HOWTO_PUBLICATION_ID.md` must be updated together.
After every edit, assign the same `Documentation revision` marker to both and
run:

```bash
python -m publication.check_howto_sync
```
