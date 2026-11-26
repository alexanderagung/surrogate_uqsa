#!/usr/bin/env python3
# Last updated: 2026-08-31 15:02:00 WIB

"""Jalankan Langkah 6--8 untuk tiga campaign OpenMC terpusat.

Pipeline memakai tag dan struktur direktori kanonik sehingga user tidak perlu
mengulang ``--case`` atau ``--runs-dir``. Urutan default adalah verifikasi
checksum, audit basic, audit deep, lalu post-processing untuk none, gadolinia,
dan erbia. Setiap subprocess mempunyai log sendiri; status ditulis atomik agar
``--resume`` aman setelah terminal, jaringan, atau host terputus.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shlex
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


SCHEMA_VERSION = 1
CASES = {
    "none": "none_direct_n2000",
    "gadolinia": "gadolinia_10wt_direct_n2000",
    "erbia": "erbia_10wt_direct_n2000",
}
STAGES = ("verify", "basic", "deep", "postprocess")
STAGE_NUMBERS = {
    "verify": "06",
    "basic": "07a",
    "deep": "07b",
    "postprocess": "08",
}


def now_wib() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def expand_stages(values: list[str] | None) -> list[str]:
    if not values or "all" in values:
        return list(STAGES)
    selected = set(values)
    return [stage for stage in STAGES if stage in selected]


def discover_transfer_manifests(
    manifest_dir: Path,
    *,
    require_all: bool = True,
    required_cases: set[str] | None = None,
) -> dict[str, Path]:
    """Temukan manifest transfer berdasarkan isi field case.

    Duplikasi ditolak untuk case yang masih membutuhkan verifikasi. Case yang
    sudah mempunyai bukti PASS boleh mempunyai arsip manifest duplikat ketika
    ``--resume`` karena file tersebut tidak akan dibaca lagi. ``require_all=False``
    dipakai pipeline agar dry-run dapat melaporkan case yang transfernya belum
    selesai tanpa traceback; eksekusi aktual tetap memblokir stage verify yang
    manifestnya belum tersedia.
    """

    found: dict[str, list[Path]] = {case: [] for case in CASES}
    required = set(CASES) if required_cases is None else set(required_cases)
    unknown = required - set(CASES)
    if unknown:
        raise ValueError(f"required_cases tidak dikenali: {sorted(unknown)}")
    if not manifest_dir.is_dir() and require_all:
        raise FileNotFoundError(f"Folder manifest tidak ditemukan: {manifest_dir}")
    if not manifest_dir.is_dir():
        return {}
    for path in sorted(manifest_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        case = payload.get("case")
        if (
            payload.get("manifest_type") == "openmc_centralization_transfer"
            and case in found
        ):
            found[case].append(path.resolve())
    duplicates = [
        f"{case}={len(paths)} manifest"
        for case, paths in found.items()
        if case in required and len(paths) > 1
    ]
    if duplicates:
        raise ValueError(
            "Ditemukan transfer manifest duplikat: " + ", ".join(duplicates)
        )
    missing = [case for case, paths in found.items() if case in required and not paths]
    if require_all and missing:
        raise ValueError(
            "Setiap case harus mempunyai tepat satu transfer manifest; hilang: "
            + ", ".join(missing)
        )
    return {case: paths[0] for case, paths in found.items() if len(paths) == 1}


def read_json_gate(path: Path, key: str, expected: dict | None = None) -> bool:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if payload.get(key) is not True:
        return False
    return all(payload.get(name) == value for name, value in (expected or {}).items())


def count_csv_rows(path: Path) -> tuple[int, set[int], list[str]]:
    if not path.is_file() or path.stat().st_size <= 0:
        return 0, set(), []
    with path.open("r", encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        iterations: set[int] = set()
        statuses: list[str] = []
        count = 0
        for row in reader:
            count += 1
            try:
                iterations.add(int(float(row.get("iteration", "nan"))))
            except (TypeError, ValueError):
                pass
            status = row.get("postprocess_status", row.get("status", ""))
            statuses.append(str(status).strip().lower())
    return count, iterations, statuses


class CentralizedPipeline:
    def __init__(
        self,
        project: Path,
        *,
        expected_samples: int,
        verify_jobs: int,
        basic_jobs: int,
        deep_jobs: int,
        dry_run: bool,
    ):
        self.project = project.resolve()
        self.expected_samples = expected_samples
        self.verify_jobs = verify_jobs
        self.basic_jobs = basic_jobs
        self.deep_jobs = deep_jobs
        self.dry_run = dry_run
        self.python = sys.executable

    def paths(self, case: str) -> dict[str, Path]:
        tag = CASES[case]
        campaign = self.project / "campaign_results" / tag
        audit = campaign / "01_openmc" / "statepoint_audit"
        return {
            "campaign": campaign,
            "runs": campaign / "01_openmc" / "results",
            "plots": campaign / "01_openmc" / "plots",
            "audit": audit,
            "verify_report": audit / "transfer_verification.json",
            "basic_report": audit / "basic" / "statepoint_validation_report.json",
            "deep_report": audit / "deep" / "statepoint_validation_report.json",
            "postprocessed": campaign / "01_openmc" / "results" / "lhs_sensitivity_results_postprocessed.csv",
            "axial": campaign / "01_openmc" / "results" / "axial_power_shapes_postprocessed.csv",
            "logs": campaign / "09_logs" / "centralized_steps_6_8",
        }

    def command(self, stage: str, case: str, manifest: Path | None) -> list[str]:
        paths = self.paths(case)
        if stage == "verify":
            if manifest is None:
                raise ValueError(f"{case}: manifest dibutuhkan untuk verify")
            return [
                self.python,
                str(self.project / "openmc_transfer_manifest.py"),
                "verify",
                "--runs-dir",
                str(paths["runs"]),
                "--manifest",
                str(manifest),
                "--jobs",
                str(self.verify_jobs),
                "--report",
                str(paths["verify_report"]),
            ]
        if stage in {"basic", "deep"}:
            jobs = self.basic_jobs if stage == "basic" else self.deep_jobs
            return [
                self.python,
                str(self.project / "validate_centralized_openmc.py"),
                "--case",
                case,
                "--runs-dir",
                str(paths["runs"]),
                "--output-dir",
                str(paths[f"{stage}_report"].parent),
                "--expected-samples",
                str(self.expected_samples),
                "--check-level",
                stage,
                "--jobs",
                str(jobs),
            ]
        if stage == "postprocess":
            return [
                self.python,
                str(self.project / "postprocess_statepoints.py"),
                "--poison-type",
                case,
                "--runs-dir",
                str(paths["runs"]),
                "--plots-dir",
                str(paths["plots"]),
                "--plots",
                "none",
                "--spectrum-plots",
                "none",
                "--physics-plots",
                "none",
            ]
        raise ValueError(f"Stage tidak dikenali: {stage}")

    def output_passes(self, stage: str, case: str) -> bool:
        paths = self.paths(case)
        if stage == "verify":
            return read_json_gate(
                paths["verify_report"], "verified", {"case": case}
            )
        if stage in {"basic", "deep"}:
            return read_json_gate(
                paths[f"{stage}_report"],
                "passed",
                {"case": case, "check_level": stage},
            )
        if stage == "postprocess":
            rows, iterations, statuses = count_csv_rows(paths["postprocessed"])
            axial_rows, axial_iterations, _ = count_csv_rows(paths["axial"])
            expected_iterations = set(range(1, self.expected_samples + 1))
            return (
                rows == self.expected_samples
                and iterations == expected_iterations
                and bool(statuses)
                and all(value == "success" for value in statuses)
                and axial_rows == self.expected_samples * 41
                and axial_iterations == expected_iterations
            )
        return False

    def run_stage(
        self, stage: str, case: str, manifest: Path | None
    ) -> tuple[list[str], Path]:
        paths = self.paths(case)
        paths["logs"].mkdir(parents=True, exist_ok=True)
        log_path = paths["logs"] / f"{STAGE_NUMBERS[stage]}_{stage}.log"
        command = self.command(stage, case, manifest)
        print(f"[{now_wib()}] {stage.upper():11s} {case:10s}", flush=True)
        print("+", shlex.join(command), flush=True)
        if self.dry_run:
            return command, log_path
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n=== {now_wib()} | {case} | {stage} ===\n")
            log.write("+ " + shlex.join(command) + "\n")
            log.flush()
            result = subprocess.run(
                command,
                cwd=self.project,
                stdout=log,
                stderr=subprocess.STDOUT,
                text=True,
            )
            log.write(f"=== exit_code={result.returncode} | {now_wib()} ===\n")
        if result.returncode != 0:
            raise subprocess.CalledProcessError(result.returncode, command)
        if not self.output_passes(stage, case):
            raise ValueError(
                f"{case}/{stage}: subprocess selesai tetapi output gate tidak lulus"
            )
        return command, log_path


def print_status(project: Path, expected_samples: int) -> None:
    pipeline = CentralizedPipeline(
        project,
        expected_samples=expected_samples,
        verify_jobs=2,
        basic_jobs=8,
        deep_jobs=4,
        dry_run=True,
    )
    print("case        verify  basic   deep    postprocess")
    for case in CASES:
        states = ["PASS" if pipeline.output_passes(stage, case) else "-" for stage in STAGES]
        print(f"{case:11s} " + "  ".join(f"{value:7s}" for value in states))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--stage",
        action="append",
        choices=(*STAGES, "all"),
        help="Default all; dapat diulang untuk memilih subset stage.",
    )
    parser.add_argument(
        "--project-root", type=Path, default=Path(__file__).resolve().parent
    )
    parser.add_argument("--manifest-dir", type=Path)
    parser.add_argument("--expected-samples", type=int, default=2000)
    parser.add_argument("--verify-jobs", type=int, default=2)
    parser.add_argument("--basic-jobs", type=int, default=8)
    parser.add_argument("--deep-jobs", type=int, default=4)
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Lewati stage yang bukti outputnya telah lulus; stage gagal/tidak lengkap diulang.",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    project = args.project_root.expanduser().resolve()
    if args.expected_samples < 1 or min(
        args.verify_jobs, args.basic_jobs, args.deep_jobs
    ) < 1:
        parser.error("expected-samples dan seluruh jobs harus positif")
    if args.status:
        print_status(project, args.expected_samples)
        return

    stages = expand_stages(args.stage)
    manifest_dir = (
        args.manifest_dir.expanduser().resolve()
        if args.manifest_dir
        else project / "transfer_manifests"
    )
    pipeline = CentralizedPipeline(
        project,
        expected_samples=args.expected_samples,
        verify_jobs=args.verify_jobs,
        basic_jobs=args.basic_jobs,
        deep_jobs=args.deep_jobs,
        dry_run=args.dry_run,
    )
    required_manifest_cases = (
        {
            case
            for case in CASES
            if not (args.resume and pipeline.output_passes("verify", case))
        }
        if "verify" in stages
        else set()
    )
    manifests = (
        discover_transfer_manifests(
            manifest_dir,
            require_all=False,
            required_cases=required_manifest_cases,
        )
        if "verify" in stages
        else {}
    )

    run_id = datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y%m%dT%H%M%S%z")
    run_manifest = project / "centralization_runs" / f"steps_6_8_{run_id}.json"
    stable_status = project / "centralization_runs" / "steps_6_8_status.json"
    summary = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "started_at_wib": now_wib(),
        "finished_at_wib": None,
        "hostname": socket.gethostname(),
        "project": str(project),
        "stages": stages,
        "case_order": list(CASES),
        "expected_samples": args.expected_samples,
        "jobs": {
            "verify": args.verify_jobs,
            "basic": args.basic_jobs,
            "deep": args.deep_jobs,
        },
        "resume": args.resume,
        "dry_run": args.dry_run,
        "status": "running",
        "campaigns": {case: {} for case in CASES},
    }
    atomic_json(run_manifest, summary)
    atomic_json(stable_status, summary)
    try:
        for stage in stages:
            for case in CASES:
                state = summary["campaigns"][case].setdefault(stage, {})
                if args.resume and pipeline.output_passes(stage, case):
                    state.update(
                        {"status": "skipped_pass", "checked_at_wib": now_wib()}
                    )
                    print(f"[SKIP PASS] {stage:11s} {case}", flush=True)
                else:
                    if stage == "verify" and case not in manifests:
                        message = (
                            f"transfer manifest {case} belum tersedia di {manifest_dir}"
                        )
                        state.update(
                            {
                                "status": "blocked_missing_manifest",
                                "checked_at_wib": now_wib(),
                                "error": message,
                            }
                        )
                        print(f"[BLOCKED]   {stage:11s} {case}: {message}", flush=True)
                        atomic_json(run_manifest, summary)
                        atomic_json(stable_status, summary)
                        if args.dry_run:
                            continue
                        raise FileNotFoundError(message)
                    state.update({"status": "running", "started_at_wib": now_wib()})
                    atomic_json(run_manifest, summary)
                    atomic_json(stable_status, summary)
                    command, log_path = pipeline.run_stage(
                        stage, case, manifests.get(case)
                    )
                    state.update(
                        {
                            "status": "dry_run" if args.dry_run else "complete",
                            "finished_at_wib": now_wib(),
                            "command": command,
                            "log": str(log_path),
                        }
                    )
                atomic_json(run_manifest, summary)
                atomic_json(stable_status, summary)
        has_blocked = any(
            stage_state.get("status") == "blocked_missing_manifest"
            for case_state in summary["campaigns"].values()
            for stage_state in case_state.values()
        )
        summary["status"] = (
            "dry_run_incomplete"
            if args.dry_run and has_blocked
            else "dry_run"
            if args.dry_run
            else "complete"
        )
    except Exception as exc:
        state.update(
            {
                "status": "failed",
                "finished_at_wib": now_wib(),
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        summary["status"] = "failed"
        summary["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        summary["finished_at_wib"] = now_wib()
        atomic_json(run_manifest, summary)
        atomic_json(stable_status, summary)
        print(f"Run manifest : {run_manifest}", flush=True)
        print(f"Status       : {stable_status}", flush=True)


if __name__ == "__main__":
    main()
