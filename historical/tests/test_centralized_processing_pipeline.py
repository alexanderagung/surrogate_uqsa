"""Tests untuk pipeline lokal Langkah 6--8 tiga campaign."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from process_centralized_campaigns import (
    CASES,
    CentralizedPipeline,
    discover_transfer_manifests,
    expand_stages,
)


class CentralizedProcessingPipelineTests(unittest.TestCase):
    def test_stage_expansion_preserves_gate_order(self):
        self.assertEqual(
            expand_stages(None), ["verify", "basic", "deep", "postprocess"]
        )
        self.assertEqual(expand_stages(["postprocess", "basic"]), ["basic", "postprocess"])

    def test_manifest_discovery_uses_payload_case_not_filename(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for index, case in enumerate(CASES):
                (root / f"arbitrary_{index}.json").write_text(
                    json.dumps(
                        {
                            "schema_version": 1,
                            "manifest_type": "openmc_centralization_transfer",
                            "case": case,
                            "files": [],
                        }
                    ),
                    encoding="utf-8",
                )
            found = discover_transfer_manifests(root)
            self.assertEqual(set(found), set(CASES))
            self.assertEqual(found["none"].name, "arbitrary_0.json")

    def test_duplicate_manifest_case_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for case in CASES:
                (root / f"{case}.json").write_text(
                    json.dumps(
                        {
                            "manifest_type": "openmc_centralization_transfer",
                            "case": case,
                        }
                    ),
                    encoding="utf-8",
                )
            (root / "duplicate.json").write_text(
                json.dumps(
                    {
                        "manifest_type": "openmc_centralization_transfer",
                        "case": "none",
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "none=2"):
                discover_transfer_manifests(root)

    def test_partial_manifest_discovery_is_available_for_dry_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "completed_none.json").write_text(
                json.dumps(
                    {
                        "manifest_type": "openmc_centralization_transfer",
                        "case": "none",
                    }
                ),
                encoding="utf-8",
            )
            found = discover_transfer_manifests(root, require_all=False)
            self.assertEqual(set(found), {"none"})
            with self.assertRaisesRegex(ValueError, "hilang: gadolinia, erbia"):
                discover_transfer_manifests(root)

    def test_cli_dry_run_reports_partial_transfer_without_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            manifest_dir = project / "transfer_manifests"
            manifest_dir.mkdir(parents=True)
            (manifest_dir / "only_none.json").write_text(
                json.dumps(
                    {
                        "manifest_type": "openmc_centralization_transfer",
                        "case": "none",
                    }
                ),
                encoding="utf-8",
            )
            (manifest_dir / "duplicate_none_archive.json").write_text(
                json.dumps(
                    {
                        "manifest_type": "openmc_centralization_transfer",
                        "case": "none",
                    }
                ),
                encoding="utf-8",
            )
            report = (
                project
                / "campaign_results"
                / CASES["none"]
                / "01_openmc"
                / "statepoint_audit"
                / "transfer_verification.json"
            )
            report.parent.mkdir(parents=True)
            report.write_text(
                json.dumps({"verified": True, "case": "none"}), encoding="utf-8"
            )
            script = Path(__file__).resolve().parents[1] / "process_centralized_campaigns.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--project-root",
                    str(project),
                    "--resume",
                    "--dry-run",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("[SKIP PASS] verify      none", result.stdout)
            self.assertIn("[BLOCKED]   verify      gadolinia", result.stdout)
            self.assertIn("[BLOCKED]   verify      erbia", result.stdout)
            status = json.loads(
                (project / "centralization_runs" / "steps_6_8_status.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(status["status"], "dry_run_incomplete")

    def test_postprocess_resume_gate_checks_complete_iteration_and_axial_coverage(self):
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            pipeline = CentralizedPipeline(
                project,
                expected_samples=2,
                verify_jobs=1,
                basic_jobs=1,
                deep_jobs=1,
                dry_run=True,
            )
            paths = pipeline.paths("none")
            paths["postprocessed"].parent.mkdir(parents=True, exist_ok=True)
            with paths["postprocessed"].open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["iteration", "postprocess_status"])
                writer.writeheader()
                writer.writerows(
                    [
                        {"iteration": 1, "postprocess_status": "success"},
                        {"iteration": 2, "postprocess_status": "success"},
                    ]
                )
            with paths["axial"].open("w", encoding="utf-8", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=["iteration", "z_cm"])
                writer.writeheader()
                for iteration in (1, 2):
                    for index in range(41):
                        writer.writerow({"iteration": iteration, "z_cm": index})
            self.assertTrue(pipeline.output_passes("postprocess", "none"))


if __name__ == "__main__":
    unittest.main()
