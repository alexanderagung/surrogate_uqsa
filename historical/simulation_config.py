# Last updated: 2026-07-26 18:20:45 WIB

"""Central OpenMC run settings for the non-control-rod flexBP model.

Keep these values in one place so that model generation, documentation, and
publication tables cannot silently report different Monte Carlo settings.
"""

from __future__ import annotations

OPENMC_RUN_SETTINGS = {
    "generations_per_batch": 5,
    "batches": 160,
    "inactive": 40,
    "particles": 30_000,
}


def active_histories(settings: dict | None = None) -> int:
    """Return the number of active neutron histories in one OpenMC run."""
    values = settings or OPENMC_RUN_SETTINGS
    return int(
        values["particles"]
        * values["generations_per_batch"]
        * (values["batches"] - values["inactive"])
    )


def apply_openmc_run_settings(settings) -> None:
    """Apply the approved production settings to an ``openmc.Settings``."""
    for name, value in OPENMC_RUN_SETTINGS.items():
        setattr(settings, name, value)
