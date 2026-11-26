<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Publication HOWTO — English

Documentation revision: 20260911-streamlined-v2

## 1. Prerequisites and scope

Run from the project root. Complete init, import/prepare, audit and review
as described in README. Paths come from config/campaigns.json; no ROOT shell
variables are needed. Review dataset/design/sampling metadata, training/CV,
both UQ modes and SA before building a publication package.

Draft priorities are k_eff, max_ppf, pin_ppf, axial_ppf and total_ppf_fq.
Conditional/rejected QoI remain provisional; do not relax quality gates to
promote them. Global quality does not guarantee local accuracy near a limit
state. Blocked/failed reliability remains a stated limitation, not evidence.

Paper 1 demonstrates the methodology using reference none and none–gadolinia.
Paper 2 assesses BOL absorber effectiveness/robustness against common
requirements. Neither evaluates depletion, SDM or full-cycle operation.
See docs/RELIABILITY_METHOD.md.

## 2. Centralized route (also after merging standalone data)

```bash
python3 -m workflow status
python3 -m workflow compare
python3 -m workflow analyze --phase report --resume
python3 -m workflow physics --dry-run
python3 -m workflow physics
python3 -m workflow publish --paper both --dry-run
mkdir -p workflow_runs/logs
nohup python3 -u -m workflow publish --paper both \
  > workflow_runs/logs/publication.log 2>&1 < /dev/null &
```

Wait for nohup to finish and inspect publication.log and manifests. Compare
produces none_gadolinia and none_gadolinia_erbia. Physics reads available
nominal-nearest statepoints without running OpenMC. If a selected statepoint
is missing, obtain it or document the missing plot; never silently substitute
another sample. Nominal-nearest is campaign_level, not matched_input.

## 3. Two UQ modes: never overwrite

Main results use 05_uq/mean_only to compare input-induced variation of the
surrogate mean. with_gp_uncertainty uses calibration-eligible QoI only.
Use a different directory for supplementary epistemic bundles, e.g. one case:

```bash
python3 -m publication.build_publication \
  --models-dir campaign_results/none_direct_n2000/03_surrogate/models \
  --cv-dir campaign_results/none_direct_n2000/03_surrogate/cv \
  --uq-dir campaign_results/none_direct_n2000/05_uq/with_gp_uncertainty \
  --output-dir publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/none \
  --allow-epistemic-uq
```

Do not just append --allow-epistemic-uq without changing output-dir.
This package supplements rather than replaces the main bundle. Mode metadata
must be present in uq_manifest.json. Reliability uses fixed predictive mean
and MC sampling intervals, not GP posterior reliability. Eligibility uses
global_reliability_eligible and diagnostics in docs/CALIBRATION_METHOD.md.

## 4. Output layout and checks

- publication_results/paper_1_methodology/01_reference_none/
- publication_results/paper_1_methodology/02_two_case_none_gadolinia/
- publication_results/paper_2_application/01_individual_cases/<case>/
- publication_results/paper_2_application/02_three_case_comparison/
- Each paper: 03_reliability_screening/ and 04_reactor_physics/.
- publication_results/openmc_data/<case>/ contains extracted small tables
  and openmc_publication_data_manifest.json.
- publication_results/paper_context/{common,paper_1_methodology,paper_2_application}/.
- RESULTS_INDEX.csv and paper_1_artifact_index.csv/paper_2_artifact_index.csv.

Generators provide publication-resolution PNG and vector PDF according to
the style configuration; figure labels and captions are English. Visually
check axes, units, case labels, intervals, sources and provisional labels.
Learning curves come from 04_validation/plots/learning_curve and validation
tables, not a single final training. SA includes Morris, Sobol, Borgonovo
delta, PAWN, RBD-FAST, RSA and HSIC; their scales are not interchangeable.

## 5. Standalone and manuscript drafting

`python3 -m workflow --cases none publish --paper 1` builds a one-case
reference. `--cases gadolinia publish --paper 2` builds an individual bundle.
Build comparisons and full context after centralizing all three campaigns.
Merging evidence does not require rerunning OpenMC or training.

```bash
python3 -m workflow index
python3 -m workflow status
python3 -m publication.check_howto_sync
```

Upload individual files from common/ and the selected paper folder to the manuscript project;
do not assume a project source preserves folder hierarchy. Request a draft
that separates accepted, provisional, missing/failed results, assumptions and
future work. Missing source commit is optional provenance information, not a
critical finding invalidating numerical results.
Method documentation: docs/publication/PAPER_CONTEXT_METHOD.md.

## 6. Scientific generators behind the CLI

workflow publish invokes publication.build_publication,
publication.build_two_case_methodology, publication.build_three_case_comparison,
and publication.build_paper_context. Physics uses reactor.select_samples
(nominal_nearest logic), reactor.extract_publication and
publication.build_openmc_physics. See docs/OPENMC_PUBLICATION_METHOD.md.
The two_case_comparison_manifest.json records the comparison basis.

Update this HOWTO and the Indonesian version together. The checker verifies
revision, command blocks and anchors; semantic parity still needs human review.
