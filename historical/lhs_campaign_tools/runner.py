# Last updated: 2026-07-21 13:00:22 WIB
"""Shared safe execution helpers for design-driven OpenMC campaign runners."""

from __future__ import annotations

import argparse
import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pandas as pd

from .io import atomic_dataframe_csv, load_design_bundle


DESIGN_RESULT_METADATA = (
    "sampling_batch",
    "design_id",
    "design_mode",
    "design_seed",
    "poison_type",
)

SETTINGS_METADATA_NAMES = (
    "generations_per_batch",
    "batches",
    "inactive",
    "particles",
)


def empty_settings_metadata() -> dict[str, float]:
    """Return a stable settings schema before a sample XML is regenerated."""
    return {name: float("nan") for name in (*SETTINGS_METADATA_NAMES, "active_histories")}


def read_settings_metadata(path: Path | str) -> dict[str, int | float]:
    """Read OpenMC history settings without trusting interrupted-run artifacts.

    A reboot can leave ``settings.xml`` empty or partially written. Resume must
    still reach ``generate_core_xmls()``, which rebuilds that file, so malformed
    pre-existing XML is treated as unavailable metadata rather than a fatal
    campaign error.
    """
    metadata: dict[str, int | float] = empty_settings_metadata()
    path = Path(path)
    if not path.is_file():
        return metadata

    try:
        root = ET.parse(path).getroot()
        values: dict[str, int] = {}
        for name in SETTINGS_METADATA_NAMES:
            node = root.find(name)
            if node is None or not node.text:
                return metadata
            values[name] = int(node.text)
    except (OSError, ET.ParseError, TypeError, ValueError):
        return metadata

    metadata.update(values)
    metadata["active_histories"] = int(
        (values["batches"] - values["inactive"])
        * values["generations_per_batch"]
        * values["particles"]
    )
    return metadata


def add_design_runner_args(
    parser: argparse.ArgumentParser,
    default_runs_dir: str | None,
) -> None:
    parser.add_argument(
        "--design-file",
        type=Path,
        required=True,
        help="Validated design CSV prepared by lhs_campaign_tools.prepare_design.",
    )
    parser.add_argument("--slice", dest="sampling_batch", default=None)
    parser.add_argument("--start", type=int, default=None, help="First global iteration, inclusive.")
    parser.add_argument("--stop", type=int, default=None, help="Last global iteration, inclusive.")
    parser.add_argument(
        "--runs-dir",
        type=Path,
        default=Path(default_runs_dir) if default_runs_dir is not None else None,
    )
    parser.add_argument("--results-csv", type=Path, default=None)
    parser.add_argument("--resume", action="store_true", help="Skip existing successful iterations.")
    parser.add_argument("--retry-failed", action="store_true", help="Run failed iterations again.")
    parser.add_argument("--dry-run", action="store_true", help="Validate and select cases without OpenMC.")


def read_existing_results(path: Path) -> pd.DataFrame:
    path = Path(path)
    if not path.is_file():
        return pd.DataFrame()
    frame = pd.read_csv(path)
    if "iteration" not in frame.columns:
        raise ValueError(f"CSV hasil tidak memiliki iteration: {path}")
    if frame["iteration"].duplicated().any():
        duplicate = frame.loc[frame["iteration"].duplicated(), "iteration"].tolist()
        raise ValueError(f"CSV hasil memiliki iteration duplikat: {duplicate[:10]}")
    return frame


def select_design_cases(
    design: pd.DataFrame,
    sampling_batch: str | None,
    start: int | None,
    stop: int | None,
) -> pd.DataFrame:
    selected = design.copy()
    if sampling_batch is not None:
        available = sorted(selected["sampling_batch"].astype(str).unique())
        selected = selected[selected["sampling_batch"].astype(str) == sampling_batch]
        if selected.empty:
            raise ValueError(
                f"Slice {sampling_batch!r} tidak ditemukan. Pilihan: {available}"
            )
    if start is not None:
        selected = selected[selected["iteration"] >= start]
    if stop is not None:
        selected = selected[selected["iteration"] <= stop]
    if selected.empty:
        raise ValueError("Tidak ada design cases dalam seleksi yang diminta")
    return selected.sort_values("iteration").reset_index(drop=True)


