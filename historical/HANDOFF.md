<!-- Last updated: 2026-09-11 17:48:00 WIB -->

# Handoff — 20260831 flexBP calibrated + centralized OpenMC

Authoritative implementation folder:
`20260831-surrogate_flexBP_hybridLHS_calibrated_pub`.

Immediate source snapshot:
`20260726-surrogate_flexBP_hybridLHS_pub`.

Start with `CENTRALIZED_OPENMC_WORKFLOW.md` for the three completed campaigns.
Run `initialize_centralized_campaigns.py`, create source-side transfer
manifests, and fill one private `centralization_sources.json`. The recommended
`centralize_three_campaigns.py --component all` invocation then transfers all
three campaigns sequentially with resumable `rsync`; require its checksum
verification plus basic/deep audit PASS before retraining. Use `--component
metadata` when results/statepoints are already centralized. `README.md`
remains the full analysis and publication guide.

The centralized initializer now writes both `centralization_manifest.json`
for ingest provenance and canonical `campaign_manifest.json` for downstream
analysis/publication. Re-running it migrates legacy centralized trees without
rerunning OpenMC. Paper-context preflight reports unset/duplicate roots and
all missing canonical manifests before evidence extraction.

SSH key remains the recommended unattended mode. If unavailable, run the same
orchestrator in the foreground with `--interactive-password`. The credential
is handled only by SSH and never stored; this mode intentionally rejects
`nohup`/non-TTY stdin.

After all transfers finish, run `process_centralized_campaigns.py --resume`
once under `nohup` for Steps 6--8. It covers all canonical cases, discovers
transfer manifests by payload identity, and writes separate verify/basic/deep/
postprocess logs. Do not replace its evidence-aware resume with a hand-written
loop that skips gates only because a file happens to exist.
Incomplete derived axial/postprocessed CSV is a pre-Step-8 warning, not a raw
statepoint audit failure. Completion is enforced after postprocessing by the
2,000-iteration/82,000-axial-row gate; use the validator's strict flag only
after that stage.

Setelah status Steps 6--8 adalah PASS untuk ketiga case, lanjutkan dengan
`CENTRALIZED_ANALYSIS_WORKFLOW.md` dan
`process_three_campaign_analysis.py`. Jalankan fase `pretrain`, `training`,
`uq_sa`, `reliability`, lalu `report` secara terpisah di bawah `nohup` agar
tersedia checkpoint review ilmiah. Script menetapkan seluruh case/tag/path
secara kanonik, tidak mencampur surrogate lintas-poison, dan hanya melewati
stage pada `--resume` jika command, konfigurasi stage, fingerprint input/
dependency, serta evidence masih sah. Salin
`analysis_pipeline_config.example.json` menjadi file lokal
`analysis_pipeline_config.json`; isi limit reliability eksplisit sebelum fase
tersebut. README Steps 7--12 tetap merupakan referensi standalone/manual.

Important safeguards:

- Publication SA uses Sobol as the primary variance-based result and Morris
  as screening/rank-robustness evidence with explicit QoI scope. Cross-case Morris plots
  normalize `mu_star` on shared parameters; inspect
  `publication/MORRIS_PUBLICATION_METHOD.md` before manuscript use.
