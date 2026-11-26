# Last updated: 2026-07-17 15:51:10 WIB
"""Sampling configuration factory for none/gadolinia/erbia campaigns."""

from __future__ import annotations


DEFAULT_POISON_CONCENTRATION = {"none": 0.0, "gadolinia": 10.0, "erbia": 10.0}


def get_sampling_config(
    poison_type: str | None = None,
    poison_concentration: float | None = None,
    poison_relative_range: float = 0.05,
) -> dict:
    if poison_type not in DEFAULT_POISON_CONCENTRATION:
        raise ValueError("FlexBP memerlukan --poison-type none/gadolinia/erbia")
    if not 0.0 < poison_relative_range < 1.0:
        raise ValueError("poison_relative_range harus berada di antara 0 dan 1")
    poison_nominal = (
        DEFAULT_POISON_CONCENTRATION[poison_type]
        if poison_concentration is None
        else float(poison_concentration)
    )
    if poison_type == "none" and poison_nominal != 0.0:
        raise ValueError("poison_concentration harus 0 untuk poison_type none")
    if poison_type != "none" and not 0.0 < poison_nominal < 100.0:
        raise ValueError("poison_concentration harus berada di antara 0 dan 100 wt%")

    nominal = {
        "pitch": 1.23225404,
        "radius": 0.3101,
        "enrichment_a": 6.80,
        "enrichment_b": 6.65,
        "enrichment_c": 6.50,
        "fuel_density": 11.468,
        "clad_density": 2.58,
        "clad_thickness": 0.057,
        "gap_thickness": 0.009,
    }
    limits = {
        "pitch": [1.15, 1.31450808],
        "radius": [0.25, 0.3702],
        "enrichment_a": [6.75, 6.85],
        "enrichment_b": [6.55, 6.75],
        "enrichment_c": [6.44, 6.56],
        "fuel_density": [11.3, 11.636],
        "clad_density": [2.3, 2.86],
        "clad_thickness": [0.045, 0.069],
        "gap_thickness": [0.009 * 0.9, 0.009 * 1.1],
    }
    if poison_type != "none":
        nominal["poison_concentration"] = poison_nominal
        limits["poison_concentration"] = [
            poison_nominal * (1.0 - poison_relative_range),
            poison_nominal * (1.0 + poison_relative_range),
        ]
    names = list(nominal)
    return {
        "schema_version": 1,
        "campaign": f"flexBP {poison_type} fabrication UQ",
        "poison_type": poison_type,
        "parameter_names": names,
        "nominal": nominal,
        "limits": limits,
        "std": {name: (limits[name][1] - limits[name][0]) / 6.0 for name in names},
        "fixed_operating_conditions": {
            "mod_temp": 571.0,
            "fuel_temp": 900.0,
            "water_pressure": 15.0,
        },
        "poison_relative_range": poison_relative_range,
    }