def prepare_execution(args: argparse.Namespace) -> tuple[pd.DataFrame, dict[str, Any], Path, pd.DataFrame]:
    design, manifest = load_design_bundle(args.design_file.expanduser().resolve())
    selected = select_design_cases(
        design,
        sampling_batch=args.sampling_batch,
        start=args.start,
        stop=args.stop,
    )
    if args.runs_dir is None:
        raise ValueError("runs_dir belum ditetapkan")
    runs_dir = args.runs_dir.expanduser().resolve()
    results_csv = (
        args.results_csv.expanduser().resolve()
        if args.results_csv is not None
        else runs_dir / "lhs_sensitivity_results.csv"
    )
    existing = read_existing_results(results_csv)
    if not existing.empty and "design_id" in existing.columns:
        known = existing["design_id"].dropna().astype(str).unique()
        if len(known) and any(value != manifest["design_id"] for value in known):
            raise ValueError(
                f"CSV hasil berisi design_id {known.tolist()} yang tidak cocok dengan "
                f"design saat ini {manifest['design_id']}"
            )
    return selected, manifest, results_csv, existing


def filter_resume_cases(
    selected: pd.DataFrame,
    existing: pd.DataFrame,
    resume: bool,
    retry_failed: bool,
) -> tuple[pd.DataFrame, list[int]]:
    if existing.empty:
        return selected, []
    existing_status = {
        int(row["iteration"]): str(row.get("status", "")).strip().lower()
        for _, row in existing.iterrows()
    }
    selected_iterations = set(selected["iteration"].astype(int))
    collisions = sorted(selected_iterations.intersection(existing_status))
    if collisions and not resume and not retry_failed:
        raise ValueError(
            "Iteration hasil sudah ada. Gunakan --resume untuk melewati success atau "
            f"--retry-failed untuk mengulang failed. Contoh: {collisions[:10]}"
        )
    skipped: list[int] = []
    keep = []
    for _, row in selected.iterrows():
        iteration = int(row["iteration"])
        status = existing_status.get(iteration)
        if status == "success" and (resume or retry_failed):
            skipped.append(iteration)
            keep.append(False)
        elif status == "failed" and retry_failed:
            keep.append(True)
        elif status == "failed" and resume:
            skipped.append(iteration)
            keep.append(False)
        else:
            keep.append(True)
    return selected.loc[keep].reset_index(drop=True), skipped


def initialize_run_directory(
    runs_dir: Path,
    manifest: dict[str, Any],
) -> None:
    runs_dir = Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    config_path = runs_dir / "sampling_config.json"
    config = dict(manifest["config"])
    config.update(
        {
            "design_id": manifest["design_id"],
            "design_mode": manifest["design_mode"],
            "n_samples": manifest["n"],
            "sampling_batch_counts": manifest["sampling_batch_counts"],
        }
    )
    if config_path.is_file():
        old = json.loads(config_path.read_text(encoding="utf-8"))
        old_design_id = old.get("design_id")
        if old_design_id is not None and old_design_id != manifest["design_id"]:
            raise ValueError(
                f"{config_path} berasal dari design_id lain: {old_design_id}"
            )
    temporary = config_path.with_name(f".{config_path.name}.tmp")
    temporary.write_text(json.dumps(config, indent=2), encoding="utf-8")
    os.replace(temporary, config_path)


def atomic_upsert_result(
    results_csv: Path,
    existing: pd.DataFrame,
    record: dict[str, Any],
) -> pd.DataFrame:
    """Upsert one iteration and atomically persist the complete result table."""
    iteration = int(record["iteration"])
    if existing.empty:
        updated = pd.DataFrame([record])
    else:
        updated = existing[existing["iteration"].astype(int) != iteration].copy()
        updated = pd.concat([updated, pd.DataFrame([record])], ignore_index=True, sort=False)
    updated = updated.sort_values("iteration").reset_index(drop=True)
    if updated["iteration"].duplicated().any():
        raise RuntimeError("Internal error: atomic upsert menghasilkan iteration duplikat")
    atomic_dataframe_csv(updated, results_csv)
    return updated


def backfill_design_metadata(
    existing: pd.DataFrame,
    design: pd.DataFrame,
    results_csv: Path,
) -> pd.DataFrame:
    """Attach design metadata to legacy result rows without changing QoI."""
    if existing.empty:
        return existing
    metadata_columns = ["iteration", *DESIGN_RESULT_METADATA]
    lookup = design[metadata_columns].drop_duplicates("iteration")
    updated = existing.merge(lookup, on="iteration", how="left", suffixes=("", "__design"))
    for name in DESIGN_RESULT_METADATA:
        design_name = f"{name}__design"
        if design_name not in updated.columns:
            continue
        if name in updated.columns:
            current = updated[name]
            updated[name] = current.where(current.notna(), updated[design_name])
        else:
            updated[name] = updated[design_name]
        updated = updated.drop(columns=design_name)
    atomic_dataframe_csv(updated.sort_values("iteration"), results_csv)
    return updated.sort_values("iteration").reset_index(drop=True)


def design_metadata(row: pd.Series) -> dict[str, Any]:
    return {name: row[name] for name in DESIGN_RESULT_METADATA if name in row.index}
