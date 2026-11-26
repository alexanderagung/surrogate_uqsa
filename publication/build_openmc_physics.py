# Last updated: 2026-07-29 11:30:00 WIB

"""Bangun gambar fisika OpenMC publication-ready dari tabel hasil ekstraksi."""

from __future__ import annotations

import argparse
import gc
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .output_layout import update_paper_artifact_index
from .style import COLORS, DOUBLE_COLUMN_IN, apply_publication_style, save_publication_figure


CASE_COLORS = {"none": COLORS[0], "gadolinia": COLORS[1], "erbia": COLORS[2]}
CASE_LABELS = {"none": "No poison", "gadolinia": "Gadolinia", "erbia": "Erbia"}
GROUP_LABELS = {"Termal": "Thermal", "Epitermal": "Epithermal", "Cepat": "Fast"}
GROUP_COLORS = {"Thermal": COLORS[0], "Epithermal": COLORS[4], "Fast": COLORS[1]}
SHARED_PARAMETERS = (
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


def _case_spec(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError(
            "--case-data harus berbentuk CASE=PUBLICATION_DATA_DIR"
        )
    case, path = value.split("=", 1)
    if case not in CASE_LABELS:
        raise argparse.ArgumentTypeError(f"Kasus tidak dikenali: {case}")
    return case, Path(path).expanduser()


def _read_optional(path: Path, name: str) -> pd.DataFrame:
    target = path / name
    return pd.read_csv(target) if target.exists() else pd.DataFrame()


def load_case(case: str, directory: Path) -> dict:
    directory = directory.expanduser().resolve()
    manifest_path = directory / "openmc_publication_data_manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("case") != case:
        raise ValueError(
            f"Case manifest {manifest.get('case')!r} tidak sama dengan {case!r}."
        )
    return {
        "case": case,
        "directory": directory,
        "manifest_path": manifest_path,
        "manifest": manifest,
        "convergence": _read_optional(directory, "convergence.csv"),
        "convergence_batch": _read_optional(directory, "convergence_batch.csv"),
        "axial": _read_optional(directory, "axial_profiles.csv"),
        "pin": _read_optional(directory, "pin_quantities.csv"),
        "spectrum": _read_optional(directory, "neutron_spectrum.csv"),
        "flux": _read_optional(directory, "energy_group_flux.csv"),
        "leakage": _read_optional(directory, "boundary_leakage.csv"),
        "balance": _read_optional(directory, "neutron_balance.csv"),
        "hot_channel": _read_optional(directory, "hot_channel.csv"),
    }


def _panel_label(axis, label: str) -> None:
    axis.text(
        -0.11,
        1.04,
        label,
        transform=axis.transAxes,
        fontsize=9,
        fontweight="bold",
        va="bottom",
    )


def _panel_label_inside(axis, label: str) -> None:
    """Label panel di dalam axis untuk judul multi-baris yang panjang."""

    axis.text(
        0.02,
        0.97,
        label,
        transform=axis.transAxes,
        fontsize=9,
        fontweight="bold",
        va="top",
        ha="left",
        bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.82, "pad": 1.0},
    )


def _save(fig, base: Path, caption: str, caption_rows: list[dict]) -> list[Path]:
    paths = save_publication_figure(fig, base)
    # Gambar pin multi-panel pada 600 dpi dapat menahan buffer raster cukup
    # besar. Lepaskan segera agar bundle tiga-kasus tidak kehabisan memori.
    gc.collect()
    caption_rows.append(
        {
            "figure": str(base.name),
            "caption": caption,
            "png": str(paths[0]),
            "pdf": str(paths[1]),
        }
    )
    return paths


def _validate_matched_inputs(cases: dict[str, dict], tolerance: float) -> None:
    rows = [state["manifest"].get("input_row", {}) for state in cases.values()]
    if len(rows) < 2:
        return
    failures = []
    for parameter in SHARED_PARAMETERS:
        values = [row.get(parameter) for row in rows]
        if any(value is None for value in values):
            failures.append(f"{parameter}: missing")
            continue
        numeric = np.asarray(values, dtype=float)
        if float(np.max(numeric) - np.min(numeric)) > tolerance:
            failures.append(f"{parameter}: {numeric.tolist()}")
    if failures:
        raise ValueError(
            "Comparison basis 'matched-input' tidak valid:\n- "
            + "\n- ".join(failures)
        )


def build_selection_table(cases: dict[str, dict], basis: str) -> pd.DataFrame:
    records = []
    for case, state in cases.items():
        manifest = state["manifest"]
        row = {
            "case": case,
            "case_label": CASE_LABELS[case],
            "iteration": manifest.get("iteration"),
            "comparison_basis": basis,
            "statepoint_sha256": manifest.get("statepoint_sha256"),
            "keff": manifest.get("keff", {}).get("nominal_value"),
            "keff_std": manifest.get("keff", {}).get("std_dev"),
        }
        inputs = manifest.get("input_row", {})
        for parameter in SHARED_PARAMETERS + ("poison_concentration",):
            if parameter in inputs:
                row[parameter] = inputs[parameter]
        records.append(row)
    return pd.DataFrame(records)


def plot_convergence(
    cases: dict[str, dict],
    output_dir: Path,
    basis: str,
    captions: list[dict],
) -> list[Path]:
    count = len(cases)
    fig, axes = plt.subplots(
        2,
        count,
        figsize=(DOUBLE_COLUMN_IN, 5.0),
        squeeze=False,
        sharex="col",
    )
    for column, (case, state) in enumerate(cases.items()):
        raw = state["convergence"]
        batch = state["convergence_batch"]
        if raw.empty or batch.empty:
            axes[0, column].axis("off")
            axes[1, column].axis("off")
            continue
        color = CASE_COLORS[case]
        metadata = state["manifest"]["convergence"]
        boundary = int(metadata["inactive_end_generation"])
        axes[0, column].plot(
            raw["generation"], raw["entropy"], color=color, alpha=0.18, linewidth=0.55
        )
        axes[0, column].plot(
            batch["generation_mean"], batch["entropy_mean"], color=color, linewidth=1.4
        )
        axes[1, column].plot(
            raw["generation"], raw["k_generation"], color="#999999", alpha=0.22, linewidth=0.5
        )
        axes[1, column].plot(
            batch["generation_mean"], batch["k_generation_mean"], color=color, linewidth=1.2
        )
        for axis in axes[:, column]:
            axis.axvline(boundary, color="#CC3311", linestyle="--", linewidth=0.8)
            axis.grid(alpha=0.18)
        slope = metadata.get("entropy_slope_per_generation")
        slope_text = "n/a" if slope is None else f"{float(slope):.2e}"
        axes[0, column].set_title(CASE_LABELS[case])
        axes[0, column].text(
            0.97,
            0.04,
            f"Theil–Sen slope\n{slope_text} gen$^{{-1}}$",
            transform=axes[0, column].transAxes,
            ha="right",
            va="bottom",
            fontsize=6.7,
            bbox={
                "facecolor": "white",
                "edgecolor": "#BBBBBB",
                "alpha": 0.88,
                "pad": 1.5,
            },
        )
        axes[1, column].set_xlabel("Generation")
        if column == 0:
            axes[0, column].set_ylabel("Shannon entropy")
            axes[1, column].set_ylabel(r"$k$ per generation")
    _panel_label_inside(axes[0, 0], "(a)")
    _panel_label_inside(axes[1, 0], "(b)")
    caption = (
        "OpenMC source-convergence diagnostics. Thin curves show individual "
        "generations, solid curves show five-generation batch means, and dashed "
        "vertical lines mark the end of inactive generations. Plateau slopes are "
        f"Theil–Sen estimates from the final inactive batch means. Selection basis: {basis}."
    )
    return _save(
        fig,
        output_dir / "fig_openmc_entropy_keff_convergence",
        caption,
        captions,
    )


def _pin_map(axis, frame: pd.DataFrame, column: str, title: str, cmap: str, limits=None):
    valid = pd.to_numeric(frame[column], errors="coerce").notna()
    values = pd.to_numeric(frame.loc[valid, column], errors="coerce")
    kwargs = {}
    if limits is not None:
        kwargs = {"vmin": limits[0], "vmax": limits[1]}
    scatter = axis.scatter(
        frame.loc[valid, "x"],
        frame.loc[valid, "y"],
        c=values,
        s=1.7,
        cmap=cmap,
        rasterized=True,
        **kwargs,
    )
    axis.set_aspect("equal")
    axis.set_xlabel("x (cm)")
    axis.set_ylabel("y (cm)")
    axis.set_title(title)
    return scatter


def plot_power(
    cases: dict[str, dict],
    output_dir: Path,
    basis: str,
    captions: list[dict],
) -> list[Path]:
    fig, axes = plt.subplots(
        2,
        len(cases),
        figsize=(DOUBLE_COLUMN_IN, 5.0),
        squeeze=False,
    )
    pin_frames = [
        state["pin"][["fission_relative"]]
        for state in cases.values()
        if not state["pin"].empty and "fission_relative" in state["pin"]
    ]
    all_pin = (
        pd.concat(pin_frames, ignore_index=True)
        if pin_frames
        else pd.DataFrame(columns=["fission_relative"])
    )
    pin_limits = (
        float(all_pin["fission_relative"].quantile(0.01)),
        float(all_pin["fission_relative"].quantile(0.99)),
    ) if not all_pin.empty else None
    for column, (case, state) in enumerate(cases.items()):
        pin = state["pin"]
        axial = state["axial"]
        if not pin.empty:
            sc = _pin_map(
                axes[0, column],
                pin,
                "fission_relative",
                CASE_LABELS[case],
                "inferno",
                pin_limits,
            )
            fig.colorbar(sc, ax=axes[0, column], label="Relative pin fission rate")
        else:
            axes[0, column].axis("off")
        if not axial.empty:
            styles = {
                "fission": ("Fission", "-"),
                "kappa_fission": ("Kappa-fission", "--"),
                "heating_local": ("Local heating", ":"),
            }
            for score, (label, style) in styles.items():
                rows = axial.loc[axial["score"] == score]
                if not rows.empty:
                    axes[1, column].plot(
                        rows["relative"], rows["z_cm"], style, label=label
                    )
            hot = state["hot_channel"]
            if not hot.empty:
                axes[1, column].plot(
                    hot["relative"],
                    hot["z_cm"],
                    color="#AA3377",
                    linewidth=1.0,
                    label="Direct hot channel",
                )
            axes[1, column].axvline(1.0, color="#777777", linestyle="--", linewidth=0.7)
            axes[1, column].set_xlabel("Relative rate")
            axes[1, column].set_ylabel("Axial position, z (cm)")
            axes[1, column].grid(alpha=0.18)
            axes[1, column].legend(fontsize=6.5)
        else:
            axes[1, column].axis("off")
    _panel_label(axes[0, 0], "(a)")
    _panel_label(axes[1, 0], "(b)")
    caption = (
        "Pin-resolved fission-rate maps and axial power/heating profiles for "
        f"the selected OpenMC states. Pin colors share percentile limits. Selection basis: {basis}."
    )
    return _save(fig, output_dir / "fig_openmc_power_distribution", caption, captions)


def _core_spectrum(frame: pd.DataFrame) -> pd.DataFrame:
    grouped = (
        frame.groupby(["energy_low_ev", "energy_high_ev"], as_index=False)["flux"]
        .sum()
        .sort_values("energy_low_ev")
    )
    grouped["energy_center_ev"] = np.sqrt(
        grouped["energy_low_ev"] * grouped["energy_high_ev"]
    )
    grouped["per_lethargy"] = grouped["flux"] / np.log(
        grouped["energy_high_ev"] / grouped["energy_low_ev"]
    )
    grouped["normalized_per_lethargy"] = grouped["per_lethargy"] / grouped["flux"].sum()
    return grouped


def _group_fractions(spectrum: pd.DataFrame) -> dict[str, float]:
    centers = np.sqrt(spectrum["energy_low_ev"] * spectrum["energy_high_ev"])
    flux = spectrum["flux"].to_numpy(float)
    total = float(np.sum(flux))
    return {
        "Thermal": float(np.sum(flux[centers < 0.625]) / total),
        "Epithermal": float(np.sum(flux[(centers >= 0.625) & (centers < 1.0e5)]) / total),
        "Fast": float(np.sum(flux[centers >= 1.0e5]) / total),
    }


def plot_spectrum(
    cases: dict[str, dict],
    output_dir: Path,
    basis: str,
    captions: list[dict],
) -> list[Path]:
    fig, axes = plt.subplots(1, 2, figsize=(DOUBLE_COLUMN_IN, 3.0))
    fractions = {}
    for case, state in cases.items():
        if state["spectrum"].empty:
            continue
        spectrum = _core_spectrum(state["spectrum"])
        positive = spectrum["normalized_per_lethargy"] > 0.0
        axes[0].loglog(
            spectrum.loc[positive, "energy_center_ev"],
            spectrum.loc[positive, "normalized_per_lethargy"],
            label=CASE_LABELS[case],
            color=CASE_COLORS[case],
        )
        fractions[case] = _group_fractions(spectrum)
    axes[0].axvline(0.625, color="#777777", linestyle=":", linewidth=0.7)
    axes[0].axvline(1.0e5, color="#777777", linestyle=":", linewidth=0.7)
    axes[0].set_xlabel("Neutron energy (eV)")
    axes[0].set_ylabel("Normalized flux per unit lethargy")
    axes[0].grid(which="both", alpha=0.16)
    axes[0].legend()
    width = 0.22
    x = np.arange(len(fractions))
    for index, group in enumerate(("Thermal", "Epithermal", "Fast")):
        axes[1].bar(
            x + (index - 1) * width,
            [fractions[case][group] for case in fractions],
            width,
            label=group,
            color=GROUP_COLORS[group],
        )
    axes[1].set_xticks(x)
    axes[1].set_xticklabels([CASE_LABELS[case] for case in fractions], rotation=15)
    axes[1].set_ylabel("Integrated flux fraction")
    axes[1].set_ylim(0.0, 1.0)
    axes[1].grid(axis="y", alpha=0.18)
    axes[1].legend(fontsize=6.5)
    _panel_label(axes[0], "(a)")
    _panel_label(axes[1], "(b)")
    caption = (
        "Core-integrated neutron spectra normalized per unit lethargy and "
        f"broad-group flux fractions. Selection basis: {basis}."
    )
    return _save(fig, output_dir / "fig_openmc_neutron_spectrum", caption, captions)


def plot_balance_leakage(
    cases: dict[str, dict],
    output_dir: Path,
    basis: str,
    captions: list[dict],
) -> list[Path]:
    fig, axes = plt.subplots(1, 2, figsize=(DOUBLE_COLUMN_IN, 3.0))
    components = ("production", "absorption", "leakage", "loss")
    width = 0.8 / max(len(cases), 1)
    for index, (case, state) in enumerate(cases.items()):
        balance = state["balance"].set_index("component") if not state["balance"].empty else pd.DataFrame()
        if not balance.empty:
            axes[0].bar(
                np.arange(len(components)) + (index - (len(cases) - 1) / 2) * width,
                [balance.loc[item, "mean"] for item in components],
                width,
                yerr=[balance.loc[item, "std"] for item in components],
                label=CASE_LABELS[case],
                color=CASE_COLORS[case],
                capsize=1.5,
            )
        leakage = state["leakage"]
        if not leakage.empty:
            total = leakage.groupby("boundary", sort=False)["mean"].sum()
            axes[1].bar(
                np.arange(3) + (index - (len(cases) - 1) / 2) * width,
                [total.get(item, np.nan) for item in ("radial", "top", "bottom")],
                width,
                label=CASE_LABELS[case],
                color=CASE_COLORS[case],
            )
    axes[0].set_xticks(np.arange(len(components)))
    axes[0].set_xticklabels(("Production", "Absorption", "Leakage", "Total loss"), rotation=15)
    axes[0].set_ylabel("Reaction rate per source neutron")
    axes[1].set_xticks(np.arange(3))
    axes[1].set_xticklabels(("Radial", "Top", "Bottom"))
    axes[1].set_ylabel("Outward current per source neutron")
    for axis in axes:
        axis.grid(axis="y", alpha=0.18)
        axis.legend(fontsize=6.5)
    _panel_label(axes[0], "(a)")
    _panel_label(axes[1], "(b)")
    caption = (
        "Neutron production–loss balance and boundary leakage for the selected "
        f"OpenMC states. Error bars are OpenMC tally standard deviations. Selection basis: {basis}."
    )
    return _save(fig, output_dir / "fig_openmc_balance_leakage", caption, captions)


def plot_flux_maps(case: str, state: dict, output_dir: Path, captions: list[dict]) -> list[Path]:
    frame = state["flux"]
    if frame.empty:
        return []
    groups = [group for group in ("Termal", "Epitermal", "Cepat") if group in set(frame["energy_group"])]
    fig, axes = plt.subplots(1, len(groups), figsize=(DOUBLE_COLUMN_IN, 2.45), squeeze=False)
    for index, group in enumerate(groups):
        rows = frame.loc[frame["energy_group"] == group]
        grid = rows.pivot(index="mesh_y", columns="mesh_x", values="relative")
        image = axes[0, index].imshow(grid, origin="lower", cmap="viridis")
        axes[0, index].set_title(f"{GROUP_LABELS[group]} flux")
        axes[0, index].set_xlabel("Assembly index x")
        if index == 0:
            axes[0, index].set_ylabel("Assembly index y")
        fig.colorbar(image, ax=axes[0, index], label="Flux / core mean")
        _panel_label(axes[0, index], f"({chr(97 + index)})")
    caption = (
        f"Assembly-level broad-group neutron-flux maps for {CASE_LABELS[case]}. "
        "Each group is normalized by its positive core mean."
    )
    return _save(fig, output_dir / f"fig_openmc_flux_maps_{case}", caption, captions)


def plot_pin_diagnostics(
    case: str,
    state: dict,
    output_dir: Path,
    captions: list[dict],
) -> list[Path]:
    frame = state["pin"]
    if frame.empty:
        return []
    specs = [
        ("fission_rel_err_percent", "Pin-fission relative error (%)", "magma"),
        ("u238_capture_to_u235_fission", r"$^{238}$U capture / $^{235}$U fission", "cividis"),
    ]
    if case == "gadolinia" and frame["gd_absorption_fraction"].notna().any():
        specs.append(("gd_absorption_fraction", "Gd-155 + Gd-157 absorption fraction", "plasma"))
    if case == "erbia" and frame["er_absorption_fraction"].notna().any():
        specs.append(("er_absorption_fraction", "Er-167 absorption fraction", "plasma"))
    fig, axes = plt.subplots(1, len(specs), figsize=(DOUBLE_COLUMN_IN, 2.65), squeeze=False)
    for index, (column, title, cmap) in enumerate(specs):
        scatter = _pin_map(axes[0, index], frame, column, title, cmap)
        fig.colorbar(scatter, ax=axes[0, index])
        _panel_label(axes[0, index], f"({chr(97 + index)})")
    caption = (
        f"Pin-resolved reaction-rate and tally-quality diagnostics for {CASE_LABELS[case]}."
    )
    return _save(
        fig,
        output_dir / f"fig_openmc_pin_diagnostics_{case}",
        caption,
        captions,
    )


def write_captions(captions: list[dict], table_dir: Path) -> list[Path]:
    table_dir.mkdir(parents=True, exist_ok=True)
    frame = pd.DataFrame(captions)
    csv_path = table_dir / "openmc_figure_captions.csv"
    md_path = table_dir / "openmc_figure_captions.md"
    frame.to_csv(csv_path, index=False)
    lines = ["# OpenMC figure captions", ""]
    for row in captions:
        lines += [f"## {row['figure']}", "", row["caption"], ""]
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return [csv_path, md_path]


def build_openmc_physics_bundle(
    case_directories: dict[str, Path],
    output_dir: Path,
    comparison_basis: str = "available-statepoint",
    matched_tolerance: float = 5e-5,
) -> list[Path]:
    apply_publication_style()
    cases = {case: load_case(case, path) for case, path in case_directories.items()}
    if comparison_basis == "matched-input":
        _validate_matched_inputs(cases, matched_tolerance)
    main_dir = output_dir / "figures" / "main" / "openmc_physics"
    supplementary_dir = (
        output_dir / "figures" / "supplementary" / "openmc_diagnostics"
    )
    table_dir = output_dir / "tables" / "openmc_physics"
    captions: list[dict] = []
    artifacts: list[Path] = []
    artifacts += plot_convergence(cases, main_dir, comparison_basis, captions)
    artifacts += plot_power(cases, main_dir, comparison_basis, captions)
    artifacts += plot_spectrum(cases, main_dir, comparison_basis, captions)
    artifacts += plot_balance_leakage(cases, main_dir, comparison_basis, captions)
    for case, state in cases.items():
        artifacts += plot_flux_maps(case, state, supplementary_dir, captions)
        artifacts += plot_pin_diagnostics(case, state, supplementary_dir, captions)
    table_dir.mkdir(parents=True, exist_ok=True)
    selection_path = table_dir / "openmc_selected_samples.csv"
    build_selection_table(cases, comparison_basis).to_csv(selection_path, index=False)
    artifacts.append(selection_path)
    artifacts += write_captions(captions, table_dir)
    manifest = {
        "schema_version": 1,
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds"),
        "comparison_basis": comparison_basis,
        "matched_input_tolerance": matched_tolerance,
        "cases": {
            case: {
                "data_dir": str(state["directory"]),
                "source_manifest": str(state["manifest_path"]),
                "iteration": state["manifest"].get("iteration"),
                "statepoint_sha256": state["manifest"].get("statepoint_sha256"),
            }
            for case, state in cases.items()
        },
        "artifacts": [str(path.relative_to(output_dir)) for path in artifacts],
    }
    manifest_path = output_dir / "openmc_publication_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    artifacts.append(manifest_path)
    update_paper_artifact_index(output_dir)
    return artifacts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--case-data",
        action="append",
        type=_case_spec,
        required=True,
        metavar="CASE=DIR",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--comparison-basis",
        choices=("available-statepoint", "nominal-nearest", "matched-input", "bounding-case"),
        default="available-statepoint",
    )
    parser.add_argument("--matched-tolerance", type=float, default=5e-5)
    args = parser.parse_args()
    case_directories = dict(args.case_data)
    if len(case_directories) != len(args.case_data):
        parser.error("Setiap --case-data harus mempunyai case yang unik.")
    artifacts = build_openmc_physics_bundle(
        case_directories,
        args.output_dir,
        args.comparison_basis,
        args.matched_tolerance,
    )
    print(f"[SUKSES] {len(artifacts)} artefak OpenMC publikasi -> {args.output_dir.resolve()}")


if __name__ == "__main__":
    main()
