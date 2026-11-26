# Last updated: 2026-09-11 21:32:02 WIB

"""Post-process existing OpenMC LHS statepoints without rerunning OpenMC.

This script scans ``lhs_runs_<poison-type>/sample_*`` directories, reads the latest
``statepoint.*.h5`` in every sample directory, and recomputes:

* assembly-level radial PPF;
* pin-level radial PPF;
* core-averaged axial PPF; and
* the engineering product approximation F_q = pin_ppf * axial_ppf.

When present in newer statepoints, the script also exports and plots the
axial ``kappa-fission`` and ``heating-local`` profiles, broad-group neutron
flux, reaction-rate maps, Gd/Er absorption, boundary leakage, neutron balance,
relative errors, and the direct pin-by-axial hot channel. Older statepoints
that only contain the fission tally remain supported.

The mesh tally is expanded with OpenMC's ``get_reshaped_data`` API.  This is
important because a plain NumPy C-order reshape mixes OpenMC's x-fastest mesh
bin ordering across the x, y, and z axes.

The original LHS result CSV and all statepoint files are left unchanged.
"""

from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

from surrogate.config import POISON_TYPES


SCRIPT_DIR = Path(__file__).resolve().parents[1]
SAMPLE_RE = re.compile(r"^sample_(\d+)")
STATEPOINT_RE = re.compile(r"^statepoint\.(\d+)\.h5$")
QOI_COLUMNS = (
    "max_ppf",
    "pin_ppf",
    "axial_ppf",
    "total_ppf_fq",
    "k_eff",
    "k_eff_std",
)
ENERGY_QOI_COLUMNS = (
    "kappa_fission_axial_ppf",
    "heating_local_axial_ppf",
)
EXTENDED_PHYSICS_COLUMNS = (
    "direct_hot_channel_fq",
    "hot_channel_rel_err_percent",
    "leakage_total_per_source",
    "radial_leakage_fraction",
    "neutron_production_to_loss",
)
RUN_SETTING_COLUMNS = (
    "generations_per_batch",
    "batches",
    "inactive",
    "particles",
    "active_histories",
)
OPTIONAL_AXIAL_TALLIES = {
    "kappa_fission": {
        "tally_name": "kappa_fission_mesh",
        "title": "Bentuk daya aksial kappa-fission",
        "x_label": "Daya relatif (kappa-fission/rerata)",
    },
    "heating_local": {
        "tally_name": "heating_local_mesh",
        "title": "Bentuk daya aksial heating-local",
        "x_label": "Daya relatif (heating-local/rerata)",
    },
}


