# Last updated: 2026-07-10 18:23:21 WIB

"""Post-processing and plots for extended reactor-physics tallies."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd


ENERGY_GROUP_LABELS = ("Termal", "Epitermal", "Cepat")


def _optional_tally(statepoint, name):
    try:
        return statepoint.get_tally(name=name)
    except LookupError:
        return None


def _assign_instances(df, fuel_type, values, column):
    mask = df["fuel_type"] == fuel_type
    instances = df.loc[mask, "instance"].to_numpy(dtype=int)
    values = np.asarray(values, dtype=float).ravel()
    if len(instances) != len(values):
        raise ValueError(
            f"Jumlah instance {fuel_type} dalam geometry map ({len(instances)}) "
            f"tidak cocok dengan tally {column} ({len(values)})."
        )
    df.loc[mask, column] = values[instances]


def _score_values(tally, score, nuclide, value="mean"):
    return tally.get_values(scores=[score], nuclides=[nuclide], value=value).ravel()


def extract_mesh_energy_tally(tally, value="mean"):
    """Return an ``(n_x, n_y, n_z, n_group)`` mesh-energy array."""
    expanded = np.asarray(
        tally.get_reshaped_data(value=value, expand_dims=True),
        dtype=float,
    )
    if expanded.ndim != 6 or expanded.shape[-2:] != (1, 1):
        raise ValueError(
            f"Tally {tally.name!r} diharapkan berbentuk "
            f"(n_x,n_y,n_z,n_group,1,1), ditemukan {expanded.shape}."
        )
    return expanded[..., 0, 0]


def extract_hot_channel_tally(tally, value="mean"):
    """Return a ``(n_instance, n_z)`` Distribcell x axial-mesh array."""
    expanded = np.asarray(
        tally.get_reshaped_data(value=value, expand_dims=True),
        dtype=float,
    )
    if expanded.ndim != 6 or expanded.shape[1:3] != (1, 1) or expanded.shape[-2:] != (1, 1):
        raise ValueError(
            f"Tally {tally.name!r} diharapkan berbentuk "
            f"(n_instance,1,1,n_z,1,1), ditemukan {expanded.shape}."
        )
    return expanded[:, 0, 0, :, 0, 0]


def analyze_reactor_physics(statepoint, pin_geometry_df, pin_height=200.0):
    """Extract all available extended tallies from one statepoint."""
    pin_df = pin_geometry_df.copy()
    pin_types = tuple(pd.unique(pin_df["fuel_type"].dropna().astype(str)))
    for column in (
        "fission", "fission_std", "fission_rel_err_percent",
        "u235_fission", "u235_fission_std", "u238_capture",
        "u238_capture_std", "u235_fission_rel_err_percent",
        "u238_capture_rel_err_percent", "u238_capture_to_u235_fission",
        "gd155_absorption", "gd155_absorption_std",
        "gd155_absorption_rel_err_percent", "gd157_absorption",
        "gd157_absorption_std", "gd157_absorption_rel_err_percent",
        "er167_absorption", "er167_absorption_std",
        "er167_absorption_rel_err_percent",
        "total_absorption", "total_absorption_std",
        "gd_absorption_fraction", "er_absorption_fraction",
    ):
        pin_df[column] = np.nan

    hot_by_type = {}
    for fuel_type in pin_types:
        fission_tally = _optional_tally(statepoint, f"fission_pin_{fuel_type}")
        if fission_tally is not None:
            mean = fission_tally.mean.ravel()
            std = fission_tally.std_dev.ravel()
            _assign_instances(pin_df, fuel_type, mean, "fission")
            _assign_instances(pin_df, fuel_type, std, "fission_std")

        reaction_tally = _optional_tally(statepoint, f"reaction_pin_{fuel_type}")
        if reaction_tally is not None:
            for column, score, nuclide in (
                ("u235_fission", "fission", "U235"),
                ("u238_capture", "(n,gamma)", "U238"),
            ):
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(reaction_tally, score, nuclide, "mean"),
                    column,
                )
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(reaction_tally, score, nuclide, "std_dev"),
                    f"{column}_std",
                )

        gd_tally = _optional_tally(statepoint, f"gd_absorption_pin_{fuel_type}")
        if gd_tally is not None:
            for column, nuclide in (
                ("gd155_absorption", "Gd155"),
                ("gd157_absorption", "Gd157"),
                ("total_absorption", "total"),
            ):
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(gd_tally, "absorption", nuclide, "mean"),
                    column,
                )
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(gd_tally, "absorption", nuclide, "std_dev"),
                    f"{column}_std",
                )

        er_tally = _optional_tally(statepoint, f"er_absorption_pin_{fuel_type}")
        if er_tally is not None:
            for column, nuclide in (
                ("er167_absorption", "Er167"),
                ("total_absorption", "total"),
            ):
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(er_tally, "absorption", nuclide, "mean"),
                    column,
                )
                _assign_instances(
                    pin_df, fuel_type,
                    _score_values(er_tally, "absorption", nuclide, "std_dev"),
                    f"{column}_std",
                )

        hot_tally = _optional_tally(statepoint, f"hot_channel_kappa_fission_{fuel_type}")
        if hot_tally is not None:
            hot_by_type[fuel_type] = {
                "mean": extract_hot_channel_tally(hot_tally, "mean"),
                "std": extract_hot_channel_tally(hot_tally, "std_dev"),
            }

    positive_fission = pin_df["fission"] > 0.0
    pin_df.loc[positive_fission, "fission_rel_err_percent"] = (
        100.0
        * pin_df.loc[positive_fission, "fission_std"]
        / pin_df.loc[positive_fission, "fission"]
    )
    positive_u235 = pin_df["u235_fission"] > 0.0
    pin_df.loc[positive_u235, "u235_fission_rel_err_percent"] = (
        100.0
        * pin_df.loc[positive_u235, "u235_fission_std"]
        / pin_df.loc[positive_u235, "u235_fission"]
    )
    pin_df.loc[positive_u235, "u238_capture_to_u235_fission"] = (
        pin_df.loc[positive_u235, "u238_capture"]
        / pin_df.loc[positive_u235, "u235_fission"]
    )
    positive_u238 = pin_df["u238_capture"] > 0.0
    pin_df.loc[positive_u238, "u238_capture_rel_err_percent"] = (
        100.0
        * pin_df.loc[positive_u238, "u238_capture_std"]
        / pin_df.loc[positive_u238, "u238_capture"]
    )
    for isotope in ("gd155", "gd157"):
        column = f"{isotope}_absorption"
        positive = pin_df[column] > 0.0
        pin_df.loc[positive, f"{column}_rel_err_percent"] = (
            100.0
            * pin_df.loc[positive, f"{column}_std"]
            / pin_df.loc[positive, column]
        )
    positive_er167 = pin_df["er167_absorption"] > 0.0
    pin_df.loc[positive_er167, "er167_absorption_rel_err_percent"] = (
        100.0
        * pin_df.loc[positive_er167, "er167_absorption_std"]
        / pin_df.loc[positive_er167, "er167_absorption"]
    )
    positive_abs = pin_df["total_absorption"] > 0.0
    gd_absorption = pin_df[["gd155_absorption", "gd157_absorption"]].sum(
        axis=1, min_count=1
    )
    gd_valid = positive_abs & gd_absorption.notna()
    pin_df.loc[gd_valid, "gd_absorption_fraction"] = (
        gd_absorption.loc[gd_valid] / pin_df.loc[gd_valid, "total_absorption"]
    )
    er_valid = positive_abs & pin_df["er167_absorption"].notna()
    pin_df.loc[er_valid, "er_absorption_fraction"] = (
        pin_df.loc[er_valid, "er167_absorption"]
        / pin_df.loc[er_valid, "total_absorption"]
    )

    flux_group_tally = _optional_tally(statepoint, "flux_energy_groups_mesh")
    flux_groups = None
    if flux_group_tally is not None:
        flux_groups = {
            "mean": extract_mesh_energy_tally(flux_group_tally, "mean"),
            "std": extract_mesh_energy_tally(flux_group_tally, "std_dev"),
        }

    flux_group_radial_tally = _optional_tally(statepoint, "flux_energy_groups_radial")
    flux_groups_radial = None
    if flux_group_radial_tally is not None:
        flux_groups_radial = {
            "mean": extract_mesh_energy_tally(flux_group_radial_tally, "mean"),
            "std": extract_mesh_energy_tally(flux_group_radial_tally, "std_dev"),
        }

    fission_radial_tally = _optional_tally(statepoint, "fission_radial_mesh")
    fission_radial = None
    if fission_radial_tally is not None:
        fission_radial = {
            "mean": np.asarray(
                fission_radial_tally.get_reshaped_data(value="mean", expand_dims=True),
                dtype=float,
            )[..., 0, 0],
            "std": np.asarray(
                fission_radial_tally.get_reshaped_data(value="std_dev", expand_dims=True),
                dtype=float,
            )[..., 0, 0],
        }

    leakage_tally = _optional_tally(statepoint, "boundary_leakage_current")
    leakage = None
    if leakage_tally is not None:
        mean = np.asarray(leakage_tally.get_reshaped_data(value="mean"), dtype=float)[..., 0, 0]
        std = np.asarray(leakage_tally.get_reshaped_data(value="std_dev"), dtype=float)[..., 0, 0]
        if mean.shape != (3, 3):
            raise ValueError(f"boundary_leakage_current berbentuk {mean.shape}, diharapkan (3,3).")
        mean = mean.copy()
        mean[2, :] *= -1.0
        leakage = {"mean": mean, "std": std}

    balance_tally = _optional_tally(statepoint, "neutron_balance")
    balance = None
    if balance_tally is not None:
        production = float(balance_tally.get_values(scores=["nu-fission"], value="mean").item())
        absorption = float(balance_tally.get_values(scores=["absorption"], value="mean").item())
        production_std = float(
            balance_tally.get_values(scores=["nu-fission"], value="std_dev").item()
        )
        absorption_std = float(
            balance_tally.get_values(scores=["absorption"], value="std_dev").item()
        )
        leakage_total = float(np.sum(leakage["mean"])) if leakage is not None else np.nan
        leakage_std = (
            float(np.sqrt(np.sum(leakage["std"] ** 2)))
            if leakage is not None else np.nan
        )
        balance = {
            "production": production,
            "production_std": production_std,
            "absorption": absorption,
            "absorption_std": absorption_std,
            "leakage": leakage_total,
            "leakage_std": leakage_std,
            "loss": absorption + leakage_total,
            "loss_std": np.sqrt(absorption_std**2 + leakage_std**2),
            "production_to_loss": production / (absorption + leakage_total),
        }

    hot_channel = None
    if hot_by_type:
        all_positive = [
            data["mean"][data["mean"] > 0.0]
            for data in hot_by_type.values()
            if np.any(data["mean"] > 0.0)
        ]
        if not all_positive:
            raise ValueError("Seluruh tally hot-channel kappa-fission bernilai nol.")
        joint_mean = float(np.mean(np.concatenate(all_positive)))
        best = None
        for fuel_type, data in hot_by_type.items():
            index = np.unravel_index(np.argmax(data["mean"]), data["mean"].shape)
            value = float(data["mean"][index])
            if best is None or value > best["value"]:
                best = {
                    "fuel_type": fuel_type,
                    "instance": int(index[0]),
                    "z_index": int(index[1]),
                    "value": value,
                    "std": float(data["std"][index]),
                    "profile": data["mean"][index[0], :].copy(),
                    "profile_std": data["std"][index[0], :].copy(),
                }
        row = pin_df[
            (pin_df["fuel_type"] == best["fuel_type"])
            & (pin_df["instance"] == best["instance"])
        ].iloc[0]
        n_z = len(best["profile"])
        z_edges = np.linspace(-pin_height / 2.0, pin_height / 2.0, n_z + 1)
        best.update(
            {
                "x": float(row["x"]),
                "y": float(row["y"]),
                "z_centers": 0.5 * (z_edges[:-1] + z_edges[1:]),
                "joint_mean": joint_mean,
                "joint_ppf": best["value"] / joint_mean,
                "max_rel_err_percent": 100.0 * best["std"] / best["value"],
            }
        )
        hot_channel = best

    return {
        "pin_df": pin_df,
        "flux_groups": flux_groups,
        "flux_groups_radial": flux_groups_radial,
        "fission_radial": fission_radial,
        "leakage": leakage,
        "balance": balance,
        "hot_channel": hot_channel,
    }


def _pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, dpi=220, bbox_inches="tight")
    _pyplot().close(fig)


def _pin_scatter(pin_df, column, path, title, colorbar_label, relative=False, cmap="viridis"):
    data = pin_df[column].to_numpy(dtype=float)
    valid = np.isfinite(data)
    if not np.any(valid):
        return False
    plotted = data.copy()
    if relative:
        positive = valid & (data > 0.0)
        if not np.any(positive):
            return False
        plotted = data / np.mean(data[positive])

    plt = _pyplot()
    fig, ax = plt.subplots(figsize=(8, 7))
    sc = ax.scatter(pin_df.loc[valid, "x"], pin_df.loc[valid, "y"], c=plotted[valid], s=4, cmap=cmap)
    ax.set_xlabel("x (cm)")
    ax.set_ylabel("y (cm)")
    ax.set_title(title)
    ax.set_aspect("equal")
    fig.colorbar(sc, ax=ax, label=colorbar_label)
    _save(fig, path)
    return True


def plot_reactor_physics_suite(analysis, fission_grid, fission_grid_std, output_dir, sample_label):
    """Create all available extended reactor-physics diagnostic plots."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    pin_df = analysis["pin_df"]
    generated = []

    pin_specs = (
        ("fission_rel_err_percent", "pin_fission_relative_error", "Relative error tally fisi per pin", "Relative error (%)", False, "magma"),
        ("u235_fission", "u235_fission_map", "Distribusi fisi U-235 level-pin", "Fisi U-235 relatif", True, "inferno"),
        ("u235_fission_rel_err_percent", "u235_fission_relative_error", "Relative error fisi U-235 level-pin", "Relative error (%)", False, "magma"),
        ("u238_capture", "u238_capture_map", "Distribusi capture U-238 level-pin", "Capture U-238 relatif", True, "viridis"),
        ("u238_capture_rel_err_percent", "u238_capture_relative_error", "Relative error capture U-238 level-pin", "Relative error (%)", False, "magma"),
        ("u238_capture_to_u235_fission", "capture_to_fission_ratio", "Rasio capture U-238 / fisi U-235", "Rasio reaction rate", False, "cividis"),
        ("gd155_absorption", "gd155_absorption_map", "Absorpsi Gd-155 pada pin Gd", "Absorpsi Gd-155 relatif", True, "plasma"),
        ("gd155_absorption_rel_err_percent", "gd155_absorption_relative_error", "Relative error absorpsi Gd-155", "Relative error (%)", False, "magma"),
        ("gd157_absorption", "gd157_absorption_map", "Absorpsi Gd-157 pada pin Gd", "Absorpsi Gd-157 relatif", True, "plasma"),
        ("gd157_absorption_rel_err_percent", "gd157_absorption_relative_error", "Relative error absorpsi Gd-157", "Relative error (%)", False, "magma"),
        ("gd_absorption_fraction", "gd_absorption_fraction", "Fraksi absorpsi Gd-155 + Gd-157", "Fraksi absorpsi", False, "magma"),
        ("er167_absorption", "er167_absorption_map", "Absorpsi Er-167 pada pin Er", "Absorpsi Er-167 relatif", True, "plasma"),
        ("er167_absorption_rel_err_percent", "er167_absorption_relative_error", "Relative error absorpsi Er-167", "Relative error (%)", False, "magma"),
        ("er_absorption_fraction", "er_absorption_fraction", "Fraksi absorpsi Er-167", "Fraksi absorpsi", False, "magma"),
    )
    for column, filename, title, label, relative, cmap in pin_specs:
        path = output_dir / f"{filename}_{sample_label}.png"
        if _pin_scatter(pin_df, column, path, title, label, relative=relative, cmap=cmap):
            generated.append(path)

    # Assembly-radial relative-error map for the axially integrated fission tally.
    fission_radial = analysis.get("fission_radial")
    if fission_radial is not None:
        radial_mean = fission_radial["mean"][:, :, 0]
        radial_std = fission_radial["std"][:, :, 0]
    else:
        # Backward-compatible approximation for old statepoints. New runs use
        # fission_radial_mesh so OpenMC evaluates the uncertainty directly.
        radial_mean = np.sum(fission_grid, axis=2)
        radial_std = np.sqrt(np.sum(np.asarray(fission_grid_std) ** 2, axis=2))
    radial_rel = np.divide(100.0 * radial_std, radial_mean, out=np.full_like(radial_mean, np.nan), where=radial_mean > 0.0)
    plt = _pyplot()
    fig, ax = plt.subplots(figsize=(6.5, 5.5))
    im = ax.imshow(radial_rel.T, origin="lower", cmap="magma")
    ax.set_xlabel("Indeks mesh x")
    ax.set_ylabel("Indeks mesh y")
    ax.set_title("Relative error fisi radial terintegrasi aksial")
    fig.colorbar(im, ax=ax, label="Relative error (%)")
    path = output_dir / f"fission_mesh_relative_error_{sample_label}.png"
    _save(fig, path)
    generated.append(path)

    flux = analysis.get("flux_groups")
    if flux is not None:
        flux_radial = analysis.get("flux_groups_radial")
        if flux_radial is not None:
            radial = flux_radial["mean"][:, :, 0, :]
            radial_std = flux_radial["std"][:, :, 0, :]
        else:
            radial = np.sum(flux["mean"], axis=2)
            radial_std = np.sqrt(np.sum(flux["std"] ** 2, axis=2))
        for group, label in enumerate(ENERGY_GROUP_LABELS):
            values = radial[:, :, group]
            positive = values > 0.0
            relative = values / np.mean(values[positive])
            fig, ax = plt.subplots(figsize=(6.5, 5.5))
            im = ax.imshow(relative.T, origin="lower", cmap="viridis")
            ax.set_title(f"Flux neutron {label.lower()} relatif")
            ax.set_xlabel("Indeks mesh x")
            ax.set_ylabel("Indeks mesh y")
            fig.colorbar(im, ax=ax, label="Flux/rerata")
            path = output_dir / f"flux_{label.lower()}_map_{sample_label}.png"
            _save(fig, path)
            generated.append(path)

            rel_err = np.divide(
                100.0 * radial_std[:, :, group], values,
                out=np.full_like(values, np.nan), where=values > 0.0,
            )
            fig, ax = plt.subplots(figsize=(6.5, 5.5))
            im = ax.imshow(rel_err.T, origin="lower", cmap="magma")
            ax.set_title(f"Relative error flux {label.lower()}")
            ax.set_xlabel("Indeks mesh x")
            ax.set_ylabel("Indeks mesh y")
            fig.colorbar(im, ax=ax, label="Relative error (%)")
            path = output_dir / f"flux_{label.lower()}_relative_error_{sample_label}.png"
            _save(fig, path)
            generated.append(path)

        ratio = np.divide(radial[:, :, 2], radial[:, :, 0], out=np.full(radial.shape[:2], np.nan), where=radial[:, :, 0] > 0.0)
        fig, ax = plt.subplots(figsize=(6.5, 5.5))
        im = ax.imshow(ratio.T, origin="lower", cmap="coolwarm")
        ax.set_title("Rasio flux cepat / termal")
        ax.set_xlabel("Indeks mesh x")
        ax.set_ylabel("Indeks mesh y")
        fig.colorbar(im, ax=ax, label="Fast/Thermal")
        path = output_dir / f"fast_to_thermal_ratio_{sample_label}.png"
        _save(fig, path)
        generated.append(path)

        axial = np.sum(flux["mean"], axis=(0, 1))
        z = np.linspace(-100.0, 100.0, axial.shape[0] + 1)
        z = 0.5 * (z[:-1] + z[1:])
        fig, ax = plt.subplots(figsize=(6.5, 5.5))
        for group, label in enumerate(ENERGY_GROUP_LABELS):
            values = axial[:, group]
            ax.plot(values / np.mean(values[values > 0.0]), z, marker="o", markersize=2.5, label=label)
        ax.axvline(1.0, color="black", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Flux relatif")
        ax.set_ylabel("z (cm)")
        ax.set_title("Profil aksial flux per grup energi")
        ax.legend()
        ax.grid(alpha=0.25)
        path = output_dir / f"flux_group_axial_profiles_{sample_label}.png"
        _save(fig, path)
        generated.append(path)

    leakage = analysis.get("leakage")
    if leakage is not None:
        boundaries = ("Radial", "Atas", "Bawah")
        x = np.arange(3)
        width = 0.24
        fig, ax = plt.subplots(figsize=(7, 4.8))
        for group, label in enumerate(ENERGY_GROUP_LABELS):
            ax.bar(
                x + (group - 1) * width,
                leakage["mean"][:, group],
                width,
                yerr=leakage["std"][:, group],
                capsize=2,
                label=label,
            )
        ax.set_xticks(x)
        ax.set_xticklabels(boundaries)
        ax.set_ylabel("Outward neutron current per source")
        ax.set_title("Leakage neutron per batas dan grup energi")
        ax.legend()
        ax.grid(axis="y", alpha=0.2)
        path = output_dir / f"boundary_leakage_{sample_label}.png"
        _save(fig, path)
        generated.append(path)

    balance = analysis.get("balance")
    if balance is not None:
        labels = ("Produksi nu-fission", "Absorpsi", "Leakage", "Total loss")
        values = (balance["production"], balance["absorption"], balance["leakage"], balance["loss"])
        errors = (
            balance["production_std"], balance["absorption_std"],
            balance["leakage_std"], balance["loss_std"],
        )
        fig, ax = plt.subplots(figsize=(7, 4.8))
        ax.bar(
            labels,
            values,
            yerr=errors,
            capsize=3,
            color=("#228833", "#4477AA", "#CC6677", "#AA3377"),
        )
        ax.set_ylabel("Reaction rate / source")
        ax.set_title(f"Neutron balance (production/loss={balance['production_to_loss']:.4f})")
        ax.tick_params(axis="x", rotation=15)
        ax.grid(axis="y", alpha=0.2)
        path = output_dir / f"neutron_balance_{sample_label}.png"
        _save(fig, path)
        generated.append(path)

    hot = analysis.get("hot_channel")
    if hot is not None:
        relative = hot["profile"] / hot["joint_mean"]
        relative_std = hot["profile_std"] / hot["joint_mean"]
        fig, ax = plt.subplots(figsize=(6.5, 5.5))
        ax.errorbar(relative, hot["z_centers"], xerr=relative_std, marker="o", capsize=2)
        ax.axvline(1.0, color="black", linestyle="--", linewidth=0.8)
        ax.set_xlabel("Kappa-fission relatif terhadap rerata pin×aksial")
        ax.set_ylabel("z (cm)")
        ax.set_title(
            f"Hot channel {hot['fuel_type']} instance {hot['instance']} "
            f"(Fq={hot['joint_ppf']:.3f})"
        )
        ax.grid(alpha=0.25)
        path = output_dir / f"hot_channel_axial_{sample_label}.png"
        _save(fig, path)
        generated.append(path)

    return generated
