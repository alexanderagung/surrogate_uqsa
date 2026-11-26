# Last updated: 2026-07-14 09:15:39 WIB
"""Atomic, checksummed I/O for immutable LHS design bundles."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from .design import normalize_config, validate_design_dataframe


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def atomic_dataframe_csv(frame: pd.DataFrame, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    frame.to_csv(temporary, index=False, float_format="%.17g")
    os.replace(temporary, path)


def bundle_paths(design_path: Path) -> tuple[Path, Path]:
    design_path = Path(design_path)
    return (
        design_path.with_suffix(".manifest.json"),
        design_path.with_suffix(".validation.json"),
    )


def write_design_bundle(
    design: pd.DataFrame,
    config: dict[str, Any],
    validation: dict[str, Any],
    design_path: Path,
) -> dict[str, Any]:
    config = normalize_config(config)
    design_path = Path(design_path)
    manifest_path, validation_path = bundle_paths(design_path)
    atomic_dataframe_csv(design, design_path)
    checksum = file_sha256(design_path)
    manifest = {
        "schema_version": 1,
        "validated": bool(validation.get("validated")),
        "design_id": str(design["design_id"].iloc[0]),
        "design_mode": str(design["design_mode"].iloc[0]),
        "design_csv": design_path.name,
        "design_csv_sha256": checksum,
        "n": int(len(design)),
        "sampling_batch_counts": {
            str(name): int(count)
            for name, count in design["sampling_batch"].value_counts(sort=False).items()
        },
        "config": config,
    }
    _atomic_text(validation_path, json.dumps(validation, indent=2, sort_keys=True))
    _atomic_text(manifest_path, json.dumps(manifest, indent=2, sort_keys=True))
    return manifest


def load_design_bundle(design_path: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    design_path = Path(design_path)
    manifest_path, _ = bundle_paths(design_path)
    if not design_path.is_file():
        raise FileNotFoundError(f"Design CSV tidak ditemukan: {design_path}")
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Design manifest tidak ditemukan: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not manifest.get("validated"):
        raise ValueError("Manifest design belum berstatus validated")
    actual_checksum = file_sha256(design_path)
    if actual_checksum != manifest.get("design_csv_sha256"):
        raise ValueError(
            f"Checksum design berubah: manifest={manifest.get('design_csv_sha256')}, "
            f"aktual={actual_checksum}"
        )
    design = pd.read_csv(design_path)
    validation = validate_design_dataframe(design, manifest["config"])
    if validation["design_id"] != manifest.get("design_id"):
        raise ValueError("design_id CSV tidak cocok dengan manifest")
    return design, manifest