def load_openmc_dependencies() -> None:
    """Load heavy dependencies only when statepoints will actually be read."""
    global openmc, extract_axial_spectrum, plot_spectrum_suite
    global compute_assembly_ppf, compute_axial_ppf, compute_axial_shape
    global compute_pin_ppf, compute_total_ppf_fq, plot_axial_shape
    global plot_pin_power_map, z_bin_centers
    global analyze_reactor_physics, plot_reactor_physics_suite

    import openmc as openmc_module
    from reactor.neutron_spectrum import extract_axial_spectrum, plot_spectrum_suite
    from reactor.power_distribution import (
        compute_assembly_ppf,
        compute_axial_ppf,
        compute_axial_shape,
        compute_pin_ppf,
        compute_total_ppf_fq,
        plot_axial_shape,
        plot_pin_power_map,
        z_bin_centers,
    )
    from reactor.reactor_physics import analyze_reactor_physics, plot_reactor_physics_suite

    openmc = openmc_module


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Hitung ulang PPF dan profil daya dari seluruh statepoint LHS "
            "tanpa menjalankan OpenMC."
        )
    )
    parser.add_argument(
        "--iteration-min",
        type=int,
        default=None,
        help="Process only global iterations >= this value.",
    )
    parser.add_argument(
        "--iteration-max",
        type=int,
        default=None,
        help="Process only global iterations <= this value.",
    )
    parser.add_argument(
        "--poison-type", choices=POISON_TYPES, default="none",
        help="Kasus reaktor untuk menentukan default folder hasil.",
    )
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=None,
        help="Folder run; default: lhs_runs_<poison-type> di sebelah script.",
    )
    parser.add_argument(
        "--results-output",
        type=Path,
        default=None,
        help=(
            "CSV rekap keluaran. Default: "
            "<runs-dir>/lhs_sensitivity_results_postprocessed.csv."
        ),
    )
    parser.add_argument(
        "--axial-output",
        type=Path,
        default=None,
        help=(
            "CSV profil aksial long-form. Default: "
            "<runs-dir>/axial_power_shapes_postprocessed.csv."
        ),
    )
    parser.add_argument(
        "--plots-dir",
        type=Path,
        default=None,
        help=(
            "Root folder plot. Default: <runs-dir>/postprocessed_plots. "
            "Untuk layout kampanye baru gunakan <campaign>/01_openmc/plots."
        ),
    )
    parser.add_argument(
        "--plots",
        choices=("none", "axial", "all"),
        default="axial",
        help=(
            "Plot yang dibuat: none, axial untuk seluruh sampel (default), "
            "atau all termasuk peta daya pin."
        ),
    )
    parser.add_argument(
        "--spectrum-plots",
        choices=("none", "first", "all"),
        default="first",
        help=(
            "Plot spektrum neutron: none, hanya sampel pertama (default), "
            "atau all untuk seluruh sampel. Dipisahkan dari --plots karena "
            "satu sampel menghasilkan empat plot spektrum."
        ),
    )
    parser.add_argument(
        "--physics-plots",
        choices=("none", "first", "all"),
        default="first",
        help=(
            "Plot fisika reaktor tambahan: none, sampel pertama (default), "
            "atau seluruh sampel. Statepoint lama hanya menghasilkan plot "
            "untuk tally yang tersedia."
        ),
    )
    parser.add_argument(
        "--pin-height",
        type=float,
        default=200.0,
        help="Tinggi aktif pin dalam cm untuk koordinat plot aksial (default: 200).",
    )
    return parser.parse_args()


def sample_iteration(sample_dir: Path) -> int:
    match = SAMPLE_RE.match(sample_dir.name)
    if match is None:
        raise ValueError(f"Nama folder sampel tidak dikenali: {sample_dir.name}")
    return int(match.group(1))


def latest_statepoint(sample_dir: Path) -> Path:
    """Return the statepoint with the highest batch number."""
    candidates = []
    for path in sample_dir.glob("statepoint.*.h5"):
        match = STATEPOINT_RE.match(path.name)
        if match is not None:
            candidates.append((int(match.group(1)), path))

    if not candidates:
        raise FileNotFoundError(f"Tidak ada statepoint.*.h5 di {sample_dir}")
    return max(candidates, key=lambda item: item[0])[1]


def read_run_settings(sample_dir: Path) -> dict:
    """Read OpenMC histories metadata from one sample's settings.xml."""
    path = sample_dir / "settings.xml"
    if not path.is_file():
        return {column: np.nan for column in RUN_SETTING_COLUMNS}

    root = ET.parse(path).getroot()
    values = {}
    for name in RUN_SETTING_COLUMNS[:-1]:
        node = root.find(name)
        values[name] = int(node.text) if node is not None and node.text else np.nan

    required = [values[name] for name in RUN_SETTING_COLUMNS[:-1]]
    if all(np.isfinite(required)):
        values["active_histories"] = int(
            (values["batches"] - values["inactive"])
            * values["generations_per_batch"]
            * values["particles"]
        )
    else:
        values["active_histories"] = np.nan
    return values


