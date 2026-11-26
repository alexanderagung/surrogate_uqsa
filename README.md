# Paper 1 code release —  surrogate UQ/SA and reliability workflow

Source code accompanying Paper 1 (OpenMC-based hybrid Latin hypercube sampling, Gaussian-process /
PCE surrogates with calibration gates, Sobol/Morris/HSIC sensitivity analysis, UQ propagation and
Monte Carlo reliability screening of a flexible-burnable-poison core at BOL).

> Article: *TO BE ADDED* · Data archive (Zenodo): https://doi.org/10.5281/zenodo.24572030 · License: BSD-3-Clause

## What is (and is not) in this repository

| Included | Not included (see the Zenodo data archive) |
|---|---|
| Code, example configuration, tests, method documents | Sampled designs, OpenMC result tables, trained models, logs and SHA-256 manifests |

The three campaigns are `none`, `gadolinia` and `erbia` (BOL). Never merge campaigns into one table
or one surrogate.

## Layout

| Folder | Role |
|---|---|
| `reactor/` | OpenMC core model, LHS runner, statepoint post-processing, convergence, transfer manifest |
| `sampling/` | Hybrid LHS design, preparation and campaign runner |
| `surrogate/` | Data handling, GP/PCE fitting, calibration diagnostics, Sobol, Morris, HSIC, UQ propagation |
| `reliability/` | Monte Carlo reliability engine, quality checks, solvers, case comparison |
| `workflow/` | Single CLI (`python3 -m workflow`) that chains the stages |
| `publication/` | Builders for figures, tables and quality gates |
| `experiments/nominal_reference/` | Nominal reference runs and kinetics parameters |
| `experiments/surrogate_diagnostics/` | `max_ppf` diagnostic stages, paired evaluation, poison validation |
| `kinetics_parameters/` | Kinetic-parameter and MTC/void analysis |
| `notebooks/` | OpenMC model validation notebooks (outputs cleared) |
| `paper1_figures/` | Generators of the manuscript figures and a figure/table → code map (`paper1_figures/README.md`) |
| `historical/` | Frozen 20260831 snapshot that generated the historical campaign data |
| `config/` | `*.example.json` templates |
| `docs/` | Method documents (sampling, calibration, reliability, reactor model) |
| `tests/` | Unit tests |

## Installation

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

OpenMC 0.15.3 (with Python API; the version used for the article) and an ENDF/B-VIII.1 HDF5 library are required to run new simulations,
but not for re-analysing archived results. Point OpenMC to the library with:

```bash
export OPENMC_CROSS_SECTIONS=/path/to/endfb-viii.1-hdf5/cross_sections.xml
```

Do not upgrade the environment used for the archived joblib models without a compatibility test.

## Running

All commands run from the repository root.

```bash
python3 -m workflow --help
python3 -m workflow init --source-root /path/to/archived/campaign_results   # writes config/*.json from templates
python3 -m workflow import        # link archived results (no re-computation)
python3 -m workflow audit
python3 -m workflow analyze --phase pretrain --resume
python3 -m workflow analyze --phase training --resume
python3 -m workflow analyze --phase uq_sa --resume
python3 -m workflow reliability --resume
python3 -m workflow compare
python3 -m workflow publish --paper both
python3 -m workflow status
```

Step-by-step guides: `docs/QUICKSTART_EXISTING_RESULTS.md` (re-analyse archived data),
`docs/NEW_CAMPAIGN.md` (new simulations), `docs/STANDALONE_WORKFLOW.md`, `docs/CENTRALIZED_WORKFLOW.md`.
Method documents: `docs/SAMPLING_METHOD.md`, `docs/CALIBRATION_METHOD.md`,
`docs/RELIABILITY_METHOD.md`, `docs/REACTOR_MODEL.md`.

## Tests

```bash
python3 -m unittest discover -s tests -t .
```

## Reproducibility notes

- Each stage records SHA-256 checksums of inputs and outputs, package versions and sampling signatures.
- The source commit of the historical campaigns was not recorded; `historical/` archives the closest source snapshot.
- Some documents and code comments are in Indonesian (mixed language is intentional).

## Citation

See `CITATION.cff`.
