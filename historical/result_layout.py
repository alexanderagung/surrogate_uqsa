# Last updated: 2026-07-29 11:30:00 WIB

"""Canonical, traceable result layout for a flexBP hybrid-LHS campaign."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

CAMPAIGN_SUBDIRS = (
    "00_design",
    "01_openmc/results",
    "01_openmc/statepoints",
    "01_openmc/plots/pin",
    "01_openmc/plots/axial",
    "01_openmc/plots/spectrum",
    "01_openmc/plots/reactor_physics",
    "01_openmc/plots/tally_diagnostics",
    "01_openmc/publication_data",
    "02_lhs_analysis/tables",
    "02_lhs_analysis/plots/uq_empirical",
    "02_lhs_analysis/plots/scatter",
    "02_lhs_analysis/plots/sensitivity/spearman",
    "02_lhs_analysis/plots/sensitivity/src",
    "02_lhs_analysis/plots/sensitivity/prcc",
    "02_lhs_analysis/plots/design",
    "03_surrogate/models",
    "03_surrogate/cv",
    "03_surrogate/plots",
    "04_validation/tables",
    "04_validation/plots/batch_holdout",
    "04_validation/plots/learning_curve",
    "04_validation/plots/calibration_stability",
    "04_validation/plots/model_stability",
    "04_validation/plots/reliability_stability",
    "05_uq/mean_only",
    "05_uq/with_gp_uncertainty",
    "06_sa/results",
    "07_reliability",
    "08_report/plots/surrogate",
    "08_report/plots/validation",
    "08_report/plots/uq",
    "08_report/plots/sa",
    "08_report/plots/reliability",
    "08_report/plots/reactivity",
    "09_logs",
)


def jakarta_timestamp() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def initialize_campaign(root: str | Path, metadata: dict | None = None) -> Path:
    """Create the canonical tree and a machine-readable campaign manifest."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for relative in CAMPAIGN_SUBDIRS:
        (root / relative).mkdir(parents=True, exist_ok=True)

    manifest_path = root / "campaign_manifest.json"
    existing = {}
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest = {
        **existing,
        "schema_version": 1,
        "campaign_root": str(root.resolve()),
        "updated_at": jakarta_timestamp(),
        "layout": list(CAMPAIGN_SUBDIRS),
    }
    manifest.setdefault("created_at", manifest["updated_at"])
    if metadata:
        manifest.update(metadata)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def classify_artifact(path: Path) -> str:
    """Return a stable, human-readable category for an artifact."""
    parts = set(path.parts)
    if (
        "learning_curve" in parts
        or "batch_holdout" in parts
        or "calibration_stability" in parts
    ):
        return "validation"
    if "05_uq" in parts or "uq" in parts:
        return "uq"
    if "06_sa" in parts or "sa" in parts:
        return "sensitivity"
    if "07_reliability" in parts or "reliability" in parts:
        return "reliability"
    if "03_surrogate" in parts or "surrogate" in parts:
        return "surrogate"
    if "02_lhs_analysis" in parts:
        return "lhs_analysis"
    if "01_openmc" in parts:
        return "openmc"
    return "other"
