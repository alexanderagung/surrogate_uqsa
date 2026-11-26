#!/usr/bin/env python3
# Last updated: 2026-09-05 06:16:20 WIB

"""Buat tiga tree campaign kosong untuk ingest hasil OpenMC lintas-server."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from result_layout import initialize_campaign


CAMPAIGNS = {
    "none": "none_direct_n2000",
    "gadolinia": "gadolinia_10wt_direct_n2000",
    "erbia": "erbia_10wt_direct_n2000",
}
STAGES = (
    "00_design",
    "01_openmc/results",
    "01_openmc/publication_data",
    "01_openmc/plots",
    "01_openmc/statepoint_audit",
    "02_lhs_analysis",
    "03_surrogate/models",
    "03_surrogate/cv",
    "03_surrogate/plots",
    "04_validation",
    "05_uq/mean_only",
    "05_uq/with_gp_uncertainty",
    "06_sa/results",
    "07_reliability",
    "08_report",
    "09_logs",
)


def now_wib() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def atomic_json(path: Path, payload: dict) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def initialize_centralized_campaigns(
    root: Path,
    *,
    source_openmc_code_date: str,
) -> dict[str, dict[str, Path]]:
    """Buat tiga tree beserta manifest centralization dan campaign canonical."""
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    initialized: dict[str, dict[str, Path]] = {}

    for case, tag in CAMPAIGNS.items():
        campaign = root / tag
        for stage in STAGES:
            (campaign / stage).mkdir(parents=True, exist_ok=True)

        centralization_manifest = campaign / "centralization_manifest.json"
        if centralization_manifest.exists():
            payload = json.loads(
                centralization_manifest.read_text(encoding="utf-8")
            )
            if payload.get("case") != case or payload.get("tag") != tag:
                raise ValueError(
                    "Manifest centralization yang sudah ada tidak cocok: "
                    f"{centralization_manifest}"
                )
        else:
            payload = {
                "schema_version": 1,
                "case": case,
                "tag": tag,
                "initialized_at_wib": now_wib(),
                "source_openmc_code_date": source_openmc_code_date,
                "analysis_code_snapshot": "20260831",
                "status": "awaiting_transfer_and_validation",
                "provenance_note": (
                    "Statepoint dibuat oleh source lama; analisis, training, "
                    "kalibrasi, UQ/SA, reliability, dan publikasi dibuat ulang "
                    "dengan snapshot 20260831. Jangan menyamakan dua provenance."
                ),
            }
            atomic_json(centralization_manifest, payload)

        campaign_manifest = campaign / "campaign_manifest.json"
        if campaign_manifest.exists():
            canonical = json.loads(campaign_manifest.read_text(encoding="utf-8"))
            conflicts = {
                "tag": (canonical.get("tag"), tag),
                "poison_type": (canonical.get("poison_type"), case),
            }
            mismatches = [
                f"{field}={actual!r} (expected {expected!r})"
                for field, (actual, expected) in conflicts.items()
                if actual not in (None, expected)
            ]
            if mismatches:
                raise ValueError(
                    f"Manifest campaign yang sudah ada tidak cocok: "
                    f"{campaign_manifest}: " + ", ".join(mismatches)
                )

        campaign_manifest = initialize_campaign(
            campaign,
            {
                "tag": tag,
                "poison_type": case,
                "campaign_mode": "centralized",
                "centralization_manifest": centralization_manifest.name,
                "source_openmc_code_date": source_openmc_code_date,
                "analysis_code_snapshot": "20260831",
            },
        )
        initialized[case] = {
            "campaign_root": campaign,
            "centralization_manifest": centralization_manifest,
            "campaign_manifest": campaign_manifest,
        }

    return initialized


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("campaign_results"))
    parser.add_argument(
        "--source-openmc-code-date",
        default="2026-07-27T03:26:43+07:00",
        help="Timestamp snapshot source yang dipakai saat produksi OpenMC lama.",
    )
    args = parser.parse_args()
    initialized = initialize_centralized_campaigns(
        args.root,
        source_openmc_code_date=args.source_openmc_code_date,
    )
    for case, paths in initialized.items():
        print(f"[SIAP] {case:10s} -> {paths['campaign_root']}")
        print(f"       canonical -> {paths['campaign_manifest']}")
        print(f"       provenance -> {paths['centralization_manifest']}")


if __name__ == "__main__":
    main()
