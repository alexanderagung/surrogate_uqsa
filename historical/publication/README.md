<!-- Last updated: 2026-09-11 18:28:00 WIB -->

# Publication documentation

- English: [HOWTO_PUBLICATION.md](HOWTO_PUBLICATION.md)
- Bahasa Indonesia: [HOWTO_PUBLICATION_ID.md](HOWTO_PUBLICATION_ID.md)
- Metode kalibrasi GP: [../CALIBRATION_METHOD.md](../CALIBRATION_METHOD.md)
- Metode Morris untuk publikasi: [MORRIS_PUBLICATION_METHOD.md](MORRIS_PUBLICATION_METHOD.md)
- Multi-method SA (English): [MULTIMETHOD_SA_PUBLICATION.md](MULTIMETHOD_SA_PUBLICATION.md)
- Multi-method SA (Bahasa Indonesia): [MULTIMETHOD_SA_PUBLICATION_ID.md](MULTIMETHOD_SA_PUBLICATION_ID.md)
- Draft QoI policy (English): [DRAFT_QOI_POLICY.md](DRAFT_QOI_POLICY.md)
- Kebijakan QoI draft (Bahasa Indonesia): [DRAFT_QOI_POLICY_ID.md](DRAFT_QOI_POLICY_ID.md)

Publication processing supports two data topologies: compact campaign
exchange from three source servers, or direct processing of the three
canonical `campaign_results/` trees on one centralized server. Both are
normalized to `NONE_ROOT`, `GD_ROOT`, and `ER_ROOT`; see Section 13 of the
main README and Section 1.1 of either HOWTO. An unavailable reliability stage
does not block non-reliability publication artifacts, but its omission must
remain explicit.

The centralized initializer creates both the ingest-provenance manifest and
the canonical `campaign_manifest.json`. Re-run it once to migrate an older
centralized tree. Paper-context preflight also detects missing root variables,
duplicate roots, and all missing canonical manifests before evidence loading.

Git `source_commit` remains optional provenance metadata. A missing commit is
not a numerical-quality failure or critical audit finding and does not block
publication generation; see `PAPER_CONTEXT_METHOD.md` for the recorded status.

Sobol remains the primary global SA result. Morris provides screening, while
Borgonovo delta, PAWN, RBD-FAST, RSA, and HSIC provide complementary
distributional, regional, variance, and dependence evidence. Publication
bundles report raw OpenMC--surrogate rank agreement and percentile-rank
consensus. Accepted supporting QoIs and the five priority draft QoIs are
retained; non-accepted priority results are visibly provisional and remain
outside confirmatory inference and reliability. Cross-case plots use shared
parameters only.

Individual-case generator:

```bash
python -m publication.build_publication --help
```

Paper 1 two-case methodology demonstration:

```bash
python -m publication.build_two_case_methodology --help
```

Paper 2 additional `none`/gadolinia/erbia comparison:

```bash
python -m publication.build_three_case_comparison --help
```

Source-grounded context package for manuscript writing:

```bash
python -m publication.build_paper_context --help
```

OpenMC reactor-physics and source-convergence figures:

```bash
python select_openmc_publication_samples.py --help
python extract_openmc_publication_data.py --help
python -m publication.build_openmc_physics --help
```

The extractor is run in the OpenMC environment on the server. Only its
CSV/JSON output needs to be transferred to the local computer. The plotting
generator writes English-captioned 600-dpi PNG and vector PDF files to the
selected Paper 1 or Paper 2 output directory. The method and interpretation
limits are documented in
[../OPENMC_PUBLICATION_METHOD.md](../OPENMC_PUBLICATION_METHOD.md).

Metode, preflight, evidence inventory, dan aturan `needs_confirmation`
didokumentasikan di [PAPER_CONTEXT_METHOD.md](PAPER_CONTEXT_METHOD.md).

Canonical output structure:

```text
output/paper_1_methodology/{01_reference_none,02_two_case_none_gadolinia}
output/paper_2_application/{01_individual_cases,02_three_case_comparison}
```

The compatibility entry point `python illustrate_two_case_comparison.py`
delegates to `publication.build_two_case_methodology`.

After changing either HOWTO, update both files with the same documentation
revision and run:

```bash
python -m publication.check_howto_sync
```
