# Last updated: 2026-09-11 17:48:00 WIB

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from result_layout import CAMPAIGN_SUBDIRS, initialize_campaign
from init_campaign import copy_design_bundle
from simulation_config import OPENMC_RUN_SETTINGS, active_histories
from surrogate.uq_manifest import (
    ensure_sa_compatible_uq,
    guard_uq_output_dir,
    write_uq_manifest,
)


class SimulationConfigTests(unittest.TestCase):
    def test_approved_openmc_settings(self):
        self.assertEqual(OPENMC_RUN_SETTINGS["batches"], 160)
        self.assertEqual(OPENMC_RUN_SETTINGS["inactive"], 40)
        self.assertEqual(OPENMC_RUN_SETTINGS["particles"], 30_000)
        self.assertEqual(OPENMC_RUN_SETTINGS["generations_per_batch"], 5)
        self.assertEqual(active_histories(), 18_000_000)


class ResultLayoutTests(unittest.TestCase):
    def test_initialize_is_idempotent_and_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "campaign"
            manifest = initialize_campaign(root, {"tag": "test"})
            initialize_campaign(root, {"poison_type": "none"})
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            self.assertEqual(payload["tag"], "test")
            self.assertEqual(payload["poison_type"], "none")
            for relative in CAMPAIGN_SUBDIRS:
                self.assertTrue((root / relative).is_dir(), relative)

    def test_design_bundle_copy_refuses_different_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "design.csv"
            source.write_text("iteration,x\n1,0.5\n", encoding="utf-8")
            source.with_suffix(".manifest.json").write_text("{}", encoding="utf-8")
            source.with_suffix(".validation.json").write_text("{}", encoding="utf-8")
            campaign = root / "campaign"
            initialize_campaign(campaign)
            copied = copy_design_bundle(source, campaign)
            self.assertEqual(len(copied), 3)
            (campaign / "00_design" / "design.csv").write_text(
                "changed", encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                copy_design_bundle(source, campaign)

    def test_publication_artifact_index_for_canonical_paper_root(self):
        import publication.output_layout as layout

        with tempfile.TemporaryDirectory() as directory:
            paper_root = Path(directory) / "paper_1_methodology"
            bundle = paper_root / "01_reference_none" / "tables"
            bundle.mkdir(parents=True)
            artifact = bundle / "table_k_eff.csv"
            artifact.write_text("k_eff\n1.0\n", encoding="utf-8")
            with mock.patch.object(layout, "PAPER_1_ROOT", paper_root):
                index_path = layout.update_paper_artifact_index(bundle)
            self.assertEqual(
                index_path.resolve(),
                (paper_root / "paper_1_artifact_index.csv").resolve(),
            )
            index = pd.read_csv(index_path)
            self.assertEqual(index.loc[0, "paper"], "paper_1_methodology")
            self.assertEqual(index.loc[0, "qoi"], "k_eff")
            self.assertEqual(index.loc[0, "scope"], "one_case_reference")
            self.assertEqual(len(index.loc[0, "sha256"]), 64)


class UqManifestTests(unittest.TestCase):
    def _write(self, directory, uncertainty):
        write_uq_manifest(
            directory,
            poison_type="gadolinia",
            models_dir=directory,
            outputs=["k_eff"],
            n_samples=10,
            seed=1,
            include_surrogate_uncertainty=uncertainty,
            status="complete",
        )

    def test_cross_mode_overwrite_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write(directory, False)
            with self.assertRaises(ValueError):
                guard_uq_output_dir(directory, True)

    def test_sa_rejects_epistemic_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write(directory, True)
            with self.assertRaises(ValueError):
                ensure_sa_compatible_uq(directory)
            message = ensure_sa_compatible_uq(
                directory, allow_epistemic_uq=True
            )
            self.assertIn("with_gp_uncertainty", message)

    def test_mean_only_is_sa_compatible(self):
        with tempfile.TemporaryDirectory() as directory:
            self._write(directory, False)
            self.assertIn("mean_only", ensure_sa_compatible_uq(directory))

    def test_probabilistic_uq_preflight_requires_calibration(self):
        from surrogate.run_uq_propagation import (
            probabilistic_uq_quality_preflight,
        )

        calibrated = {
            "n": 100,
            "z_mean": 0.01,
            "z_std": 1.0,
            "ks_statistic": 0.05,
            "ks_p_value_nominal": 0.8,
            "coverage": {"95": {"observed": 0.95}},
        }
        config = {
            "quality_gates": {
                "accepted_r2_min": 0.9,
                "conditional_r2_min": 0.6,
                "calibration": {},
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cv_dir = root / "cv"
            cv_dir.mkdir()
            config_path = root / "quality.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            (cv_dir / "cv_report.json").write_text(
                json.dumps(
                    {
                        "gp_k_eff": {
                            "r2_mean": 0.99,
                            "calibration": calibrated,
                        },
                        "gp_axial_ppf": {"r2_mean": 0.99},
                    }
                ),
                encoding="utf-8",
            )
            passed = probabilistic_uq_quality_preflight(
                ["k_eff"], cv_dir, config_path
            )
            failed = probabilistic_uq_quality_preflight(
                ["k_eff", "axial_ppf"], cv_dir, config_path
            )
            self.assertTrue(passed["probabilistic_uq_gate_passed"])
            self.assertFalse(failed["probabilistic_uq_gate_passed"])
            self.assertIn("axial_ppf", failed["failures"][0])

    def test_uq_manifest_records_quality_preflight(self):
        with tempfile.TemporaryDirectory() as directory:
            preflight = {
                "probabilistic_uq_gate_passed": True,
                "override_used": False,
            }
            write_uq_manifest(
                directory,
                poison_type="none",
                models_dir=directory,
                outputs=["k_eff"],
                n_samples=10,
                seed=1,
                include_surrogate_uncertainty=True,
                status="complete",
                quality_preflight=preflight,
            )
            payload = json.loads(
                (Path(directory) / "uq_manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(payload["schema_version"], 2)
            self.assertEqual(
                payload["surrogate_quality_preflight"], preflight
            )


class PublicationInputTests(unittest.TestCase):
    def test_quality_gate_preserves_rejected_qoi(self):
        from publication.quality_gates import classify_cv_metrics

        calibrated = {
            "n": 100,
            "z_mean": 0.01,
            "z_std": 1.0,
            "ks_statistic": 0.05,
            "ks_p_value_nominal": 0.8,
            "coverage": {"95": {"observed": 0.95}},
        }
        metrics = pd.DataFrame(
            [
                {
                    "model": "gp",
                    "output": "k_eff",
                    "r2_mean": 0.99,
                    "calibration": calibrated,
                },
                {"model": "gp", "output": "axial_ppf", "r2_mean": 0.01},
            ]
        )
        config = {
            "quality_gates": {
                "accepted_r2_min": 0.9,
                "conditional_r2_min": 0.6,
                "calibration": {},
            }
        }
        result = classify_cv_metrics(metrics, config)
        status = dict(zip(result["output"], result["publication_status"]))
        self.assertEqual(status["k_eff"], "accepted")
        self.assertEqual(status["axial_ppf"], "rejected")
        eligible = dict(
            zip(result["output"], result["global_reliability_eligible"])
        )
        self.assertTrue(eligible["k_eff"])
        self.assertFalse(eligible["axial_ppf"])

    def test_missing_calibration_downgrades_high_r2(self):
        from publication.quality_gates import classify_cv_metrics

        metrics = pd.DataFrame(
            [{"model": "gp", "output": "k_eff", "r2_mean": 0.99}]
        )
        config = {
            "quality_gates": {
                "accepted_r2_min": 0.9,
                "conditional_r2_min": 0.6,
                "calibration": {},
            }
        }
        result = classify_cv_metrics(metrics, config).iloc[0]
        self.assertEqual(result["publication_status"], "conditional")
        self.assertEqual(result["calibration_gate"], "not_available")
        self.assertFalse(result["global_reliability_eligible"])


class ThreeCasePublicationTests(unittest.TestCase):
    def test_bootstrap_difference_is_b_minus_a(self):
        from publication.build_three_case_comparison import bootstrap_difference

        result = bootstrap_difference(
            np.zeros(20, dtype=float),
            np.full(20, 2.0),
            resamples=100,
            max_points=20,
            seed=1,
        )
        self.assertGreater(result["mean_difference_ci95_low"], 0.0)
        self.assertGreater(result["median_difference_ci95_low"], 0.0)

    def test_three_case_bundle_end_to_end(self):
        from publication.build_three_case_comparison import (
            build_comparison,
            infer_case_paths,
        )
        from publication.check_howto_sync import check_howto_sync
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        check_howto_sync()
        publication_config = json.loads(
            (project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            temp_root = Path(directory)
            roots = create_three_case_fixture(temp_root / "campaigns")
            cases = {
                key: infer_case_paths(key, root)
                for key, root in roots.items()
            }
            output_dir = temp_root / "publication"
            manifest = build_comparison(
                cases=cases,
                comparison_config={
                    "comparison_id": "synthetic_test",
                    "matched_input": {
                        "n_samples": 120,
                        "seed": 7,
                        "poison_concentration_mode": "nominal",
                    },
                    "bootstrap": {
                        "resamples": 100,
                        "max_points_per_case": 100,
                        "seed": 7,
                    },
                },
                publication_config=publication_config,
                output_dir=output_dir,
                include_conditional=False,
                requested_outputs=["k_eff"],
                skip_matched_input=False,
            )
            self.assertEqual(manifest["campaign_level_outputs"], ["k_eff"])
            self.assertEqual(manifest["matched_input_outputs"], ["k_eff"])
            self.assertTrue(
                (output_dir / "tables" / "table_three_case_campaign_uq.csv").is_file()
            )
            self.assertTrue(
                (output_dir / "tables" / "table_three_case_matched_differences.csv").is_file()
            )
            self.assertTrue(
                (
                    output_dir
                    / "figures"
                    / "campaign_level"
                    / "fig_three_case_campaign_cdf.png"
                ).is_file()
            )
            self.assertTrue(
                (
                    output_dir / "tables"
                    / "table_three_case_extra_sa_agreement.csv"
                ).is_file()
            )
            self.assertTrue(
                (
                    output_dir / "figures" / "supplementary"
                    / "fig_three_case_extra_sa_driver_consensus.pdf"
                ).is_file()
            )
            self.assertTrue(
                (output_dir / "three_case_comparison_manifest.json").is_file()
            )
            self.assertTrue(
                (output_dir / "tables" / "table_three_case_morris.csv").is_file()
            )
            self.assertTrue(
                (
                    output_dir
                    / "tables"
                    / "table_three_case_morris_sobol_agreement.csv"
                ).is_file()
            )
            self.assertTrue(
                (
                    output_dir
                    / "figures"
                    / "supplementary"
                    / "fig_three_case_morris_common_parameters.pdf"
                ).is_file()
            )

    def test_individual_calibration_figure_is_generated(self):
        from publication.build_publication import build_calibration_figures
        from publication.quality_gates import preferred_gp_quality
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        config = json.loads(
            (project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            cv_dir = campaigns["none"] / "03_surrogate" / "cv"
            quality = preferred_gp_quality(cv_dir, config)
            artifacts = build_calibration_figures(
                cv_dir, quality, config, root / "figures"
            )
            self.assertTrue(artifacts)
            self.assertTrue(
                (root / "figures" / "fig_calibration_k_eff.png").is_file()
            )
            self.assertTrue(
                (root / "figures" / "fig_calibration_k_eff.pdf").is_file()
            )

    def test_individual_morris_and_sobol_agreement_are_generated(self):
        from publication.build_publication import build_morris_outputs
        from publication.quality_gates import preferred_gp_quality
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        config = json.loads(
            (project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            campaign = campaigns["none"]
            quality = preferred_gp_quality(
                campaign / "03_surrogate/cv", config
            )
            artifacts, morris, agreement = build_morris_outputs(
                campaign / "06_sa/results",
                quality,
                config,
                root / "figures",
                include_conditional=False,
            )
            self.assertTrue(artifacts)
            self.assertEqual(set(morris["output"]), {"k_eff", "max_ppf"})
            self.assertFalse(agreement.empty)
            self.assertTrue(
                (root / "figures/fig_morris_screening.pdf").is_file()
            )

    def test_individual_extra_sa_outputs_are_generated(self):
        from publication.build_publication import build_extra_sa_outputs
        from publication.quality_gates import preferred_gp_quality
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        config = json.loads(
            (project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            campaign = campaigns["none"]
            quality = preferred_gp_quality(campaign / "03_surrogate/cv", config)
            artifacts, indices, agreement, consensus = build_extra_sa_outputs(
                campaign / "06_sa/results",
                quality,
                config,
                root / "figures",
                include_conditional=False,
            )
            self.assertTrue(artifacts)
            self.assertEqual(
                set(indices["method"]),
                {"delta", "pawn", "rbd_fast", "rsa", "hsic"},
            )
            self.assertEqual(set(indices["source"]), {"raw", "surrogate"})
            self.assertFalse(agreement.empty)
            self.assertFalse(consensus.empty)
            self.assertTrue(
                (root / "figures/fig_extra_sa_driver_consensus.pdf").is_file()
            )


class TwoCaseMethodologyTests(unittest.TestCase):
    def test_two_case_bundle_end_to_end(self):
        from publication.build_three_case_comparison import infer_case_paths
        from publication.build_two_case_methodology import (
            build_two_case_methodology,
        )
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        config_path = project / "publication" / "publication_config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            output = root / "paper_1_two_case"
            manifest = build_two_case_methodology(
                cases={
                    "a": infer_case_paths("none", campaigns["none"]),
                    "b": infer_case_paths(
                        "gadolinia", campaigns["gadolinia"]
                    ),
                },
                publication_config=config,
                publication_config_path=config_path,
                output_dir=output,
                requested_outputs=["k_eff"],
                matched_samples=120,
                bootstrap_resamples=100,
                bootstrap_max_points=100,
                seed=7,
            )
            self.assertEqual(manifest["quality_eligible_outputs"], ["k_eff"])
            self.assertEqual(
                manifest["matched_input_metadata"][
                    "common_parameters_in_reference_order"
                ][0],
                "pitch",
            )
            self.assertTrue(
                (
                    output
                    / "tables"
                    / "quality"
                    / "table_two_case_quality.csv"
                ).is_file()
            )
            self.assertTrue(
                (
                    output / "tables" / "sensitivity"
                    / "table_two_case_extra_sa_agreement.csv"
                ).is_file()
            )
            self.assertTrue(
                (
                    output / "figures" / "supplementary" / "sensitivity"
                    / "fig_two_case_extra_sa_driver_consensus.pdf"
                ).is_file()
            )
            self.assertTrue(
                (
                    output
                    / "figures"
                    / "main"
                    / "campaign_level"
                    / "fig_two_case_campaign_cdf.png"
                ).is_file()
            )
            self.assertTrue(
                (
                    output
                    / "figures"
                    / "main"
                    / "matched_input"
                    / "fig_two_case_matched_differences.pdf"
                ).is_file()
            )
            self.assertTrue(
                (output / "two_case_comparison_manifest.json").is_file()
            )
            self.assertTrue(
                (
                    output
                    / "tables"
                    / "sensitivity"
                    / "table_two_case_morris_sobol_agreement.csv"
                ).is_file()
            )
            self.assertTrue(
                (
                    output
                    / "figures"
                    / "main"
                    / "sensitivity"
                    / "fig_two_case_morris_sobol_agreement.pdf"
                ).is_file()
            )

    def test_two_case_keeps_priority_qoi_as_provisional_draft(self):
        from publication.build_three_case_comparison import infer_case_paths
        from publication.build_two_case_methodology import (
            build_two_case_methodology,
        )
        from tests.comparison_fixture import create_three_case_fixture

        project = Path(__file__).resolve().parents[1]
        config_path = project / "publication" / "publication_config.json"
        config = json.loads(config_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            campaigns = create_three_case_fixture(root / "campaigns")
            cv_report_path = (
                campaigns["gadolinia"]
                / "03_surrogate"
                / "cv"
                / "cv_report.json"
            )
            report = json.loads(cv_report_path.read_text(encoding="utf-8"))
            report["gp_k_eff"].pop("calibration")
            cv_report_path.write_text(json.dumps(report), encoding="utf-8")
            manifest = build_two_case_methodology(
                cases={
                    "a": infer_case_paths("none", campaigns["none"]),
                    "b": infer_case_paths(
                        "gadolinia", campaigns["gadolinia"]
                    ),
                },
                publication_config=config,
                publication_config_path=config_path,
                output_dir=root / "provisional",
                requested_outputs=["k_eff"],
                matched_samples=120,
                bootstrap_resamples=100,
                bootstrap_max_points=100,
                seed=7,
            )
            self.assertEqual(manifest["draft_included_outputs"], ["k_eff"])
            self.assertEqual(manifest["inference_eligible_outputs"], [])
            self.assertEqual(
                manifest["provisional_priority_outputs"], ["k_eff"]
            )

    def test_publication_config_declares_five_priority_qoi(self):
        project = Path(__file__).resolve().parents[1]
        config = json.loads(
            (project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            config["publication_scope"]["priority_qoi"],
            ["k_eff", "max_ppf", "pin_ppf", "axial_ppf", "total_ppf_fq"],
        )

    def test_shared_input_mismatch_is_not_silent(self):
        from publication.build_two_case_methodology import (
            validate_shared_input_definitions,
        )
        from surrogate.config import legacy_sampling_config

        names = ["pitch", "radius"]
        sampling_a = legacy_sampling_config(names, poison_type="none")
        sampling_b = legacy_sampling_config(names, poison_type="none")
        sampling_b["nominal"]["pitch"] += 0.01
        with self.assertRaisesRegex(ValueError, "shared-input"):
            validate_shared_input_definitions(
                sampling_a, sampling_b, allow_mismatch=False
            )


if __name__ == "__main__":
    unittest.main()