def correctly_reshaped_mesh_tally(tally: openmc.Tally) -> np.ndarray:
    """Return mesh tally mean as (n_x, n_y, n_z), preserving bin order."""
    expanded = np.asarray(
        tally.get_reshaped_data(value="mean", expand_dims=True)
    )
    tally_name = getattr(tally, "name", "mesh tally")
    if expanded.ndim != 5 or expanded.shape[-2:] != (1, 1):
        raise ValueError(
            f"Tally {tally_name!r} diharapkan memiliki bentuk "
            f"(n_x, n_y, n_z, 1, 1), tetapi ditemukan {expanded.shape}."
        )

    grid = expanded[..., 0, 0]
    if grid.ndim != 3:
        raise ValueError(f"Mesh tally {tally_name!r} harus 3D, tetapi ditemukan bentuk {grid.shape}.")
    if not np.any(grid > 0.0):
        raise ValueError(f"Seluruh nilai tally mesh {tally_name!r} nol atau tidak valid.")
    return grid


def relative_axial_shape(axial_shape: np.ndarray, score_name: str) -> np.ndarray:
    positive = axial_shape > 0.0
    if not np.any(positive):
        raise ValueError(f"Profil aksial {score_name} tidak memiliki nilai positif.")
    return axial_shape / float(np.mean(axial_shape[positive]))


