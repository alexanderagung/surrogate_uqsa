# Last updated: 2026-07-28 06:08:54 WIB

"""Metadata and overwrite guards for the two distinct UQ propagation modes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

MANIFEST_NAME = "uq_manifest.json"


def uq_mode(include_surrogate_uncertainty: bool) -> str:
    return "with_gp_uncertainty" if include_surrogate_uncertainty else "mean_only"


def read_uq_manifest(output_dir: str | Path) -> dict | None:
    path = Path(output_dir) / MANIFEST_NAME
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def guard_uq_output_dir(
    output_dir: str | Path,
    include_surrogate_uncertainty: bool,
    allow_mode_overwrite: bool = False,
) -> Path:
    """Reject accidental reuse of one output directory by two UQ modes."""
    output_dir = Path(output_dir)
    expected = uq_mode(include_surrogate_uncertainty)
    manifest = read_uq_manifest(output_dir)
    sample_files = list(output_dir.glob("uq_propagation_*.csv")) if output_dir.exists() else []
    if manifest and manifest.get("mode") != expected and not allow_mode_overwrite:
        raise ValueError(
            f"{output_dir} sudah berisi mode UQ {manifest.get('mode')!r}, "
            f"bukan {expected!r}. Gunakan --output-dir berbeda. "
            "Gunakan --allow-mode-overwrite hanya jika penggantian memang disengaja."
        )
    if sample_files and manifest is None and not allow_mode_overwrite:
        raise ValueError(
            f"{output_dir} sudah berisi {len(sample_files)} CSV UQ tanpa {MANIFEST_NAME}; "
            "mode lamanya tidak dapat diverifikasi. Gunakan direktori baru, atau "
            "--allow-mode-overwrite setelah memeriksa isinya."
        )
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def write_uq_manifest(
    output_dir: str | Path,
    *,
    poison_type: str,
    models_dir: str | Path,
    outputs: list[str],
    n_samples: int,
    seed: int,
    include_surrogate_uncertainty: bool,
    status: str,
    quality_preflight: dict | None = None,
) -> Path:
    path = Path(output_dir) / MANIFEST_NAME
    payload = {
        "schema_version": 2,
        "mode": uq_mode(include_surrogate_uncertainty),
        "include_surrogate_uncertainty": bool(include_surrogate_uncertainty),
        "interpretation": (
            "input uncertainty plus GP predictive uncertainty"
            if include_surrogate_uncertainty
            else "input uncertainty propagated through the GP predictive mean"
        ),
        "poison_type": poison_type,
        "models_dir": str(Path(models_dir).resolve()),
        "outputs": list(outputs),
        "n_samples_per_output": int(n_samples),
        "seed": int(seed),
        "status": status,
        "updated_at": datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds"),
    }
    if quality_preflight is not None:
        payload["surrogate_quality_preflight"] = quality_preflight
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path


def ensure_sa_compatible_uq(
    uq_dir: str | Path,
    *,
    allow_epistemic_uq: bool = False,
) -> str:
    """Ensure SA reuses GP-mean UQ samples, not stochastic GP draws."""
    manifest = read_uq_manifest(uq_dir)
    if manifest is None:
        return (
            f"[PERINGATAN] {Path(uq_dir) / MANIFEST_NAME} tidak ada; "
            "mode UQ tidak dapat diverifikasi. Untuk hasil baru, jalankan ulang "
            "propagasi UQ dengan versi script ini."
        )
    if manifest.get("include_surrogate_uncertainty") and not allow_epistemic_uq:
        raise ValueError(
            "Sampel UQ memakai GP predictive uncertainty. Sampel stochastic ini "
            "tidak sesuai sebagai default SA karena menambahkan noise epistemik ke Y. "
            "Arahkan --uq-dir ke hasil mean_only, atau gunakan "
            "--allow-epistemic-uq jika analisis khusus itu memang disengaja."
        )
    return f"[INFO] Mode UQ terverifikasi: {manifest.get('mode')}"
