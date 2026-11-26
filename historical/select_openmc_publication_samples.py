# Last updated: 2026-07-29 11:30:00 WIB

"""Pilih statepoint representatif secara auditable dari CSV campaign.

Mode ``nominal-nearest`` memilih jarak Euclidean terkecil di ruang parameter
yang dinormalisasi oleh standard deviation. Mode ``matched-input`` mencari
shared fabrication parameters yang sama setelah pembulatan terkontrol.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


SHARED_PARAMETERS = (
    "pitch",
    "radius",
    "enrichment_a",
    "enrichment_b",
    "enrichment_c",
    "fuel_density",
    "clad_density",
    "clad_thickness",
    "gap_thickness",
)


def _case_spec(value: str) -> tuple[str, Path]:
    if "=" not in value:
        raise argparse.ArgumentTypeError("--case harus berbentuk CASE=RESULTS_CSV")
    case, path = value.split("=", 1)
    if case not in {"none", "gadolinia", "erbia"}:
        raise argparse.ArgumentTypeError(f"Case tidak dikenali: {case}")
    return case, Path(path).expanduser()


def _sampling_config(results_csv: Path) -> dict:
    path = results_csv.parent / "sampling_config.json"
    if not path.exists():
        raise FileNotFoundError(
            f"sampling_config.json tidak ditemukan di sebelah {results_csv}"
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _valid_rows(path: Path) -> pd.DataFrame:
    frame = pd.read_csv(path)
    if "status" in frame:
        frame = frame.loc[frame["status"].astype(str).str.lower() == "success"]
    if frame.empty:
        raise ValueError(f"Tidak ada baris sukses di {path}")
    return frame.reset_index(drop=True)


def _distance(frame: pd.DataFrame, config: dict, names: list[str]) -> np.ndarray:
    total = np.zeros(len(frame), dtype=float)
    for name in names:
        values = pd.to_numeric(frame[name], errors="coerce").to_numpy(float)
        total += ((values - float(config["nominal"][name])) / float(config["std"][name])) ** 2
    return np.sqrt(total)


def nominal_nearest(case: str, results_csv: Path) -> dict:
    frame = _valid_rows(results_csv)
    config = _sampling_config(results_csv)
    names = [name for name in config["parameter_names"] if name in frame.columns]
    distances = _distance(frame, config, names)
    index = int(np.nanargmin(distances))
    row = frame.iloc[index]
    return {
        "case": case,
        "selection_mode": "nominal-nearest",
        "results_csv": str(results_csv.resolve()),
        "iteration": int(row["iteration"]),
        "sample_name": str(row.get("sample_name", "")),
        "normalized_distance_to_nominal": float(distances[index]),
        "parameters": {
            name: float(row[name]) for name in names
        },
    }


def bounding_case(
    case: str,
    results_csv: Path,
    qoi: str,
    direction: str,
) -> dict:
    frame = _valid_rows(results_csv)
    if qoi not in frame:
        raise KeyError(f"QoI {qoi!r} tidak tersedia di {results_csv}")
    values = pd.to_numeric(frame[qoi], errors="coerce")
    index = int(values.idxmax() if direction == "max" else values.idxmin())
    row = frame.loc[index]
    return {
        "case": case,
        "selection_mode": f"bounding-{direction}",
        "results_csv": str(results_csv.resolve()),
        "iteration": int(row["iteration"]),
        "sample_name": str(row.get("sample_name", "")),
        "qoi": qoi,
        "qoi_value": float(row[qoi]),
        "parameters": {
            name: float(row[name])
            for name in SHARED_PARAMETERS
            if name in row and pd.notna(row[name])
        },
    }


def matched_input(cases: dict[str, Path], decimals: int) -> list[dict]:
    prepared = {}
    for case, path in cases.items():
        frame = _valid_rows(path)
        missing = [name for name in SHARED_PARAMETERS if name not in frame]
        if missing:
            raise KeyError(f"{case} tidak memiliki shared parameters: {missing}")
        keys = frame[list(SHARED_PARAMETERS)].round(decimals).astype(str).agg("|".join, axis=1)
        if keys.duplicated().any():
            raise ValueError(f"{case} mempunyai matched-input key duplikat.")
        frame = frame.copy()
        frame["_match_key"] = keys
        prepared[case] = frame
    common = set.intersection(
        *(set(frame["_match_key"]) for frame in prepared.values())
    )
    if not common:
        raise ValueError(
            f"Tidak ada exact matched input pada pembulatan {decimals} desimal. "
            "Gunakan nominal-nearest dan beri label campaign-level comparison."
        )
    reference_case = next(iter(cases))
    reference = prepared[reference_case]
    config = _sampling_config(cases[reference_case])
    candidates = reference.loc[reference["_match_key"].isin(common)].copy()
    candidates["_distance"] = _distance(
        candidates, config, list(SHARED_PARAMETERS)
    )
    selected_key = str(candidates.loc[candidates["_distance"].idxmin(), "_match_key"])
    records = []
    for case, frame in prepared.items():
        row = frame.loc[frame["_match_key"] == selected_key].iloc[0]
        records.append(
            {
                "case": case,
                "selection_mode": "matched-input",
                "results_csv": str(cases[case].resolve()),
                "iteration": int(row["iteration"]),
                "sample_name": str(row.get("sample_name", "")),
                "match_key": selected_key,
                "parameters": {
                    name: float(row[name]) for name in SHARED_PARAMETERS
                },
            }
        )
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", action="append", type=_case_spec, required=True)
    parser.add_argument(
        "--mode",
        choices=("nominal-nearest", "matched-input", "bounding"),
        default="nominal-nearest",
    )
    parser.add_argument("--qoi")
    parser.add_argument("--direction", choices=("min", "max"), default="max")
    parser.add_argument("--match-decimals", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    cases = dict(args.case)
    if len(cases) != len(args.case):
        parser.error("Case pada --case harus unik.")
    if args.mode == "bounding" and not args.qoi:
        parser.error("--qoi wajib untuk --mode bounding.")
    if args.mode == "matched-input":
        selections = matched_input(cases, args.match_decimals)
    elif args.mode == "bounding":
        selections = [
            bounding_case(case, path, args.qoi, args.direction)
            for case, path in cases.items()
        ]
    else:
        selections = [
            nominal_nearest(case, path) for case, path in cases.items()
        ]
    payload = {
        "schema_version": 1,
        "generated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(
            timespec="seconds"
        ),
        "mode": args.mode,
        "selections": selections,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, indent=2))
    print(f"[SUKSES] Daftar statepoint -> {args.output.resolve()}")


if __name__ == "__main__":
    main()
