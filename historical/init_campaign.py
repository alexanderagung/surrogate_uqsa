# Last updated: 2026-07-26 18:20:45 WIB

"""Initialize the canonical result tree for one campaign."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from result_layout import initialize_campaign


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True, help="Example: gadolinia_10wt_direct_n2000")
    parser.add_argument("--root", default="campaign_results")
    parser.add_argument("--poison-type", choices=("none", "gadolinia", "erbia"), required=True)
    parser.add_argument("--design-file")
    args = parser.parse_args()

    campaign_root = Path(args.root) / args.tag
    manifest = initialize_campaign(
        campaign_root,
        {
            "tag": args.tag,
            "poison_type": args.poison_type,
            "design_file": args.design_file,
        },
    )
    if args.design_file:
        copied = copy_design_bundle(Path(args.design_file).resolve(), campaign_root)
        manifest = initialize_campaign(campaign_root, {"design_bundle": copied})
    print(f"[SUKSES] Struktur kampanye: {campaign_root.resolve()}")
    print(f"[SUKSES] Manifest          : {manifest.resolve()}")


if __name__ == "__main__":
    main()
