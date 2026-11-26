# Last updated: 2026-09-11 21:32:02 WIB
"""Serialisasi ringkasan quality gate."""
import math

def _quality_snapshot(row: dict) -> dict:
    keys = (
        "output",
        "r2_mean",
        "r2_gate",
        "calibration_gate",
        "publication_status",
        "global_reliability_eligible",
        "z_mean",
        "z_std",
        "ks_statistic",
        "ks_p_value_nominal",
        "coverage_95",
        "gate_reason",
    )
    snapshot = {}
    for key in keys:
        value = row.get(key)
        if hasattr(value, "item"):
            value = value.item()
        if isinstance(value, float) and not math.isfinite(value):
            value = None
        snapshot[key] = value
    return snapshot
