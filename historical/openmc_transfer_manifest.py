#!/usr/bin/env python3
# Last updated: 2026-08-31 09:15:00 WIB

"""Bangun dan verifikasi manifest SHA-256 hasil OpenMC yang ditransfer.

Manifest dibuat pada server sumber sebelum ``rsync`` dan diverifikasi kembali
di server pusat. Semua path disimpan relatif terhadap ``--runs-dir`` sehingga
manifest tetap portabel dan tidak bergantung pada nama host atau mount point.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import platform
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo


SCHEMA_VERSION = 1
CASES = ("none", "gadolinia", "erbia")
IGNORED_NAMES = {".DS_Store"}
IGNORED_PARTS = {"__pycache__", ".ipynb_checkpoints", ".pytest_cache"}


def jakarta_now() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _allowed(path: Path, root: Path, output: Path | None) -> bool:
    if output is not None and path.resolve() == output.resolve():
        return False
    relative = path.relative_to(root)
    if path.name in IGNORED_NAMES:
        return False
    if any(part in IGNORED_PARTS for part in relative.parts):
        return False
    return path.is_file() and not path.is_symlink()


def enumerate_files(root: Path, output: Path | None = None) -> list[Path]:
    symlinks = sorted(path for path in root.rglob("*") if path.is_symlink())
    if symlinks:
        preview = "\n- ".join(str(path) for path in symlinks[:10])
        raise ValueError(
            "Symlink tidak diizinkan dalam payload OpenMC:\n- " + preview
        )
    return sorted(
        path for path in root.rglob("*") if _allowed(path, root, output)
    )


def _inventory_row(path: Path, root: Path) -> dict:
    stat = path.stat()
    return {
        "path": path.relative_to(root).as_posix(),
        "size_bytes": int(stat.st_size),
        "mtime_ns": int(stat.st_mtime_ns),
        "sha256": sha256_file(path),
    }


def build_manifest(
    runs_dir: Path,
    case: str,
    output: Path,
    jobs: int,
) -> dict:
    runs_dir = runs_dir.expanduser().resolve()
    output = output.expanduser().resolve()
    if not runs_dir.is_dir():
        raise FileNotFoundError(runs_dir)
    files = enumerate_files(runs_dir, output)
    worker = lambda path: _inventory_row(path, runs_dir)
    if jobs == 1:
        inventory = [worker(path) for path in files]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            inventory = list(executor.map(worker, files))

    sample_dirs = sorted(path for path in runs_dir.glob("sample_*") if path.is_dir())
    statepoints = [
        row for row in inventory
        if PurePosixPath(row["path"]).name.startswith("statepoint.")
        and PurePosixPath(row["path"]).suffix.lower() == ".h5"
    ]
    payload = {
        "schema_version": SCHEMA_VERSION,
        "manifest_type": "openmc_centralization_transfer",
        "created_at_wib": jakarta_now(),
        "case": case,
        "source": {
            "hostname": socket.gethostname(),
            "fqdn": socket.getfqdn(),
            "user": getpass.getuser(),
            "platform": platform.platform(),
            "python": sys.version.split()[0],
            "runs_dir": str(runs_dir),
        },
        "summary": {
            "sample_directory_count": len(sample_dirs),
            "statepoint_count": len(statepoints),
            "file_count": len(inventory),
            "total_size_bytes": sum(row["size_bytes"] for row in inventory),
        },
        "files": inventory,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, output)
    return payload


def _safe_relative(value: str) -> Path:
    pure = PurePosixPath(value)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts:
        raise ValueError(f"Path manifest tidak aman: {value!r}")
    return Path(*pure.parts)


def verify_manifest(
    runs_dir: Path,
    manifest_path: Path,
    jobs: int,
    strict_extra: bool,
) -> dict:
    runs_dir = runs_dir.expanduser().resolve()
    manifest_path = manifest_path.expanduser().resolve()
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("schema_version manifest tidak didukung")
    declared_rows = payload.get("files")
    if not isinstance(declared_rows, list):
        raise ValueError("Field files pada manifest tidak valid")
    declared = {}
    for row in declared_rows:
        relative = _safe_relative(row["path"])
        key = relative.as_posix()
        if key in declared:
            raise ValueError(f"Path duplikat dalam manifest: {key}")
        declared[key] = row

    def check(item: tuple[str, dict]) -> dict:
        relative, expected = item
        path = runs_dir / Path(*PurePosixPath(relative).parts)
        result = {
            "path": relative,
            "exists": path.is_file(),
            "size_ok": False,
            "sha256_ok": False,
            "actual_sha256": None,
        }
        if not path.is_file():
            return result
        result["size_ok"] = path.stat().st_size == int(expected["size_bytes"])
        actual = sha256_file(path)
        result["actual_sha256"] = actual
        result["sha256_ok"] = actual == expected["sha256"]
        return result

    items = sorted(declared.items())
    if jobs == 1:
        checks = [check(item) for item in items]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            checks = list(executor.map(check, items))

    actual_files = {
        path.relative_to(runs_dir).as_posix()
        for path in enumerate_files(runs_dir, None)
        if path.resolve() != manifest_path
    }
    extras = sorted(actual_files - set(declared))
    failures = [
        row for row in checks
        if not row["exists"] or not row["size_ok"] or not row["sha256_ok"]
    ]
    verified = not failures and (not strict_extra or not extras)
    return {
        "schema_version": SCHEMA_VERSION,
        "verified_at_wib": jakarta_now(),
        "case": payload.get("case"),
        "manifest": str(manifest_path),
        "runs_dir": str(runs_dir),
        "declared_file_count": len(declared),
        "verified_file_count": len(checks) - len(failures),
        "failure_count": len(failures),
        "extra_file_count": len(extras),
        "strict_extra": strict_extra,
        "verified": verified,
        "failures": failures,
        "extra_files": extras,
    }


def _write_report(report: dict, path: Path | None) -> None:
    if path is None:
        return
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser("build", help="Buat manifest pada server sumber")
    build.add_argument("--runs-dir", type=Path, required=True)
    build.add_argument("--case", choices=CASES, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--jobs", type=int, default=2)

    verify = subparsers.add_parser("verify", help="Verifikasi payload di server pusat")
    verify.add_argument("--runs-dir", type=Path, required=True)
    verify.add_argument("--manifest", type=Path, required=True)
    verify.add_argument("--jobs", type=int, default=2)
    verify.add_argument("--strict-extra", action="store_true")
    verify.add_argument("--report", type=Path)

    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs minimal 1")
    if args.command == "build":
        payload = build_manifest(args.runs_dir, args.case, args.output, args.jobs)
        print(f"[SUKSES] Manifest : {args.output.resolve()}")
        print(f"Case              : {payload['case']}")
        print(f"Files             : {payload['summary']['file_count']}")
        print(f"Statepoints       : {payload['summary']['statepoint_count']}")
        print(f"Bytes             : {payload['summary']['total_size_bytes']}")
        return

    report = verify_manifest(
        args.runs_dir, args.manifest, args.jobs, args.strict_extra
    )
    _write_report(report, args.report)
    print(json.dumps({key: value for key, value in report.items() if key not in {"failures", "extra_files"}}, indent=2))
    if not report["verified"]:
        for row in report["failures"][:20]:
            print(f"[GAGAL] {row['path']}")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