def process_sample(
    sample_dir: Path,
    pin_height: float,
    plots: str,
    plots_dir: Path,
    plot_spectrum: bool = False,
    plot_physics: bool = False,
) -> tuple[dict, list[dict]]:
    iteration = sample_iteration(sample_dir)
    statepoint_path = latest_statepoint(sample_dir)
    run_settings = read_run_settings(sample_dir)
    geometry_path = sample_dir / "pin_geometry_map.csv"
    if not geometry_path.is_file():
        raise FileNotFoundError(f"File tidak ditemukan: {geometry_path}")

    with openmc.StatePoint(statepoint_path) as sp:
        tally = sp.get_tally(name="fission_in_fuel_cells")
        fission_grid_3d = correctly_reshaped_mesh_tally(tally)
        fission_grid_std = np.asarray(
            tally.get_reshaped_data(value="std_dev", expand_dims=True)
        )[..., 0, 0]
        axial_shape = compute_axial_shape(fission_grid_3d)
        axial_shapes = {"fission": axial_shape}

        # Statepoint lama belum mempunyai kedua energy-deposition tally ini.
        # Lewati secara aman agar post-processing fission lama tetap bekerja.
        for score_name, metadata in OPTIONAL_AXIAL_TALLIES.items():
            try:
                energy_tally = sp.get_tally(name=metadata["tally_name"])
            except LookupError:
                continue
            energy_grid = correctly_reshaped_mesh_tally(energy_tally)
            if energy_grid.shape != fission_grid_3d.shape:
                raise ValueError(
                    f"Bentuk mesh {metadata['tally_name']} {energy_grid.shape} tidak sama "
                    f"dengan mesh fission {fission_grid_3d.shape}."
                )
            axial_shapes[score_name] = compute_axial_shape(energy_grid)

        spectrum_by_z_energy = spectrum_energy_edges = None
        try:
            spectrum_tally = sp.get_tally(name="neutron_spectrum_axial")
        except LookupError:
            pass
        else:
            spectrum_by_z_energy, spectrum_energy_edges = extract_axial_spectrum(spectrum_tally)
            if spectrum_by_z_energy.shape[0] != fission_grid_3d.shape[2]:
                raise ValueError(
                    "Jumlah bin aksial neutron_spectrum_axial "
                    f"({spectrum_by_z_energy.shape[0]}) tidak sama dengan mesh daya "
                    f"({fission_grid_3d.shape[2]})."
                )

        pin_geometry_df = pd.read_csv(geometry_path)
        if "fuel_type" not in pin_geometry_df.columns:
            raise ValueError(f"Kolom fuel_type tidak ditemukan dalam {geometry_path}")

        physics = analyze_reactor_physics(
            sp,
            pin_geometry_df,
            pin_height=pin_height,
        )
        pin_df = physics["pin_df"]
        if not np.any(pin_df["fission"].to_numpy(dtype=float) > 0.0):
            raise LookupError(
                "Tidak ada tally fission_pin_* yang cocok dengan pin_geometry_map.csv."
            )

        max_ppf = compute_assembly_ppf(fission_grid_3d)
        axial_ppf = compute_axial_ppf(fission_grid_3d)
        pin_ppf = compute_pin_ppf(pin_df)
        total_ppf_fq = compute_total_ppf_fq(pin_ppf, axial_ppf)
        k_eff_mean = sp.keff.nominal_value
        k_eff_std = sp.keff.std_dev

        hot_channel = physics.get("hot_channel")
        leakage = physics.get("leakage")
        balance = physics.get("balance")

    z_centers = z_bin_centers(pin_height, len(axial_shape))
    relative_shapes = {
        score_name: relative_axial_shape(shape, score_name)
        for score_name, shape in axial_shapes.items()
    }

    short_name = f"sample_{iteration:03d}"
    if plots in {"axial", "all"}:
        axial_plot_dir = plots_dir / "axial"
        axial_plot_dir.mkdir(parents=True, exist_ok=True)
        plot_axial_shape(
            z_centers,
            axial_shape,
            axial_plot_dir / f"axial_shape_{short_name}.png",
            title=f"Bentuk daya aksial - {short_name}",
        )
        for score_name, metadata in OPTIONAL_AXIAL_TALLIES.items():
            if score_name not in axial_shapes:
                continue
            plot_axial_shape(
                z_centers,
                axial_shapes[score_name],
                axial_plot_dir / f"axial_{score_name}_{short_name}.png",
                title=f"{metadata['title']} - {short_name}",
                x_label=metadata["x_label"],
            )

    if plot_spectrum and spectrum_by_z_energy is not None:
        plot_spectrum_suite(
            spectrum_by_z_energy,
            spectrum_energy_edges,
            z_centers,
            plots_dir / "spectrum",
            sample_label=short_name,
        )

    if plot_physics:
        plot_reactor_physics_suite(
            physics,
            fission_grid_3d,
            fission_grid_std,
            plots_dir / "reactor_physics",
            sample_label=short_name,
        )

    if plots == "all":
        pin_plot_dir = plots_dir / "pin"
        pin_plot_dir.mkdir(parents=True, exist_ok=True)
        plot_pin_power_map(
            pin_df,
            pin_plot_dir / f"pin_power_map_{short_name}.png",
            title=f"Peta daya relatif pin - {short_name}",
        )

    result = {
        "iteration": iteration,
        "sample_name": sample_dir.name,
        "sample_dir": str(sample_dir.resolve()),
        "statepoint_file": statepoint_path.name,
        "n_axial_bins": len(axial_shape),
        **run_settings,
        "max_ppf": max_ppf,
        "pin_ppf": pin_ppf,
        "axial_ppf": axial_ppf,
        "total_ppf_fq": total_ppf_fq,
        "k_eff": k_eff_mean,
        "k_eff_std": k_eff_std,
        "kappa_fission_axial_ppf": (
            float(np.max(relative_shapes["kappa_fission"]))
            if "kappa_fission" in relative_shapes
            else np.nan
        ),
        "heating_local_axial_ppf": (
            float(np.max(relative_shapes["heating_local"]))
            if "heating_local" in relative_shapes
            else np.nan
        ),
        "direct_hot_channel_fq": (
            hot_channel["joint_ppf"] if hot_channel is not None else np.nan
        ),
        "hot_channel_rel_err_percent": (
            hot_channel["max_rel_err_percent"]
            if hot_channel is not None else np.nan
        ),
        "leakage_total_per_source": (
            float(np.sum(leakage["mean"])) if leakage is not None else np.nan
        ),
        "radial_leakage_fraction": (
            float(np.sum(leakage["mean"][0, :]) / np.sum(leakage["mean"]))
            if leakage is not None and np.sum(leakage["mean"]) > 0.0
            else np.nan
        ),
        "neutron_production_to_loss": (
            balance["production_to_loss"] if balance is not None else np.nan
        ),
        "available_axial_scores": ",".join(axial_shapes),
        "has_neutron_spectrum": spectrum_by_z_energy is not None,
        "has_extended_physics": any(
            value is not None for value in (physics.get("flux_groups"), leakage, balance, hot_channel)
        ),
        "status": "success",
        "error": "",
    }
    axial_records = []
    for index, z in enumerate(z_centers):
        record = {
            "iteration": iteration,
            "sample_name": sample_dir.name,
            "z_cm": float(z),
            "fission": float(axial_shapes["fission"][index]),
            "relative_power": float(relative_shapes["fission"][index]),
        }
        for score_name in OPTIONAL_AXIAL_TALLIES:
            if score_name in axial_shapes:
                record[score_name] = float(axial_shapes[score_name][index])
                record[f"{score_name}_relative_power"] = float(relative_shapes[score_name][index])
        axial_records.append(record)
    return result, axial_records


