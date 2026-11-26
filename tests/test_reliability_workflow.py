# Last updated: 2026-09-11 21:36:56 WIB
"""Uji sintetis; tidak memerlukan OpenMC atau model produksi."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from reliability.monte_carlo import event_summary, predict_batched
from reliability.comparison import matched_inputs
from workflow.storage import assert_writable, digest, inventory, write_json
from workflow.reuse import import_campaign, audit_campaign, approve, require_review
from workflow.config import default_config, initialize


class LinearModel:
    def predict(self, x):
        return np.asarray(x)[:, 0]


class StatisticsTests(unittest.TestCase):
    def test_zero_events(self):
        result = event_summary(np.ones(50000), 1.5)
        self.assertEqual(result["event_status"], "zero_observed")
        self.assertAlmostEqual(result["upper_one_sided"], 1 - .05 ** (1/50000), places=12)
        self.assertGreater(result["ci_two_sided"][1], result["upper_one_sided"])
        self.assertEqual(result["engineering_decision"], "not_assessed_no_target_pf")

    def test_all_events(self):
        result = event_summary(np.ones(100) * 2, 1.5)
        self.assertEqual(result["pf_estimate"], 1)
        self.assertLess(result["lower_one_sided"], 1)
        self.assertEqual(result["boundary_existence"], "not_determined")

    def test_mixed_and_direction(self):
        result = event_summary([1, 2, 3], 2)
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["equal_to_threshold"], 1)
        self.assertEqual(event_summary([1, 2, 3], 2, "less")["failures"], 1)

    def test_decision_and_precision(self):
        self.assertEqual(event_summary(np.ones(1000), 2, target_pf=.01)["engineering_decision"], "meets_target_on_surrogate")
        self.assertEqual(event_summary([1, 3], 2, max_interval_width=.01)["precision_status"], "insufficient")

    def test_invalid(self):
        for values in ([], [np.nan], [np.inf]):
            with self.assertRaises(ValueError):
                event_summary(values, 1)
        with self.assertRaises(ValueError):
            event_summary([1], 2, "unknown")

    def test_batched_exact(self):
        x = np.arange(43).reshape(-1, 1)
        np.testing.assert_equal(predict_batched(LinearModel(), x, 7), x[:, 0])


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.source, self.dest = self.base / "old", self.base / "new"
        write_json(self.source / "04_validation/validation_summary.json", {"n": 2000})

    def tearDown(self):
        self.temp.cleanup()

    def test_import_idempotent_and_write_guard(self):
        import_campaign(self.source, self.dest, ["04_validation"])
        import_campaign(self.source, self.dest, ["04_validation"])
        with self.assertRaises(ValueError):
            assert_writable(self.dest / "04_validation/out.json")
        with self.assertRaises(ValueError):
            assert_writable(self.dest)
        self.assertTrue((self.source / "04_validation/validation_summary.json").exists())

    def test_review_invalidation(self):
        import_campaign(self.source, self.dest, ["04_validation"])
        with self.assertRaises(ValueError):
            require_review(self.dest, ["04_validation"])
        approve(self.dest, ["04_validation"], "Reviewer", "Dataset, settings and validation evidence inspected.")
        require_review(self.dest, ["04_validation"])
        write_json(self.source / "04_validation/validation_summary.json", {"n": 1000})
        self.assertEqual(audit_campaign(self.dest)["sections"]["04_validation"]["status"], "changed_since_review")

    def test_path_independent_hash(self):
        write_json(self.base / "other/validation_summary.json", {"n": 2000})
        self.assertEqual(digest(inventory(self.base / "other")), digest(inventory(self.source / "04_validation")))

    def test_no_overwrite(self):
        (self.dest / "04_validation").mkdir(parents=True)
        write_json(self.dest / '04_validation/local.json', {'keep': True})
        with self.assertRaises(ValueError):
            import_campaign(self.source, self.dest, ["04_validation"])

    def test_empty_design_not_approved(self):
        (self.dest / "00_design").mkdir(parents=True)
        with self.assertRaises(ValueError):
            approve(self.dest, ["00_design"], "Reviewer", "This deliberately incomplete design must be rejected.")

    def test_upstream_change_invalidates_validation_review(self):
        write_json(self.source / "01_openmc/metadata.json", {"n": 2000})
        import_campaign(self.source, self.dest, ["01_openmc", "04_validation"])
        approve(self.dest, ["01_openmc", "04_validation"], "Reviewer", "Data and validation configurations reviewed together.")
        write_json(self.source / "01_openmc/metadata.json", {"n": 3000})
        self.assertEqual(audit_campaign(self.dest)["sections"]["04_validation"]["status"], "changed_since_review")


class ComparisonTests(unittest.TestCase):
    def configs(self):
        from surrogate.config import COMMON_PARAM_NAMES
        result = {}
        for case in ("none", "gadolinia", "erbia"):
            names = COMMON_PARAM_NAMES + (["poison_concentration"] if case != "none" else [])
            result[case] = {"parameter_names": names, "limits": {n: [0, 2] for n in names},
                            "nominal": {n: 1 for n in names}, "std": {n: .3 for n in names}}
        return result

    def test_matched_nominal(self):
        result = matched_inputs(self.configs(), 100, 4, "nominal")
        np.testing.assert_equal(result["none"], result["erbia"][:, :9])
        np.testing.assert_equal(result["erbia"][:, -1], np.ones(100))

    def test_matched_quantile(self):
        result = matched_inputs(self.configs(), 100, 4, "sampled_shared_quantile")
        np.testing.assert_equal(result["gadolinia"], result["erbia"])
        self.assertGreater(np.std(result["erbia"][:, -1]), 0)

    def test_mismatch_rejected(self):
        configs = self.configs()
        configs["erbia"]["std"]["pitch"] = .1
        with self.assertRaises(ValueError):
            matched_inputs(configs, 10, 1, "nominal")

    def test_joint_uses_paired_event_and_keeps_provisional(self):
        from reliability.comparison import run_comparison
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            configs = self.configs()
            roots = {case: root / case for case in configs}
            for case, directory in roots.items():
                write_json(directory / "01_openmc/results/sampling_config.json", configs[case])
            write_json(root / "quality.json", {})
            settings = {**default_config()["reliability"], **default_config()["comparison"], "n_samples": 30}
            settings["joint_criteria"] = [{"output": "max_ppf", "threshold": 2.3, "direction": "greater", "basis": "synthetic"}]
            with patch("reliability.comparison.load_model", return_value=LinearModel()), \
                 patch("reliability.comparison.quality", return_value={"global_reliability_eligible": True}):
                result = run_comparison(roots, settings, root / "quality.json", root / "comparison", delta_rho_min=.1)
            self.assertEqual(result["joint_screening"][0]["mc"]["pf_estimate"], 1)
            with patch("reliability.comparison.load_model", return_value=LinearModel()), \
                 patch("reliability.comparison.quality", return_value={"global_reliability_eligible": False}):
                result = run_comparison(roots, settings, root / "quality.json", root / "provisional")
            self.assertEqual(len(result["rows"]), 10)
            self.assertTrue(all(r["interpretation"] == "provisional_not_for_reliability" for r in result["rows"]))
            self.assertEqual(result["joint_screening"][0]["status"], "blocked_quality_or_missing_output")


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_json(self.root / "01_openmc/results/sampling_config.json", {})
        write_json(self.root / "quality.json", {})
        self.settings = default_config()["reliability"]
        self.criterion = self.settings["limits"][0]

    def tearDown(self):
        self.temp.cleanup()

    def run_case(self, gate, predictions, methods=None, resume=False):
        from reliability.engine import run_criterion
        if methods:
            self.settings["methods"] = methods
        with patch("reliability.engine.quality", return_value={"global_reliability_eligible": gate, "gate_reason": "synthetic"}), \
             patch("reliability.engine.load_model", return_value=LinearModel()), \
             patch("reliability.engine.cached_predictions", return_value=(np.array(predictions), "synthetic")):
            return run_criterion(self.root, "none", self.criterion, self.settings, self.root / "quality.json", resume)

    def test_gate_blocks_without_loading(self):
        result = self.run_case(False, [1.4])
        self.assertEqual(result["execution_status"], "blocked_quality")
        self.assertNotIn("mc", result)

    def test_zero_does_not_call_solver(self):
        with patch("reliability.solvers.safely_run") as call:
            result = self.run_case(True, [1.4] * 100, ["mc", "form", "subset"])
            call.assert_not_called()
        self.assertEqual(result["execution_status"], "complete")
        self.assertEqual(result["methods"]["form"]["status"], "not_attempted")

    def test_failed_solver_keeps_mc(self):
        with patch("reliability.solvers.safely_run", return_value={"status": "failed", "error": "budget"}):
            result = self.run_case(True, [1.4, 1.6], ["mc", "form"])
        self.assertEqual(result["execution_status"], "partial")
        self.assertEqual(result["mc"]["pf_estimate"], .5)

    def test_resume_completed_method(self):
        with patch("reliability.solvers.safely_run", return_value={"status": "complete", "pf": .5}) as call:
            self.run_case(True, [1.4, 1.6], ["mc", "form"])
            self.run_case(True, [1.4, 1.6], ["mc", "form"], resume=True)
            self.assertEqual(call.call_count, 1)

    def test_exception_is_labeled_failed(self):
        result = self.run_case(True, [np.nan])
        self.assertEqual(result["execution_status"], "failed")
        self.assertNotIn("mc", result)

    def test_publication_mc_and_stale_detection(self):
        from publication.reliability_evidence import build, collect, write_context
        from workflow.storage import file_hash
        self.run_case(True, [1.4, 1.6])
        directory = self.root / "07_reliability/cache"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "k_eff_synthetic.npy"
        np.save(path, [1.4, 1.6])
        write_json(path.with_suffix(".json"), {"sha256": file_hash(path)})
        build({"none": self.root}, self.root / "publication")
        write_context({"none": self.root}, self.root / "context")
        self.assertTrue((self.root / "publication/figures/reliability_k_eff.pdf").is_file())
        self.assertTrue((self.root / "publication/figures/threshold_sensitivity_k_eff.png").is_file())
        self.assertTrue((self.root / "context/common/RELIABILITY_SCREENING.csv").is_file())
        write_json(self.root / "03_surrogate/models/changed.json", {"different": True})
        self.assertEqual(collect({"none": self.root})[0]["execution_status"], "stale_or_unverified")


class OrchestrationTests(unittest.TestCase):
    def test_failure_does_not_stop_next_case(self):
        import workflow.__main__ as cli
        from workflow.config import TAGS
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            initialize(project / 'config.json')
            criteria = json.loads((project / 'criteria.json').read_text())
            criteria['limits'] = criteria['limits'][:1]
            write_json(project / 'criteria.json', criteria)
            outcomes = [{"execution_status": "complete", "fingerprint": "a"},
                        RuntimeError("synthetic gadolinia failure"),
                        {"execution_status": "complete", "fingerprint": "b"}]
            with patch.object(cli, "PROJECT", project), patch("workflow.config.PROJECT", project), \
                 patch.object(cli, "require_review"), \
                 patch("reliability.engine.run_criterion", side_effect=outcomes) as run, \
                 patch("sys.argv", ["workflow", "--config", str(project / "config.json"), "reliability"]):
                with self.assertRaises(SystemExit) as error:
                    cli.main()
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(run.call_count, 3)
            manifest = json.loads((project / "campaign_results" / TAGS["erbia"] / "07_reliability/reliability_run_manifest.json").read_text())
            self.assertEqual(manifest["outputs"]["k_eff"]["status"], "complete")

    def test_standalone_case_argument(self):
        import workflow.__main__ as cli
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            initialize(project / 'config.json')
            with patch.object(cli, "PROJECT", project), patch("workflow.config.PROJECT", project), \
                 patch("sys.argv", ["workflow", "--config", str(project / "config.json"), "--cases", "none", "status"]):
                cli.main()


if __name__ == "__main__":
    unittest.main()
