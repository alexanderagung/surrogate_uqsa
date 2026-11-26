<!-- Last updated: 2026-10-14 05:10:22 WIB -->
# Step-by-step publication guide — English

Documentation revision: 20261014-publication-step-by-step-v2

Companion document: [Bahasa Indonesia](HOWTO_PUBLICATION_STEP_BY_STEP_ID.md).
The previous concise guide remains available as the [original HOWTO](HOWTO_PUBLICATION.md).
Update both language versions together, including the revision, commands,
folder names, and meaning of the instructions.

## 1. Purpose and starting point

This guide turns **existing research results** into figures, tables, comparison
packages, and writing context for Papers 1 and 2. It does not start a new simulation
campaign. Follow the [project README](../README.md) first for init,
import/prepare, audit, and reuse review.

The main route assumes that none, gadolinia, and erbia results are available or
accessible on one computer/server. Copies and symlinks are supported according
to the project's reuse rules. Do not write through symlinks to historical results.

There is no need to repeat OpenMC or training merely to combine compatible
publication evidence. However, compare performs new surrogate evaluations and
physics reads statepoints; neither is just a file-copy operation.

| Command | What it does | What it does not do |
|---|---|---|
| `workflow compare` | Compares surrogate responses at matched inputs | Run new paired OpenMC simulations |
| `workflow analyze --phase report` | Builds per-campaign analysis reports/visualizations | Retrain models |
| `workflow physics` | Extracts representative statepoints and creates physics plots | Run OpenMC again |
| `workflow publish` | Builds publication packages and paper_context | Write a final manuscript |

Paper 1 focuses on methodology: the none reference and a none–gadolinia
demonstration. Paper 2 focuses on absorber effectiveness: none–gadolinia–erbia
at BOL under common requirement criteria. This is not a depletion, SDM,
or safety-certification study.

## 2. Enter the project root and activate the environment

Adjust this example server location if your project is elsewhere:

```bash
cd ~/pnbp/20260911-surrogate_flexBP_reliability_pub
```

Activate the environment already used for analysis. For conda with the name
used on the laptop:

```bash
conda activate openmc-env
```

If the server uses virtualenv/openmc_env, use its activation procedure rather
than assuming the conda name above. Physics requires Python to import OpenMC
and its extraction dependencies.

The project root contains README.md, config/, workflow/, publication/,
surrogate/, and campaign_results/. Do not execute these examples from publication/.
Campaign locations come from `config/campaigns.json`: shell variables NONE_ROOT,
GD_ROOT, and ER_ROOT are unnecessary. The commands below use standard campaign
tags; adjust direct-command paths if your configuration uses different tags.

## 3. Check result readiness

```bash
python3 -m workflow status
```

This displays stored status, not a fresh audit of every file. For imported or
historical results, complete the README's audit and reuse review first.
`needs_review` requires inspection; do not approve it merely to proceed.

Evidence sources within each campaign:

| Section | Expected contents |
|---|---|
| `00_design/` | Design and sampling metadata |
| `01_openmc/` | Results/postprocessed CSVs, sampling config, statepoints for physics |
| `03_surrogate/models/` | GP/PCE models and training manifest |
| `03_surrogate/cv/` | OOF predictions, CV metrics, calibration diagnostics |
| `04_validation/` | Learning curves, repeated CV, batch holdout |
| `05_uq/mean_only/` | UQ results for the main package |
| `05_uq/with_gp_uncertainty/` | Additional Mode B results if computed |
| `06_sa/` | Morris, Sobol, additional methods, HSIC results |
| `07_reliability/` | Reliability results or execution/quality status |

Blocked/failed reliability is not a zero probability. A draft may discuss these
limitations. Mode B need not exist for every QoI to build a mean-only package.
Other missing mandatory evidence may stop a generator.

Proceed when campaign identity, paths, and result compatibility are clear.
Do not repeat init/import if the project is already configured.

## 4. Compute cross-campaign comparisons

```bash
python3 -m workflow compare --dry-run
python3 -m workflow compare
```

Dry-run only shows the plan. The actual run evaluates models at common fabrication
inputs (matched_input), according to the configured policy. This helps separate
absorber effects from unpaired input variation.

With all three campaigns, inspect `comparison.json` in:

```text
comparison_results/none_gadolinia/
comparison_results/none_gadolinia_erbia/
```

