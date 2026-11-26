#!/usr/bin/env python3
# Last updated: 2026-09-11 21:32:02 WIB
"""Kemas, verifikasi, dan rakit hasil campaign flexBP dari beberapa server."""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import shutil
import socket
import subprocess
import tarfile
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo


SCHEMA_VERSION = 1
CASES = ("none", "gadolinia", "erbia")

REQUIRED_FILES = (
    "campaign_manifest.json",
    "01_openmc/results/sampling_config.json",
    "03_surrogate/cv/cv_report.json",
    "03_surrogate/models/training_manifest.json",
    "05_uq/mean_only/uq_manifest.json",
)

COMPARISON_PREFIXES = (
    "01_openmc/results/",
    "03_surrogate/models/",
    "03_surrogate/cv/",
    "04_validation/tables/",
    "05_uq/mean_only/",
    "06_sa/results/",
    "07_reliability/",
)

PUBLICATION_PREFIXES = COMPARISON_PREFIXES + (
    "00_design/",
    "02_lhs_analysis/",
    "03_surrogate/plots/",
    "04_validation/",
    "08_report/",
)

ROOT_OPTIONAL_FILES = (
    "artifact_manifest.csv",
    "results_index.md",
)

EXCLUDED_PARTS = {
    ".git",
    "__pycache__",
    ".ipynb_checkpoints",
    ".pytest_cache",
    ".ruff_cache",
    "statepoints",
}
EXCLUDED_NAMES = {".DS_Store"}
EXCLUDED_SUFFIXES = {".h5", ".hdf5"}


def jakarta_now() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sha256_and_size_stream(stream) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
        size += len(block)
    return digest.hexdigest(), size


def json_bytes(payload: dict) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON tidak dapat dibaca: {path}: {exc}") from exc


def git_provenance(root: Path) -> dict:
    def run(*args: str) -> str | None:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), *args],
                check=True,
                capture_output=True,
                text=True,
            )
            return result.stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return None

    commit = run("rev-parse", "HEAD")
    branch = run("rev-parse", "--abbrev-ref", "HEAD")
    status = run("status", "--porcelain")
    return {
        "repository_root": run("rev-parse", "--show-toplevel"),
        "commit": commit,
        "branch": branch,
        "dirty": bool(status) if status is not None else None,
    }


def environment_provenance() -> dict:
    packages = {}
    for name in ("numpy", "pandas", "scikit-learn", "joblib", "openmc", "SALib"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "captured_at": jakarta_now(),
        "host": {
            "hostname": socket.gethostname(),
            "fqdn": socket.getfqdn(),
            "platform_node": platform.node(),
            "user": getpass.getuser(),
            "machine": platform.machine(),
            "operating_system": platform.platform(),
        },
        "runtime": {
            "python": platform.python_version(),
            "python_implementation": platform.python_implementation(),
            "packages": packages,
        },
    }


def validate_campaign(case: str, campaign_root: Path) -> dict:
    if case not in CASES:
        raise ValueError(f"Case harus salah satu {CASES}: {case!r}")
    campaign_root = campaign_root.resolve()
    if not campaign_root.is_dir():
        raise FileNotFoundError(campaign_root)
    missing = [relative for relative in REQUIRED_FILES if not (campaign_root / relative).is_file()]
    if missing:
        raise FileNotFoundError(
            "File wajib campaign tidak lengkap:\n- " + "\n- ".join(missing)
        )

    sampling_path = campaign_root / "01_openmc/results/sampling_config.json"
    sampling = load_json(sampling_path)
    actual_case = str(sampling.get("poison_type", "")).strip().lower()
    if actual_case != case:
        raise ValueError(
            f"Identitas poison tidak cocok: --case={case!r}, "
            f"sampling_config.poison_type={actual_case!r}"
        )

    uq_manifest = load_json(campaign_root / "05_uq/mean_only/uq_manifest.json")
    if uq_manifest.get("mode") != "mean_only":
        raise ValueError(
            "Bundle perbandingan memerlukan UQ mode='mean_only'; "
            f"diperoleh {uq_manifest.get('mode')!r}."
        )

    models = sorted((campaign_root / "03_surrogate/models").glob("gp_*.joblib"))
    uq_csv = sorted((campaign_root / "05_uq/mean_only").glob("uq_propagation_*.csv"))
    if not models:
        raise FileNotFoundError("Tidak ditemukan model GP gp_*.joblib")
    if not uq_csv:
        raise FileNotFoundError("Tidak ditemukan uq_propagation_*.csv pada mean_only")

    results_dir = campaign_root / "01_openmc/results"
    results_csv = next(
        (
            path for path in (
                results_dir / "lhs_sensitivity_results_postprocessed.csv",
                results_dir / "lhs_sensitivity_results.csv",
            )
            if path.is_file()
        ),
        None,
    )
    if results_csv is None:
        raise FileNotFoundError("CSV hasil OpenMC tidak ditemukan")

    return {
        "sampling_config": sampling,
        "uq_manifest": uq_manifest,
        "results_csv": str(results_csv.relative_to(campaign_root)),
        "gp_models": [path.name for path in models],
        "uq_csv": [path.name for path in uq_csv],
    }


