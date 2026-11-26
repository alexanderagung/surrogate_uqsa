# Last updated: 2026-09-11 21:32:02 WIB
"""Command dan pemeriksaan bukti tahap analisis; tanpa orkestrator kedua."""
from __future__ import annotations
import json
import sys
from pathlib import Path
SCHEMA_VERSION = 1
PHASES = {"pretrain": ("lhs", "validation"), "training": ("training",),
          "uq_sa": ("uq_mean", "uq_gp", "morris", "sobol_gp", "sobol_pce", "extra_sa", "hsic"), "report": ("report",)}


def read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None

def nonempty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0

def stage_config(stage: str, config: dict) -> dict:
    """Ambil hanya konfigurasi yang benar-benar memengaruhi suatu stage.

    Fingerprint per-stage mencegah perubahan limit reliability membuat marker
    LHS, validasi, atau training yang masih sah menjadi invalid.
    """
    payload = {"schema_version": config["schema_version"]}
    if stage == "lhs":
        payload["expected_samples"] = config["expected_samples"]
    elif stage == "validation":
        payload.update(seed=config["seed"], validation=config["validation"])
    elif stage == "training":
        payload["training"] = config["training"]
    elif stage in {"uq_mean", "uq_gp"}:
        payload.update(seed=config["seed"], uq=config["uq"])
    elif stage in {"morris", "sobol_gp", "sobol_pce", "extra_sa", "hsic"}:
        payload.update(seed=config["seed"], sa=config["sa"])
        if stage == "sobol_pce":
            payload["with_pce"] = config["training"]["with_pce"]
    elif stage != "report":
        raise ValueError(f"Stage tidak dikenali: {stage}")
    return payload

