# Last updated: 2026-07-26 18:20:45 WIB

"""Build a searchable inventory of campaign outputs, tables, and plots."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from result_layout import classify_artifact, jakarta_timestamp

ARTIFACT_SUFFIXES = {".csv", ".json", ".md", ".png", ".pdf", ".svg", ".tex"}


def build_index(campaign_root: Path) -> tuple[Path, Path, int]:
    records = []
    excluded = {"results_index.md", "artifact_manifest.csv"}
    for path in sorted(campaign_root.rglob("*")):
        if not path.is_file() or path.name in excluded or path.suffix.lower() not in ARTIFACT_SUFFIXES:
            continue
        relative = path.relative_to(campaign_root)
        records.append(
            {
                "category": classify_artifact(relative),
                "artifact_type": path.suffix.lower().lstrip("."),
                "relative_path": relative.as_posix(),
                "size_bytes": path.stat().st_size,
            }
        )

    csv_path = campaign_root / "artifact_manifest.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(
            stream,
            fieldnames=("category", "artifact_type", "relative_path", "size_bytes"),
        )
        writer.writeheader()
        writer.writerows(records)

    grouped: dict[str, list[dict]] = {}
    for record in records:
        grouped.setdefault(record["category"], []).append(record)
    lines = [
        "# Campaign results index",
        "",
        f"Generated: `{jakarta_timestamp()}`",
        "",
        f"Artifacts indexed: **{len(records)}**",
        "",
    ]
    for category in sorted(grouped):
        lines.extend((f"## {category.replace('_', ' ').title()}", ""))
        for record in grouped[category]:
            lines.append(
                f"- [{record['relative_path']}]({record['relative_path']}) "
                f"({record['artifact_type']}, {record['size_bytes']:,} bytes)"
            )
        lines.append("")
    md_path = campaign_root / "results_index.md"
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, csv_path, len(records)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign-root", required=True)
    args = parser.parse_args()
    md_path, csv_path, count = build_index(Path(args.campaign_root))
    print(f"[SUKSES] {count} artifacts -> {csv_path}")
    print(f"[SUKSES] Navigasi hasil     -> {md_path}")


if __name__ == "__main__":
    main()
