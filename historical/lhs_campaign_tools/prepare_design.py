# Last updated: 2026-07-14 09:15:39 WIB
"""CLI for preparing immutable augmented or direct-sliced LHS designs."""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
from pathlib import Path

import pandas as pd

from .design import build_augmented_design, build_direct_sliced_design
from .io import write_design_bundle


def load_campaign_config(path: Path, args: argparse.Namespace) -> dict:
    path = Path(path).expanduser().resolve()
    spec = importlib.util.spec_from_file_location("lhs_campaign_config", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Tidak dapat memuat campaign config: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    builder = getattr(module, "get_sampling_config", None)
    if builder is None:
        raise AttributeError(f"{path} tidak memiliki get_sampling_config()")
    candidates = {
        "poison_type": args.poison_type,
        "poison_concentration": args.poison_concentration,
        "poison_relative_range": args.poison_relative_range,
    }
    parameters = inspect.signature(builder).parameters
    kwargs = {key: value for key, value in candidates.items() if key in parameters}
    return builder(**kwargs)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prepare and validate augmented/direct-sliced Latin hypercube designs."
    )
    parser.add_argument("--mode", choices=("augment", "direct-sliced"), required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--total-samples", type=int, required=True)
    parser.add_argument("--seed", type=int, default=54321)
    parser.add_argument("--base-seed", type=int, default=54321)
    parser.add_argument("--augmentation-seed", type=int, default=98765)
    parser.add_argument("--base-results", type=Path)
    parser.add_argument("--slices", type=int, default=2)
    parser.add_argument("--candidates", type=int, default=32)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--poison-type", choices=("none", "gadolinia", "erbia"), default=None)
    parser.add_argument("--poison-concentration", type=float, default=None)
    parser.add_argument("--poison-relative-range", type=float, default=0.05)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_campaign_config(args.config, args)
    if args.mode == "augment":
        if args.base_results is None:
            raise ValueError("--base-results wajib untuk mode augment")
        base = pd.read_csv(args.base_results)
        design, validation = build_augmented_design(
            base,
            config,
            total_samples=args.total_samples,
            base_seed=args.base_seed,
            augmentation_seed=args.augmentation_seed,
            candidates=args.candidates,
        )
    else:
        design, validation = build_direct_sliced_design(
            config,
            total_samples=args.total_samples,
            seed=args.seed,
            slices=args.slices,
            candidates=args.candidates,
        )
    manifest = write_design_bundle(design, config, validation, args.output)
    print(json.dumps(manifest, indent=2))
    print(f"[SUKSES] Design tervalidasi: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