Read status, quality gates, and provisional interpretation; an existing folder
does not mean all results support reliability. If the step fails, inspect
`workflow_runs/compare_latest.json` before treating the comparison as complete.

## 5. Refresh per-campaign analysis reports

```bash
python3 -m workflow analyze --phase report --resume
```

Report assembles analysis evidence into each campaign's `08_report/`. This is
different from the publication packages organized by paper. Resume can skip work
that remains valid. Check status/logs if reporting fails; do not retrain a model
merely because one figure could not be generated.

## 6. Generate reactor-physics figures

```bash
python3 -m workflow physics --dry-run
python3 -m workflow physics
```

Physics selects the nominal-nearest sample from the CSV, reads that sample's
directory, extracts data, and generates figures. It does not run OpenMC again.
Even dry-run can detect an unavailable selected sample directory.

If the selected statepoint is missing, transfer the named sample directory from
its source server, including supporting files required by the extractor, and retry.
Do not silently substitute a different statepoint that happens to be available.

Outputs:

```text
publication_results/openmc_data/sample_selection.json
publication_results/openmc_data/<case>/
publication_results/paper_1_methodology/04_reactor_physics/
publication_results/paper_2_application/04_reactor_physics/
```

The extraction manifest is `openmc_publication_data_manifest.json`. Also inspect
`workflow_runs/physics_latest.json`. Figures depend on available tallies; a
missing tally is not a zero value. Nominal-nearest is a campaign_level comparison
of representative examples, **not matched_input**: inputs can differ between
the selected cases. State this limitation in captions/discussion.

## 7. Build the main packages for Papers 1 and 2

```bash
python3 -m workflow publish --paper both --dry-run
```

Check source roots and output paths. Dry-run does not create figures, tables,
or context. If correct, use nohup to avoid depending on the terminal connection:

```bash
mkdir -p workflow_runs/logs
nohup python3 -u -m workflow publish --paper both \
  > workflow_runs/logs/publication.log 2>&1 < /dev/null &
```

```bash
tail -f workflow_runs/logs/publication.log
```

Ctrl+C in tail stops log viewing, not the nohup process.
Wait for completion before reviewing/copying the package as a final result.
Inspect `workflow_runs/publish_latest.json` and individual generator logs
`workflow_runs/logs/publication_*.log`. Some generators can succeed while others
fail. The main log above is overwritten on rerun; archive it or change its name
to preserve history. Do not run two generators concurrently against the same
output directory.

Publish invokes build_publication, build_two_case_methodology,
build_three_case_comparison, build_paper_context, and reliability-evidence assembly.
Physics remains a separate operation in step 6; publish does not run it automatically.

## 8. Browse results by paper rather than script name

```text
publication_results/
├── paper_1_methodology/
│   ├── 01_reference_none/
│   ├── 02_two_case_none_gadolinia/
│   ├── 03_reliability_screening/
│   └── 04_reactor_physics/
├── paper_2_application/
│   ├── 01_individual_cases/
│   │   ├── none/
│   │   ├── gadolinia/
│   │   └── erbia/
│   ├── 02_three_case_comparison/
│   ├── 03_reliability_screening/
│   └── 04_reactor_physics/
├── openmc_data/
└── paper_context/
```

Paper 1: start with none validation, then the two-case demonstration of the
methodology. Paper 2: start with individual results, then the three-case
comparison of absorber effectiveness and trade-offs. Main packages separate
figures/main, figures/supplementary, and tables where the relevant generator
produces them. Not every figure belongs in the main manuscript.

Use PNG for inspection/preview and vector PDF for layout where appropriate for
the journal. Still check text size and rendering quality.

## 9. Build an additional Mode B UQ package without overwriting the main one

The main package uses `05_uq/mean_only/`. Mode B must already have been computed
and have `uq_manifest.json`; the following command only publishes those results.

```bash
python3 -m publication.build_publication \
  --models-dir campaign_results/none_direct_n2000/03_surrogate/models \
  --cv-dir campaign_results/none_direct_n2000/03_surrogate/cv \
  --uq-dir campaign_results/none_direct_n2000/05_uq/with_gp_uncertainty \
  --output-dir publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/none \
  --allow-epistemic-uq
```

