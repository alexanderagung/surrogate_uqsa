# Last updated: 2026-09-11 21:36:56 WIB
"""Regresi konfigurasi, struktur dan CLI tanpa OpenMC/training produksi."""
import ast
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from workflow.config import PROJECT, default_config, initialize, load
from workflow.paths import campaign_paths
from workflow.stages import StageBuilder, stage_config
from workflow.operations import command_for, operate
from workflow.layout import initialize_campaign


class StreamlinedTests(unittest.TestCase):
    def test_import_replaces_empty_skeleton_only(self):
        from workflow.reuse import import_campaign
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'source'; target = root / 'target'
            (source / '00_design').mkdir(parents=True)
            (source / '00_design/design.csv').write_text('data')
            (target / '00_design/nested/empty').mkdir(parents=True)
            import_campaign(source, target, ['00_design'])
            self.assertTrue((target / '00_design').is_symlink())
            self.assertEqual((source / '00_design/design.csv').read_text(), 'data')

    def test_import_keeps_populated_skeleton(self):
        from workflow.reuse import import_campaign
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); source = root / 'source'; target = root / 'target'
            (source / '00_design').mkdir(parents=True)
            (target / '00_design').mkdir(parents=True)
            (target / '00_design/local.csv').write_text('keep')
            with self.assertRaises(ValueError):
                import_campaign(source, target, ['00_design'])
            self.assertEqual((target / '00_design/local.csv').read_text(), 'keep')

    def test_no_root_python_or_legacy_engines(self):
        self.assertEqual(list(PROJECT.glob('*.py')), [])
        for name in ('workflow/snapshot.py', 'workflow/openmc_processing.py',
                     'workflow/campaign.py', 'workflow/initialize.py',
                     'docs/LEGACY_WORKFLOW_20260831.md', 'surrogate/run_reliability.py'):
            self.assertFalse((PROJECT / name).exists(), name)

    def test_configs_created_separately_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config/campaigns.json'
            initialize(path)
            cfg = load(path)
            self.assertEqual(cfg['reliability']['limits'][0]['threshold'], 1.5)
            self.assertIn('validation', cfg['analysis'])
            self.assertTrue(Path(cfg['quality_config']).is_file())
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                initialize(path)
            self.assertEqual(before, path.read_bytes())
            self.assertNotIn('reliability', json.loads(path.read_text()))

    def test_missing_referenced_config_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'campaigns.json'
            initialize(path)
            (path.parent / 'criteria.json').unlink()
            with self.assertRaises(FileNotFoundError):
                load(path)

    def test_criteria_change_does_not_change_training_signature(self):
        cfg = default_config()
        before = stage_config('training', cfg['analysis'])
        cfg['reliability']['limits'][0]['threshold'] = 1.4
        self.assertEqual(before, stage_config('training', cfg['analysis']))

    def test_custom_campaign_paths_and_module_commands(self):
        cfg = default_config()
        cfg['campaigns']['none']['root'] = 'campaign_results/custom'
        builder = StageBuilder(PROJECT, cfg)
        self.assertEqual(builder.paths('none')['campaign'], PROJECT / 'campaign_results/custom')
        self.assertEqual(builder.commands('none', 'lhs')[0][1:3], ['-m', 'surrogate.analyze_lhs'])
        for phase in ('lhs', 'validation', 'training', 'uq_mean', 'morris', 'sobol_gp', 'sobol_pce', 'extra_sa', 'hsic', 'report'):
            for cmd in builder.commands('none', phase):
                self.assertTrue((PROJECT / (cmd[2].replace('.', '/') + '.py')).is_file(), cmd)
        with patch.object(builder, 'selected_mode_b_outputs', return_value=['k_eff']):
            cmd = builder.commands('none', 'uq_gp')[0]
        self.assertIn('--quality-config', cmd)

    def test_single_case_design_dry_run_no_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            args = SimpleNamespace(command='design', mode='direct-sliced', total_samples=32,
                                   slices=2, seed=7, dry_run=True)
            records = operate(p, default_config(), ['none'], args)
            self.assertEqual(records[0]['status'], 'planned_not_executed')
            self.assertEqual(list(p.iterdir()), [])

    def test_run_slice_translation(self):
        args = SimpleNamespace(command='run-openmc', start=None, stop=None,
                               slice_id='slice_2', cross_sections=None, resume=True)
        cmd = command_for(PROJECT, default_config(), 'none', args)
        self.assertIn('--slice', cmd)
        self.assertNotIn('--slice-id', cmd)
        self.assertEqual(cmd[cmd.index('--slice') + 1], 'slice_2')

    def test_augment_rejects_multiple_cases(self):
        with self.assertRaisesRegex(ValueError, 'satu campaign'):
            operate(PROJECT, default_config(), ['none', 'gadolinia'],
                    SimpleNamespace(command='design', mode='augment'))

    def test_postprocess_refuses_input_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp); cfg = default_config()
            root = campaign_paths(p, cfg, 'none')['campaign']
            root.mkdir(parents=True)
            (p / 'source').mkdir()
            (root / '01_openmc').symlink_to(p / 'source', target_is_directory=True)
            records = operate(p, cfg, ['none'], SimpleNamespace(command='postprocess', dry_run=True))
            self.assertEqual(records[0]['status'], 'failed')
            self.assertEqual(list((p / 'source').iterdir()), [])

    def test_openmc_audit_logs_are_local(self):
        cmd = command_for(PROJECT, default_config(), 'none',
                          SimpleNamespace(command='check-openmc', level='deep', jobs=4))
        self.assertIn('09_logs/workflow/openmc_audit_deep', cmd[cmd.index('--output-dir') + 1])
        self.assertIn('--expected-generations-per-batch', cmd)

    def test_shared_sa_folder_does_not_invalidate_other_stage(self):
        from workflow.analysis import stage_outputs
        with tempfile.TemporaryDirectory() as tmp:
            cfg = default_config(); builder = StageBuilder(Path(tmp), cfg)
            sa = builder.paths('none')['sa']; sa.mkdir(parents=True)
            (sa / 'morris_k_eff.csv').write_text('a,b\n1,2\n')
            previous = stage_outputs(builder, 'none', 'morris')
            (sa / 'sobol_k_eff.csv').write_text('a,b\n3,4\n')
            self.assertEqual(previous, stage_outputs(builder, 'none', 'morris'))
            self.assertNotEqual(previous, stage_outputs(builder, 'none', 'sobol_gp'))

    def test_initializer_rejects_changed_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            initialize_campaign(tmp, {'poison_type': 'none'})
            with self.assertRaisesRegex(ValueError, 'tidak cocok'):
                initialize_campaign(tmp, {'poison_type': 'erbia'})
            self.assertEqual(json.loads((Path(tmp) / 'campaign_manifest.json').read_text())['poison_type'], 'none')

    def test_publication_roots_and_source_evidence_exist(self):
        from publication.output_layout import OUTPUT_ROOT
        from publication.build_paper_context import DEFAULT_OUTPUT_DIR, SOURCE_EVIDENCE
        self.assertEqual(OUTPUT_ROOT, PROJECT / 'publication_results')
        self.assertEqual(DEFAULT_OUTPUT_DIR, PROJECT / 'publication_results/paper_context')
        for relative, _ in SOURCE_EVIDENCE.values():
            self.assertTrue((PROJECT / relative).is_file(), relative)


if __name__ == '__main__':
    unittest.main()
