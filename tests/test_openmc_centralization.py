# Last updated: 2026-09-11 21:32:02 WIB
"""Regression tests untuk manifest transfer dan audit basic statepoint."""

from __future__ import annotations

import json
import hashlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from reactor.transfer_manifest import build_manifest, verify_manifest
from reactor.validate_results import HDF5_SIGNATURE, audit_sample


class OpenMCCentralizationTests(unittest.TestCase):
    def _sample(self, root: Path) -> Path:
        sample = root / "sample_0001_demo"
        sample.mkdir(parents=True)
        for name, text in {
            "geometry.xml": "<geometry/>",
            "materials.xml": "<materials/>",
            "tallies.xml": "<tallies/>",
            "settings.xml": (
                "<settings><particles>30000</particles><batches>160</batches>"
                "<inactive>40</inactive><generations_per_batch>5"
                "</generations_per_batch></settings>"
            ),
        }.items():
            (sample / name).write_text(text, encoding="utf-8")
        (sample / "statepoint.160.h5").write_bytes(HDF5_SIGNATURE + b"demo")
        (sample / "summary.h5").write_bytes(HDF5_SIGNATURE + b"summary")
        (sample / "pin_geometry_map.csv").write_text("x,y\n0,0\n", encoding="utf-8")
        return sample

    def test_manifest_detects_tampering(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "runs"
            sample = self._sample(root)
            manifest_path = Path(temporary) / "manifest.json"
            build_manifest(root, "none", manifest_path, jobs=1)
            report = verify_manifest(root, manifest_path, jobs=1, strict_extra=True)
            self.assertTrue(report["verified"])
            (sample / "geometry.xml").write_text("<changed/>", encoding="utf-8")
            report = verify_manifest(root, manifest_path, jobs=1, strict_extra=True)
            self.assertFalse(report["verified"])
            self.assertEqual(report["failure_count"], 1)

    def test_basic_sample_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            sample = self._sample(Path(temporary) / "runs")
            row = audit_sample(
                {
                    "iteration": 1,
                    "sample_name": sample.name,
                    "sample_dir": str(sample),
                    "k_eff": 1.0,
                    "check_level": "basic",
                    "expected_settings": {
                        "particles": 30000,
                        "batches": 160,
                        "inactive": 40,
                        "generations_per_batch": 5,
                    },
                    "keff_tolerance": 5.0e-6,
                    "required_tallies": [],
                }
            )
            self.assertTrue(row["valid"], row["errors"])

    def test_incomplete_axial_is_warning_before_postprocess_and_strict_failure_after(self):
        with tempfile.TemporaryDirectory() as temporary:
            campaign = Path(temporary) / "campaign"
            runs = campaign / "01_openmc" / "results"
            sample = self._sample(runs)
            design_id = "synthetic-design"
            frame = pd.DataFrame(
                [
                    {
                        "iteration": 1,
                        "sample_name": sample.name,
                        "status": "success",
                        "design_id": design_id,
                        "k_eff": 1.0,
                    }
                ]
            )
            frame.to_csv(runs / "lhs_sensitivity_results.csv", index=False)
            frame.to_csv(
                runs / "lhs_sensitivity_results_postprocessed.csv", index=False
            )
            pd.DataFrame([{"iteration": 1, "z_cm": 0.0}]).to_csv(
                runs / "axial_power_shapes_postprocessed.csv", index=False
            )
            (runs / "sampling_config.json").write_text(
                json.dumps({"poison_type": "none", "design_id": design_id}),
                encoding="utf-8",
            )

            design_dir = campaign / "00_design"
            design_dir.mkdir(parents=True)
            design_csv = design_dir / "synthetic.csv"
            design_csv.write_text("iteration,x\n1,0.5\n", encoding="utf-8")
            digest = hashlib.sha256(design_csv.read_bytes()).hexdigest()
            (design_dir / "synthetic.manifest.json").write_text(
                json.dumps(
                    {
                        "validated": True,
                        "n": 1,
                        "design_id": design_id,
                        "design_csv": design_csv.name,
                        "design_csv_sha256": digest,
                        "config": {"poison_type": "none"},
                    }
                ),
                encoding="utf-8",
            )
            (design_dir / "synthetic.validation.json").write_text(
                json.dumps({"validated": True, "design_id": design_id}),
                encoding="utf-8",
            )

            script = Path(__file__).resolve().parents[1] / "reactor/validate_results.py"
            base_command = [
                sys.executable,
                str(script),
                "--case",
                "none",
                "--runs-dir",
                str(runs),
                "--expected-samples",
                "1",
                "--check-level",
                "basic",
                "--jobs",
                "1",
            ]
            warning_dir = campaign / "warning_audit"
            warning_result = subprocess.run(
                [*base_command, "--output-dir", str(warning_dir)],
                text=True,
                capture_output=True,
            )
            self.assertEqual(warning_result.returncode, 0, warning_result.stderr)
            warning_report = json.loads(
                (warning_dir / "statepoint_validation_report.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertTrue(warning_report["passed"])
            self.assertEqual(warning_report["global_failures"], [])
            self.assertIn("baris axial=1, expected=41", warning_report["warnings"])

            strict_dir = campaign / "strict_audit"
            strict_result = subprocess.run(
                [
                    *base_command,
                    "--output-dir",
                    str(strict_dir),
                    "--require-complete-postprocessing",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(strict_result.returncode, 2)
            strict_report = json.loads(
                (strict_dir / "statepoint_validation_report.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertFalse(strict_report["passed"])
            self.assertIn(
                "baris axial=1, expected=41", strict_report["global_failures"]
            )


if __name__ == "__main__":
    unittest.main()