def is_allowed_campaign_file(relative: Path, profile: str) -> bool:
    posix = relative.as_posix()
    if relative.name in EXCLUDED_NAMES or relative.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    if any(part in EXCLUDED_PARTS for part in relative.parts):
        return False
    if posix in REQUIRED_FILES or posix in ROOT_OPTIONAL_FILES:
        return True
    prefixes = PUBLICATION_PREFIXES if profile == "publication" else COMPARISON_PREFIXES
    return any(posix.startswith(prefix) for prefix in prefixes)


def enumerate_tree(
    source: Path,
    archive_prefix: PurePosixPath,
    *,
    predicate=None,
    max_file_size_bytes: int,
) -> tuple[list[tuple[Path, str]], list[dict]]:
    selected = []
    skipped = []
    if not source.exists():
        return selected, skipped
    for path in sorted(item for item in source.rglob("*") if item.is_file()):
        relative = path.relative_to(source)
        if predicate is not None and not predicate(relative):
            continue
        size = path.stat().st_size
        if size > max_file_size_bytes:
            skipped.append(
                {
                    "path": str(archive_prefix / PurePosixPath(relative.as_posix())),
                    "size_bytes": size,
                    "reason": "exceeds_max_file_size",
                }
            )
            continue
        selected.append(
            (path, str(archive_prefix / PurePosixPath(relative.as_posix())))
        )
    return selected, skipped


def expected_publication_dirs(project_root: Path, case: str) -> list[tuple[str, Path]]:
    candidates = []
    if case == "none":
        candidates.append(
            (
                "paper_1_reference_none",
                project_root / "publication_results/paper_1_methodology/01_reference_none",
            )
        )
    candidates.append(
        (
            "paper_2_individual",
            project_root / f"publication_results/paper_2_application/01_individual_cases/{case}",
        )
    )
    return candidates


def build_file_inventory(files: list[tuple[Path, str]]) -> list[dict]:
    seen = set()
    inventory = []
    for source, archive_path in files:
        if archive_path in seen:
            raise ValueError(f"Path archive duplikat: {archive_path}")
        seen.add(archive_path)
        inventory.append(
            {
                "path": archive_path,
                "size_bytes": source.stat().st_size,
                "sha256": sha256_path(source),
            }
        )
    return inventory


