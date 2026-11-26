# Last updated: 2026-09-11 21:32:02 WIB

"""Canonical, traceable result layout for a flexBP hybrid-LHS campaign."""

from __future__ import annotations

import json
import shutil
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
    # Update 2026-09-11 WIB: container harus lokal; section reuse tidak dimutasi.
    from workflow.storage import assert_writable
    assert_writable(root, recursive=False)
    root.mkdir(parents=True, exist_ok=True)
    for relative in CAMPAIGN_SUBDIRS:
        target = root / relative
        if any(part.is_symlink() for part in (target, *target.parents) if root in part.parents):
            continue
        target.mkdir(parents=True, exist_ok=True)

    manifest_path = root / "campaign_manifest.json"
    existing = {}
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in ('tag', 'poison_type'):
            if metadata and key in metadata and key in existing and metadata[key] != existing[key]:
                raise ValueError(f'Manifest {key} tidak cocok; tidak ditimpa')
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


def copy_design_bundle(design_file: Path, campaign_root: Path) -> list[str]:
    """Copy CSV + manifest + validation sidecars without silent replacement."""
    sources = [
        design_file,
        design_file.with_suffix(".manifest.json"),
        design_file.with_suffix(".validation.json"),
    ]
    missing = [path for path in sources if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "Design bundle tidak lengkap: " + ", ".join(str(path) for path in missing)
        )
    copied = []
    destination_dir = campaign_root / "00_design"
    # Update 2026-09-11 WIB: tidak menyalin bundle melalui link input immutable.
    from workflow.storage import assert_writable
    assert_writable(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    for source in sources:
        destination = destination_dir / source.name
        if destination.exists() and destination.read_bytes() != source.read_bytes():
            raise ValueError(
                f"{destination} sudah ada tetapi isinya berbeda; "
                "gunakan tag kampanye lain atau periksa provenance."
            )
        if not destination.exists():
            shutil.copy2(source, destination)
        copied.append(destination.relative_to(campaign_root).as_posix())
    return copied