- Complementary publication SA includes Delta, PAWN, RBD-FAST, RSA, and HSIC
  with raw OpenMC--surrogate rank agreement and percentile-rank consensus.
  Cross-case figures use shared parameters. In the current draft,
  `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, and `total_ppf_fq` remain visible
  when non-accepted but carry a `PROVISIONAL DRAFT` label and remain ineligible
  for reliability.

- Never combine none/Gd/Er rows into one training CSV or one surrogate.
- Preserve the July OpenMC provenance separately from the August analysis
  provenance in every report.
- `campaign_exchange.py` excludes HDF5 by design and is not the statepoint
  centralization mechanism.
- Keep source-server payloads until SHA-256 and all 6.000 deep checks pass.

- OpenMC run settings come only from `simulation_config.py`.
- Keep UQ input-only results in `05_uq/mean_only`.
- Keep GP-uncertainty-inclusive results in
  `05_uq/with_gp_uncertainty`.
- Pass `--cv-dir` when running UQ `with_gp_uncertainty`; it blocks any
  selected QoI that has not passed the accuracy/calibration gate and records
  the preflight in `uq_manifest.json`.
- Point SA/HSIC to `mean_only`; the scripts reject the other mode by default.
- Do not draw primary conclusions from QoIs marked `rejected` in
  `qoi_publication_gate.csv`.
- Retrain legacy GP/CV outputs so every QoI has `calibration_<QoI>.json`;
  R² accepted without calibration is intentionally downgraded to conditional.
- Pass `--cv-dir` to `surrogate.run_reliability`; it enforces
  `global_reliability_eligible` unless an explicit recorded override is used.
- Run slice writers sequentially when they share one results CSV.
- Use `notebooks/manual_openmc_model_validation.ipynb` for manual model QA.
  It writes only to ignored `notebook_runs/<design_id>/`, defaults to
  `RUN_OPENMC=False`, and must use the `openmc-env` kernel. Treat
  `quick_check` QoI as diagnostic only; use `production` for interpretable
  results. The full-core result is `k_eff`, not `k_inf`.
- Use
  `notebooks/standalone_openmc_audit/manual_openmc_noncr_engineering_smoke_test.ipynb`
  for an independent inline engineering smoke test. It is deliberately
  detached from campaign/UQ code, defaults all three execution guards to
  false, and writes only to ignored fingerprinted artifact directories.
  Treat model drift against `base_model.py` as an item to audit, not as an
  automatic equivalence claim.

Publication workflow and manuscript checks are documented in synchronized
English (`publication/HOWTO_PUBLICATION.md`) and Indonesian
(`publication/HOWTO_PUBLICATION_ID.md`) guides. Run
`python3 -m publication.check_howto_sync` after editing either guide.
The equations, default thresholds, interpretation, and failure-remediation
workflow are documented in `CALIBRATION_METHOD.md`.

For compact analysis/publication exchange (not statepoint centralization), run
`campaign_exchange.py pack` and `verify` on each source server. Transfer only
`flexbp_none.tar.gz`, `flexbp_gadolinia.tar.gz`, and
`flexbp_erbia.tar.gz`, then run `assemble` locally. Every bundle records its
source hostname, environment, Git provenance, file inventory, and SHA-256
checksums. Never bypass a checksum or poison-identity failure; use a new
destination when rebuilding the combined tree. This distributed path is in
README Section 13.1. If all three campaign trees already reside on the same
server, use the direct roots in Section 13.2 and skip archive/assembly.

Long validation and GP/PCE training should be launched with the documented
`nohup` commands and separate PID/log files. After reconnecting, confirm the
log terminus and expected manifests rather than treating a missing PID as
proof of success.

For the compact publication path after full centralization/audit, first run
`select_openmc_publication_samples.py`, then run
`extract_openmc_publication_data.py` in the server OpenMC environment for
each selected statepoint. The compact CSV/JSON bundle is sufficient for a
later plotting-only machine, while the centralized server retains every raw
statepoint. Build figures
locally with `python -m publication.build_openmc_physics`. Do not describe a
`nominal-nearest` comparison as matched input. Full rules are in
`OPENMC_PUBLICATION_METHOD.md`.

Keep the individual none, gadolinia, and erbia publication bundles. Generate
the additional cross-case bundle with
`python3 -m publication.build_three_case_comparison`; do not interpret its
`campaign_level` and `matched_input` outputs as the same statistical
estimand.

Publication output is separated by paper:

- `publication/output/paper_1_methodology/01_reference_none`;
- `publication/output/paper_1_methodology/02_two_case_none_gadolinia`;
- `publication/output/paper_2_application/01_individual_cases/{none,gadolinia,erbia}`;
- `publication/output/paper_2_application/02_three_case_comparison`.

Use `python -m publication.build_two_case_methodology` for the Paper 1
comparison. `illustrate_two_case_comparison.py` is only a compatibility entry
point. Default two-case output requires accepted QoIs in both campaigns,
verified UQ `mean_only`, and identical definitions for shared random inputs.
Do not reinterpret its finite-sample bootstrap interval as total surrogate
or model-form uncertainty.

After all three local campaign roots are synchronized, build the manuscript
context with `python -m publication.build_paper_context`. Upload `common/`
plus `paper_1_methodology/` to the Paper 1 manuscript project, and `common/`
plus `paper_2_application/` to the Paper 2 Project. Resolve every
`needs_confirmation` entry before using it as a factual claim. The extraction
and evidence-status method is documented in
`publication/PAPER_CONTEXT_METHOD.md`.

No production OpenMC calculation was launched during implementation.