This is a one-campaign supplementary example, not a full three-campaign package.
For other cases, change source and destination paths together. The flag permits
reading this UQ mode; it does not make calibration pass. Do not add only the flag
while retaining the main output-dir. Do not call all predictive uncertainty purely
epistemic when the model uses WhiteKernel. Current project reliability uses a
fixed GP mean, not posterior reliability from Mode B.

### 9.1. Individual Mode B packages for Paper 1

Run from the project root after Mode B results and uq_manifest.json are available
for none and gadolinia. This command only creates figures/tables from existing UQ
results; it does not rerun UQ or OpenMC.

```bash
for TAG in \
  none_direct_n2000 \
  gadolinia_10wt_direct_n2000
do
  CASE="${TAG%%_*}"
  ROOT="campaign_results/$TAG"

  python3 -m publication.build_publication \
    --models-dir "$ROOT/03_surrogate/models" \
    --cv-dir "$ROOT/03_surrogate/cv" \
    --uq-dir "$ROOT/05_uq/with_gp_uncertainty" \
    --output-dir "publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/$CASE" \
    --allow-epistemic-uq \
    || break
done
```

Each case is written to
publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/<case>/.

### 9.2. Individual Mode B packages for Paper 2

Use this loop for all three campaigns. Make sure tags match your configuration.

```bash
for TAG in \
  none_direct_n2000 \
  gadolinia_10wt_direct_n2000 \
  erbia_10wt_direct_n2000
do
  CASE="${TAG%%_*}"
  ROOT="campaign_results/$TAG"

  python3 -m publication.build_publication \
    --models-dir "$ROOT/03_surrogate/models" \
    --cv-dir "$ROOT/03_surrogate/cv" \
    --uq-dir "$ROOT/05_uq/with_gp_uncertainty" \
    --output-dir "publication_results/paper_2_application/05_uq_with_gp_uncertainty/$CASE" \
    --allow-epistemic-uq \
    || break
done
```

Each case is written to
publication_results/paper_2_application/05_uq_with_gp_uncertainty/<case>/.
Both loops stop at the first failure so that the error can be inspected. Producing
figures does not mean the model passes the gate; --allow-epistemic-uq is not a
quality-gate override. Preserve provisional labels where applicable.

**These loops produce individual packages, not combined cross-case figures
or mean-only versus Mode B comparisons.** Separate directories preserve the main
mean-only packages. Do not rerun into final-result folders without reviewing the
artifacts that will be updated.

### 9.3. Smoke-test combined two/three-campaign figures — mean-only

Current comparison generators read 05_uq/mean_only and check the UQ mode.
There is no option to overlay mean-only and Mode B in cross-campaign comparison
figures. Do not redirect these generators to Mode B or alter manifests to bypass
checks. That functionality requires a separate code change.

The commands below test whether existing tools generate **mean-only** comparison
figures. Use QoI whose current CV evidence passes the gate in the relevant cases;
examples reflect the last discussed results, not a guarantee of server status.
No --include-conditional or gate override is used. The 1000 matched samples and
100 bootstrap resamples are reduced for technical testing, not final publication.

Paper 1 — none and gadolinia, k_eff:

```bash
python3 -m publication.build_two_case_methodology \
  --case-a-root campaign_results/none_direct_n2000 \
  --case-b-root campaign_results/gadolinia_10wt_direct_n2000 \
  --outputs k_eff \
  --matched-samples 1000 \
  --bootstrap-resamples 100 \
  --bootstrap-max-points 500 \
  --output-dir publication_results/smoke_tests/paper_1_none_gadolinia
```

Paper 2 — none, gadolinia, erbia, two leakage QoI:

```bash
python3 -m publication.build_three_case_comparison \
  --none-root campaign_results/none_direct_n2000 \
  --gadolinia-root campaign_results/gadolinia_10wt_direct_n2000 \
  --erbia-root campaign_results/erbia_10wt_direct_n2000 \
  --outputs leakage_total_per_source radial_leakage_fraction \
  --matched-samples 1000 \
  --bootstrap-resamples 100 \
  --bootstrap-max-points 500 \
  --output-dir publication_results/smoke_tests/paper_2_three_campaigns
```

Inspect generated figures:

```bash
find publication_results/smoke_tests \
  -type f \( -name '*.png' -o -name '*.pdf' \)
```