def failed_result(sample_dir: Path, error: Exception) -> dict:
    return {
        "iteration": sample_iteration(sample_dir),
        "sample_name": sample_dir.name,
        "sample_dir": str(sample_dir.resolve()),
        "statepoint_file": "",
        "n_axial_bins": np.nan,
        **read_run_settings(sample_dir),
        **{column: np.nan for column in QOI_COLUMNS},
        **{column: np.nan for column in ENERGY_QOI_COLUMNS},
        **{column: np.nan for column in EXTENDED_PHYSICS_COLUMNS},
        "available_axial_scores": "",
        "has_neutron_spectrum": False,
        "has_extended_physics": False,
        "status": "failed",
        "error": str(error),
    }


def merge_with_original_results(runs_dir: Path, post_df: pd.DataFrame) -> pd.DataFrame:
    """Incrementally update processed rows while preserving unavailable rows.

    A local archive may intentionally contain only a subset of statepoints.
    Rows whose sample directory was not processed must retain every existing
    QoI instead of being converted to failed/NaN by an outer merge.
    """
    original_path = runs_dir / "lhs_sensitivity_results.csv"
    if not original_path.is_file():
        return post_df.sort_values("iteration").reset_index(drop=True)

    original = pd.read_csv(original_path)
    if "iteration" not in original.columns:
        raise ValueError(f"Kolom iteration tidak ditemukan dalam {original_path}")

    if original["iteration"].duplicated().any() or post_df["iteration"].duplicated().any():
        raise ValueError("iteration harus unik pada CSV original dan hasil post-processing")

    original = original.rename(columns={"status": "simulation_status", "error": "simulation_error"})
    post_df = post_df.rename(columns={"status": "postprocess_status", "error": "postprocess_error"})
    merged = original.set_index("iteration", drop=False)

    for _, post_row in post_df.iterrows():
        iteration = int(post_row["iteration"])
        success = str(post_row.get("postprocess_status", "")).lower() == "success"
        if iteration not in merged.index:
            merged = pd.concat(
                [merged, pd.DataFrame([post_row]).set_index("iteration", drop=False)],
                axis=0,
                sort=False,
            )
            continue
        for column, value in post_row.items():
            if column == "iteration":
                continue
            diagnostic = column in {"postprocess_status", "postprocess_error", "sample_dir", "sample_name"}
            if success or diagnostic:
                merged.loc[iteration, column] = value

    merged = merged.reset_index(drop=True)
    simulation_status = merged.get("simulation_status", pd.Series(index=merged.index, dtype=object))
    postprocess_status = merged.get("postprocess_status", pd.Series(index=merged.index, dtype=object))
    merged["status"] = postprocess_status.where(postprocess_status.notna(), simulation_status)
    simulation_error = merged.get("simulation_error", pd.Series(index=merged.index, dtype=object))
    postprocess_error = merged.get("postprocess_error", pd.Series(index=merged.index, dtype=object))
    merged["error"] = postprocess_error.where(postprocess_error.notna(), simulation_error)
    return merged.sort_values("iteration").reset_index(drop=True)


