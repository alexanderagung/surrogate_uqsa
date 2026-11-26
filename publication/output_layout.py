# Last updated: 2026-09-11 21:32:02 WIB

"""Struktur keluaran publikasi dan indeks artefak lintas-generator."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

PUBLICATION_DIR = Path(__file__).resolve().parent
OUTPUT_ROOT = PUBLICATION_DIR.parent / "publication_results"
PAPER_1_ROOT = OUTPUT_ROOT / "paper_1_methodology"
PAPER_2_ROOT = OUTPUT_ROOT / "paper_2_application"

PAPER_1_REFERENCE_NONE = PAPER_1_ROOT / "01_reference_none"
PAPER_1_TWO_CASE = PAPER_1_ROOT / "02_two_case_none_gadolinia"
PAPER_2_INDIVIDUAL_ROOT = PAPER_2_ROOT / "01_individual_cases"
PAPER_2_THREE_CASE = PAPER_2_ROOT / "02_three_case_comparison"

PAPER_INDEX_NAMES = {
    "paper_1_methodology": "paper_1_artifact_index.csv",
    "paper_2_application": "paper_2_artifact_index.csv",
}

QOI_NAMES = (
    "k_eff",
    "max_ppf",
    "pin_ppf",
    "axial_ppf",
    "total_ppf_fq",
    "kappa_fission_axial_ppf",
    "heating_local_axial_ppf",
    "direct_hot_channel_fq",
    "leakage_total_per_source",
    "radial_leakage_fraction",
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _paper_root_for(path: str | Path) -> tuple[str, Path] | None:
    resolved = Path(path).resolve()
    for paper_name, root in (
        ("paper_1_methodology", PAPER_1_ROOT.resolve()),
        ("paper_2_application", PAPER_2_ROOT.resolve()),
    ):
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        return paper_name, root
    return None


def _scope_from_parts(parts: tuple[str, ...]) -> str:
    if "01_reference_none" in parts:
        return "one_case_reference"
    if "02_two_case_none_gadolinia" in parts:
        if "campaign_level" in parts:
            return "two_case_campaign_level"
        if "matched_input" in parts:
            return "two_case_matched_input"
        return "two_case"
    if "01_individual_cases" in parts:
        return "individual_case"
    if "02_three_case_comparison" in parts:
        if "campaign_level" in parts:
            return "three_case_campaign_level"
        if "matched_input" in parts:
            return "three_case_matched_input"
        return "three_case"
    return "unclassified"


def _case_from_parts(parts: tuple[str, ...]) -> str:
    for case in ("none", "gadolinia", "erbia"):
        if case in parts:
            return case
    if "01_reference_none" in parts:
        return "none"
    if "02_two_case_none_gadolinia" in parts:
        return "none|gadolinia"
    if "02_three_case_comparison" in parts:
        return "none|gadolinia|erbia"
    return ""


def _qoi_from_name(name: str) -> str:
    matches = [qoi for qoi in QOI_NAMES if qoi in name]
    return max(matches, key=len) if matches else ""


def _artifact_type(path: Path) -> str:
    if "figures" in path.parts:
        return "figure"
    if "tables" in path.parts:
        return "table"
    if path.name.endswith("manifest.json"):
        return "manifest"
    if path.suffix.lower() == ".md":
        return "documentation"
    return "supporting_file"


def update_paper_artifact_index(output_dir: str | Path) -> Path | None:
    """Bangun ulang indeks paper jika output berada di struktur kanonik."""
    located = _paper_root_for(output_dir)
    if located is None:
        return None
    paper_name, paper_root = located
    index_path = paper_root / PAPER_INDEX_NAMES[paper_name]
    paper_root.mkdir(parents=True, exist_ok=True)
    records = []
    excluded = set(PAPER_INDEX_NAMES.values()) | {".DS_Store"}
    for path in sorted(item for item in paper_root.rglob("*") if item.is_file()):
        if path.name in excluded:
            continue
        relative = path.relative_to(paper_root)
        parts = relative.parts
        records.append(
            {
                "artifact_id": hashlib.sha256(
                    str(relative).encode("utf-8")
                ).hexdigest()[:16],
                "paper": paper_name,
                "section": parts[0] if parts else "",
                "scope": _scope_from_parts(parts),
                "case": _case_from_parts(parts),
                "artifact_type": _artifact_type(relative),
                "qoi": _qoi_from_name(path.stem),
                "relative_path": str(relative),
                "size_bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
        )
    columns = (
        "artifact_id",
        "paper",
        "section",
        "scope",
        "case",
        "artifact_type",
        "qoi",
        "relative_path",
        "size_bytes",
        "sha256",
    )
    pd.DataFrame(records, columns=columns).to_csv(index_path, index=False)
    return index_path