def add_bytes_tar(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    info.mtime = int(datetime.now().timestamp())
    info.mode = 0o644
    archive.addfile(info, io.BytesIO(data))


def write_archive(
    archive_path: Path,
    files: list[tuple[Path, str]],
    manifest_path: str,
    manifest_bytes: bytes,
    checksum_path: str,
    checksum_bytes: bytes,
) -> None:
    temporary = archive_path.with_name(archive_path.name + ".partial")
    if temporary.exists():
        temporary.unlink()
    try:
        if archive_path.name.endswith(".tar.gz"):
            with tarfile.open(temporary, "w:gz") as archive:
                for source, name in files:
                    archive.add(source, arcname=name, recursive=False)
                add_bytes_tar(archive, manifest_path, manifest_bytes)
                add_bytes_tar(archive, checksum_path, checksum_bytes)
        elif archive_path.suffix.lower() == ".zip":
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for source, name in files:
                    archive.write(source, arcname=name)
                archive.writestr(manifest_path, manifest_bytes)
                archive.writestr(checksum_path, checksum_bytes)
        else:
            raise ValueError("Format archive harus .tar.gz atau .zip")
        temporary.replace(archive_path)
    finally:
        if temporary.exists():
            temporary.unlink()


def pack_bundle(
    *,
    case: str,
    campaign_root: str | Path,
    output_dir: str | Path,
    profile: str = "publication",
    archive_format: str = "tar.gz",
    publication_dirs: list[str | Path] | None = None,
    openmc_data_dir: str | Path | None = None,
    max_file_size_mb: float = 2048.0,
    overwrite: bool = False,
) -> Path:
    if profile not in {"comparison", "publication"}:
        raise ValueError("profile harus comparison atau publication")
    if archive_format not in {"tar.gz", "zip"}:
        raise ValueError("archive_format harus tar.gz atau zip")
    if max_file_size_mb <= 0:
        raise ValueError("max_file_size_mb harus lebih besar dari nol")
    campaign_root = Path(campaign_root).expanduser().resolve()
    validation = validate_campaign(case, campaign_root)
    project_root = Path(__file__).resolve().parents[1]
    output_dir = Path(output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = ".tar.gz" if archive_format == "tar.gz" else ".zip"
    archive_path = output_dir / f"flexbp_{case}{suffix}"
    if archive_path.exists() and not overwrite:
        raise FileExistsError(
            f"Archive sudah ada: {archive_path}. Gunakan --overwrite hanya setelah memeriksanya."
        )

    max_bytes = int(max_file_size_mb * 1024 * 1024)
    case_prefix = PurePosixPath("cases") / case
    campaign_files, skipped = enumerate_tree(
        campaign_root,
        case_prefix / "campaign",
        predicate=lambda relative: is_allowed_campaign_file(relative, profile),
        max_file_size_bytes=max_bytes,
    )
    files = list(campaign_files)

    publication_sources = []
    if profile == "publication":
        if publication_dirs:
            publication_sources = [
                (Path(path).expanduser().resolve().name, Path(path).expanduser().resolve())
                for path in publication_dirs
            ]
        else:
            publication_sources = expected_publication_dirs(project_root, case)
        missing_publication = [
            path for _, path in publication_sources if not path.is_dir()
        ]
        if missing_publication:
            raise FileNotFoundError(
                "Folder bundle publikasi tidak ditemukan. Jalankan README "
                "Bagian 13.1 atau gunakan --profile comparison:\n- "
                + "\n- ".join(str(path) for path in missing_publication)
            )
        for label, source in publication_sources:
            selected, omitted = enumerate_tree(
                source,
                case_prefix / "publication" / label,
                max_file_size_bytes=max_bytes,
            )
            files.extend(selected)
            skipped.extend(omitted)

    openmc_source = Path(openmc_data_dir).expanduser().resolve() if openmc_data_dir else None
    if openmc_source is None:
        candidate = campaign_root / "01_openmc/publication_data"
        openmc_source = candidate if candidate.is_dir() else None
    if openmc_source is not None and openmc_source.is_dir():
        selected, omitted = enumerate_tree(
            openmc_source,
            case_prefix / "openmc_publication_data",
            max_file_size_bytes=max_bytes,
        )
        files.extend(selected)
        skipped.extend(omitted)

    inventory = build_file_inventory(files)
    environment = environment_provenance()
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "bundle_type": "flexbp_campaign_exchange",
        "case": case,
        "archive_name": archive_path.name,
        "created_at": jakarta_now(),
        "profile": profile,
        "source": {
            "campaign_root": str(campaign_root),
            "project_root": str(project_root),
            "host": environment["host"],
            "git": git_provenance(project_root),
        },
        "environment": environment["runtime"],
        "validation": validation,
        "publication_sources": [
            {"label": label, "path": str(path)} for label, path in publication_sources
        ],
        "openmc_publication_data_source": str(openmc_source) if openmc_source else None,
        "file_count": len(inventory),
        "total_uncompressed_bytes": sum(row["size_bytes"] for row in inventory),
        "files": inventory,
        "skipped": skipped,
        "exclusions": {
            "statepoints_and_hdf5": True,
            "python_caches": True,
            "uq_with_gp_uncertainty": True,
        },
    }
    manifest_name = str(case_prefix / "bundle_manifest.json")
    checksum_name = str(case_prefix / "checksums.sha256")
    checksums = "".join(f"{row['sha256']}  {row['path']}\n" for row in inventory).encode("utf-8")
    write_archive(
        archive_path,
        files,
        manifest_name,
        json_bytes(manifest),
        checksum_name,
        checksums,
    )
    verify_bundle(archive_path)
    return archive_path


class ArchiveReader:
    def __init__(self, path: Path):
        self.path = path
        self.archive = None
        self.kind = None

    def __enter__(self):
        if self.path.name.endswith(".tar.gz"):
            self.kind = "tar"
            self.archive = tarfile.open(self.path, "r:gz")
        elif self.path.suffix.lower() == ".zip":
            self.kind = "zip"
            self.archive = zipfile.ZipFile(self.path, "r")
        else:
            raise ValueError(f"Format archive tidak didukung: {self.path}")
        return self

    def __exit__(self, *_):
        self.archive.close()

    def names(self) -> list[str]:
        if self.kind == "tar":
            return [member.name for member in self.archive.getmembers() if member.isfile()]
        return [info.filename for info in self.archive.infolist() if not info.is_dir()]

    def open(self, name: str):
        if self.kind == "tar":
            member = self.archive.getmember(name)
            stream = self.archive.extractfile(member)
            if stream is None:
                raise ValueError(f"Bukan regular file: {name}")
            return stream
        return self.archive.open(name, "r")

    def members_for_extract(self):
        if self.kind == "tar":
            return self.archive.getmembers()
        return self.archive.infolist()


def safe_member_path(name: str) -> PurePosixPath:
    pure = PurePosixPath(name)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts:
        raise ValueError(f"Path archive tidak aman: {name!r}")
    return pure


def locate_manifest_name(names: list[str]) -> str:
    matches = [name for name in names if name.endswith("/bundle_manifest.json")]
    if len(matches) != 1:
        raise ValueError(f"Archive harus memiliki tepat satu bundle_manifest.json: {matches}")
    return matches[0]


def verify_bundle(archive_path: str | Path) -> dict:
    archive_path = Path(archive_path).expanduser().resolve()
    if not archive_path.is_file():
        raise FileNotFoundError(archive_path)
    with ArchiveReader(archive_path) as reader:
        names = reader.names()
        if len(names) != len(set(names)):
            raise ValueError("Archive memiliki path file duplikat")
        for name in names:
            safe_member_path(name)
        manifest_name = locate_manifest_name(names)
        with reader.open(manifest_name) as stream:
            manifest = json.loads(stream.read().decode("utf-8"))
        if manifest.get("schema_version") != SCHEMA_VERSION:
            raise ValueError("Schema bundle tidak didukung")
        case = manifest.get("case")
        if case not in CASES:
            raise ValueError(f"Case manifest tidak valid: {case!r}")
        expected_prefix = f"cases/{case}/"
        if any(not name.startswith(expected_prefix) for name in names):
            raise ValueError("Archive berisi file di luar case prefix")
        rows = manifest.get("files", [])
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError("Inventaris files pada manifest tidak valid")
        try:
            indexed = {row["path"]: row for row in rows}
        except KeyError as exc:
            raise ValueError("Inventaris manifest memiliki baris tanpa path") from exc
        if len(indexed) != len(rows):
            raise ValueError("Inventaris manifest memiliki path duplikat")
        if manifest.get("file_count") != len(rows):
            raise ValueError("file_count manifest tidak konsisten")
        try:
            declared_total = sum(row["size_bytes"] for row in rows)
        except (KeyError, TypeError) as exc:
            raise ValueError("size_bytes inventaris manifest tidak valid") from exc
        if manifest.get("total_uncompressed_bytes") != declared_total:
            raise ValueError("total_uncompressed_bytes manifest tidak konsisten")

        required_archive_paths = {
            f"cases/{case}/campaign/{relative}" for relative in REQUIRED_FILES
        }
        missing_required = sorted(required_archive_paths.difference(indexed))
        if missing_required:
            raise ValueError(
                "File wajib campaign tidak tercatat dalam manifest: "
                + ", ".join(missing_required)
            )

        for path, row in indexed.items():
            if not path.startswith(expected_prefix):
                raise ValueError(f"Path manifest di luar case prefix: {path}")
            if path not in names:
                raise ValueError(f"File manifest hilang dari archive: {path}")
            with reader.open(path) as stream:
                digest, actual_size = sha256_and_size_stream(stream)
            if digest != row.get("sha256"):
                raise ValueError(f"Checksum gagal: {path}")
            if actual_size != row.get("size_bytes"):
                raise ValueError(f"Ukuran file tidak cocok: {path}")

        checksum_name = f"cases/{case}/checksums.sha256"
        if checksum_name not in names:
            raise ValueError("checksums.sha256 tidak ditemukan")
        with reader.open(checksum_name) as stream:
            checksum_lines = stream.read().decode("utf-8").splitlines()
        checksum_index = {}
        for line in checksum_lines:
            if not line.strip():
                continue
            try:
                digest, path = line.split("  ", 1)
            except ValueError as exc:
                raise ValueError(
                    f"Format checksums.sha256 tidak valid: {line!r}"
                ) from exc
            if path in checksum_index:
                raise ValueError(f"Path checksum duplikat: {path}")
            checksum_index[path] = digest
        expected_checksums = {
            path: row.get("sha256") for path, row in indexed.items()
        }
        if checksum_index != expected_checksums:
            raise ValueError(
                "checksums.sha256 tidak konsisten dengan bundle_manifest.json"
            )

        extra_payload = [
            name for name in names
            if name not in indexed
            and not name.endswith("/bundle_manifest.json")
            and not name.endswith("/checksums.sha256")
        ]
        if extra_payload:
            raise ValueError(f"File tidak tercatat dalam manifest: {extra_payload[:5]}")
    return manifest


def extract_verified_bundle(archive_path: Path, destination: Path) -> dict:
    manifest = verify_bundle(archive_path)
    with ArchiveReader(archive_path) as reader:
        for member in reader.members_for_extract():
            name = member.name if reader.kind == "tar" else member.filename
            pure = safe_member_path(name)
            if reader.kind == "tar":
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError(f"Tipe member tar tidak aman: {name}")
                is_dir = member.isdir()
            else:
                mode = (member.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ValueError(f"Symbolic link ZIP ditolak: {name}")
                is_dir = member.is_dir()
            target = destination.joinpath(*pure.parts)
            if is_dir:
                target.mkdir(parents=True, exist_ok=True)
                continue
            if target.exists():
                raise FileExistsError(f"Collision saat assemble: {target}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with reader.open(name) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    return manifest


def assemble_bundles(
    archives: list[str | Path],
    destination: str | Path,
    *,
    allow_provenance_mismatch: bool = False,
) -> Path:
    if len(archives) != 3:
        raise ValueError("assemble memerlukan tepat tiga archive")
    archive_paths = [Path(path).expanduser().resolve() for path in archives]
    manifests = [verify_bundle(path) for path in archive_paths]
    cases = [manifest["case"] for manifest in manifests]
    if set(cases) != set(CASES) or len(cases) != len(set(cases)):
        raise ValueError(f"Archive harus tepat none/gadolinia/erbia; diperoleh {cases}")

    commits = {
        manifest.get("source", {}).get("git", {}).get("commit")
        for manifest in manifests
        if manifest.get("source", {}).get("git", {}).get("commit")
    }
    if len(commits) > 1 and not allow_provenance_mismatch:
        raise ValueError(
            "Git commit antar-server berbeda. Periksa provenance atau gunakan "
            "--allow-provenance-mismatch dengan justifikasi."
        )

    destination = Path(destination).expanduser().resolve()
    if destination.exists():
        raise FileExistsError(
            f"Destination sudah ada: {destination}. Pilih folder baru agar hasil lama tidak tertimpa."
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{destination.name}.partial-", dir=destination.parent)
    )
    try:
        for path in archive_paths:
            extract_verified_bundle(path, temporary)

        versions = {
            case: next(
                manifest["environment"].get("packages", {})
                for manifest in manifests if manifest["case"] == case
            )
            for case in CASES
        }
        warnings = []
        for package in ("scikit-learn", "joblib", "numpy"):
            observed = {case: versions[case].get(package) for case in CASES}
            if len(set(observed.values())) > 1:
                warnings.append({"type": "package_version_mismatch", "package": package, "values": observed})

        combined = {
            "schema_version": SCHEMA_VERSION,
            "bundle_type": "flexbp_combined_exchange",
            "assembled_at": jakarta_now(),
            "assembled_on_host": environment_provenance()["host"],
            "cases": {
                manifest["case"]: {
                    "archive": str(path),
                    "source_host": manifest["source"]["host"],
                    "source_git": manifest["source"]["git"],
                    "profile": manifest["profile"],
                    "file_count": manifest["file_count"],
                }
                for path, manifest in zip(archive_paths, manifests)
            },
            "warnings": warnings,
            "provenance_mismatch_override": allow_provenance_mismatch,
            "ready": True,
        }
        (temporary / "combined_manifest.json").write_bytes(json_bytes(combined))
        ready = "# Combined flexBP campaign exchange\n\n"
        ready += "Campaign roots:\n\n"
        for case in CASES:
            ready += f"- `{case}`: `cases/{case}/campaign`\n"
        ready += "\nRun the Paper 1 two-case and Paper 2 three-case commands from the project README.\n"
        (temporary / "READY.md").write_text(ready, encoding="utf-8")
        temporary.replace(destination)
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return destination


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    pack = subparsers.add_parser("pack", help="Buat satu archive untuk satu case")
    pack.add_argument("--case", choices=CASES, required=True)
    pack.add_argument("--campaign-root", required=True, type=Path)
    pack.add_argument("--output-dir", default=Path("exchange_archives"), type=Path)
    pack.add_argument("--profile", choices=("comparison", "publication"), default="publication")
    pack.add_argument("--format", choices=("tar.gz", "zip"), default="tar.gz")
    pack.add_argument("--publication-dir", action="append", type=Path)
    pack.add_argument("--openmc-data-dir", type=Path)
    pack.add_argument("--max-file-size-mb", type=float, default=2048.0)
    pack.add_argument("--overwrite", action="store_true")

    verify = subparsers.add_parser("verify", help="Verifikasi manifest dan checksum archive")
    verify.add_argument("archive", type=Path)

    assemble = subparsers.add_parser("assemble", help="Rakit tiga archive menjadi satu staging tree")
    assemble.add_argument("--archive", action="append", required=True, type=Path)
    assemble.add_argument("--destination", required=True, type=Path)
    assemble.add_argument("--allow-provenance-mismatch", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()
    if args.command == "pack":
        path = pack_bundle(
            case=args.case,
            campaign_root=args.campaign_root,
            output_dir=args.output_dir,
            profile=args.profile,
            archive_format=args.format,
            publication_dirs=args.publication_dir,
            openmc_data_dir=args.openmc_data_dir,
            max_file_size_mb=args.max_file_size_mb,
            overwrite=args.overwrite,
        )
        manifest = verify_bundle(path)
        print(f"Archive : {path}")
        print(f"Host    : {manifest['source']['host']['hostname']}")
        print(f"Files   : {manifest['file_count']}")
    elif args.command == "verify":
        manifest = verify_bundle(args.archive)
        print(f"PASS    : {args.archive.resolve()}")
        print(f"Case    : {manifest['case']}")
        print(f"Host    : {manifest['source']['host']['hostname']}")
        print(f"Files   : {manifest['file_count']}")
    else:
        destination = assemble_bundles(
            args.archive,
            args.destination,
            allow_provenance_mismatch=args.allow_provenance_mismatch,
        )
        print(f"Combined exchange ready: {destination}")


if __name__ == "__main__":
    main()
