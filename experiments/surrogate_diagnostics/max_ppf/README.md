# max_ppf diagnostic and independent-validation scripts

Run from the repository root, e.g. `python3 experiments/surrogate_diagnostics/max_ppf/scripts/<script>.py --help`.
Configuration template: `config/none.example.json` (copy to `config/none.local.json`, which is git-ignored).

| Order | Script | Purpose |
|---|---|---|
| 1 | `diagnose.py` | A0a/A1/A2 read-only diagnosis; no model training, no OpenMC |
| 2 | `followup.py` | A0b and repeated-seed pilot; does not write to production campaigns |
| 3 | `next_stage.py` | Convergence audit of the pilot and stage-B benchmark (exploratory) |
| 4 | `stage_d.py` | Label-precision intervention; plan frozen before running |
| 5 | `stage_e.py` | Independent validation of `max_ppf`: freeze, prepare, evaluate (OpenMC only on explicit run) |
| 6 | `joint_evaluation.py` | Joint evaluation of the three PPF QoIs from stage-E statepoints; no new fitting/transport |
| 7 | `pooling_intervention.py` | One estimator intervention: pool raw tallies before taking the maximum |
| 8 | `paired_publication.py` | Paired `k_eff`/`max_ppf` evaluation for publication; no fit or transport |
| 9 | `independent_validation.py` | Freeze/prepare two-QoI validation across poison campaigns |
| 10 | `compare_independent_validation.py` | Compare validation evidence across two/three campaigns |

Tests: `cd experiments/surrogate_diagnostics/max_ppf && python3 -m unittest discover -s tests`.
Run products (`runs/`, `logs/`) are not part of this repository.
