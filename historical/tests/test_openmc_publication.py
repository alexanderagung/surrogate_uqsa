# Last updated: 2026-07-29 11:20:00 WIB

"""Uji regresi untuk ekstraksi konvergensi dan pemilihan statepoint publikasi."""

from __future__ import annotations

import json
from pathlib import Path

import h5py
import numpy as np
import pandas as pd

from openmc_convergence import json_safe, latest_statepoint, read_convergence
from select_openmc_publication_samples import matched_input, nominal_nearest


PARAMETERS = (
    "pitch",
    "radius",
    "enrichment_a",
    "enrichment_b",
    "enrichment_c",
    "fuel_density",
    "clad_density",
    "clad_thickness",
    "gap_thickness",
)


def _write_statepoint(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    generations_per_batch = 5
    generations = 20
    with h5py.File(path, "w") as handle:
        handle["generations_per_batch"] = generations_per_batch
        handle["n_batches"] = 4
        handle["n_inactive"] = 2
        handle["n_particles"] = 30000
        # Dua inactive batch mean masing-masing 1.02 dan 1.07: slope 0.05/batch.
        handle["entropy"] = np.r_[
            np.full(5, 1.02),
            np.full(5, 1.07),
            np.full(10, 1.10),
        ]
        handle["k_generation"] = np.linspace(0.95, 1.05, generations)


def _write_campaign(path: Path, offset: float = 0.0) -> Path:
    path.mkdir()
    rows = []
    nominal = {}
    std = {}
    for name_index, name in enumerate(PARAMETERS):
        nominal[name] = float(name_index + 1)
        std[name] = 0.1
    for iteration, delta in ((1, 0.4), (2, 0.0), (3, -0.3)):
        row = {
            "iteration": iteration,
            "sample_name": f"sample_{iteration:04d}",
            "status": "success",
        }
        for name in PARAMETERS:
            row[name] = nominal[name] + delta + offset
        rows.append(row)
    results = path / "lhs_sensitivity_results.csv"
    pd.DataFrame(rows).to_csv(results, index=False)
    (path / "sampling_config.json").write_text(
        json.dumps(
            {
                "parameter_names": list(PARAMETERS),
                "nominal": nominal,
                "std": std,
            }
        ),
        encoding="utf-8",
    )
    return results


def test_convergence_uses_dynamic_inactive_boundary_and_batch_slope(tmp_path):
    statepoint = tmp_path / "sample_0012" / "statepoint.4.h5"
    _write_statepoint(statepoint)

    record = read_convergence(statepoint, "none", plateau_batches=2)

    assert record.iteration == 12
    assert record.summary["inactive_end_generation"] == 10
    assert record.frame["is_inactive"].sum() == 10
    assert len(record.batch_frame) == 4
    assert np.isclose(record.summary["entropy_slope_per_batch"], 0.05)
    assert np.isclose(record.summary["entropy_slope_per_generation"], 0.01)


def test_json_safe_replaces_nonfinite_values():
    assert json_safe({"nan": np.nan, "inf": np.inf, "value": np.float64(2.0)}) == {
        "nan": None,
        "inf": None,
        "value": 2.0,
    }


def test_latest_statepoint_uses_numeric_batch_order(tmp_path):
    sample = tmp_path / "sample_0001"
    _write_statepoint(sample / "statepoint.9.h5")
    _write_statepoint(sample / "statepoint.100.h5")

    assert latest_statepoint(sample).name == "statepoint.100.h5"


def test_nominal_nearest_and_matched_input_are_auditable(tmp_path):
    none = _write_campaign(tmp_path / "none")
    gadolinia = _write_campaign(tmp_path / "gadolinia")

    selected = nominal_nearest("none", none)
    assert selected["iteration"] == 2
    assert selected["normalized_distance_to_nominal"] == 0.0

    paired = matched_input({"none": none, "gadolinia": gadolinia}, decimals=6)
    assert {item["case"] for item in paired} == {"none", "gadolinia"}
    assert {item["iteration"] for item in paired} == {2}