Look for basenames fig_two_case_campaign_cdf and fig_three_case_campaign_cdf.
Open PNG/PDF files and check cases, QoI, curves, legends, and labels. Also inspect
logs and comparison manifests; file existence alone does not establish success.
The smoke_tests folder is separate from the main packages. Smaller sampling does
not reduce existing UQ CSVs or guarantee that every generator stage runs quickly.
For final analysis, use approved production settings, assess sampling/bootstrap
stability, and write to a different final-output folder.

## 10. Checklist before using artifacts in the manuscript

- Case names, QoI, units, sample counts, and settings match the actual runs.
- Learning curves come from validation, not a single final model fit.
- State the UQ mode and interval meaning; a quantile interval is not a CI for mean/Pf.
- SA identifies method and raw/surrogate source; do not equate index scales.
- Priority QoI k_eff, max_ppf, pin_ppf, axial_ppf, total_ppf_fq remain discussed
  even if provisional; conditional/rejected must not become validated by wording.
- Do not replace blocked/failed reliability with zero; complete does not mean safe.
- Physics captions identify representative samples and the comparison basis.
- Axes, legends, panels, English captions, and numbers are legible.

```bash
python3 -m workflow index
```

Open `RESULTS_INDEX.csv` to locate artifacts. The index is not a scientific
validity audit. If numbers or status change, regenerate affected packages/context;
do not update manuscript prose alone while leaving outdated tables.

## 11. Use paper_context for writing

Complete context is generated when all three roots are available. Inspect the
README, warnings, and `context_manifest.json` in `publication_results/paper_context/`.

| Material | Purpose |
|---|---|
| `common/METHODOLOGY_MASTER.md` | Shared methodology |
| `common/QUALITY_GATE_SUMMARY.csv` | Quality by campaign/QoI |
| `common/VALIDATION_AND_CALIBRATION.md` | Evaluation evidence |
| Paper folder: `CLAIM_EVIDENCE_MATRIX.csv` | Claims linked to evidence |
| Paper folder: `FIGURE_TABLE_CATALOG.csv` | Figure/table plan |

Use common plus paper_1_methodology for Paper 1, and common plus
paper_2_application for Paper 2. Upload relevant individual files and figures/tables
to separate writing workspaces. Verify that files are readable rather than assuming
the folder hierarchy is preserved.

Ask drafts to distinguish accepted, provisional, missing/failed results,
assumptions, and future work. Verify references, numbers, and interpretations.
Context is not a final manuscript. Missing source commit is an optional provenance
limitation, not an automatic invalidation of numerical results; do not claim
historical source equivalence that cannot be demonstrated.

## 12. If data are still on separate servers

On the none server, build the Paper 1 reference:

```bash
python3 -m workflow --cases none publish --paper 1
```

On the gadolinia server, an individual Paper 2 package example:

```bash
python3 -m workflow --cases gadolinia publish --paper 2
```

Use case erbia for the erbia server. Once analysis data are gathered and roots
configured centrally, follow steps 3–11. Copying figures alone is insufficient
for comparison/context generators: source models, CV, validation, UQ, SA,
metadata, and other required evidence must be available. Statepoints are needed
specifically for physics extraction. Centralization alone does not require OpenMC reruns.

## 13. Troubleshooting

| Symptom | First check / action |
|---|---|
| needs_review | Review the reuse audit; do not bypass evidence inspection |
| Missing campaign_manifest | Check configuration and README import/prepare procedure |
| Physics: selected sample unavailable | Transfer the selected sample, not an arbitrary substitute |
| Missing learning-curve figure | Check 04_validation tables/plots and generator logs |
| UQ mode mismatch | Check uq_manifest and use a separate output-dir |
| Partial package exists but command fails | Inspect publish_latest.json and individual logs |
| Reliability blocked | Document limitations; do not invent probabilities |
| Incomplete context | Read warnings and supply evidence; incomplete is not validated |

Method details: [calibration](../docs/CALIBRATION_METHOD.md),
[reliability](../docs/RELIABILITY_METHOD.md),
[reactor physics](../docs/OPENMC_PUBLICATION_METHOD.md), and
[paper context](../docs/publication/PAPER_CONTEXT_METHOD.md).

Practical sequence: **review data → compare → report → physics → publish →
inspect artifacts/context → write → scientific review and submission**.