def main() -> int:
    args = parse_args()
    # Update 2026-09-11 WIB: periksa path sebelum resolve agar link tidak tersembunyi.
    from workflow.storage import assert_writable
    raw_runs = args.runs_dir or SCRIPT_DIR / f"lhs_runs_{args.poison_type}"
    assert_writable(args.results_output or raw_runs / "lhs_sensitivity_results_postprocessed.csv")
    assert_writable(args.axial_output or raw_runs / "axial_power_shapes_postprocessed.csv")
    assert_writable(args.plots_dir or raw_runs / "postprocessed_plots")
    load_openmc_dependencies()
    runs_dir = (
        args.runs_dir.expanduser().resolve()
        if args.runs_dir is not None
        else SCRIPT_DIR / f"lhs_runs_{args.poison_type}"
    )
    results_output = (
        args.results_output.expanduser().resolve()
        if args.results_output is not None
        else runs_dir / "lhs_sensitivity_results_postprocessed.csv"
    )
    axial_output = (
        args.axial_output.expanduser().resolve()
        if args.axial_output is not None
        else runs_dir / "axial_power_shapes_postprocessed.csv"
    )
    plots_dir = (
        args.plots_dir.expanduser().resolve()
        if args.plots_dir is not None
        else runs_dir / "postprocessed_plots"
    )

    if not runs_dir.is_dir():
        raise FileNotFoundError(f"Folder runs tidak ditemukan: {runs_dir}")
    if args.pin_height <= 0.0:
        raise ValueError("--pin-height harus lebih besar dari nol.")

    sample_dirs = sorted(
        (path for path in runs_dir.glob("sample_*") if path.is_dir()),
        key=sample_iteration,
    )
    if args.iteration_min is not None:
        sample_dirs = [path for path in sample_dirs if sample_iteration(path) >= args.iteration_min]
    if args.iteration_max is not None:
        sample_dirs = [path for path in sample_dirs if sample_iteration(path) <= args.iteration_max]
    if not sample_dirs:
        raise FileNotFoundError(f"Tidak ada folder sample_* di {runs_dir}")

    iterations = [sample_iteration(path) for path in sample_dirs]
    if len(iterations) != len(set(iterations)):
        raise ValueError("Ditemukan lebih dari satu folder untuk nomor iterasi yang sama.")

    results = []
    axial_records = []
    total = len(sample_dirs)
    for index, sample_dir in enumerate(sample_dirs, start=1):
        iteration = sample_iteration(sample_dir)
        print(f"[{index:03d}/{total:03d}] Memproses sample_{iteration:03d} ...", end=" ")
        try:
            result, sample_axial_records = process_sample(
                sample_dir=sample_dir,
                pin_height=args.pin_height,
                plots=args.plots,
                plots_dir=plots_dir,
                plot_spectrum=(
                    args.spectrum_plots == "all"
                    or (args.spectrum_plots == "first" and index == 1)
                ),
                plot_physics=(
                    args.physics_plots == "all"
                    or (args.physics_plots == "first" and index == 1)
                ),
            )
            results.append(result)
            axial_records.extend(sample_axial_records)
            print(
                f"OK | assembly={result['max_ppf']:.4f}, "
                f"pin={result['pin_ppf']:.4f}, axial={result['axial_ppf']:.4f}, "
                f"F_q={result['total_ppf_fq']:.4f}"
            )
        except Exception as exc:
            results.append(failed_result(sample_dir, exc))
            print(f"GAGAL | {exc}")

    post_df = pd.DataFrame(results)
    final_df = merge_with_original_results(runs_dir, post_df)

    results_output.parent.mkdir(parents=True, exist_ok=True)
    final_df.to_csv(results_output, index=False, float_format="%.8g")

    axial_output.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(axial_records).to_csv(axial_output, index=False, float_format="%.8g")

    n_success = int((post_df["status"] == "success").sum())
    n_failed = len(post_df) - n_success
    print("\nPost-processing selesai.")
    print(f"  Berhasil       : {n_success}")
    print(f"  Gagal          : {n_failed}")
    print(f"  Rekap hasil    : {results_output}")
    print(f"  Profil aksial  : {axial_output}")
    if (
        args.plots != "none"
        or args.spectrum_plots != "none"
        or args.physics_plots != "none"
    ):
        print(f"  Folder plot    : {plots_dir}")
    return 0 if n_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
