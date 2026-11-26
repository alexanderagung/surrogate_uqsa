"""Extract and plot axially resolved neutron-energy spectra.

The OpenMC ``flux`` score is integrated over each energy bin. Because the
model uses logarithmically spaced bins, spectra are converted to flux per
unit lethargy, ``phi_i / ln(E_hi/E_lo)``, before plotting. Curves are then
normalized to unit integral in log-energy so their spectral shapes can be
compared independently of the local flux magnitude.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np


SPACER_INTERVALS_CM = (
    (-100.0, -96.0),
    (-51.0, -47.0),
    (-2.0, 2.0),
    (47.0, 51.0),
    (96.0, 100.0),
)

ENERGY_GROUPS_EV = {
    "Termal (<0.625 eV)": (0.0, 0.625),
    "Epitermal (0.625 eV-100 keV)": (0.625, 1.0e5),
    "Cepat (>100 keV)": (1.0e5, np.inf),
}


def extract_axial_spectrum(tally):
    """Return ``(flux_by_z_energy, energy_edges)`` from the spectrum tally.

    The expected expanded tally shape is ``(1, 1, n_z, n_E, 1, 1)``:
    three mesh dimensions, one EnergyFilter dimension, nuclide, and score.
    """
    expanded = np.asarray(
        tally.get_reshaped_data(value="mean", expand_dims=True),
        dtype=float,
    )
    if expanded.ndim != 6 or expanded.shape[:2] != (1, 1) or expanded.shape[-2:] != (1, 1):
        raise ValueError(
            "Tally neutron_spectrum_axial diharapkan berbentuk "
            f"(1, 1, n_z, n_E, 1, 1), tetapi ditemukan {expanded.shape}."
        )

    energy_filter = next(
        (filt for filt in tally.filters if type(filt).__name__ == "EnergyFilter"),
        None,
    )
    if energy_filter is None:
        raise ValueError("EnergyFilter tidak ditemukan pada tally neutron_spectrum_axial.")

    bins = np.asarray(energy_filter.bins, dtype=float)
    if bins.ndim != 2 or bins.shape[1] != 2:
        raise ValueError(f"Bentuk bin EnergyFilter tidak dikenali: {bins.shape}")
    energy_edges = np.concatenate(([bins[0, 0]], bins[:, 1]))

    flux_by_z_energy = expanded[0, 0, :, :, 0, 0]
    if flux_by_z_energy.shape[1] != len(energy_edges) - 1:
        raise ValueError(
            f"Jumlah bin spektrum {flux_by_z_energy.shape[1]} tidak cocok "
            f"dengan EnergyFilter {len(energy_edges) - 1}."
        )
    return flux_by_z_energy, energy_edges


def flux_per_unit_lethargy(flux, energy_edges):
    flux = np.asarray(flux, dtype=float)
    energy_edges = np.asarray(energy_edges, dtype=float)
    if flux.shape[-1] != len(energy_edges) - 1:
        raise ValueError("Dimensi energi flux tidak cocok dengan energy_edges.")
    delta_log_energy = np.log(energy_edges[1:] / energy_edges[:-1])
    return flux / delta_log_energy


def normalized_lethargy_spectrum(flux, energy_edges):
    """Normalize a spectrum so its integral over ln(E) equals one."""
    per_lethargy = flux_per_unit_lethargy(flux, energy_edges)
    total = float(np.sum(flux))
    if not np.isfinite(total) or total <= 0.0:
        raise ValueError("Spektrum tidak mempunyai flux total positif.")
    return per_lethargy / total


def spacer_bin_mask(z_centers):
    z_centers = np.asarray(z_centers, dtype=float)
    mask = np.zeros(len(z_centers), dtype=bool)
    for lower, upper in SPACER_INTERVALS_CM:
        inside = (z_centers >= lower) & (z_centers <= upper)
        if np.any(inside):
            mask |= inside
        else:
            # Coarse/even meshes may have no center inside a 4-cm spacer
            # interval. Use the nearest bin so older 20-bin conventions can
            # still be plotted, while noting that the spacer effect is then
            # diluted over the wider bin volume.
            midpoint = 0.5 * (lower + upper)
            mask[int(np.argmin(np.abs(z_centers - midpoint)))] = True
    return mask


def energy_group_fractions(flux, energy_edges):
    """Return fractions of energy-integrated flux in three broad groups."""
    flux = np.asarray(flux, dtype=float)
    centers = np.sqrt(energy_edges[:-1] * energy_edges[1:])
    total = float(np.sum(flux))
    if total <= 0.0:
        raise ValueError("Flux total harus positif untuk menghitung fraksi grup.")
    return {
        label: float(np.sum(flux[(centers >= lower) & (centers < upper)]) / total)
        for label, (lower, upper) in ENERGY_GROUPS_EV.items()
    }


def _pyplot():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _plot_spectra(curves, energy_edges, path, title):
    plt = _pyplot()
    energy_centers = np.sqrt(energy_edges[:-1] * energy_edges[1:])

    fig, ax = plt.subplots(figsize=(8, 5.5))
    for label, flux in curves.items():
        spectrum = normalized_lethargy_spectrum(flux, energy_edges)
        positive = spectrum > 0.0
        ax.loglog(energy_centers[positive], spectrum[positive], linewidth=1.7, label=label)

    ax.axvline(0.625, color="gray", linestyle=":", linewidth=0.9)
    ax.axvline(1.0e5, color="gray", linestyle=":", linewidth=0.9)
    ax.set_xlabel("Energi neutron (eV)")
    ax.set_ylabel("Spektrum ternormalisasi per unit lethargy")
    ax.set_title(title)
    ax.grid(which="both", alpha=0.2)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def plot_spectrum_suite(
    flux_by_z_energy,
    energy_edges,
    z_centers,
    output_dir,
    sample_label,
    location_targets=(0.0, 25.0, 49.0),
):
    """Create four complementary neutron-spectrum plots for one sample."""
    flux_by_z_energy = np.asarray(flux_by_z_energy, dtype=float)
    z_centers = np.asarray(z_centers, dtype=float)
    if flux_by_z_energy.ndim != 2 or flux_by_z_energy.shape[0] != len(z_centers):
        raise ValueError(
            f"Spektrum aksial harus berbentuk (n_z, n_E); ditemukan "
            f"{flux_by_z_energy.shape} untuk {len(z_centers)} pusat bin z."
        )

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    core_flux = flux_by_z_energy.sum(axis=0)
    _plot_spectra(
        {"Teras aktif": core_flux},
        energy_edges,
        output_dir / f"neutron_spectrum_core_{sample_label}.png",
        f"Spektrum neutron rerata teras aktif - {sample_label}",
    )

    spacer_mask = spacer_bin_mask(z_centers)
    if not np.any(spacer_mask) or np.all(spacer_mask):
        raise ValueError(
            "Pusat bin aksial tidak memisahkan daerah spacer dan non-spacer. "
            "Gunakan jumlah bin aksial yang cukup halus (direkomendasikan 41)."
        )
    spacer_flux = flux_by_z_energy[spacer_mask].mean(axis=0)
    nonspacer_flux = flux_by_z_energy[~spacer_mask].mean(axis=0)
    _plot_spectra(
        {"Daerah spacer": spacer_flux, "Daerah non-spacer": nonspacer_flux},
        energy_edges,
        output_dir / f"neutron_spectrum_spacer_vs_nonspacer_{sample_label}.png",
        f"Spektrum neutron: spacer vs non-spacer - {sample_label}",
    )

    location_curves = {}
    used_indices = set()
    for target in location_targets:
        index = int(np.argmin(np.abs(z_centers - target)))
        if index in used_indices:
            continue
        used_indices.add(index)
        location_curves[f"z={z_centers[index]:.1f} cm"] = flux_by_z_energy[index]
    _plot_spectra(
        location_curves,
        energy_edges,
        output_dir / f"neutron_spectrum_axial_locations_{sample_label}.png",
        f"Spektrum neutron pada beberapa posisi aksial - {sample_label}",
    )

    group_sets = {
        "Teras aktif": core_flux,
        "Spacer": spacer_flux,
        "Non-spacer": nonspacer_flux,
    }
    group_labels = list(ENERGY_GROUPS_EV)
    fractions = {
        region: energy_group_fractions(flux, energy_edges)
        for region, flux in group_sets.items()
    }

    plt = _pyplot()
    fig, ax = plt.subplots(figsize=(8, 4.8))
    x = np.arange(len(group_sets))
    bottom = np.zeros(len(group_sets))
    colors = ("#4477AA", "#DDCC77", "#CC6677")
    for group_label, color in zip(group_labels, colors):
        values = np.array([fractions[region][group_label] for region in group_sets])
        ax.bar(x, values, bottom=bottom, label=group_label, color=color)
        bottom += values
    ax.set_xticks(x)
    ax.set_xticklabels(group_sets)
    ax.set_ylim(0.0, 1.0)
    ax.set_ylabel("Fraksi flux neutron")
    ax.set_title(f"Fraksi grup energi neutron - {sample_label}")
    ax.legend(fontsize=8)
    ax.grid(axis="y", alpha=0.2)
    fig.tight_layout()
    fig.savefig(
        output_dir / f"neutron_energy_group_fractions_{sample_label}.png",
        dpi=220,
        bbox_inches="tight",
    )
    plt.close(fig)

    return {
        "energy_edges": np.asarray(energy_edges),
        "core_flux": core_flux,
        "spacer_flux": spacer_flux,
        "nonspacer_flux": nonspacer_flux,
        "group_fractions": fractions,
    }
