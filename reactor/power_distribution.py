# Last updated: 2026-09-11 21:32:02 WIB
"""Post-processing for the pin-level and axial power distribution tallies
added to reactor/base_model.py: pin-level radial PPF (from the DistribcellFilter
tallies + pin_geometry_map.csv), axial PPF (from the now-3D assembly mesh
tally), and the combined 3D peaking factor F_q.

F_q is computed as the standard engineering product approximation
F_q = pin_ppf (radial) * axial_ppf, rather than from a single fully-joint
pin x axial tally -- a joint tally would multiply the already-large
pin-level tally by axial_mesh_bins, and with the current particle/batch
budget the per-bin statistics would be dominated by Monte Carlo noise
rather than signal. The product form is the conventional definition used
in LWR/MTR thermal margin analysis (e.g. F_q ~= F_radial * F_axial).

Kept separate from reactor.reactor/run_lhs.py so the calculations here (pure functions on
numpy arrays / DataFrames) can be unit-tested without running OpenMC.
"""

import numpy as np
import pandas as pd


def compute_assembly_ppf(fission_grid_3d):
    """Assembly-level radial PPF (same definition as the original
    9x9-only max_ppf), from a (9, 9, n_z) fission-rate grid: sum over z
    first, then take max(assembly)/mean(assembly) over fueled assemblies."""
    radial = fission_grid_3d.sum(axis=2)
    fuel_mask = radial > 0.0
    avg = np.mean(radial[fuel_mask])
    return float(np.max(radial[fuel_mask]) / avg)


def compute_axial_shape(fission_grid_3d):
    """Sum over the radial (x, y) dimensions to get the core-averaged
    axial power shape (one value per z bin)."""
    return fission_grid_3d.sum(axis=(0, 1))


def compute_axial_ppf(fission_grid_3d):
    shape = compute_axial_shape(fission_grid_3d)
    nonzero = shape[shape > 0.0]
    return float(np.max(nonzero) / np.mean(nonzero))


def merge_pin_fission(pin_geometry_df, fission_by_type):
    """pin_geometry_df: from pin_geometry_map.csv (fuel_type, instance,
    core_i, core_j, pin_i, pin_j, x, y).
    fission_by_type: dict {"A": array, "B": array, "C": array} of
    per-instance fission tally means (DistribcellFilter order == the
    'instance' column order in pin_geometry_map.csv).
    Returns pin_geometry_df with a "fission" column added.
    """
    df = pin_geometry_df.copy()
    df["fission"] = np.nan
    for fuel_type, values in fission_by_type.items():
        mask = df["fuel_type"] == fuel_type
        n = mask.sum()
        if n != len(values):
            raise ValueError(
                f"Jumlah instance pin_geometry_map untuk tipe {fuel_type} ({n}) tidak cocok "
                f"dengan panjang tally fission_pin_{fuel_type} ({len(values)})."
            )
        df.loc[mask, "fission"] = np.asarray(values)[df.loc[mask, "instance"].to_numpy()]
    return df


def compute_pin_ppf(pin_df):
    fuel_mask = pin_df["fission"] > 0.0
    avg = pin_df.loc[fuel_mask, "fission"].mean()
    return float(pin_df.loc[fuel_mask, "fission"].max() / avg)


def compute_total_ppf_fq(pin_ppf, axial_ppf):
    return float(pin_ppf * axial_ppf)


def z_bin_centers(pin_height, n_bins):
    edges = np.linspace(-pin_height / 2, pin_height / 2, n_bins + 1)
    return (edges[:-1] + edges[1:]) / 2


def plot_pin_power_map(pin_df, path, title="Peta daya relatif level-pin"):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fuel_mask = pin_df["fission"] > 0.0
    avg = pin_df.loc[fuel_mask, "fission"].mean()
    relative = pin_df["fission"] / avg

    fig, ax = plt.subplots(figsize=(8, 7))
    sc = ax.scatter(pin_df["x"], pin_df["y"], c=relative, s=4, cmap="inferno")
    ax.set_xlabel("x (cm)")
    ax.set_ylabel("y (cm)")
    ax.set_title(title)
    ax.set_aspect("equal")
    fig.colorbar(sc, ax=ax, label="Daya relatif pin (fisi/rerata)")
    fig.tight_layout()
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)


def plot_axial_shape(
    z_centers,
    axial_shape,
    path,
    title="Bentuk daya aksial (rerata teras)",
    x_label="Daya relatif (fisi/rerata)",
):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    avg = np.mean(axial_shape[axial_shape > 0])
    relative = axial_shape / avg

    fig, ax = plt.subplots(figsize=(6, 5))
    ax.plot(relative, z_centers, marker="o", markersize=3, color="#CC6677")
    ax.axvline(1.0, color="black", linewidth=0.8, linestyle="--")
    ax.set_xlabel(x_label)
    ax.set_ylabel("z (cm)")
    ax.set_title(title)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(path, dpi=200, bbox_inches="tight")
    plt.close(fig)
