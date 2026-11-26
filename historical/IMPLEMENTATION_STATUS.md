<!-- Last updated: 2026-09-11 17:48:00 WIB -->

# Implementation Status — 20260831 flexBP calibrated + centralized OpenMC

Status: source snapshot and centralization tools implemented. Production
OpenMC runs were not launched or copied by this implementation; server ingest
and full 6.000-statepoint validation remain operational tasks.

## Isolation

- Source copied from the current working tree of
  `20260726-surrogate_flexBP_hybridLHS_pub` into this new folder as Python,
  Markdown, tests, campaign tools, surrogate code, publication code, and
  notebooks only.
- Existing OpenMC outputs, statepoints, trained models, plots, and reports were
  not duplicated.
- The 20260726 source folder was not edited.
- Full-statepoint ingest uses a separate SHA-256 manifest and basic/deep audit;
  it is intentionally different from compact `campaign_exchange.py` bundles.

## Implemented

- Central OpenMC production configuration: 30,000 particles, 160 batches,
  40 inactive batches, and 5 generations per batch (18,000,000 active
  histories per sample).
- Canonical campaign result tree plus initialization and artifact-index tools.
- Centralized initialization creates separate ingest-provenance and canonical
  campaign manifests; legacy trees can be migrated idempotently, and Paper
  Context rejects missing/duplicate roots or incomplete canonical manifests
  with actionable diagnostics.
- Separate `mean_only` and `with_gp_uncertainty` UQ modes, each with a manifest
  and cross-mode overwrite protection.
- SA and HSIC guard against accidental use of stochastic GP-uncertainty UQ
  samples.
- Categorized LHS-analysis, validation, and integrated-report plot trees.
- Learning curves and batch-holdout plots collected into the central report.
- Publication package with 600-dpi PNG, vector PDF, CSV/Markdown/LaTeX tables,
  English labels, QoI quality gates, and provenance manifest.
- Practical README plus synchronized English and Indonesian publication
  HOWTOs, with an automated revision/command parity check.
- Dual publication-ingest topology: distributed campaign exchange and direct
  centralized campaign roots converge to the same Paper 1/Paper 2,
  reactor-physics, and paper-context commands. Reliability may remain
  explicitly unavailable without blocking non-reliability publication
  artifacts.
- Additional none–gadolinia–erbia publication generator. It preserves the
  three individual bundles and separates campaign-level comparisons from
  matched-input GP comparisons.
- Publication-ready Morris screening for individual campaigns, Paper 1, and
  Paper 2, including shared-parameter normalization and Morris–Sobol rank
  agreement. Paper Context inventories Morris as executed evidence.
- Publication-ready multi-method SA triangulation (Delta, PAWN, RBD-FAST,
  RSA, HSIC), including raw--surrogate rank checks, consensus ranking,
  shared-parameter comparisons, and Paper Context traceability.
- Campaign identity is injected authoritatively into generated quality and
  validation summaries, preventing blank `case` fields from upstream CV data.
