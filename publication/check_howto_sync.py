# Last updated: 2026-09-11 21:32:02 WIB

"""Check revision and command parity of English/Indonesian publication HOWTOs."""

from __future__ import annotations

import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ENGLISH = BASE_DIR / "HOWTO_PUBLICATION.md"
INDONESIAN = BASE_DIR / "HOWTO_PUBLICATION_ID.md"
REVISION_RE = re.compile(r"Documentation revision:\s*([0-9A-Za-z._-]+)")
REQUIRED_ANCHORS = (
    "publication.build_publication",
    "publication.build_two_case_methodology",
    "publication.build_three_case_comparison",
    "publication.build_paper_context",
    "paper_1_methodology",
    "paper_2_application",
    "two_case_comparison_manifest.json",
    "python3 -m workflow publish --paper both",
    "config/campaigns.json",
    "publication_results/",
    "campaign_level",
    "matched_input",
    "mean_only",
    "with_gp_uncertainty",
    "docs/CALIBRATION_METHOD.md",
    "global_reliability_eligible",
    "PAPER_CONTEXT_METHOD.md",
    "reactor.select_samples",
    "reactor.extract_publication",
    "publication.build_openmc_physics",
    "docs/OPENMC_PUBLICATION_METHOD.md",
    "openmc_publication_data_manifest.json",
)


def documentation_revision(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    match = REVISION_RE.search(text)
    if match is None:
        raise ValueError(f"Documentation revision tidak ditemukan: {path}")
    return match.group(1)


def check_howto_sync() -> dict:
    en_text = ENGLISH.read_text(encoding="utf-8")
    id_text = INDONESIAN.read_text(encoding="utf-8")
    en_revision = documentation_revision(ENGLISH)
    id_revision = documentation_revision(INDONESIAN)
    if en_revision != id_revision:
        raise ValueError(
            f"Revision HOWTO berbeda: EN={en_revision}, ID={id_revision}"
        )
    commands = lambda text: re.findall(r'```bash\n(.*?)```', text, re.S)
    if commands(en_text) != commands(id_text):
        raise ValueError('Command blocks HOWTO Inggris/Indonesia tidak identik')
    missing = {
        "english": [anchor for anchor in REQUIRED_ANCHORS if anchor not in en_text],
        "indonesian": [anchor for anchor in REQUIRED_ANCHORS if anchor not in id_text],
    }
    if missing["english"] or missing["indonesian"]:
        raise ValueError(f"Anchor dokumentasi tidak sinkron: {missing}")
    return {
        "revision": en_revision,
        "english": str(ENGLISH),
        "indonesian": str(INDONESIAN),
        "anchors_checked": len(REQUIRED_ANCHORS),
    }


def main():
    result = check_howto_sync()
    print(
        "[SUKSES] HOWTO publikasi sinkron: "
        f"revision={result['revision']}, anchors={result['anchors_checked']}"
    )


if __name__ == "__main__":
    main()
