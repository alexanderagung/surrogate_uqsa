# Last updated: 2026-09-11 21:32:02 WIB

"""Pengujian generator paket konteks Paper 1 dan Paper 2."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from publication.build_paper_context import build_paper_context
from tests.comparison_fixture import create_three_case_fixture


class PaperContextTests(unittest.TestCase):
    def test_complete_three_case_context(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            output = root / "paper_context"

            manifest = build_paper_context(
                roots=campaigns,
                output_dir=output,
            )

            expected = (
                "README.md",
                "context_manifest.json",
                "common/PROJECT_OVERVIEW.md",
                "common/METHODOLOGY_MASTER.md",
                "common/WORKFLOW_ALGORITHM.md",
                "common/INPUT_PARAMETER_SPACE.csv",
                "common/OPENMC_MODEL.md",
                "common/QOI_DEFINITIONS.md",
                "common/SURROGATE_METHODS.md",
                "common/VALIDATION_AND_CALIBRATION.md",
                "common/UQ_SA_RELIABILITY.md",
                "common/SENSITIVITY_ANALYSIS.md",
                "common/QUALITY_GATES.md",
                "common/SOFTWARE_PROVENANCE.md",
                "common/EVIDENCE_INVENTORY.csv",
                "paper_1_methodology/REFERENCE_NONE_SUMMARY.md",
                "paper_1_methodology/NONE_VS_GADOLINIA_SUMMARY.md",
                "paper_1_methodology/CLAIM_EVIDENCE_MATRIX.csv",
                "paper_1_methodology/FIGURE_TABLE_CATALOG.csv",
                "paper_2_application/THREE_CASE_SUMMARY.md",
                "paper_2_application/CLAIM_EVIDENCE_MATRIX.csv",
                "paper_2_application/FIGURE_TABLE_CATALOG.csv",
            )
            for relative in expected:
                self.assertTrue((output / relative).is_file(), relative)

            self.assertEqual(
                manifest["paper_1"]["common_accepted_outputs"],
                ["k_eff", "max_ppf"],
            )
            self.assertEqual(
                manifest["paper_2"]["common_accepted_outputs"],
                ["k_eff", "max_ppf"],
            )
            self.assertEqual(manifest["warnings"], [])

            parameter_space = pd.read_csv(
                output / "common/INPUT_PARAMETER_SPACE.csv"
            )
            sampled = parameter_space.loc[
                parameter_space["sampled"].astype(str).str.lower() == "true"
            ]
            counts = sampled.groupby("case")["parameter"].nunique().to_dict()
            self.assertEqual(
                counts, {"none": 9, "gadolinia": 10, "erbia": 10}
            )

            inventory = pd.read_csv(
                output / "common/EVIDENCE_INVENTORY.csv"
            )
            ids = set(inventory["evidence_id"])
            self.assertIn("SRC-CALIBRATION", ids)
            self.assertIn("SRC-MORRIS", ids)
            self.assertIn("SRC-EXTRA-SA", ids)
            self.assertIn("SRC-HSIC", ids)
            self.assertIn("NONE-GP-MODEL", ids)
            self.assertIn("NONE-MORRIS-RESULT", ids)
            self.assertIn("NONE-DELTA-RESULT", ids)
            self.assertIn("NONE-PAWN-RESULT", ids)
            self.assertIn("NONE-RBD-FAST-RESULT", ids)
            self.assertIn("NONE-RSA-RESULT", ids)
            self.assertIn("NONE-HSIC-RESULT", ids)
            self.assertIn("GADOLINIA-UQ-MANIFEST", ids)
            self.assertIn("ERBIA-RELIABILITY-RESULT", ids)
            self.assertNotIn("NONE-SOURCE-COMMIT", ids)

            provenance = (
                output / "common/SOFTWARE_PROVENANCE.md"
            ).read_text(encoding="utf-8")
            self.assertIn("not_recorded_optional", provenance)
            self.assertIn("data-integrity defect", provenance)
            for case in ("none", "gadolinia", "erbia"):
                campaign = manifest["campaigns"][case]
                self.assertEqual(
                    campaign["source_commit_status"],
                    "not_recorded_optional",
                )
                self.assertFalse(campaign["source_commit_required"])
                self.assertEqual(
                    campaign["source_commit_numerical_quality_impact"],
                    "none",
                )

            paper_1_claims = pd.read_csv(
                output
                / "paper_1_methodology"
                / "CLAIM_EVIDENCE_MATRIX.csv"
            )
            status = dict(
                zip(paper_1_claims["claim_id"], paper_1_claims["status"])
            )
            self.assertEqual(status["P1-METHOD-001"], "verified")
            self.assertEqual(status["P1-SA-001"], "verified")
            self.assertEqual(
                status["P1-INTERP-001"], "needs_confirmation"
            )
            for relative in (
                "paper_1_methodology/CLAIM_EVIDENCE_MATRIX.csv",
                "paper_2_application/CLAIM_EVIDENCE_MATRIX.csv",
            ):
                claims = pd.read_csv(output / relative)
                for encoded in claims["evidence_ids"]:
                    for evidence_id in json.loads(encoded):
                        self.assertIn(evidence_id, ids)

            quality_summary = pd.read_csv(
                output / "common/QUALITY_GATE_SUMMARY.csv"
            )
            self.assertFalse(quality_summary["case"].isna().any())
            self.assertEqual(
                set(quality_summary["case"]),
                {"none", "gadolinia", "erbia"},
            )
            validation = (
                output / "common/VALIDATION_AND_CALIBRATION.md"
            ).read_text(encoding="utf-8")
            self.assertIn("| none | k_eff |", validation)
            self.assertIn("| gadolinia | k_eff |", validation)
            self.assertIn("| erbia | k_eff |", validation)

            sensitivity = (
                output / "common/SENSITIVITY_ANALYSIS.md"
            ).read_text(encoding="utf-8")
            self.assertIn("Morris", sensitivity)
            self.assertIn("Sobol", sensitivity)
            self.assertIn("Borgonovo delta", sensitivity)
            self.assertIn("PAWN", sensitivity)
            self.assertIn("RBD-FAST", sensitivity)
            self.assertIn("RSA", sensitivity)
            self.assertIn("HSIC", sensitivity)
            self.assertIn("Raw OpenMC--surrogate", sensitivity)

    def test_poison_identity_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            path = (
                campaigns["erbia"]
                / "01_openmc"
                / "results"
                / "sampling_config.json"
            )
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["poison_type"] = "gadolinia"
            path.write_text(json.dumps(payload), encoding="utf-8")

            with self.assertRaises(ValueError):
                build_paper_context(
                    roots=campaigns,
                    output_dir=root / "paper_context",
                )

    def test_incomplete_uq_requires_explicit_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            uq_manifest = (
                campaigns["erbia"]
                / "05_uq"
                / "mean_only"
                / "uq_manifest.json"
            )
            uq_manifest.unlink()

            with self.assertRaises(FileNotFoundError):
                build_paper_context(
                    roots=campaigns,
                    output_dir=root / "strict_context",
                )

            manifest = build_paper_context(
                roots=campaigns,
                output_dir=root / "incomplete_context",
                allow_incomplete=True,
            )
            self.assertTrue(manifest["warnings"])
            self.assertIn(
                "uq_manifest.json",
                " ".join(manifest["warnings"]),
            )

    def test_preflight_reports_all_missing_campaign_manifests(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            for key in ("none", "gadolinia"):
                (campaigns[key] / "campaign_manifest.json").unlink()

            with self.assertRaises(FileNotFoundError) as caught:
                build_paper_context(
                    roots=campaigns,
                    output_dir=root / "paper_context",
                )
            message = str(caught.exception)
            self.assertIn("none", message)
            self.assertIn("gadolinia", message)
            self.assertIn("python3 -m workflow prepare", message)

    def test_preflight_rejects_duplicate_roots_from_unset_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            campaigns["none"] = campaigns["gadolinia"]
            with self.assertRaisesRegex(ValueError, "ROOT"):
                build_paper_context(
                    roots=campaigns,
                    output_dir=root / "paper_context",
                )


if __name__ == "__main__":
    unittest.main()
