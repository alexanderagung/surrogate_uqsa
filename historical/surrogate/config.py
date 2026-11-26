                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        # Last updated: 2026-07-17 15:51:10 WIB

"""Shared configuration helpers for the surrogate/UQ/SA pipeline.

Each new ``run_lhs.py`` dataset writes ``sampling_config.json`` beside its
CSV. That file is the authoritative parameter list and distribution for the
selected poison type, and is embedded into every trained surrogate. This
keeps Morris/Sobol/UQ/reliability synchronized with the actual LHS design.
The module-level values below remain a gadolinia fallback only for older
datasets/models that predate per-case metadata.

Scope note (Paper 1 vs Paper 2): PARAM_NAMES below covers ONLY fuel/
cladding fabrication uncertainty. mod_temp, fuel_temp, and
water_pressure are operating-condition uncertainty, not fabrication, and
are intentionally excluded here -- run_lhs.py fixes them at nominal (see
FIXED_OPERATING_CONDITIONS) rather than sampling them, so this Paper 1
pipeline never trains a surrogate or runs Morris/Sobol/UQ on them. They are
reserved for the depletion-coupled Paper 2 study, where mod_temp/fuel_temp
are needed as the FTC/MTC derivative variables.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path


POISON_TYPES = ("none", "gadolinia", "erbia")
COMMON_PARAM_NAMES = [
    "pitch",
    "radius",
    "enrichment_a",
    "enrichment_b",
    "enrichment_c",
    "fuel_density",
    "clad_density",
    "clad_thickness",
    "gap_thickness",
]

PARAM_NAMES = COMMON_PARAM_NAMES + ["poison_concentration"]

# Physical QoI that may be used as surrogate targets.  The first five are
# retained for backward compatibility with old LHS CSV files.  Extended QoI
# appear only after the corresponding tallies were added to base_model.py.
CORE_OUTPUT_NAMES = [
    "k_eff",
    "max_ppf",
    "pin_ppf",
    "axial_ppf",
    "total_ppf_fq",
]
EXTENDED_OUTPUT_NAMES = [
    "kappa_fission_axial_ppf",
    "heating_local_axial_ppf",
    "direct_hot_channel_fq",
    "leakage_total_per_source",
    "radial_leakage_fraction",
]
OUTPUT_NAMES = CORE_OUTPUT_NAMES + EXTENDED_OUTPUT_NAMES

# These columns are useful convergence/statistical diagnostics, but should
# not be learned as reactor-physics responses.  In particular,
# hot_channel_rel_err_percent depends strongly on run statistics, while
# neutron_production_to_loss should track k_eff in an eigenvalue calculation
# and is therefore mainly a redundant tally-consistency diagnostic.
DIAGNOSTIC_OUTPUT_NAMES = [
    "hot_channel_rel_err_percent",
    "neutron_production_to_loss",
]

# Default quality gates for training/raw-SA data. They deliberately reject
# quick smoke-test runs (e.g. a few thousand active histories) from being
# mixed with production OpenMC runs. A k_eff uncertainty of 100 pcm is a
# generous upper ceiling relative to the ~30--40 pcm production target.
MAX_KEFF_STD_FOR_SURROGATE = 1.0e-3
MIN_ACTIVE_HISTORIES_FOR_SURROGATE = 100_000
MAX_HOT_CHANNEL_REL_ERR_PERCENT = 10.0

# Legacy gadolinia fallback for CSV/model files without sampling_config.json.
NOMINAL = {
    "pitch": 1.23225404,
    "radius": 0.3101,
    "enrichment_a": 6.80,
    "enrichment_b": 6.65,
    "enrichment_c": 6.50,
    "fuel_density": 11.468,
    "clad_density": 2.58,
    "clad_thickness": 0.057,
    "gap_thickness": 0.009,
    "poison_concentration": 10.0,
}

# Kept for reference/provenance only (e.g. reading the constant mod_temp/
# fuel_temp/water_pressure columns run_lhs.py still writes to the CSV) and
# as the starting point for Paper 2's config -- NOT part of PARAM_NAMES,
# NOT used by salib_problem() below, and NOT trained on by this pipeline.
FIXED_OPERATING_CONDITIONS = {
    "mod_temp": 571.0,
    "fuel_temp": 900.0,
    "water_pressure": 15.0,
}

LIMITS = {
    # These values are used only by the explicit legacy fallback above.
    "pitch": (1.15, 1.31450808),
    "radius": (0.25, 0.3702),
    "enrichment_a": (6.75, 6.85),
    "enrichment_b": (6.55, 6.75),
    "enrichment_c": (6.44, 6.56),
    "fuel_density": (11.3, 11.636),
    "clad_density": (2.3, 2.86),
    "clad_thickness": (0.045, 0.069),
    "gap_thickness": (0.009 * 0.9, 0.009 * 1.1),
    "poison_concentration": (10.0 * 0.95, 10.0 * 1.05),
}

# Sanity check for the legacy fallback distribution.
for _name, (_lo, _hi) in LIMITS.items():
    _mid = (_lo + _hi) / 2.0
    if abs(NOMINAL[_name] - _mid) > 1e-9:
        raise ValueError(
            f"Fallback config.py tidak valid: NOMINAL['{_name}']="
            f"{NOMINAL[_name]} tidak persis di titik tengah LIMITS['{_name}']="
            f"{LIMITS[_name]} (titik tengah={_mid}). Salin ulang limit_{_name} "
            "di fallback lama. Dataset baru harus memakai sampling_config.json."
        )
del _name, _lo, _hi, _mid

# std = range / 6, identical formula to run_lhs.py's "tolerance = 3 sigma"
# convention.
STD = {name: (hi - lo) / 6.0 for name, (lo, hi) in LIMITS.items()}


# Single source of truth for which output has a known per-sample Monte
# Carlo noise column in the training CSV (k_eff_std from OpenMC's k_combined
# std_dev). Previously duplicated independently in train_surrogates.py and
# run_extra_sa.py -- centralized here so extending noise-tracking to the PPF
# outputs (once run_lhs.py/power_distribution.py export tally.std_dev for
# them) only needs to change in one place.
NOISE_COLUMNS = {
    "k_eff": "k_eff_std",
    "max_ppf": None,
    "pin_ppf": None,
    "axial_ppf": None,
    "total_ppf_fq": None,
    "kappa_fission_axial_ppf": None,
    "heating_local_axial_ppf": None,
    "direct_hot_channel_fq": None,
    "leakage_total_per_source": None,
    "radial_leakage_fraction": None,
}


def _normalize_config(config):
    """Validate and normalize JSON-loaded per-case sampling metadata."""
    config = deepcopy(config)
    poison_type = str(config.get("poison_type", "gadolinia")).lower()
    if poison_type not in POISON_TYPES:
        raise ValueError(
            f"poison_type={poison_type!r} tidak valid dalam sampling_config.json"
        )
    names = list(config.get("parameter_names", []))
    if not names:
        raise ValueError("sampling_config.json tidak memiliki parameter_names")
    if len(names) != len(set(names)):
        raise ValueError("parameter_names dalam sampling_config.json mengandung duplikat")
    if poison_type == "none" and "poison_concentration" in names:
        raise ValueError("Kasus none tidak boleh memvariasikan poison_concentration")
    if poison_type != "none" and "poison_concentration" not in names:
        raise ValueError("Kasus dengan poison harus memvariasikan poison_concentration")

    for key in ("nominal", "limits", "std"):
        missing = [name for name in names if name not in config.get(key, {})]
        if missing:
            raise ValueError(f"sampling_config.json: {key} tidak memiliki {missing}")
    config["poison_type"] = poison_type
    config["parameter_names"] = names
    config["nominal"] = {name: float(config["nominal"][name]) for name in names}
    config["limits"] = {
        name: tuple(float(value) for value in config["limits"][name])
        for name in names
    }
    config["std"] = {name: float(config["std"][name]) for name in names}
    for name in names:
        lo, hi = config["limits"][name]
        if not lo < hi or not lo <= config["nominal"][name] <= hi:
            raise ValueError(f"Distribusi parameter {name!r} tidak valid")
        if config["std"][name] <= 0.0:
            raise ValueError(f"std parameter {name!r} harus positif")
    return config


def legacy_sampling_config(param_names=None, poison_type=None, poison_nominal=None):
    """Best-effort fallback for old CSV/model files without case metadata."""
    names = list(param_names or PARAM_NAMES)
    if poison_type is None:
        poison_type = (
            "none"
            if not {"poison_concentration", "gd_concentration"}.intersection(names)
            else "gadolinia"
        )
    if poison_type not in POISON_TYPES:
        raise ValueError(f"poison_type fallback tidak valid: {poison_type!r}")
    aliases = {"gd_concentration": "poison_concentration"}
    normalized = [aliases.get(name, name) for name in names]
    config = {
        "schema_version": 1,
        "poison_type": poison_type,
        "parameter_names": names,
        "nominal": {},
        "limits": {},
        "std": {},
        "legacy_fallback": True,
    }
    for original, canonical in zip(names, normalized):
        if canonical == "poison_concentration" and poison_type == "erbia":
            nominal = float(poison_nominal if poison_nominal is not None else 10.0)
            limits = (0.95 * nominal, 1.05 * nominal)
            std = (limits[1] - limits[0]) / 6.0
        else:
            nominal = NOMINAL[canonical]
            limits = LIMITS[canonical]
            std = STD[canonical]
        config["nominal"][original] = nominal
        config["limits"][original] = limits
        config["std"][original] = std
    return config


def load_sampling_config(path_or_dir, required=False):
    """Load ``sampling_config.json`` from a file, runs directory, or CSV sibling."""
    path = Path(path_or_dir)
    if path.is_dir():
        path = path / "sampling_config.json"
    elif path.suffix.lower() == ".csv":
        path = path.parent / "sampling_config.json"
    if not path.is_file():
        if required:
            raise FileNotFoundError(f"Konfigurasi sampling tidak ditemukan: {path}")
        return None
    return _normalize_config(json.loads(path.read_text(encoding="utf-8")))


def model_sampling_config(model):
    """Return distribution metadata embedded in a trained surrogate."""
    config = getattr(model, "input_config", None)
    if config:
        return _normalize_config(config)
    return legacy_sampling_config(getattr(model, "param_names", None))


def distribution_values(name, sampling_config=None):
    config = sampling_config or legacy_sampling_config()
    return (
        config["limits"][name],
        config["nominal"][name],
        config["std"][name],
    )


def salib_problem(param_names=None, sampling_config=None):
    """Build a SALib ``problem`` dict with truncnorm bounds matching the
    LHS sampling distribution in run_lhs.py.

    SALib's truncnorm bound format is [lower, upper, mean, std].
    """
    config = sampling_config or legacy_sampling_config(param_names)
    names = list(param_names or config["parameter_names"])
    return {
        "num_vars": len(names),
        "names": names,
        "bounds": [
            [
                config["limits"][name][0],
                config["limits"][name][1],
                config["nominal"][name],
                config["std"][name],
            ]
            for name in names
        ],
        "dists": ["truncnorm"] * len(names),
    }
