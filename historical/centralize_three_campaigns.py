#!/usr/bin/env python3
# Last updated: 2026-08-31 13:30:00 WIB

"""Orkestrasi ingest none, gadolinia, dan erbia dari tiga server sumber.

Satu file JSON menyimpan host dan path sumber. Satu invocation memproses semua
campaign secara berurutan dan fail-fast. Autentikasi default menggunakan SSH
key dan ``BatchMode=yes``. Opsi ``--interactive-password`` mengizinkan prompt
password langsung oleh SSH dalam terminal foreground; password tidak pernah
diterima, disimpan, atau dicatat oleh Python.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path, PurePosixPath
from zoneinfo import ZoneInfo

from openmc_transfer_manifest import verify_manifest


SCHEMA_VERSION = 1
CAMPAIGNS = {
    "none": ("none_direct_n2000", "none_direct_sliced_n2000"),
    "gadolinia": (
        "gadolinia_10wt_direct_n2000",
        "gadolinia_10wt_direct_sliced_n2000",
    ),
    "erbia": ("erbia_10wt_direct_n2000", "erbia_10wt_direct_sliced_n2000"),
}
COMPONENTS = ("metadata", "results", "design", "logs", "all")


def now_wib() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def contains_password_key(value) -> bool:
    if isinstance(value, dict):
        return any(
            "password" in str(key).lower() or contains_password_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(contains_password_key(item) for item in value)
    return False


def load_and_validate_config(
    path: Path, components: set[str], *, interactive_password: bool = False
) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("schema_version konfigurasi tidak didukung")
    if contains_password_key(payload):
        raise ValueError("Konfigurasi tidak boleh menyimpan password")
    options = payload.get("ssh_options")
    if not isinstance(options, list) or not all(isinstance(item, str) for item in options):
        raise ValueError("ssh_options harus berupa list string")
    if not interactive_password and "BatchMode=yes" not in " ".join(options):
        raise ValueError("ssh_options wajib mengandung BatchMode=yes")
    configured = payload.get("campaigns")
    if not isinstance(configured, dict) or set(configured) != set(CAMPAIGNS):
        raise ValueError("campaigns harus tepat berisi none, gadolinia, dan erbia")
    for case, (expected_tag, expected_design) in CAMPAIGNS.items():
        row = configured[case]
        if row.get("tag") != expected_tag:
            raise ValueError(f"{case}: tag harus {expected_tag!r}")
        if row.get("design") != expected_design:
            raise ValueError(f"{case}: design harus {expected_design!r}")
        host = row.get("host")
        if not isinstance(host, str) or not host or any(char.isspace() for char in host):
            raise ValueError(f"{case}: host tidak valid")
        for key in ("source_project", "source_runs", "source_design_dir"):
            value = row.get(key)
            if not isinstance(value, str) or not PurePosixPath(value).is_absolute():
                raise ValueError(f"{case}: {key} harus path remote absolut")
        log_dir = row.get("source_campaign_logs")
        if log_dir is not None and not PurePosixPath(log_dir).is_absolute():
            raise ValueError(f"{case}: source_campaign_logs harus absolut/null")
        loose = row.get("source_loose_logs", [])
        if not isinstance(loose, list) or not all(
            isinstance(value, str) and PurePosixPath(value).is_absolute()
            for value in loose
        ):
            raise ValueError(f"{case}: source_loose_logs harus list path absolut")
        if "results" in components:
            manifest = row.get("source_transfer_manifest")
            if not isinstance(manifest, str) or not PurePosixPath(manifest).is_absolute():
                raise ValueError(
                    f"{case}: source_transfer_manifest wajib absolut untuk results"
                )
    return payload


def interactive_password_ssh_options(options: list[str]) -> list[str]:
    """Buang opsi key/noninteraktif dan susun transport password yang aman.

    SSH tetap menjadi satu-satunya proses yang membaca password dari terminal.
    ControlMaster mengurangi prompt berulang pada koneksi ke host yang sama.
    """

    filtered = []
    index = 0
    option_names = {
        "batchmode",
        "identityfile",
        "numberofpasswordprompts",
        "preferredauthentications",
        "pubkeyauthentication",
        "controlmaster",
        "controlpersist",
        "controlpath",
    }
    while index < len(options):
        item = options[index]
        if item == "-i":
            index += 2
            continue
        if item.startswith("-i") and item != "-i":
            index += 1
            continue
        if item == "-o" and index + 1 < len(options):
            value = options[index + 1]
            name = value.split("=", 1)[0].lower()
            if name in option_names:
                index += 2
                continue
        if item.startswith("-o") and item != "-o":
            value = item[2:]
            name = value.split("=", 1)[0].lower()
            if name in option_names:
                index += 1
                continue
        filtered.append(item)
        index += 1
    filtered.extend(
        [
            "-o",
            "BatchMode=no",
            "-o",
            "PreferredAuthentications=keyboard-interactive,password",
            "-o",
            "PubkeyAuthentication=no",
            "-o",
            "NumberOfPasswordPrompts=3",
            "-o",
            "ControlMaster=auto",
            "-o",
            "ControlPersist=600",
            "-o",
            f"ControlPath=/tmp/openmc-centralize-{os.getuid()}-%C",
        ]
    )
    return filtered


class Orchestrator:
    def __init__(
        self,
        config: dict,
        project: Path,
        dry_run: bool,
        *,
        interactive_password: bool = False,
    ):
        self.config = config
        self.project = project.resolve()
        self.dry_run = dry_run
        configured_options = [
            os.path.expandvars(os.path.expanduser(value))
            for value in config["ssh_options"]
        ]
        self.interactive_password = interactive_password
        self.ssh_options = (
            interactive_password_ssh_options(configured_options)
            if interactive_password
            else configured_options
        )
        self.ssh_transport = shlex.join(["ssh", *self.ssh_options])

    def run(self, command: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
        print("+", shlex.join(command), flush=True)
        if self.dry_run:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.run(
            command,
            check=True,
            text=True,
            capture_output=capture,
        )

    def remote(self, host: str, command: list[str], *, capture: bool = True):
        return self.run(
            ["ssh", *self.ssh_options, host, shlex.join(command)],
            capture=capture,
        )

    def remote_exists(self, host: str, path: str, kind: str = "f") -> bool:
        if self.dry_run:
            return True
        result = subprocess.run(
            ["ssh", *self.ssh_options, host, f"test -{kind} {shlex.quote(path)}"],
            text=True,
        )
        return result.returncode == 0

    def remote_sha256(self, host: str, paths: list[str]) -> dict[str, str]:
        result = self.remote(host, ["sha256sum", "--", *paths])
        if self.dry_run:
            return {Path(path).name: "DRY_RUN" for path in paths}
        hashes = {}
        for line in result.stdout.splitlines():
            digest, filename = line.split(maxsplit=1)
            hashes[Path(filename.lstrip("* ")).name] = digest
        if len(hashes) != len(paths):
            raise ValueError(f"Output sha256sum tidak lengkap dari {host}")
        return hashes

    def remote_find(self, host: str, root: str, maxdepth: int) -> list[str]:
        if not self.remote_exists(host, root, "d"):
            return []
        result = self.remote(
            host,
            ["find", root, "-maxdepth", str(maxdepth), "-type", "f", "-print"],
        )
        return [] if self.dry_run else [line for line in result.stdout.splitlines() if line]

    def rsync(self, host: str, sources: list[str], destination: Path, *, large=False, dry_verify=False):
        destination.mkdir(parents=True, exist_ok=True)
        flags = ["-rcn", "--itemize-changes"] if dry_verify else ["-a"]
        if large and not dry_verify:
            flags += [
                "-H",
                "--partial",
                "--append-verify",
                "--info=progress2",
                "--human-readable",
                "--timeout=600",
            ]
        elif not dry_verify:
            flags += ["--info=progress2"]
        command = ["rsync", *flags, "-e", self.ssh_transport]
        command += [f"{host}:{source}" for source in sources]
        command.append(str(destination) + "/")
        return self.run(command, capture=dry_verify)

    @staticmethod
    def copy_refuse_difference(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            if source.read_bytes() != destination.read_bytes():
                raise ValueError(f"Refuse overwrite file berbeda: {destination}")
            return
        shutil.copy2(source, destination)

    def transfer_design(self, case: str, row: dict) -> dict:
        design = row["design"]
        source_paths = [
            f"{row['source_design_dir'].rstrip('/')}/{design}.{suffix}"
            for suffix in ("csv", "manifest.json", "validation.json")
        ]
        remote_hashes = self.remote_sha256(row["host"], source_paths)
        incoming = self.project / "incoming_design_bundles" / case
        self.rsync(row["host"], source_paths, incoming)
        installed = []
        if not self.dry_run:
            catalog = self.project / "lhs_designs"
            campaign_design = self.project / "campaign_results" / row["tag"] / "00_design"
            for source_path in source_paths:
                name = Path(source_path).name
                staged = incoming / name
                actual = sha256_file(staged)
                if actual != remote_hashes[name]:
                    raise ValueError(f"{case}: checksum design gagal: {name}")
                catalog_path = catalog / name
                campaign_path = campaign_design / name
                self.copy_refuse_difference(staged, catalog_path)
                self.copy_refuse_difference(catalog_path, campaign_path)
                if catalog_path.read_bytes() != campaign_path.read_bytes():
                    raise ValueError(f"{case}: katalog dan 00_design berbeda: {name}")
                installed.append(str(campaign_path))
        return {"remote_sha256": remote_hashes, "installed": installed}

    @staticmethod
    def is_loose_log(path: str) -> bool:
        name = Path(path).name
        return name.endswith(".log") or name.endswith(".pid") or name == "nohup.out"

    def transfer_loose_logs(
        self, host: str, paths: list[str], destination: Path
    ) -> dict[str, str]:
        paths = sorted(set(paths))
        if not paths:
            return {}
        names = [Path(path).name for path in paths]
        if len(names) != len(set(names)):
            raise ValueError(
                f"Nama loose log bertabrakan untuk destination {destination}"
            )
        remote_hashes = self.remote_sha256(host, paths)
        self.rsync(host, paths, destination)
        if not self.dry_run:
            for name, expected in remote_hashes.items():
                actual = sha256_file(destination / name)
                if actual != expected:
                    raise ValueError(f"Checksum loose log gagal: {name}")
        return remote_hashes

    def transfer_logs(self, case: str, row: dict) -> dict:
        root = self.project / "campaign_results" / row["tag"] / "09_logs" / "source_run"
        canonical_dest = root / "canonical_09_logs"
        project_dest = root / "project_root"
        runs_dest = root / "runs_root"
        inventory = []
        for required_root in (row["source_project"], row["source_runs"]):
            if not self.remote_exists(row["host"], required_root, "d"):
                raise FileNotFoundError(
                    f"{case}: direktori sumber log tidak ditemukan: {required_root}"
                )
        canonical = row.get("source_campaign_logs")
        canonical_verify = None
        if canonical and self.remote_exists(row["host"], canonical, "d"):
            inventory += self.remote_find(row["host"], canonical, 2)
            self.rsync(row["host"], [canonical.rstrip("/") + "/"], canonical_dest)
            check = self.rsync(
                row["host"], [canonical.rstrip("/") + "/"], canonical_dest, dry_verify=True
            )
            canonical_verify = "DRY_RUN" if self.dry_run else check.stdout.strip()
            if canonical_verify not in ("", "DRY_RUN"):
                raise ValueError(f"{case}: checksum recheck canonical log berubah")

        project_logs = [
            path for path in self.remote_find(row["host"], row["source_project"], 1)
            if self.is_loose_log(path)
        ]
        runs_logs = [
            path for path in self.remote_find(row["host"], row["source_runs"], 1)
            if self.is_loose_log(path)
        ]
        for explicit in row.get("source_loose_logs", []):
            if explicit not in project_logs and explicit not in runs_logs:
                project_logs.append(explicit)
        project_hashes = self.transfer_loose_logs(
            row["host"], project_logs, project_dest
        )
        runs_hashes = self.transfer_loose_logs(row["host"], runs_logs, runs_dest)
        inventory += project_logs + runs_logs
        root.mkdir(parents=True, exist_ok=True)
        inventory_path = root / "source_log_inventory.txt"
        if not self.dry_run:
            inventory_path.write_text("\n".join(sorted(set(inventory))) + "\n", encoding="utf-8")
        return {
            "inventory_count": len(set(inventory)),
            "inventory": str(inventory_path),
            "canonical_checksum_dry_run_output": canonical_verify,
            "project_root_sha256": project_hashes,
            "runs_root_sha256": runs_hashes,
        }

    def transfer_results(self, case: str, row: dict) -> dict:
        destination = self.project / "campaign_results" / row["tag"] / "01_openmc" / "results"
        self.rsync(
            row["host"], [row["source_runs"].rstrip("/") + "/"], destination, large=True
        )
        manifest_dir = self.project / "transfer_manifests"
        manifest_dir.mkdir(parents=True, exist_ok=True)
        self.rsync(row["host"], [row["source_transfer_manifest"]], manifest_dir)
        manifest_path = manifest_dir / Path(row["source_transfer_manifest"]).name
        if self.dry_run:
            return {"verified": "DRY_RUN", "manifest": str(manifest_path)}
        report = verify_manifest(destination, manifest_path, jobs=2, strict_extra=False)
        report_path = (
            self.project / "campaign_results" / row["tag"] / "01_openmc"
            / "statepoint_audit" / "transfer_verification.json"
        )
        atomic_json(report_path, report)
        if not report["verified"]:
            raise ValueError(f"{case}: manifest transfer gagal")
        return {"verified": True, "manifest": str(manifest_path), "report": str(report_path)}


def expand_components(values: list[str] | None) -> set[str]:
    values = values or ["metadata"]
    result = set()
    for value in values:
        if value == "metadata":
            result.update(("design", "logs"))
        elif value == "all":
            result.update(("results", "design", "logs"))
        else:
            result.add(value)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--component", action="append", choices=COMPONENTS,
        help="Default metadata (= design+logs); dapat diulang. 'all' juga memindahkan results."
    )
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--interactive-password",
        action="store_true",
        help=(
            "Minta password langsung melalui SSH di terminal foreground; "
            "password tidak disimpan. Jangan gunakan dengan nohup/stdin non-TTY."
        ),
    )
    args = parser.parse_args()
    if args.interactive_password and not args.dry_run and not sys.stdin.isatty():
        parser.error(
            "--interactive-password memerlukan terminal foreground (stdin TTY); "
            "jangan gunakan nohup atau redirection '< /dev/null'"
        )
    components = expand_components(args.component)
    config = load_and_validate_config(
        args.config.resolve(),
        components,
        interactive_password=args.interactive_password,
    )
    orchestrator = Orchestrator(
        config,
        args.project_root,
        args.dry_run,
        interactive_password=args.interactive_password,
    )
    run_id = datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y%m%dT%H%M%S%z")
    run_manifest = orchestrator.project / "centralization_runs" / f"run_{run_id}.json"
    summary = {
        "schema_version": 1,
        "started_at_wib": now_wib(),
        "finished_at_wib": None,
        "run_id": run_id,
        "host": socket.gethostname(),
        "user": getpass.getuser(),
        "config": str(args.config.resolve()),
        "components": sorted(components),
        "dry_run": args.dry_run,
        "authentication_mode": (
            "interactive_password" if args.interactive_password else "ssh_key"
        ),
        "status": "running",
        "campaigns": {},
    }
    atomic_json(run_manifest, summary)
    try:
        for case in CAMPAIGNS:
            row = config["campaigns"][case]
            print(f"\n=== {case.upper()} @ {row['host']} ===", flush=True)
            state = {"status": "running", "host": row["host"]}
            summary["campaigns"][case] = state
            atomic_json(run_manifest, summary)
            if "results" in components:
                state["results"] = orchestrator.transfer_results(case, row)
            if "design" in components:
                state["design"] = orchestrator.transfer_design(case, row)
            if "logs" in components:
                state["logs"] = orchestrator.transfer_logs(case, row)
            state["status"] = "complete"
            atomic_json(run_manifest, summary)
        summary["status"] = "complete"
    except Exception as exc:
        summary["status"] = "failed"
        summary["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        summary["finished_at_wib"] = now_wib()
        atomic_json(run_manifest, summary)
        print(f"\nRun manifest: {run_manifest}", flush=True)


if __name__ == "__main__":
    main()
