# Last updated: 2026-09-11 21:32:02 WIB
"""Proteksi keluaran dan fingerprint isi, bukan identitas path absolut."""
from __future__ import annotations

import hashlib
import json
import os
import socket
import tempfile
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path


def stamp():
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def assert_writable(path, recursive=True):
    """Tolak symlink di target/induk maupun turunannya; jangan chmod data lama."""
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.is_symlink():
            # Alias sistem macOS bukan link artefak campaign yang diimpor.
            if part in {Path("/var"), Path("/tmp")} and part.resolve() == Path("/private") / part.name:
                continue
            raise ValueError(f"Target keluaran memakai symbolic link: {part}")
    if recursive and path.is_dir():
        for root, dirs, files in os.walk(path, followlinks=False):
            for name in dirs + files:
                if (Path(root) / name).is_symlink():
                    raise ValueError(f"Symbolic link di dalam target keluaran: {Path(root) / name}")
    return path


def write_json(path, value):
    path = assert_writable(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(handle, "w") as stream:
            json.dump(value, stream, indent=2, allow_nan=False)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def inventory(directory):
    """Hash artefak analisis; HDF5 besar tidak dibaca, diaudit terpisah."""
    directory = Path(directory)
    result = {}
    if not directory.is_dir():
        return result
    for root, dirs, files in os.walk(directory, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in {"__pycache__", ".git"})
        for name in sorted(files):
            path = Path(root) / name
            if path.suffix.lower() in {".h5", ".hdf5", ".pyc"}:
                continue
            result[str(path.relative_to(directory))] = file_hash(path)
    return result


def environment():
    import sys
    from importlib.metadata import PackageNotFoundError, version
    packages = {}
    for name in ("numpy", "scipy", "scikit-learn", "joblib", "openturns"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    return {"python": sys.version, "host": socket.gethostname(), "packages": packages}
