# Last updated: 2026-09-11 21:32:02 WIB

"""Ekstrak statepoint menjadi tabel kecil untuk generator gambar publikasi.

Script ini dijalankan di environment OpenMC. Keluaran CSV/JSON dapat disalin
ke komputer lokal tanpa membawa statepoint puluhan gigabyte.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from reactor.neutron_spectrum import extract_axial_spectrum, spacer_bin_mask
from reactor.convergence import (
    file_sha256,
    json_safe,
    latest_statepoint,
    read_convergence,
)
from reactor.power_distribution import compute_axial_shape, z_bin_centers
from reactor.reactor_physics import ENERGY_GROUP_LABELS, analyze_reactor_physics


def _mesh_tally(tally, value: str = "mean") -> np.ndarray:
    expanded = np.asarray(
        tally.get_reshaped_data(value=value, expand_dims=True), dtype=float
    )
    if expanded.ndim != 5 or expanded.shape[-2:] != (1, 1):
        raise ValueError(
            f"Tally {tally.name!r} tidak berbentuk (nx,ny,nz,1,1): "
            f"{expanded.shape}"
        )
    return expanded[..., 0, 0]


def _optional_tally(statepoint, name: str):
    try:
        return statepoint.get_tally(name=name)
    except LookupError:
        return None


def _relative(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=float)
    positive = values > 0.0
    if not np.any(positive):
        return np.full_like(values, np.nan)
    return values / np.mean(values[positive])


def _write_csv(frame: pd.DataFrame, path: Path, artifacts: list[Path]) -> None:
    if frame.empty:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, float_format="%.10g")
    artifacts.append(path)


def _input_row(sample_dir: Path, iteration: int) -> dict:
    for name in (
        "lhs_sensitivity_results_postprocessed.csv",
        "lhs_sensitivity_results.csv",
    ):
        path = sample_dir.parent / name
        if not path.exists():
            continue
        frame = pd.read_csv(path)
        row = frame.loc[pd.to_numeric(frame["iteration"], errors="coerce") == iteration]
        if not row.empty:
            return {
                key: (None if pd.isna(value) else value)
                for key, value in row.iloc[0].to_dict().items()
            }
    return {}


def extract_sample(
    sample_dir: Path,
    case: str,
    output_dir: Path,
    pin_height: float,
    plateau_batches: int,
) -> Path:
    import openmc

    sample_dir = sample_dir.expanduser().resolve()
    statepoint_path = latest_statepoint(sample_dir)
    geometry_path = sample_dir / "pin_geometry_map.csv"
    if not geometry_path.exists():
        raise FileNotFoundError(geometry_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    artifacts: list[Path] = []

    convergence = read_convergence(
        statepoint_path, case=case, plateau_batches=plateau_batches
    )
    _write_csv(convergence.frame, output_dir / "convergence.csv", artifacts)
    _write_csv(
        convergence.batch_frame,
        output_dir / "convergence_batch.csv",
        artifacts,
    )

    with openmc.StatePoint(statepoint_path) as statepoint:
        pin_geometry = pd.read_csv(geometry_path)
        physics = analyze_reactor_physics(
            statepoint, pin_geometry, pin_height=pin_height
        )
        pin_frame = physics["pin_df"].copy()
        positive = pin_frame["fission"] > 0.0
        pin_frame["fission_relative"] = np.nan
        if positive.any():
            pin_frame.loc[positive, "fission_relative"] = (
                pin_frame.loc[positive, "fission"]
                / pin_frame.loc[positive, "fission"].mean()
            )
        _write_csv(pin_frame, output_dir / "pin_quantities.csv", artifacts)

        axial_records = []
        fission_tally = statepoint.get_tally(name="fission_in_fuel_cells")
        score_tallies = {
            "fission": fission_tally,
            "kappa_fission": _optional_tally(statepoint, "kappa_fission_mesh"),
            "heating_local": _optional_tally(statepoint, "heating_local_mesh"),
        }
        for score, tally in score_tallies.items():
            if tally is None:
                continue
            grid = _mesh_tally(tally, "mean")
            grid_std = _mesh_tally(tally, "std_dev")
            mean = compute_axial_shape(grid)
            std = np.sqrt(np.sum(grid_std**2, axis=(0, 1)))
            z = z_bin_centers(pin_height, len(mean))
            relative = _relative(mean)
            for index in range(len(mean)):
                axial_records.append(
                    {
                        "case": case,
                        "iteration": convergence.iteration,
                        "score": score,
                        "z_cm": z[index],
                        "mean": mean[index],
                        "std": std[index],
                        "relative": relative[index],
                    }
                )
        _write_csv(
            pd.DataFrame(axial_records),
            output_dir / "axial_profiles.csv",
            artifacts,
        )

        spectrum_tally = _optional_tally(statepoint, "neutron_spectrum_axial")
        spectrum_records = []
        if spectrum_tally is not None:
            flux, edges = extract_axial_spectrum(spectrum_tally)
            z = z_bin_centers(pin_height, flux.shape[0])
            spacer = spacer_bin_mask(z)
            for iz, z_value in enumerate(z):
                region = "spacer" if spacer[iz] else "non_spacer"
                for ie, value in enumerate(flux[iz]):
                    spectrum_records.append(
                        {
                            "case": case,
                            "iteration": convergence.iteration,
                            "z_cm": z_value,
                            "region": region,
                            "energy_low_ev": edges[ie],
                            "energy_high_ev": edges[ie + 1],
                            "flux": value,
                        }
                    )
        _write_csv(
            pd.DataFrame(spectrum_records),
            output_dir / "neutron_spectrum.csv",
            artifacts,
        )

        flux_records = []
        flux_data = physics.get("flux_groups_radial") or physics.get("flux_groups")
        if flux_data is not None:
            mean = flux_data["mean"]
            std = flux_data["std"]
            if mean.shape[2] > 1:
                mean = np.sum(mean, axis=2, keepdims=True)
                std = np.sqrt(np.sum(std**2, axis=2, keepdims=True))
            for ix in range(mean.shape[0]):
                for iy in range(mean.shape[1]):
                    for group, label in enumerate(ENERGY_GROUP_LABELS):
                        value = mean[ix, iy, 0, group]
                        error = std[ix, iy, 0, group]
                        flux_records.append(
                            {
                                "case": case,
                                "iteration": convergence.iteration,
                                "mesh_x": ix,
                                "mesh_y": iy,
                                "energy_group": label,
                                "mean": value,
                                "std": error,
                                "relative_error_percent": (
                                    100.0 * error / value if value > 0.0 else np.nan
                                ),
                            }
                        )
            flux_frame = pd.DataFrame(flux_records)
            flux_frame["relative"] = flux_frame.groupby("energy_group")["mean"].transform(
                lambda values: values / values[values > 0.0].mean()
            )
        else:
            flux_frame = pd.DataFrame()
        _write_csv(flux_frame, output_dir / "energy_group_flux.csv", artifacts)

        leakage = physics.get("leakage")
        leakage_records = []
        if leakage is not None:
            for boundary, boundary_label in enumerate(("radial", "top", "bottom")):
                for group, group_label in enumerate(ENERGY_GROUP_LABELS):
                    leakage_records.append(
                        {
                            "case": case,
                            "iteration": convergence.iteration,
                            "boundary": boundary_label,
                            "energy_group": group_label,
                            "mean": leakage["mean"][boundary, group],
                            "std": leakage["std"][boundary, group],
                        }
                    )
        _write_csv(
            pd.DataFrame(leakage_records),
            output_dir / "boundary_leakage.csv",
            artifacts,
        )

        balance = physics.get("balance")
        balance_records = []
        if balance is not None:
            for component in ("production", "absorption", "leakage", "loss"):
                balance_records.append(
                    {
                        "case": case,
                        "iteration": convergence.iteration,
                        "component": component,
                        "mean": balance[component],
                        "std": balance[f"{component}_std"],
                    }
                )
        _write_csv(
            pd.DataFrame(balance_records),
            output_dir / "neutron_balance.csv",
            artifacts,
        )

        hot = physics.get("hot_channel")
        hot_frame = pd.DataFrame()
        if hot is not None:
            hot_frame = pd.DataFrame(
                {
                    "case": case,
                    "iteration": convergence.iteration,
                    "fuel_type": hot["fuel_type"],
                    "instance": hot["instance"],
                    "x_cm": hot["x"],
                    "y_cm": hot["y"],
                    "z_cm": hot["z_centers"],
                    "mean": hot["profile"],
                    "std": hot["profile_std"],
                    "relative": hot["profile"] / hot["joint_mean"],
                    "joint_ppf": hot["joint_ppf"],
                }
            )
        _write_csv(hot_frame, output_dir / "hot_channel.csv", artifacts)

        keff = {
            "nominal_value": float(statepoint.keff.nominal_value),
            "std_dev": float(statepoint.keff.std_dev),
        }

    metadata = {
        "schema_version": 1,
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(
            timespec="seconds"
        ),
        "case": case,
        "iteration": convergence.iteration,
        "sample_dir": str(sample_dir),
        "statepoint": str(statepoint_path),
        "statepoint_sha256": file_sha256(statepoint_path),
        "pin_geometry_sha256": file_sha256(geometry_path),
        "pin_height_cm": pin_height,
        "convergence": convergence.summary,
        "keff": keff,
        "input_row": _input_row(sample_dir, convergence.iteration),
        "artifacts": [path.name for path in artifacts],
    }
    metadata_path = output_dir / "openmc_publication_data_manifest.json"
    metadata_path.write_text(
        json.dumps(
            json_safe(metadata),
            indent=2,
            allow_nan=False,
            default=str,
        )
        + "\n",
        encoding="utf-8",
    )
    return metadata_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("none", "gadolinia", "erbia"), required=True)
    parser.add_argument("--sample-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--pin-height", type=float, default=200.0)
    parser.add_argument("--plateau-batches", type=int, default=10)
    args = parser.parse_args()
    if args.pin_height <= 0.0:
        parser.error("--pin-height harus positif.")
    if args.plateau_batches < 2:
        parser.error("--plateau-batches minimal 2.")
    path = extract_sample(
        args.sample_dir,
        args.case,
        args.output_dir,
        args.pin_height,
        args.plateau_batches,
    )
    print(f"[SUKSES] Data publikasi OpenMC -> {path}")


if __name__ == "__main__":
    main()
