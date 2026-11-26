#!/usr/bin/env python3
# Last updated: 2026-08-31 16:14:00 WIB

"""Audit hasil OpenMC terpusat sebelum analisis, surrogate, dan publikasi.

Level ``basic`` memeriksa CSV, folder sampel, XML, signature HDF5, ukuran file,
dan setting tanpa membuka tally. Level ``deep`` juga membuka setiap statepoint
dengan OpenMC, mencocokkan k-effective, menghitung generasi entropy/k, dan
memastikan tally produksi yang diwajibkan tersedia.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


CASES = ("none", "gadolinia", "erbia")
HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"
REQUIRED_XML = ("geometry.xml", "materials.xml", "settings.xml", "tallies.xml")
REQUIRED_AUXILIARY = ("pin_geometry_map.csv", "summary.h5")
DEFAULT_TALLIES = (
    "fission_in_fuel_cells",
    "fission_radial_mesh",
    "kappa_fission_mesh",
    "heating_local_mesh",
    "neutron_spectrum_axial",
    "flux_energy_groups_mesh",
    "flux_energy_groups_radial",
    "boundary_leakage_current",
    "neutron_balance",
)


def jakarta_now() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def is_hdf5(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            return stream.read(8) == HDF5_SIGNATURE
    except OSError:
        return False


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def validate_design_bundle(
    design_dir: Path,
    case: str,
    design_id: str | None,
    expected_samples: int,
) -> tuple[dict | None, list[str]]:
    failures: list[str] = []
    if not design_dir.is_dir():
        return None, [f"folder design tidak ditemukan: {design_dir}"]
    candidates = []
    for path in sorted(design_dir.glob("*.manifest.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"manifest design tidak valid {path.name}: {exc}")
            continue
        if design_id is None or payload.get("design_id") == design_id:
            candidates.append((path, payload))
    if len(candidates) != 1:
        failures.append(
            f"manifest design yang cocok design_id={design_id!r} berjumlah "
            f"{len(candidates)}, expected=1"
        )
        return None, failures
    manifest_path, manifest = candidates[0]
    csv_path = design_dir / str(manifest.get("design_csv", ""))
    validation_path = csv_path.with_suffix(".validation.json")
    if not csv_path.is_file():
        failures.append(f"design CSV tidak ditemukan: {csv_path.name}")
    else:
        actual_sha = sha256_file(csv_path)
        if actual_sha != manifest.get("design_csv_sha256"):
            failures.append("checksum design CSV tidak cocok manifest")
    if not manifest.get("validated"):
        failures.append("design manifest tidak berstatus validated=true")
    if manifest.get("n") != expected_samples:
        failures.append(
            f"jumlah design n={manifest.get('n')}, expected={expected_samples}"
        )
    config_case = manifest.get("config", {}).get("poison_type")
    if config_case != case:
        failures.append(
            f"poison_type design={config_case!r}, expected={case!r}"
        )
    if not validation_path.is_file():
        failures.append(f"validation sidecar tidak ditemukan: {validation_path.name}")
    else:
        try:
            validation = json.loads(validation_path.read_text(encoding="utf-8"))
            if validation.get("validated") is not True:
                failures.append("validation sidecar tidak berstatus validated=true")
            if validation.get("design_id") != manifest.get("design_id"):
                failures.append("design_id validation sidecar tidak cocok")
        except (OSError, json.JSONDecodeError) as exc:
            failures.append(f"validation sidecar tidak valid: {exc}")
    return {
        "manifest": str(manifest_path),
        "design_csv": str(csv_path),
        "validation": str(validation_path),
        "design_id": manifest.get("design_id"),
    }, failures


def parse_settings(path: Path) -> dict:
    root = ET.parse(path).getroot()

    def integer(name: str) -> int | None:
        node = root.find(name)
        return int(node.text) if node is not None and node.text else None

    return {
        "particles": integer("particles"),
        "batches": integer("batches"),
        "inactive": integer("inactive"),
        "generations_per_batch": integer("generations_per_batch"),
    }


def iteration_from_name(name: str) -> int | None:
    match = re.match(r"sample_(\d+)(?:_|$)", name)
    return int(match.group(1)) if match else None


def locate_sample(runs_dir: Path, sample_name: str, iteration: int) -> Path | None:
    direct = runs_dir / sample_name
    if direct.is_dir():
        return direct
    candidates = sorted(
        path for path in runs_dir.glob(f"sample_{iteration:04d}_*") if path.is_dir()
    )
    if not candidates:
        candidates = sorted(
            path for path in runs_dir.glob(f"sample_{iteration:03d}_*") if path.is_dir()
        )
    return candidates[0] if len(candidates) == 1 else None


def _finite_or_none(value):
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def audit_sample(task: dict) -> dict:
    sample_dir = Path(task["sample_dir"]) if task["sample_dir"] else None
    errors: list[str] = []
    row = {
        "iteration": task["iteration"],
        "sample_name": task["sample_name"],
        "sample_dir": str(sample_dir) if sample_dir else None,
        "folder_exists": bool(sample_dir and sample_dir.is_dir()),
        "statepoint": None,
        "statepoint_size_bytes": None,
        "hdf5_signature_ok": False,
        "xml_ok": False,
        "auxiliary_ok": False,
        "particles": None,
        "batches": None,
        "inactive": None,
        "generations_per_batch": None,
        "settings_ok": False,
        "openmc_deep_ok": None,
        "keff_statepoint": None,
        "keff_csv": _finite_or_none(task.get("k_eff")),
        "keff_absolute_difference": None,
        "entropy_generations": None,
        "k_generations": None,
        "tally_count": None,
        "missing_tallies": None,
    }
    if sample_dir is None or not sample_dir.is_dir():
        errors.append("folder sampel tidak ditemukan atau ambigu")
        row["errors"] = "; ".join(errors)
        row["valid"] = False
        return row

    statepoints = sorted(sample_dir.glob("statepoint.*.h5"))
    if len(statepoints) != 1:
        errors.append(f"statepoint ditemukan {len(statepoints)}, diharapkan 1")
    else:
        statepoint = statepoints[0]
        row["statepoint"] = str(statepoint)
        row["statepoint_size_bytes"] = statepoint.stat().st_size
        row["hdf5_signature_ok"] = statepoint.stat().st_size > 0 and is_hdf5(statepoint)
        if not row["hdf5_signature_ok"]:
            errors.append("statepoint kosong atau bukan HDF5 valid")

    xml_ok = True
    for name in REQUIRED_XML:
        path = sample_dir / name
        try:
            if path.stat().st_size <= 0:
                raise ValueError("file kosong")
            ET.parse(path)
        except (OSError, ET.ParseError, ValueError) as exc:
            xml_ok = False
            errors.append(f"{name}: {exc}")
    row["xml_ok"] = xml_ok

    auxiliary_ok = True
    for name in REQUIRED_AUXILIARY:
        path = sample_dir / name
        if not path.is_file() or path.stat().st_size <= 0:
            auxiliary_ok = False
            errors.append(f"{name}: hilang atau kosong")
        elif name.endswith(".h5") and not is_hdf5(path):
            auxiliary_ok = False
            errors.append(f"{name}: bukan HDF5 valid")
    row["auxiliary_ok"] = auxiliary_ok

    if xml_ok:
        try:
            settings = parse_settings(sample_dir / "settings.xml")
            row.update(settings)
            expected = task["expected_settings"]
            mismatches = [
                f"{key}={settings.get(key)} (expected {value})"
                for key, value in expected.items()
                if value is not None and settings.get(key) != value
            ]
            row["settings_ok"] = not mismatches
            if mismatches:
                errors.append("setting tidak cocok: " + ", ".join(mismatches))
        except (OSError, ET.ParseError, TypeError, ValueError) as exc:
            errors.append(f"settings.xml tidak dapat dibaca: {exc}")

    basic_ok = (
        row["folder_exists"]
        and row["hdf5_signature_ok"]
        and row["xml_ok"]
        and row["auxiliary_ok"]
        and row["settings_ok"]
    )
    if task["check_level"] == "deep" and basic_ok:
        try:
            import openmc

            with openmc.StatePoint(statepoints[0]) as statepoint:
                keff = float(statepoint.keff.nominal_value)
                row["keff_statepoint"] = keff
                if row["keff_csv"] is not None:
                    difference = abs(keff - row["keff_csv"])
                    row["keff_absolute_difference"] = difference
                    if difference > task["keff_tolerance"]:
                        errors.append(
                            f"k_eff berbeda {difference:.6g}, toleransi "
                            f"{task['keff_tolerance']:.6g}"
                        )
                entropy = np.asarray(statepoint.entropy).reshape(-1)
                k_generation = np.asarray(statepoint.k_generation).reshape(-1)
                row["entropy_generations"] = int(entropy.size)
                row["k_generations"] = int(k_generation.size)
                expected_generations = row["batches"] * row["generations_per_batch"]
                if entropy.size != expected_generations:
                    errors.append(
                        f"entropy generations={entropy.size}, expected={expected_generations}"
                    )
                if k_generation.size != expected_generations:
                    errors.append(
                        f"k generations={k_generation.size}, expected={expected_generations}"
                    )
                tally_names = {
                    tally.name for tally in statepoint.tallies.values() if tally.name
                }
                missing = sorted(set(task["required_tallies"]) - tally_names)
                row["tally_count"] = len(tally_names)
                row["missing_tallies"] = ",".join(missing)
                if missing:
                    errors.append("tally hilang: " + ", ".join(missing))
            row["openmc_deep_ok"] = not errors
        except Exception as exc:  # OpenMC/HDF5 menghasilkan beberapa kelas error.
            row["openmc_deep_ok"] = False
            errors.append(f"deep OpenMC check gagal: {type(exc).__name__}: {exc}")

    row["errors"] = "; ".join(errors)
    row["valid"] = basic_ok and (
        task["check_level"] == "basic" or row["openmc_deep_ok"] is True
    )
    return row


def choose_results_csv(runs_dir: Path, requested: Path | None) -> Path:
    if requested is not None:
        return requested.expanduser().resolve()
    for name in (
        "lhs_sensitivity_results_postprocessed.csv",
        "lhs_sensitivity_results.csv",
    ):
        path = runs_dir / name
        if path.is_file():
            return path
    raise FileNotFoundError("CSV hasil OpenMC tidak ditemukan")


def _safe_json(value):
    if isinstance(value, dict):
        return {key: _safe_json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_safe_json(item) for item in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value) if np.isfinite(value) else None
    return value


def write_markdown(summary: dict, path: Path) -> None:
    lines = [
        "# Centralized OpenMC validation report",
        "",
        f"- Generated: `{summary['generated_at_wib']}`",
        f"- Case: `{summary['case']}`",
        f"- Runs directory: `{summary['runs_dir']}`",
        f"- Check level: `{summary['check_level']}`",
        f"- CSV rows: **{summary['csv_row_count']}**",
        f"- Selected rows: **{summary['selected_row_count']}**",
        f"- Sample directories: **{summary['sample_directory_count']}**",
        f"- Valid samples: **{summary['valid_sample_count']}**",
        f"- Invalid samples: **{summary['invalid_sample_count']}**",
        f"- Overall status: **{'PASS' if summary['passed'] else 'FAIL'}**",
        "",
    ]
    if summary["global_failures"]:
        lines.extend(["## Global failures", ""])
        lines.extend(f"- {value}" for value in summary["global_failures"])
        lines.append("")
    if summary.get("warnings"):
        lines.extend(["## Warnings", ""])
        lines.extend(f"- {value}" for value in summary["warnings"])
        lines.append("")
    if summary["invalid_examples"]:
        lines.extend(["## Invalid sample examples", ""])
        for row in summary["invalid_examples"]:
            lines.append(
                f"- iteration `{row['iteration']}`, `{row['sample_name']}`: "
                f"{row['errors']}"
            )
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, required=True)
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--results-csv", type=Path)
    parser.add_argument(
        "--design-dir",
        type=Path,
        help="Default: <campaign-root>/00_design, diinfer dari --runs-dir.",
    )
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--expected-samples", type=int, default=2000)
    parser.add_argument("--iteration-min", type=int)
    parser.add_argument("--iteration-max", type=int)
    parser.add_argument("--check-level", choices=("basic", "deep"), default="basic")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--keff-tolerance", type=float, default=5.0e-6)
    parser.add_argument("--expected-particles", type=int, default=30000)
    parser.add_argument("--expected-batches", type=int, default=160)
    parser.add_argument("--expected-inactive", type=int, default=40)
    parser.add_argument("--expected-generations-per-batch", type=int, default=5)
    parser.add_argument(
        "--require-complete-postprocessing",
        action="store_true",
        help=(
            "Jadikan file postprocessed/axial yang hilang atau belum lengkap "
            "sebagai failure. Default sebelum Langkah 8: warning saja."
        ),
    )
    parser.add_argument(
        "--required-tally",
        action="append",
        dest="required_tallies",
        help="Dapat diberikan berulang; default memakai sembilan tally produksi.",
    )
    args = parser.parse_args()
    if args.jobs < 1 or args.expected_samples < 1:
        parser.error("--jobs dan --expected-samples harus positif")
    runs_dir = args.runs_dir.expanduser().resolve()
    results_csv = choose_results_csv(runs_dir, args.results_csv)
    output_dir = (
        args.output_dir.expanduser().resolve()
        if args.output_dir
        else runs_dir.parent / "statepoint_audit"
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    frame = pd.read_csv(results_csv)
    global_failures: list[str] = []
    warnings: list[str] = []
    for required_name in (
        "lhs_sensitivity_results.csv",
        "sampling_config.json",
    ):
        required_path = runs_dir / required_name
        if not required_path.is_file() or required_path.stat().st_size <= 0:
            global_failures.append(f"file hasil wajib hilang/kosong: {required_name}")

    def record_postprocessing_issue(message: str) -> None:
        target = global_failures if args.require_complete_postprocessing else warnings
        target.append(message)

    postprocessed_path = runs_dir / "lhs_sensitivity_results_postprocessed.csv"
    if not postprocessed_path.is_file() or postprocessed_path.stat().st_size <= 0:
        record_postprocessing_issue(
            "file turunan belum tersedia: lhs_sensitivity_results_postprocessed.csv"
        )
    required_columns = {"iteration", "sample_name", "status"}
    missing_columns = sorted(required_columns - set(frame.columns))
    if missing_columns:
        parser.error("Kolom CSV wajib hilang: " + ", ".join(missing_columns))
    frame["iteration"] = pd.to_numeric(frame["iteration"], errors="coerce")
    if frame["iteration"].isna().any():
        global_failures.append("iteration CSV mengandung nilai nonnumerik")
    frame = frame.dropna(subset=["iteration"]).copy()
    frame["iteration"] = frame["iteration"].astype(int)
    if frame["iteration"].duplicated().any():
        global_failures.append("iteration CSV mengandung duplikasi")
    if len(frame) != args.expected_samples:
        global_failures.append(
            f"baris CSV={len(frame)}, expected={args.expected_samples}"
        )
    failed_status = frame.loc[frame["status"].astype(str).str.lower() != "success"]
    if not failed_status.empty:
        global_failures.append(f"status non-success={len(failed_status)}")

    config_path = runs_dir / "sampling_config.json"
    config = {}
    config_design_id = None
    if not config_path.is_file():
        global_failures.append("sampling_config.json tidak ditemukan")
    else:
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            config_design_id = config.get("design_id")
            if config.get("poison_type") != args.case:
                global_failures.append(
                    "poison_type sampling_config="
                    f"{config.get('poison_type')!r}, expected={args.case!r}"
                )
            if "design_id" in frame.columns:
                ids = set(frame["design_id"].dropna().astype(str).unique())
                if config.get("design_id") not in ids or len(ids) != 1:
                    global_failures.append(
                        f"design_id CSV={sorted(ids)}, config={config.get('design_id')!r}"
                    )
        except (OSError, json.JSONDecodeError) as exc:
            global_failures.append(f"sampling_config tidak valid: {exc}")

    campaign_root = runs_dir.parent.parent
    design_dir = (
        args.design_dir.expanduser().resolve()
        if args.design_dir
        else campaign_root / "00_design"
    )
    design_bundle, design_failures = validate_design_bundle(
        design_dir, args.case, config_design_id, args.expected_samples
    )
    global_failures.extend(design_failures)

    axial_path = runs_dir / "axial_power_shapes_postprocessed.csv"
    axial_row_count = None
    if axial_path.is_file() and axial_path.stat().st_size > 0:
        try:
            axial = pd.read_csv(axial_path, usecols=["iteration"])
            axial_row_count = len(axial)
            expected_axial = args.expected_samples * 41
            if axial_row_count != expected_axial:
                record_postprocessing_issue(
                    f"baris axial={axial_row_count}, expected={expected_axial}"
                )
            counts = axial.groupby("iteration").size()
            if len(counts) != args.expected_samples or not (counts == 41).all():
                record_postprocessing_issue(
                    "cakupan axial bukan 41 bin untuk tiap iterasi"
                )
        except (OSError, ValueError, KeyError) as exc:
            record_postprocessing_issue(f"CSV axial tidak valid: {exc}")
    else:
        record_postprocessing_issue(
            "file turunan belum tersedia: axial_power_shapes_postprocessed.csv"
        )

    selected = frame
    if args.iteration_min is not None:
        selected = selected.loc[selected["iteration"] >= args.iteration_min]
    if args.iteration_max is not None:
        selected = selected.loc[selected["iteration"] <= args.iteration_max]
    expected_settings = {
        "particles": args.expected_particles,
        "batches": args.expected_batches,
        "inactive": args.expected_inactive,
        "generations_per_batch": args.expected_generations_per_batch,
    }
    tasks = []
    for _, source in selected.sort_values("iteration").iterrows():
        iteration = int(source["iteration"])
        sample_name = str(source["sample_name"])
        sample_dir = locate_sample(runs_dir, sample_name, iteration)
        tasks.append(
            {
                "iteration": iteration,
                "sample_name": sample_name,
                "sample_dir": str(sample_dir) if sample_dir else None,
                "k_eff": source.get("k_eff"),
                "check_level": args.check_level,
                "expected_settings": expected_settings,
                "keff_tolerance": args.keff_tolerance,
                "required_tallies": args.required_tallies or list(DEFAULT_TALLIES),
            }
        )
    if args.jobs == 1:
        rows = [audit_sample(task) for task in tasks]
    else:
        executor_type = (
            ProcessPoolExecutor if args.check_level == "deep" else ThreadPoolExecutor
        )
        with executor_type(max_workers=args.jobs) as executor:
            rows = list(executor.map(audit_sample, tasks))
    inventory = pd.DataFrame(rows).sort_values("iteration")
    inventory_path = output_dir / "statepoint_inventory.csv"
    inventory.to_csv(inventory_path, index=False)

    sample_dirs = [path for path in runs_dir.glob("sample_*") if path.is_dir()]
    known_names = set(frame["sample_name"].astype(str))
    extra_dirs = sorted(path.name for path in sample_dirs if path.name not in known_names)
    if extra_dirs:
        global_failures.append(f"folder sampel ekstra/tidak cocok CSV={len(extra_dirs)}")
    invalid = inventory.loc[~inventory["valid"]] if not inventory.empty else inventory
    summary = {
        "schema_version": 1,
        "generated_at_wib": jakarta_now(),
        "case": args.case,
        "runs_dir": str(runs_dir),
        "results_csv": str(results_csv),
        "sampling_config": str(config_path),
        "design_bundle": design_bundle,
        "check_level": args.check_level,
        "require_complete_postprocessing": args.require_complete_postprocessing,
        "expected_settings": expected_settings,
        "required_tallies": args.required_tallies or list(DEFAULT_TALLIES),
        "csv_row_count": len(frame),
        "axial_row_count": axial_row_count,
        "selected_row_count": len(selected),
        "sample_directory_count": len(sample_dirs),
        "valid_sample_count": int(inventory["valid"].sum()) if not inventory.empty else 0,
        "invalid_sample_count": len(invalid),
        "extra_sample_directories": extra_dirs,
        "global_failures": global_failures,
        "warnings": warnings,
        "invalid_examples": invalid[
            ["iteration", "sample_name", "errors"]
        ].head(25).to_dict("records") if not invalid.empty else [],
    }
    summary["passed"] = not global_failures and summary["invalid_sample_count"] == 0
    summary = _safe_json(summary)
    json_path = output_dir / "statepoint_validation_report.json"
    md_path = output_dir / "statepoint_validation_report.md"
    json_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    write_markdown(summary, md_path)
    print(json.dumps({key: value for key, value in summary.items() if key not in {"invalid_examples", "extra_sample_directories"}}, indent=2))
    print(f"Inventory : {inventory_path}")
    print(f"Report    : {md_path}")
    if not summary["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
