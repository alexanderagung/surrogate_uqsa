"""Tests untuk orchestrator Langkah 7--12 tiga campaign."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from process_three_campaign_analysis import (
    AnalysisPipeline,
    default_config,
    select_stages,
    stage_config_sha256,
    validate_config,
)


class ThreeCampaignAnalysisPipelineTests(unittest.TestCase):
    def test_phase_selection_preserves_scientific_order(self):
        self.assertEqual(select_stages(["training", "pretrain"], None), [
            "lhs", "validation", "training"
        ])
        self.assertEqual(select_stages(None, ["report", "uq_mean"]), [
            "uq_mean", "report"
        ])
        with self.assertRaisesRegex(ValueError, "bukan keduanya"):
            select_stages(["pretrain"], ["lhs"])

    def test_config_requires_explicit_valid_reliability_limits(self):
        config = default_config()
        config["reliability"]["limits"] = [
            {"output": "k_eff", "threshold": 1.0, "direction": "less"}
        ]
        self.assertEqual(validate_config(config), config)
        invalid = copy.deepcopy(config)
        invalid["reliability"]["limits"].append(
            {"output": "k_eff", "threshold": 1.1, "direction": "greater"}
        )
        with self.assertRaisesRegex(ValueError, "kosong/duplikat"):
            validate_config(invalid)

    def test_paths_are_canonical_and_uq_modes_are_separate(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            pipeline = AnalysisPipeline(project, default_config(), dry_run=True)
            paths = pipeline.paths("gadolinia")
            self.assertEqual(
                paths["campaign"].name, "gadolinia_10wt_direct_n2000"
            )
            self.assertEqual(
                paths["design"].name,
                "gadolinia_10wt_direct_sliced_n2000.csv",
            )
            self.assertNotEqual(paths["uq_mean"], paths["uq_gp"])

    def test_uq_gp_command_limits_outputs_to_quality_eligible_qoi(self):
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = AnalysisPipeline(
                Path(temporary), default_config(), dry_run=True
            )
            with mock.patch.object(
                pipeline,
                "eligible_mode_b_outputs",
                return_value=["k_eff", "max_ppf"],
            ):
                command = pipeline.commands("none", "uq_gp")[0]
            self.assertIn("--include-surrogate-uncertainty", command)
            self.assertIn("--cv-dir", command)
            index = command.index("--outputs")
            self.assertEqual(command[index + 1 :], ["k_eff", "max_ppf"])

    def test_reliability_command_has_no_implicit_engineering_limit(self):
        config = default_config()
        config["reliability"]["limits"] = [
            {"output": "k_eff", "threshold": 0.99, "direction": "less"},
            {"output": "max_ppf", "threshold": 1.50, "direction": "greater"},
        ]
        with tempfile.TemporaryDirectory() as temporary:
            pipeline = AnalysisPipeline(Path(temporary), config, dry_run=True)
            commands = pipeline.commands("erbia", "reliability")
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][commands[0].index("--threshold") + 1], "0.99")
        self.assertEqual(commands[1][commands[1].index("--direction") + 1], "greater")

    def test_reliability_config_change_does_not_invalidate_training_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            config = default_config()
            pipeline = AnalysisPipeline(project, config, dry_run=True)
            command = pipeline.commands("none", "training")
            marker = pipeline.marker_path("none", "training")
            marker.parent.mkdir(parents=True)
            marker.write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "commands": command,
                        "stage_config_sha256": stage_config_sha256(
                            "training", config
                        ),
                        "input_fingerprints": pipeline.input_fingerprints(
                            "none", "training"
                        ),
                    }
                ),
                encoding="utf-8",
            )
            changed = copy.deepcopy(config)
            changed["reliability"]["limits"] = [
                {"output": "k_eff", "threshold": 1.0, "direction": "less"}
            ]
            resumed = AnalysisPipeline(project, changed, dry_run=True)
            with mock.patch.object(resumed, "evidence_passes", return_value=True):
                self.assertTrue(
                    resumed.resume_passes(
                        "none", "training", resumed.commands("none", "training")
                    )
                )

    def test_changed_training_marker_invalidates_downstream_uq_resume(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            config = default_config()
            pipeline = AnalysisPipeline(project, config, dry_run=True)
            training_marker = pipeline.marker_path("none", "training")
            training_marker.parent.mkdir(parents=True)
            training_marker.write_text('{"status":"complete","revision":1}', encoding="utf-8")
            commands = pipeline.commands("none", "uq_mean")
            uq_marker = pipeline.marker_path("none", "uq_mean")
            uq_marker.write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "commands": commands,
                        "stage_config_sha256": stage_config_sha256(
                            "uq_mean", config
                        ),
                        "input_fingerprints": pipeline.input_fingerprints(
                            "none", "uq_mean"
                        ),
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch.object(pipeline, "evidence_passes", return_value=True):
                self.assertTrue(pipeline.resume_passes("none", "uq_mean", commands))
                training_marker.write_text(
                    '{"status":"complete","revision":2}', encoding="utf-8"
                )
                self.assertFalse(pipeline.resume_passes("none", "uq_mean", commands))

    def test_cli_pretrain_dry_run_covers_all_three_campaigns(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            script = Path(__file__).resolve().parents[1] / "process_three_campaign_analysis.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--project-root",
                    str(project),
                    "--phase",
                    "pretrain",
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for case in ("none", "gadolinia", "erbia"):
                self.assertIn(f"LHS          {case}", result.stdout)
                self.assertIn(f"VALIDATION   {case}", result.stdout)
            status = json.loads(
                (project / "centralization_runs" / "analysis_7_12_status.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(status["status"], "dry_run_incomplete")


if __name__ == "__main__":
    unittest.main()