- Draft-scope policy retains `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, and
  `total_ppf_fq` as manuscript priorities, labels every non-accepted instance
  as provisional, and keeps inferential and reliability eligibility unchanged.
- Paper-aware publication layout: Paper 1 contains the one-case `none`
  reference and the `none`–gadolinia methodology demonstration; Paper 2
  contains three individual bundles and the three-case application
  comparison.
- Integrated two-case methodology generator with accepted supporting QoIs and
  explicitly provisional priority draft QoIs,
  verified mean-only UQ, shared-input compatibility audit, publication
  figures/tables, provenance manifest, and a compatibility wrapper at
  `illustrate_two_case_comparison.py`.
- Per-paper artifact indexes with stable IDs, file sizes, and SHA-256
  checksums, automatically refreshed by generators under the canonical tree.
- Calibration-aware GP quality gate using OOF standardized residuals, PIT,
  KS effect/significance diagnostics, empirical coverage, NLPD, and CRPS.
- Correct combination of latent GP and known OpenMC observation uncertainty
  for `k_eff`, without double-counting WhiteKernel noise for other QoIs.
- Reliability preflight that blocks non-eligible surrogates unless an
  explicit, recorded exploratory override is used.
- Probabilistic-UQ preflight that applies the same accuracy/calibration gate
  to every selected QoI before GP predictive uncertainty is sampled, with
  any exploratory override recorded in `uq_manifest.json`.
- Detailed calibration method in `CALIBRATION_METHOD.md`, with synchronized
  English/Indonesian publication instructions.
- Source-grounded `publication.build_paper_context` generator for two
  separate manuscript projects. It validates the three canonical campaign
  identities, primary OpenMC/CV/UQ evidence, and mean-only UQ mode; emits
  common methodology, Paper 1 and Paper 2 summaries, SHA-256 evidence
  inventory, claim-evidence matrices, figure/table catalogs, and a
  reproducibility manifest.
- Detailed generator method and preflight rules in
  `publication/PAPER_CONTEXT_METHOD.md`; generated local context is ignored
  by Git because it contains machine-specific campaign paths and hashes.
- Auditable OpenMC statepoint selection (`nominal-nearest`,
  `matched-input`, or QoI `bounding`) and server-side extraction to compact
  CSV/JSON with source checksums.
- Publication-ready reactor-physics figures for Shannon entropy and
  `k_generation`, pin/axial power, neutron spectrum and group flux, neutron
  balance, boundary leakage, and supplementary pin/flux diagnostics.
- Dynamic inactive-generation boundary, batch means, and robust Theil–Sen
  entropy plateau slope; no hard-coded generation 150 in the new workflow.
- Paper-aware OpenMC figure placement for the Paper 1 reference/two-case and
  Paper 2 individual/three-case output trees, documented in
  `OPENMC_PUBLICATION_METHOD.md`.
- Manual OpenMC validation notebook with isolated design-ID run directories,
  material/geometry/settings/tally audits, FA/core plots, guarded
  `openmc.run()`, source-convergence diagnostics, QoI extraction, and a manual
  review checklist. The notebook reuses the production model and
  post-processing functions rather than duplicating them.
- Independent non-CR engineering smoke-test notebook with all audit material,
  geometry, settings, minimum tallies, and post-processing written inline. It
  has no campaign/surrogate imports, uses fingerprinted artifact directories,
  and defaults all executable/debug/transport guards to false.
- Three-server campaign exchange utility with short per-case archive names,
  poison/UQ identity preflight, source hostname and environment provenance,
  SHA-256 inventory, safe extraction, and exact none/Gd/Er assembly.
- Explicit `nohup` procedures for long validation and GP/PCE training jobs,
  including separate logs and PID records for reconnect-safe monitoring.
- One-command three-campaign centralization orchestrator driven by a single
  local JSON configuration. It processes `none`, gadolinia, and erbia in a
  fixed order, supports metadata-only or complete statepoint transfer, checks
  design/log/results integrity, and stops on the first failed campaign.
- Optional foreground `--interactive-password` transport that strips stale
  identity/BatchMode options, delegates the hidden prompt to SSH, multiplexes
  connections per host, stores no credential, and rejects non-TTY execution.
- Three-campaign Steps 6--8 pipeline with content-based transfer-manifest
  discovery, stage-major quality gates, per-case/stage logs, `nohup` support,
  dry-run/status views, and evidence-aware resume after interruptions.
- Phase-correct derived-data gate: incomplete pre-Step-8 postprocessed/axial
  files are reported as warnings, while raw statepoint integrity remains
  mandatory; final postprocess coverage is still enforced strictly.
- Three-campaign Steps 7--12 analysis orchestrator with canonical paths,
  stage-major/fail-fast execution, phase and stage selectors, dry-run/status,
  per-case logs, timestamped run manifests, and evidence-aware resume.
- Stage-specific config, direct-input, and upstream-marker fingerprints that
  invalidate stale downstream UQ/SA/report artifacts without invalidating
  unrelated completed stages.
- Quality-gated UQ Mode B selection, explicit reliability-limit blocking, a
  validated local JSON configuration, and a dedicated Indonesian centralized
  analysis guide. The original README Steps 7--12 remain available as
  standalone/manual commands.

## Local validation

- Python compile check passes.
- All 64 unit tests pass, including transfer-manifest, centralized-statepoint,
  and three-campaign-orchestrator tests, synthetic calibration, real GP OOF uncertainty,
  calibration-gate regression, individual calibration figures, and a
  synthetic end-to-end three-case publication test. This count also includes
  UQ Mode-B preflight, two-case methodology, shared-input guard, artifact
  index, manifest-provenance regression tests, paper-context end-to-end
  generation, poison-identity rejection, and explicit incomplete-input
  override behavior.
- Campaign exchange tests cover short archive naming, source-host capture,
  statepoint exclusion, poison mismatch rejection, checksum tampering, exact
  three-case assembly, and destination overwrite protection.
- LHS analysis smoke test produces categorized tables and plots.
- Central visualizer smoke test produces categorized CV/UQ/SA plots and
  collects all legacy validation/learning-curve plots.
- Publication smoke test against the existing gadolinia result set produces
  CV parity, learning curves, UQ CDF, Sobol figures, vector/600-dpi exports,
  tables, and a publication manifest.
- Visual inspection completed for representative CV, learning-curve, and
  Sobol figures.
- Synthetic none/Gd/Er smoke test produces campaign-level and matched-input
  tables/figures, cross-case CV, learning-curve, common-parameter Sobol, and
  reliability comparisons plus a provenance manifest.
- Synthetic none/Gd two-case smoke test distinguishes draft inclusion from
  accepted inferential quality,
  campaign-level, and matched-input tables/figures plus provenance; the CDF
  and matched-difference PNGs were visually inspected for labels, clipping,
  and layout.
- Local OpenMC 0.15.3 XML generation succeeds for `none`, `gadolinia` 10 wt%,
  and `erbia` 10 wt%; all three `settings.xml` files contain 30000/160/40/5.
- The manual-validation notebook passes nbformat validation and all code cells
  compile. Its safe execution path is checked with transport disabled; no
  production calculation is launched by notebook generation.
- The standalone notebook passes nbformat validation and executes all 14 code
  cells in static-audit mode. Material, FA/core maps, boundaries, four XML
  exports/round-trips, and the 14,352-row pin map pass; executable geometry
  plots were also generated and inspected with transport disabled.
- Static-audit execution also succeeds for gadolinia 10 wt% and erbia 10 wt%
  using temporary notebook copies; no geometry-debug or transport calculation
  was launched for any poison case.
- New basic centralization audit passes against iteration 1 of the existing
  2.000-row `none` result, including design checksum, 82.000 axial rows,
  XML/HDF5 signature, and settings. Deep audit is intentionally deferred to
  the server `openmc-env`, because OpenMC is not importable from the active
  local shell used for this snapshot verification.

## Required server confirmation

Before retraining, transfer and validate all three completed campaigns using
`CENTRALIZED_OPENMC_WORKFLOW.md`. Required evidence per case is a successful
transfer verification plus basic and deep statepoint reports with
`passed=true`. The expected final inventory is 2.000 statepoints per case and
6.000 total. Do not delete source-server data before this evidence exists.

Before a new large campaign, repeat the one-sample XML check on the server,
then perform an OpenMC smoke run before submitting the full sliced campaign.

Before journal use, run the individual publication generator for all three
production campaigns, then run the three-case comparison against those
campaign roots and review its QoI eligibility table.

Existing models/CV reports generated before 2026-07-28 do not contain
calibration diagnostics and are therefore classified conditional. Retrain
the GP to regenerate `cv_report.json`, `calibration_<QoI>.json`, and enriched
`cv_predictions_<QoI>.csv` before reliability/publication use.

Before using the OpenMC figures, extract the selected production statepoint
for every campaign on a machine with OpenMC and verify the generated
`openmc_publication_data_manifest.json`.
