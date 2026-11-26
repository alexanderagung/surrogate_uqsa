# Last updated: 2026-09-11 21:32:02 WIB
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from reactor.postprocess_statepoints import merge_with_original_results


class IncrementalPostprocessTests(unittest.TestCase):
    def test_unprocessed_and_failed_rows_keep_existing_qoi(self):
        with tempfile.TemporaryDirectory() as directory:
            runs_dir = Path(directory)
            original = pd.DataFrame(
                [
                    {"iteration": 1, "k_eff": 1.01, "status": "success", "error": ""},
                    {"iteration": 2, "k_eff": 1.02, "status": "success", "error": ""},
                ]
            )
            original.to_csv(runs_dir / "lhs_sensitivity_results.csv", index=False)
            processed = pd.DataFrame(
                [
                    {
                        "iteration": 2,
                        "k_eff": np.nan,
                        "status": "failed",
                        "error": "statepoint unavailable",
                    }
                ]
            )
            merged = merge_with_original_results(runs_dir, processed)
            self.assertEqual(merged["iteration"].tolist(), [1, 2])
            self.assertAlmostEqual(float(merged.loc[0, "k_eff"]), 1.01)
            self.assertAlmostEqual(float(merged.loc[1, "k_eff"]), 1.02)
            self.assertEqual(merged.loc[1, "status"], "failed")
            self.assertEqual(merged.loc[1, "error"], "statepoint unavailable")


if __name__ == "__main__":
    unittest.main()

