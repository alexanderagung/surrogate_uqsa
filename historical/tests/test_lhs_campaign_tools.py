# Last updated: 2026-07-21 13:00:22 WIB
from __future__ import annotations

import tempfile
import unittest
import inspect
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import qmc

from lhs_campaign_config import get_sampling_config
from lhs_campaign_tools.design import (
    build_augmented_design,
    build_direct_sliced_design,
    transform_uniform,
)
from lhs_campaign_tools.io import load_design_bundle, write_design_bundle
from lhs_campaign_tools.runner import (
    atomic_upsert_result,
    backfill_design_metadata,
    filter_resume_cases,
    read_settings_metadata,
)
from surrogate.config import legacy_sampling_config


class DesignTests(unittest.TestCase):
    def setUp(self):
        parameters = inspect.signature(get_sampling_config).parameters
        kwargs = {"poison_type": "gadolinia"} if "poison_type" in parameters else {}
        self.config = get_sampling_config(**kwargs)

    def test_erbia_default_is_10_wt_percent(self):
        parameters = inspect.signature(get_sampling_config).parameters
        if "poison_type" not in parameters:
            self.skipTest("Campaign config tidak mendukung poison_type")
        config = get_sampling_config(poison_type="erbia")
        self.assertEqual(config["nominal"]["poison_concentration"], 10.0)
        self.assertEqual(config["limits"]["poison_concentration"], [9.5, 10.5])
        legacy = legacy_sampling_config(
            param_names=["poison_concentration"], poison_type="erbia"
        )
        self.assertEqual(legacy["nominal"]["poison_concentration"], 10.0)

    def test_direct_sliced_is_exact_for_slices_and_union(self):
        design, report = build_direct_sliced_design(
            self.config, total_samples=32, seed=123, candidates=4
        )
        self.assertTrue(report["validated"])
        self.assertEqual(report["combined_total_strata_violations"], 0)
        self.assertEqual(set(design["sampling_batch"]), {"slice_1", "slice_2"})
        for batch in report["batches"].values():
            self.assertEqual(batch["total_strata_violations"], 0)

    def test_augmentation_reconstructs_and_preserves_base(self):
        n = 16
        uniform = qmc.LatinHypercube(
            d=len(self.config["parameter_names"]), seed=54321
        ).random(n)
        physical = transform_uniform(uniform, self.config)
        base = pd.DataFrame(physical, columns=self.config["parameter_names"])
        base.insert(0, "iteration", np.arange(1, n + 1))
        design, report = build_augmented_design(
            base,
            self.config,
            total_samples=2 * n,
            base_seed=54321,
            augmentation_seed=98765,
            candidates=4,
        )
        self.assertTrue(report["validated"])
        self.assertEqual(report["reconstruction"]["matching_rows"], n)
        self.assertEqual(report["rounded_5_duplicate_count"], 0)
        self.assertEqual(len(design), 2 * n)

    def test_bundle_checksum_and_validation(self):
        design, report = build_direct_sliced_design(
            self.config, total_samples=16, seed=7, candidates=2
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "design.csv"
            manifest = write_design_bundle(design, self.config, report, path)
            loaded, loaded_manifest = load_design_bundle(path)
            self.assertEqual(len(loaded), len(design))
            self.assertEqual(loaded_manifest["design_id"], manifest["design_id"])

    def test_atomic_upsert_and_resume(self):
        design, report = build_direct_sliced_design(
            self.config, total_samples=8, seed=11, candidates=2
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.csv"
            existing = pd.DataFrame()
            existing = atomic_upsert_result(
                path, existing, {"iteration": 1, "status": "failed", "k_eff": np.nan}
            )
            existing = atomic_upsert_result(
                path, existing, {"iteration": 1, "status": "success", "k_eff": 1.1}
            )
            self.assertEqual(len(existing), 1)
            self.assertEqual(existing.iloc[0]["status"], "success")
            existing = backfill_design_metadata(existing, design, path)
            self.assertEqual(existing.iloc[0]["design_id"], design.iloc[0]["design_id"])
            selected, skipped = filter_resume_cases(
                design.iloc[:2], existing, resume=True, retry_failed=False
            )
            self.assertEqual(skipped, [1])
            self.assertEqual(selected["iteration"].tolist(), [2])

            mixed = pd.DataFrame(
                [
                    {"iteration": 1, "status": "success"},
                    {"iteration": 2, "status": "failed"},
                ]
            )
            selected, skipped = filter_resume_cases(
                design.iloc[:2], mixed, resume=False, retry_failed=True
            )
            self.assertEqual(skipped, [1])
            self.assertEqual(selected["iteration"].tolist(), [2])

    def test_resume_normalizes_status_whitespace(self):
        design, _ = build_direct_sliced_design(
            self.config, total_samples=8, seed=13, candidates=2
        )
        existing = pd.DataFrame(
            [
                {"iteration": 1, "status": " success "},
                {"iteration": 2, "status": "FAILED"},
            ]
        )
        selected, skipped = filter_resume_cases(
            design.iloc[:2], existing, resume=True, retry_failed=True
        )
        self.assertEqual(skipped, [1])
        self.assertEqual(selected["iteration"].tolist(), [2])

    def test_settings_metadata_tolerates_interrupted_xml(self):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            missing = read_settings_metadata(directory / "missing.xml")
            self.assertTrue(np.isnan(missing["active_histories"]))

            empty = directory / "empty.xml"
            empty.write_text("", encoding="utf-8")
            empty_metadata = read_settings_metadata(empty)
            self.assertTrue(np.isnan(empty_metadata["particles"]))

            partial = directory / "partial.xml"
            partial.write_text("<settings><batches>100", encoding="utf-8")
            partial_metadata = read_settings_metadata(partial)
            self.assertTrue(np.isnan(partial_metadata["batches"]))

            valid = directory / "valid.xml"
            valid.write_text(
                """<settings>
                <generations_per_batch>5</generations_per_batch>
                <batches>100</batches>
                <inactive>30</inactive>
                <particles>30000</particles>
                </settings>""",
                encoding="utf-8",
            )
            valid_metadata = read_settings_metadata(valid)
            self.assertEqual(valid_metadata["active_histories"], 10_500_000)


if __name__ == "__main__":
    unittest.main()