class StageBuilder:
    def __init__(self, project, config):
        self.project = Path(project)
        self.workflow_config = config
        self.config = config["analysis"]
        self.python = sys.executable

    def paths(self, case):
        from workflow.paths import campaign_paths
        return campaign_paths(self.project, self.workflow_config, case)

    def eligible_mode_b_outputs(self, case):
        from publication.quality_gates import preferred_gp_quality
        cfg = json.loads((self.project / self.workflow_config["quality_config"]).read_text())
        quality = preferred_gp_quality(self.paths(case)["cv"], cfg)
        eligible = set(quality.loc[quality["probabilistic_uq_eligible"], "output"].astype(str))
        return [o for o in self.trained_outputs(case) if o in eligible]


    def training_manifest(self, case: str) -> dict | None:
        return read_json(self.paths(case)['models'] / 'training_manifest.json')

    def trained_outputs(self, case: str, prefix: str='gp') -> list[str]:
        paths = self.paths(case)
        manifest = self.training_manifest(case) or {}
        return [output for output in manifest.get('outputs', []) if (paths['models'] / f'{prefix}_{output}.joblib').is_file()]

    def selected_mode_b_outputs(self, case: str) -> list[str]:
        if self.config['uq']['eligible_only_mode_b']:
            return self.eligible_mode_b_outputs(case)
        return self.trained_outputs(case, 'gp')

    def commands(self, case: str, stage: str) -> list[list[str]]:
        p = self.paths(case)
        seed = str(self.config['seed'])
        validation = self.config['validation']
        training = self.config['training']
        uq = self.config['uq']
        sa = self.config['sa']
        if stage == 'lhs':
            return [[self.python, '-m', 'surrogate.analyze_lhs', '--poison-type', case, '--results-csv', str(p['results']), '--output-dir', str(p['lhs'])]]
        if stage == 'validation':
            return [[self.python, '-m', 'surrogate.validate_augmentation', '--results-csv', str(p['results']), '--design-file', str(p['design']), '--output-dir', str(p['validation']), '--models', *validation['models'], '--cv-folds', str(validation['cv_folds']), '--repeats', str(validation['repeats']), '--gp-restarts', str(validation['gp_restarts']), '--pce-order', str(validation['pce_order']), '--common-samples', str(validation['common_samples']), '--learning-sizes', str(validation['learning_sizes']), '--seed', seed]]
        if stage == 'training':
            command = [self.python, '-m', 'surrogate.train_surrogates', '--poison-type', case, '--results-csv', str(p['results']), '--models-dir', str(p['models']), '--cv-dir', str(p['cv']), '--cv-folds', str(training['cv_folds']), '--gp-restarts', str(training['gp_restarts']), '--pce-order', str(training['pce_order']), '-j', str(training['jobs'])]
            if training['with_pce']:
                command.append('--with-pce')
            return [command]
        if stage in {'uq_mean', 'uq_gp'}:
            output_dir = p[stage]
            command = [self.python, '-m', 'surrogate.run_uq_propagation', '--poison-type', case, '--models-dir', str(p['models']), '--output-dir', str(output_dir), '--n-samples', str(uq['n_samples']), '--seed', seed, '-j', str(uq['jobs'])]
            if stage == 'uq_gp':
                command += ['--cv-dir', str(p['cv']), '--include-surrogate-uncertainty', '--quality-config', str(self.project / self.workflow_config['quality_config'])]
                selected = self.selected_mode_b_outputs(case)
                if selected:
                    command += ['--outputs', *selected]
            return [command]
        common_sa = ['--poison-type', case, '--models-dir', str(p['models']), '--output-dir', str(p['sa']), '--seed', seed, '-j', str(sa['jobs'])]
        if stage == 'morris':
            return [[self.python, '-m', 'surrogate.run_morris', *common_sa, '--trajectories', str(sa['morris_trajectories']), '--num-levels', str(sa['morris_num_levels'])]]
        if stage == 'sobol_gp':
            return [[self.python, '-m', 'surrogate.run_sobol', *common_sa, '--n-base', str(sa['sobol_n_base'])]]
        if stage == 'sobol_pce':
            return [[self.python, '-m', 'surrogate.run_sobol_pce', *common_sa, '--n-base-fallback', str(sa['sobol_pce_n_base_fallback'])]]
        if stage == 'extra_sa':
            base = [self.python, '-m', 'surrogate.run_extra_sa', '--poison-type', case, '--output-dir', str(p['sa']), '--seed', seed, '-j', str(sa['jobs'])]
            return [[*base, '--source', 'surrogate', '--models-dir', str(p['models']), '--uq-dir', str(p['uq_mean']), '--n-samples', str(sa['extra_n_samples'])], [*base, '--source', 'raw', '--results-csv', str(p['results'])]]
        if stage == 'hsic':
            base = [self.python, '-m', 'surrogate.run_hsic', '--poison-type', case, '--output-dir', str(p['sa']), '--seed', seed, '-j', str(sa['jobs']), '--max-n', str(sa['hsic_max_n'])]
            return [[*base, '--source', 'surrogate', '--models-dir', str(p['models']), '--uq-dir', str(p['uq_mean'])], [*base, '--source', 'raw', '--results-csv', str(p['results'])]]
        if stage == 'report':
            return [[self.python, '-m', 'surrogate.visualize_results', '--poison-type', case, '--models-dir', str(p['models']), '--cv-dir', str(p['cv']), '--sa-dir', str(p['sa']), '--uq-dir', str(p['uq_mean']), '--raw-results-csv', str(p['results']), '--validation-dir', str(p['validation']), '--reliability-dir', str(p['reliability']), '--report-dir', str(p['report'])]]
        raise ValueError(f'Stage tidak dikenali: {stage}')

    def evidence_passes(self, case: str, stage: str) -> bool:
        p = self.paths(case)
        outputs = self.trained_outputs(case, 'gp')
        if stage == 'lhs':
            required = [p['lhs'] / 'lhs_uq_interpretation_report.md'] + [p['lhs'] / 'tables' / name for name in ('uq_summary.csv', 'batch_uq_summary.csv', 'parameter_summary.csv', 'pearson_correlations.csv', 'spearman_correlations.csv', 'standardized_regression_coefficients.csv', 'partial_rank_correlations.csv', 'batch_spearman_correlations.csv')]
            return all((nonempty(path) for path in required))
        if stage == 'validation':
            summary = read_json(p['validation'] / 'validation_summary.json') or {}
            return bool(summary.get('outputs')) and nonempty(p['validation'] / 'validation_report.md')
        if stage == 'training':
            manifest = self.training_manifest(case) or {}
            if manifest.get('poison_type') != case or not manifest.get('outputs'):
                return False
            if bool(manifest.get('with_pce')) != bool(self.config['training']['with_pce']):
                return False
            required = [p['cv'] / 'cv_report.json']
            for output in manifest['outputs']:
                required += [p['models'] / f'gp_{output}.joblib', p['cv'] / f'cv_predictions_{output}.csv', p['cv'] / f'calibration_{output}.json']
                if self.config['training']['with_pce']:
                    required.append(p['models'] / f'pce_{output}.joblib')
            return all((nonempty(path) for path in required))
        if stage in {'uq_mean', 'uq_gp'}:
            directory = p[stage]
            manifest = read_json(directory / 'uq_manifest.json') or {}
            expected_mode = 'mean_only' if stage == 'uq_mean' else 'with_gp_uncertainty'
            expected_outputs = outputs if stage == 'uq_mean' else self.selected_mode_b_outputs(case)
            return manifest.get('status') == 'complete' and manifest.get('mode') == expected_mode and (manifest.get('poison_type') == case) and (manifest.get('outputs') == expected_outputs) and (int(manifest.get('n_samples_per_output', -1)) == int(self.config['uq']['n_samples'])) and all((nonempty(directory / f'uq_propagation_{output}.csv') for output in expected_outputs))
        if not outputs and stage in {'morris', 'sobol_gp', 'extra_sa', 'hsic', 'report'}:
            return False
        sa = p['sa']
        patterns = {'morris': ['morris_{o}.csv'], 'sobol_gp': ['sobol_{o}.csv', 'sobol_second_order_{o}.csv'], 'sobol_pce': ['sobol_pce_{o}.csv', 'sobol_pce_second_order_{o}.csv'], 'extra_sa': ['rbd_fast_surrogate_{o}.csv', 'delta_surrogate_{o}.csv', 'pawn_surrogate_{o}.csv', 'rsa_surrogate_{o}.csv', 'rbd_fast_raw_{o}.csv', 'delta_raw_{o}.csv', 'pawn_raw_{o}.csv', 'rsa_raw_{o}.csv'], 'hsic': ['hsic_surrogate_{o}.csv', 'hsic_raw_{o}.csv']}
        if stage in patterns:
            selected = outputs if stage != 'sobol_pce' else self.trained_outputs(case, 'pce')
            return bool(selected) and all((nonempty(sa / pattern.format(o=output)) for output in selected for pattern in patterns[stage]))
        if stage == 'report':
            return nonempty(p['report'] / 'visualization_report.md') and any((path.stat().st_size > 0 for path in (p['report'] / 'plots').rglob('*.png')))
        return False
