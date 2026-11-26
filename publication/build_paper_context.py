# Last updated: 2026-09-11 21:32:02 WIB

"""Bangun paket konteks metodologi yang dapat diaudit untuk dua paper.

Generator ini tidak menulis narasi hasil fisika secara otomatis. Tugasnya
adalah mengubah source code, konfigurasi, dan artefak tiga campaign menjadi
paket fakta terstruktur yang dapat diberikan kepada penulis naskah atau diperiksa
langsung oleh penulis. Informasi yang tidak dapat dibuktikan diberi status
``needs_confirmation`` dan tidak diubah menjadi klaim ilmiah.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from workflow.layout import jakarta_timestamp
from reactor.simulation_config import OPENMC_RUN_SETTINGS, active_histories
from surrogate.config import (
    FIXED_OPERATING_CONDITIONS,
    OUTPUT_NAMES,
    load_sampling_config as load_sampling_metadata,
)
from surrogate.uq_manifest import read_uq_manifest

from .quality_gates import preferred_gp_quality
from .draft_scope import (
    annotate_quality_scope,
    common_draft_outputs,
    priority_qoi,
    publication_stage,
)
from .morris_analysis import (
    load_morris_collection,
    load_sobol_collection,
    morris_sobol_agreement,
)
from .extra_sa_analysis import (
    EXTRA_METHODS,
    METHOD_ROLES,
    load_extra_sa_collection,
    raw_surrogate_agreement,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[1] / "publication_results/paper_context"
DEFAULT_PUBLICATION_CONFIG = (
    Path(__file__).resolve().parents[1] / "config/publication.example.json"
)
CASE_ORDER = ("none", "gadolinia", "erbia")

PARAMETER_METADATA = {
    "pitch": ("Pin pitch", "cm", "fabrication"),
    "radius": ("Fuel radius", "cm", "fabrication"),
    "enrichment_a": ("U-235 enrichment, fuel type A", "wt% U-235", "material"),
    "enrichment_b": ("U-235 enrichment, fuel type B", "wt% U-235", "material"),
    "enrichment_c": ("U-235 enrichment, fuel type C", "wt% U-235", "material"),
    "fuel_density": ("Fuel density", "g/cm3", "material"),
    "clad_density": ("Cladding density", "g/cm3", "material"),
    "clad_thickness": ("Cladding thickness", "cm", "fabrication"),
    "gap_thickness": ("Fuel-cladding gap thickness", "cm", "fabrication"),
    "poison_concentration": (
        "Burnable-poison oxide concentration",
        "wt% oxide in mixed pellet",
        "material",
    ),
    "mod_temp": ("Moderator temperature", "K", "fixed operating condition"),
    "fuel_temp": ("Fuel temperature", "K", "fixed operating condition"),
    "water_pressure": ("Moderator pressure", "MPa", "fixed operating condition"),
}

QOI_METADATA = {
    "k_eff": {
        "label": "Effective multiplication factor",
        "unit": "dimensionless",
        "definition": "OpenMC combined eigenvalue estimate from the statepoint.",
        "source": "reactor/run_lhs.py; OpenMC StatePoint.keff",
    },
    "max_ppf": {
        "label": "Assembly radial peaking factor",
        "unit": "dimensionless",
        "definition": (
            "Maximum axially integrated fueled-assembly fission rate divided "
            "by the mean over fueled assemblies."
        ),
        "source": "power_distribution.compute_assembly_ppf",
    },
    "pin_ppf": {
        "label": "Pin peaking factor",
        "unit": "dimensionless",
        "definition": (
            "Maximum axially integrated fuel-pin fission rate divided by the "
            "mean over fueled pins."
        ),
        "source": "power_distribution.compute_pin_ppf",
    },
    "axial_ppf": {
        "label": "Axial peaking factor",
        "unit": "dimensionless",
        "definition": (
            "Maximum core-integrated axial fission-rate bin divided by the "
            "mean of nonzero axial bins."
        ),
        "source": "power_distribution.compute_axial_ppf",
    },
    "total_ppf_fq": {
        "label": "Separable total peaking factor",
        "unit": "dimensionless",
        "definition": "Product approximation: pin_ppf multiplied by axial_ppf.",
        "source": "power_distribution.compute_total_ppf_fq",
    },
    "kappa_fission_axial_ppf": {
        "label": "Kappa-fission axial peaking factor",
        "unit": "dimensionless",
        "definition": (
            "Axial peaking factor calculated from the kappa-fission mesh score."
        ),
        "source": "reactor/base_model.py kappa_fission_mesh; reactor/run_lhs.py",
    },
    "heating_local_axial_ppf": {
        "label": "Local-heating axial peaking factor",
        "unit": "dimensionless",
        "definition": (
            "Axial peaking factor calculated from the heating-local mesh score."
        ),
        "source": "reactor/base_model.py heating_local_mesh; reactor/run_lhs.py",
    },
    "direct_hot_channel_fq": {
        "label": "Direct hot-channel Fq",
        "unit": "dimensionless",
        "definition": (
            "Maximum direct pin-by-axial kappa-fission bin normalized by the "
            "corresponding mean."
        ),
        "source": "reactor/base_model.py hot_channel_kappa_fission_*; reactor/reactor_physics.py",
    },
    "leakage_total_per_source": {
        "label": "Total leakage per source neutron",
        "unit": "per source neutron",
        "definition": (
            "Sum of sign-corrected outward surface-current tallies over the "
            "radial, top, and bottom vacuum boundaries."
        ),
        "source": "reactor/base_model.py boundary_leakage_current; reactor/reactor_physics.py",
    },
    "radial_leakage_fraction": {
        "label": "Radial leakage fraction",
        "unit": "dimensionless",
        "definition": "Radial outward leakage divided by total outward leakage.",
        "source": "reactor/run_lhs.py leakage post-processing",
    },
}

SOURCE_EVIDENCE = {
    "SRC-SIMULATION-CONFIG": (
        "reactor/simulation_config.py",
        "Authoritative OpenMC run settings.",
    ),
    "SRC-BASE-MODEL": (
        "reactor/base_model.py",
        "OpenMC materials, geometry, tallies, and settings application.",
    ),
    "SRC-RUN-LHS": (
        "reactor/run_lhs.py",
        "Campaign execution and statepoint-to-QoI extraction.",
    ),
    "SRC-LHS-DESIGN": (
        "sampling/design.py",
        "Direct-sliced and augmented LHS construction and validation.",
    ),
    "SRC-SAMPLING-CONFIG": (
        "sampling/config.py",
        "Per-poison parameter distributions and fixed operating conditions.",
    ),
    "SRC-QOI": (
        "reactor/power_distribution.py",
        "Assembly, pin, axial, and separable peaking-factor definitions.",
    ),
    "SRC-REACTOR-PHYSICS": (
        "reactor/reactor_physics.py",
        "Hot-channel, leakage, reaction-rate, and neutron-balance post-processing.",
    ),
    "SRC-OPENMC-CONVERGENCE": (
        "reactor/convergence.py",
        "Generation/batch convergence extraction and entropy plateau diagnostics.",
    ),
    "SRC-OPENMC-PUBLICATION-EXTRACT": (
        "reactor/extract_publication.py",
        "Server-side statepoint extraction for publication tables.",
    ),
    "SRC-OPENMC-PUBLICATION-PLOT": (
        "publication/build_openmc_physics.py",
        "Publication-ready OpenMC reactor-physics figure generator.",
    ),
    "SRC-OPENMC-PUBLICATION-METHOD": (
        "docs/OPENMC_PUBLICATION_METHOD.md",
        "Statepoint-selection, convergence, provenance, and interpretation method.",
    ),
    "SRC-SURROGATE-CONFIG": (
        "surrogate/config.py",
        "Surrogate parameters, QoI registry, and noise-column mapping.",
    ),
    "SRC-GP": (
        "surrogate/fit_gp.py",
        "Gaussian-process kernel, noise handling, and cross-validation.",
    ),
    "SRC-TRAINING": (
        "surrogate/train_surrogates.py",
        "GP/PCE training, OOF predictions, and training manifest.",
    ),
    "SRC-CALIBRATION": (
        "surrogate/calibration_diagnostics.py",
        "Standardized-residual, KS, coverage, NLPD, and CRPS diagnostics.",
    ),
    "SRC-DRAFT-SCOPE": (
        "publication/draft_scope.py",
        "Separation of draft inclusion from inferential quality eligibility.",
    ),
    "SRC-UQ": (
        "surrogate/run_uq_propagation.py",
        "Mean-only and GP-uncertainty propagation entry point.",
    ),
    "SRC-UQ-MANIFEST": (
        "surrogate/uq_manifest.py",
        "UQ mode provenance and overwrite guards.",
    ),
    "SRC-SOBOL": (
        "surrogate/run_sobol.py",
        "Sobol global sensitivity analysis.",
    ),
    "SRC-MORRIS": (
        "surrogate/run_morris.py",
        "Morris elementary-effects screening and nonlinearity/interaction diagnostic.",
    ),
    "SRC-EXTRA-SA": (
        "surrogate/run_extra_sa.py",
        "Borgonovo delta, PAWN, RBD-FAST, and regional sensitivity analysis.",
    ),
    "SRC-HSIC": (
        "surrogate/run_hsic.py",
        "Kernel-based dependence sensitivity analysis and significance diagnostics.",
    ),
    "SRC-EXTRA-SA-PUBLICATION": (
        "publication/extra_sa_analysis.py",
        "Publication standardization, raw-surrogate agreement, and rank consensus.",
    ),
    "SRC-RELIABILITY": (
        "reliability/engine.py",
        "MC-first reliability, explicit gates, cache, and independent method status.",
    ),
    "SRC-RELIABILITY-MC": ("reliability/monte_carlo.py", "IID Monte Carlo event counts, signed margins, and exact finite-sample bounds."),
    "SRC-RELIABILITY-COMPARISON": ("reliability/comparison.py", "Paired-input absorber effectiveness, with explicit concentration policy."),
    "SRC-REUSE": ("workflow/reuse.py", "Read-only artifact reuse and explicit review receipts."),
    "SRC-QUALITY-GATE": (
        "publication/quality_gates.py",
        "Combined predictive-mean and calibration quality gate.",
    ),
    "SRC-PUBLICATION-CONFIG": (
        "config/publication.example.json",
        "Publication thresholds, labels, and figure configuration.",
    ),
}


@dataclass(frozen=True)
class CasePaths:
    """Path kanonik minimum yang dibutuhkan generator konteks."""

    key: str
    campaign_root: Path
    results_csv: Path | None
    sampling_config: Path
    models_dir: Path
    cv_dir: Path
    validation_dir: Path
    uq_dir: Path
    sa_dir: Path
    reliability_dir: Path


@dataclass
class CampaignEvidence:
    """Artefak dan ringkasan satu campaign."""

    key: str
    paths: CasePaths
    sampling: dict[str, Any]
    manifest: dict[str, Any]
    results_summary: dict[str, Any]
    quality: pd.DataFrame
    training_manifest: dict[str, Any] | None
    uq_manifest: dict[str, Any] | None
    reliability: list[dict[str, Any]]
    observed_openmc_settings: dict[str, Any]
    source_commit: str | None
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def infer_case_paths(key: str, root: str | Path) -> CasePaths:
    """Petakan campaign root tanpa mengimpor modul plotting publikasi."""
    campaign_root = Path(root).expanduser().resolve()
    results_dir = campaign_root / "01_openmc" / "results"
    postprocessed = (
        results_dir / "lhs_sensitivity_results_postprocessed.csv"
    )
    raw = results_dir / "lhs_sensitivity_results.csv"
    results_csv = (
        postprocessed
        if postprocessed.is_file()
        else raw
        if raw.is_file()
        else None
    )
    return CasePaths(
        key=key,
        campaign_root=campaign_root,
        results_csv=results_csv,
        sampling_config=results_dir / "sampling_config.json",
        models_dir=campaign_root / "03_surrogate" / "models",
        cv_dir=campaign_root / "03_surrogate" / "cv",
        validation_dir=campaign_root / "04_validation",
        uq_dir=campaign_root / "05_uq" / "mean_only",
        sa_dir=campaign_root / "06_sa" / "results",
        reliability_dir=campaign_root / "07_reliability",
    )


def load_sampling_config(paths: CasePaths) -> dict[str, Any]:
    """Muat sampling metadata authoritative dari campaign."""
    config = load_sampling_metadata(paths.sampling_config, required=True)
    if config is None:  # pragma: no cover - dilindungi oleh required=True.
        raise FileNotFoundError(paths.sampling_config)
    return config


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not np.isfinite(value):
            return None
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.generic):
        return _jsonable(value.item())
    if pd.isna(value):
        return None
    return str(value)


def _slug(value: str) -> str:
    normalized = "".join(
        character if character.isalnum() else "-"
        for character in value.upper()
    )
    return "-".join(part for part in normalized.split("-") if part)


def _artifact_record(
    evidence_id: str,
    *,
    scope: str,
    role: str,
    path: Path,
    required: bool,
    base: Path | None = None,
    note: str = "",
) -> dict[str, Any]:
    exists = path.is_file()
    try:
        relative = path.relative_to(base).as_posix() if base else path.as_posix()
    except ValueError:
        relative = path.as_posix()
    return {
        "evidence_id": evidence_id,
        "scope": scope,
        "role": role,
        "required": required,
        "exists": exists,
        "relative_path": relative,
        "absolute_path": str(path.resolve()),
        "size_bytes": path.stat().st_size if exists else None,
        "sha256": _sha256(path) if exists else "",
        "note": note,
    }


def _source_artifacts(publication_config_path: Path) -> list[dict[str, Any]]:
    records = []
    for evidence_id, (relative, role) in SOURCE_EVIDENCE.items():
        path = (
            publication_config_path
            if evidence_id == "SRC-PUBLICATION-CONFIG"
            else PROJECT_ROOT / relative
        )
        records.append(
            _artifact_record(
                evidence_id,
                scope="source",
                role=role,
                path=path,
                required=True,
                base=PROJECT_ROOT,
            )
        )
    return records


def _append_pattern_artifacts(
    records: list[dict[str, Any]],
    *,
    case: str,
    role: str,
    directory: Path,
    pattern: str,
    required: bool,
    root: Path,
) -> None:
    matches = sorted(directory.glob(pattern)) if directory.is_dir() else []
    try:
        relative_pattern = (directory / pattern).relative_to(root).as_posix()
    except ValueError:
        relative_pattern = (directory / pattern).as_posix()
    records.append(
        {
            "evidence_id": f"{_slug(case)}-{_slug(role)}",
            "scope": case,
            "role": f"{role} collection.",
            "required": required,
            "exists": bool(matches),
            "relative_path": relative_pattern,
            "absolute_path": str((directory / pattern).resolve()),
            "size_bytes": sum(path.stat().st_size for path in matches),
            "sha256": "",
            "note": f"{len(matches)} matching file(s).",
        }
    )
    if not matches:
        return
    for path in matches:
        records.append(
            _artifact_record(
                f"{_slug(case)}-{_slug(role)}-{_slug(path.stem)}",
                scope=case,
                role=role,
                path=path,
                required=required,
                base=root,
            )
        )


def _summarize_results(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    frame = pd.read_csv(path)
    summary: dict[str, Any] = {
        "rows": int(len(frame)),
        "columns": list(frame.columns),
        "unique_iterations": (
            int(frame["iteration"].nunique())
            if "iteration" in frame.columns
            else None
        ),
        "duplicate_iterations": (
            int(frame["iteration"].duplicated().sum())
            if "iteration" in frame.columns
            else None
        ),
        "minimum_iteration": (
            int(pd.to_numeric(frame["iteration"], errors="coerce").min())
            if "iteration" in frame.columns and len(frame)
            else None
        ),
        "maximum_iteration": (
            int(pd.to_numeric(frame["iteration"], errors="coerce").max())
            if "iteration" in frame.columns and len(frame)
            else None
        ),
        "status_counts": {},
        "sampling_batch_counts": {},
        "poison_types_in_results": [],
    }
    if "status" in frame.columns:
        summary["status_counts"] = {
            str(key): int(value)
            for key, value in frame["status"]
            .fillna("missing")
            .astype(str)
            .str.strip()
            .str.lower()
            .value_counts()
            .items()
        }
    if "sampling_batch" in frame.columns:
        summary["sampling_batch_counts"] = {
            str(key): int(value)
            for key, value in frame["sampling_batch"]
            .fillna("missing")
            .astype(str)
            .value_counts()
            .items()
        }
    if "poison_type" in frame.columns:
        summary["poison_types_in_results"] = sorted(
            value
            for value in frame["poison_type"]
            .dropna()
            .astype(str)
            .str.strip()
            .str.lower()
            .unique()
            if value
        )

    observed: dict[str, Any] = {}
    for name in (
        "generations_per_batch",
        "batches",
        "inactive",
        "particles",
        "active_histories",
    ):
        if name not in frame.columns:
            observed[name] = None
            continue
        values = pd.to_numeric(frame[name], errors="coerce").dropna().unique()
        observed[name] = (
            int(values[0])
            if len(values) == 1
            else [int(value) for value in sorted(values)]
        )
    return summary, observed


def _load_reliability(directory: Path) -> list[dict[str, Any]]:
    records = []
    if not directory.is_dir():
        return records
    for path in sorted(directory.glob("reliability_*.json")):
        if path.name == "reliability_run_manifest.json":
            continue
        payload = _read_json(path)
        if payload.get("schema_version") == 3:
            from publication.reliability_evidence import collect
            active = collect({payload.get("case", "case"): directory.parent})
            if not any(row.get("output") == payload.get("output") and row.get("pf_estimate") is not None for row in active):
                continue
        records.append(
            {
                "source_file": path.name,
                "output": payload.get("output"),
                "threshold": payload.get("threshold"),
                "direction": payload.get("direction"),
                "execution_status": payload.get("execution_status", "legacy"),
                "mc": payload.get("mc"),
                "quality_eligible": payload.get("surrogate_quality_preflight", {}).get("global_gate_passed", False),
                "form_sorm_converged": payload.get("form_sorm_converged"),
                "pf_form": payload.get("pf_form"),
                "pf_subset_sampling": payload.get("pf_subset_sampling"),
                "pf_subset_sampling_cov": payload.get(
                    "pf_subset_sampling_cov"
                ),
            }
        )
    return records


def _read_optional_text(path: Path) -> str | None:
    if not path.is_file():
        return None
    value = path.read_text(encoding="utf-8").strip()
    return value or None


def _required_failure(
    message: str,
    *,
    allow_incomplete: bool,
    warnings: list[str],
) -> None:
    if allow_incomplete:
        warnings.append(message)
        return
    raise FileNotFoundError(message)


def load_campaign_evidence(
    key: str,
    root: str | Path,
    publication_config: dict[str, Any],
    *,
    allow_incomplete: bool,
) -> CampaignEvidence:
    """Muat satu campaign dan hentikan mismatch identitas poison."""
    paths = infer_case_paths(key, root)
    if not paths.campaign_root.is_dir():
        raise FileNotFoundError(
            f"Campaign root {key} tidak ditemukan: {paths.campaign_root}"
        )
    warnings: list[str] = []
    artifacts: list[dict[str, Any]] = []

    manifest_path = paths.campaign_root / "campaign_manifest.json"
    if not manifest_path.is_file():
        _required_failure(
            f"campaign_manifest.json tidak ditemukan untuk {key}: "
            f"{manifest_path}",
            allow_incomplete=allow_incomplete,
            warnings=warnings,
        )
    manifest = _read_json(manifest_path) if manifest_path.is_file() else {}
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-CAMPAIGN-MANIFEST",
            scope=key,
            role="Canonical campaign manifest.",
            path=manifest_path,
            required=True,
            base=paths.campaign_root,
        )
    )

    if not paths.sampling_config.is_file():
        _required_failure(
            f"sampling_config.json tidak ditemukan untuk {key}: "
            f"{paths.sampling_config}",
            allow_incomplete=allow_incomplete,
            warnings=warnings,
        )
        sampling: dict[str, Any] = {
            "poison_type": key,
            "parameter_names": [],
            "nominal": {},
            "std": {},
            "limits": {},
        }
    else:
        sampling = load_sampling_config(paths)
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-SAMPLING-CONFIG",
            scope=key,
            role="Authoritative executed-campaign input distribution.",
            path=paths.sampling_config,
            required=True,
            base=paths.campaign_root,
        )
    )
    actual_poison = str(sampling.get("poison_type", "")).lower()
    if actual_poison != key:
        raise ValueError(
            f"Campaign {key} mempunyai poison_type={actual_poison!r}."
        )
    manifest_poison = manifest.get("poison_type")
    if manifest_poison is not None and str(manifest_poison).lower() != key:
        raise ValueError(
            f"Manifest campaign {key} mempunyai "
            f"poison_type={manifest_poison!r}."
        )

    results_dir = paths.campaign_root / "01_openmc" / "results"
    raw_results_path = results_dir / "lhs_sensitivity_results.csv"
    postprocessed_results_path = (
        results_dir / "lhs_sensitivity_results_postprocessed.csv"
    )
    results_path = (
        raw_results_path if raw_results_path.is_file() else paths.results_csv
    )
    if results_path is None or not results_path.is_file():
        expected = paths.campaign_root / "01_openmc/results"
        _required_failure(
            f"CSV hasil OpenMC tidak ditemukan untuk {key} di {expected}.",
            allow_incomplete=allow_incomplete,
            warnings=warnings,
        )
        results_summary: dict[str, Any] = {
            "rows": None,
            "status_counts": {},
            "sampling_batch_counts": {},
            "poison_types_in_results": [],
            "columns": [],
        }
        observed_settings: dict[str, Any] = {}
        results_record_path = expected / "lhs_sensitivity_results*.csv"
    else:
        results_summary, observed_settings = _summarize_results(results_path)
        results_record_path = results_path
        result_poison = results_summary["poison_types_in_results"]
        if result_poison and result_poison != [key]:
            raise ValueError(
                f"CSV campaign {key} berisi poison_type={result_poison}."
            )
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-OPENMC-RESULTS",
            scope=key,
            role=(
                "Raw OpenMC campaign table used for execution-integrity "
                "and status counts."
            ),
            path=results_record_path,
            required=True,
            base=paths.campaign_root,
        )
    )
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-POSTPROCESSED-RESULTS",
            scope=key,
            role="Postprocessed table normally used for surrogate training.",
            path=postprocessed_results_path,
            required=False,
            base=paths.campaign_root,
        )
    )

    cv_report = paths.cv_dir / "cv_report.json"
    if not cv_report.is_file():
        _required_failure(
            f"cv_report.json tidak ditemukan untuk {key}: {cv_report}",
            allow_incomplete=allow_incomplete,
            warnings=warnings,
        )
        quality = pd.DataFrame(
            columns=[
                "output",
                "publication_status",
                "global_reliability_eligible",
            ]
        )
    else:
        quality = preferred_gp_quality(paths.cv_dir, publication_config)
    quality = annotate_quality_scope(quality, publication_config)
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-CV-REPORT",
            scope=key,
            role="Cross-validation and calibration summary.",
            path=cv_report,
            required=True,
            base=paths.campaign_root,
        )
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="CV prediction",
        directory=paths.cv_dir,
        pattern="cv_predictions_*.csv",
        required=False,
        root=paths.campaign_root,
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Calibration diagnostic",
        directory=paths.cv_dir,
        pattern="calibration_*.json",
        required=False,
        root=paths.campaign_root,
    )

    training_path = paths.models_dir / "training_manifest.json"
    training_manifest = (
        _read_json(training_path) if training_path.is_file() else None
    )
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-TRAINING-MANIFEST",
            scope=key,
            role="Surrogate training provenance.",
            path=training_path,
            required=False,
            base=paths.campaign_root,
        )
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="GP model",
        directory=paths.models_dir,
        pattern="gp_*.joblib",
        required=False,
        root=paths.campaign_root,
    )

    uq_path = paths.uq_dir / "uq_manifest.json"
    uq_manifest = read_uq_manifest(paths.uq_dir)
    if uq_manifest is None:
        _required_failure(
            f"uq_manifest.json mean_only tidak ditemukan untuk {key}: {uq_path}",
            allow_incomplete=allow_incomplete,
            warnings=warnings,
        )
    elif uq_manifest.get("mode") != "mean_only":
        message = (
            f"Campaign {key}: UQ utama harus mode mean_only, ditemukan "
            f"{uq_manifest.get('mode')!r}."
        )
        if allow_incomplete:
            warnings.append(message)
        else:
            raise ValueError(message)
    artifacts.append(
        _artifact_record(
            f"{_slug(key)}-UQ-MANIFEST",
            scope=key,
            role="Primary mean-only UQ provenance.",
            path=uq_path,
            required=True,
            base=paths.campaign_root,
        )
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="UQ propagation",
        directory=paths.uq_dir,
        pattern="uq_propagation_*.csv",
        required=False,
        root=paths.campaign_root,
    )

    validation_tables = paths.validation_dir / "tables"
    for file_name, role in (
        ("learning_curve_metrics.csv", "Learning-curve metrics"),
        ("batch_holdout_metrics.csv", "Directional batch-holdout metrics"),
    ):
        artifacts.append(
            _artifact_record(
                f"{_slug(key)}-{_slug(role)}",
                scope=key,
                role=role,
                path=validation_tables / file_name,
                required=False,
                base=paths.campaign_root,
            )
        )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Sobol result",
        directory=paths.sa_dir,
        pattern="sobol_*.csv",
        required=False,
        root=paths.campaign_root,
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Morris result",
        directory=paths.sa_dir,
        pattern="morris_*.csv",
        required=False,
        root=paths.campaign_root,
    )
    for method, role in (
        ("delta", "Delta result"),
        ("pawn", "PAWN result"),
        ("rbd_fast", "RBD-FAST result"),
        ("rsa", "RSA result"),
        ("hsic", "HSIC result"),
    ):
        _append_pattern_artifacts(
            artifacts,
            case=key,
            role=role,
            directory=paths.sa_dir,
            pattern=f"{method}_*.csv",
            required=False,
            root=paths.campaign_root,
        )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Reliability result",
        directory=paths.reliability_dir,
        pattern="reliability_*.json",
        required=False,
        root=paths.campaign_root,
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Design manifest",
        directory=paths.campaign_root / "00_design",
        pattern="*.manifest.json",
        required=False,
        root=paths.campaign_root,
    )
    _append_pattern_artifacts(
        artifacts,
        case=key,
        role="Design validation",
        directory=paths.campaign_root / "00_design",
        pattern="*.validation.json",
        required=False,
        root=paths.campaign_root,
    )

    source_commit_path = paths.campaign_root / "09_logs/source_commit.txt"
    source_commit = _read_optional_text(source_commit_path)
    # Commit Git bukan bukti numerik dan tidak diwajibkan untuk campaign lama.
    # Catat hanya bila tersedia agar file opsional yang absen tidak keliru
    # dibaca sebagai cacat integritas oleh audit downstream.
    if source_commit is not None:
        artifacts.append(
            _artifact_record(
                f"{_slug(key)}-SOURCE-COMMIT",
                scope=key,
                role="Optional Git source-commit metadata.",
                path=source_commit_path,
                required=False,
                base=paths.campaign_root,
                note=(
                    "Optional version-control provenance; not a numerical "
                    "quality-gate input."
                ),
            )
        )

    expected_histories = active_histories()
    observed_active = observed_settings.get("active_histories")
    if (
        isinstance(observed_active, int)
        and observed_active != expected_histories
    ):
        warnings.append(
            f"{key}: active_histories CSV={observed_active}, "
            f"source-config={expected_histories}."
        )

    return CampaignEvidence(
        key=key,
        paths=paths,
        sampling=sampling,
        manifest=manifest,
        results_summary=results_summary,
        quality=quality,
        training_manifest=training_manifest,
        uq_manifest=uq_manifest,
        reliability=_load_reliability(paths.reliability_dir),
        observed_openmc_settings=observed_settings,
        source_commit=source_commit,
        artifacts=artifacts,
        warnings=warnings,
    )


def _write_csv(path: Path, rows: Iterable[dict[str, Any]], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    column: json.dumps(_jsonable(row.get(column)))
                    if isinstance(row.get(column), (dict, list, tuple))
                    else _jsonable(row.get(column))
                    for column in columns
                }
            )


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")


def _markdown_table(rows: list[dict[str, Any]], columns: list[str]) -> str:
    if not rows:
        return "_No records available._"

    def value(row: dict[str, Any], column: str) -> str:
        item = _jsonable(row.get(column))
        if isinstance(item, (dict, list)):
            item = json.dumps(item, sort_keys=True)
        text = "" if item is None else str(item)
        return text.replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(columns) + " |",
        "| " + " | ".join("---" for _ in columns) + " |",
    ]
    lines.extend(
        "| " + " | ".join(value(row, column) for column in columns) + " |"
        for row in rows
    )
    return "\n".join(lines)


def _status_counts(quality: pd.DataFrame) -> dict[str, int]:
    if quality.empty or "publication_status" not in quality:
        return {}
    return {
        str(key): int(value)
        for key, value in quality["publication_status"].value_counts().items()
    }


def _quality_outputs(
    campaign: CampaignEvidence,
    statuses: set[str] | None = None,
) -> list[str]:
    if campaign.quality.empty:
        return []
    data = campaign.quality
    if statuses is not None:
        data = data.loc[data["publication_status"].isin(statuses)]
    return sorted(data["output"].astype(str).tolist())


def _common_outputs(
    campaigns: dict[str, CampaignEvidence],
    keys: Iterable[str],
    statuses: set[str] | None = None,
) -> list[str]:
    sets = [
        set(_quality_outputs(campaigns[key], statuses))
        for key in keys
    ]
    return sorted(set.intersection(*sets)) if sets else []


def _draft_outputs(campaign: CampaignEvidence) -> list[str]:
    if campaign.quality.empty or "draft_included" not in campaign.quality:
        return []
    rows = campaign.quality.loc[campaign.quality["draft_included"]].copy()
    rows = rows.sort_values(
        ["priority_qoi", "output"], ascending=[False, True]
    )
    return rows["output"].astype(str).tolist()


def _common_draft_context(
    campaigns: dict[str, CampaignEvidence],
    keys: Iterable[str],
    publication_config: dict[str, Any],
) -> list[str]:
    return common_draft_outputs(
        [campaigns[key].quality for key in keys], publication_config
    )


def _parameter_rows(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    definitions: dict[str, set[str]] = {}
    for campaign in campaigns.values():
        for name in campaign.sampling["parameter_names"]:
            signature = json.dumps(
                {
                    "nominal": campaign.sampling["nominal"][name],
                    "std": campaign.sampling["std"][name],
                    "limits": campaign.sampling["limits"][name],
                },
                sort_keys=True,
            )
            definitions.setdefault(name, set()).add(signature)

    for key in CASE_ORDER:
        campaign = campaigns[key]
        config = campaign.sampling
        for name in config["parameter_names"]:
            label, unit, role = PARAMETER_METADATA.get(
                name, (name, "NEEDS_CONFIRMATION", "NEEDS_CONFIRMATION")
            )
            lower, upper = config["limits"][name]
            rows.append(
                {
                    "case": key,
                    "parameter": name,
                    "label": label,
                    "role": role,
                    "sampled": True,
                    "distribution": "truncated normal",
                    "nominal": config["nominal"][name],
                    "standard_deviation": config["std"][name],
                    "lower_bound": lower,
                    "upper_bound": upper,
                    "unit": unit,
                    "definition_consistent_across_present_cases": (
                        len(definitions.get(name, set())) == 1
                    ),
                    "evidence_id": f"{_slug(key)}-SAMPLING-CONFIG",
                    "verification_status": "verified",
                }
            )

        fixed = config.get(
            "fixed_operating_conditions", FIXED_OPERATING_CONDITIONS
        )
        fixed_is_campaign_evidence = "fixed_operating_conditions" in config
        for name, nominal in fixed.items():
            label, unit, role = PARAMETER_METADATA.get(
                name, (name, "NEEDS_CONFIRMATION", "fixed")
            )
            rows.append(
                {
                    "case": key,
                    "parameter": name,
                    "label": label,
                    "role": role,
                    "sampled": False,
                    "distribution": "fixed",
                    "nominal": nominal,
                    "standard_deviation": 0.0,
                    "lower_bound": nominal,
                    "upper_bound": nominal,
                    "unit": unit,
                    "definition_consistent_across_present_cases": True,
                    "evidence_id": (
                        f"{_slug(key)}-SAMPLING-CONFIG"
                        if fixed_is_campaign_evidence
                        else "SRC-SURROGATE-CONFIG"
                    ),
                    "verification_status": (
                        "verified"
                        if fixed_is_campaign_evidence
                        else "needs_campaign_confirmation"
                    ),
                }
            )
    return rows


def _qoi_rows(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    rows = []
    for output in OUTPUT_NAMES:
        metadata = QOI_METADATA.get(
            output,
            {
                "label": output,
                "unit": "NEEDS_CONFIRMATION",
                "definition": "NEEDS_CONFIRMATION",
                "source": "NEEDS_CONFIRMATION",
            },
        )
        row = {
            "qoi": output,
            **metadata,
        }
        for key in CASE_ORDER:
            quality = campaigns[key].quality
            matches = (
                quality.loc[quality["output"] == output]
                if not quality.empty
                else pd.DataFrame()
            )
            row[f"{key}_availability"] = (
                str(matches.iloc[0]["publication_status"])
                if not matches.empty
                else "not_available"
            )
        rows.append(row)
    return rows


def _quality_rows(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    columns = [
        "case",
        "output",
        "r2_mean",
        "r2_std",
        "rmse_mean",
        "rmse_std",
        "rmse_over_mc_noise",
        "z_mean",
        "z_std",
        "ks_statistic",
        "ks_p_value_nominal",
        "coverage_95",
        "calibration_gate",
        "publication_status",
        "priority_qoi",
        "draft_included",
        "inference_eligible",
        "provisional",
        "improvement_required",
        "publication_scope",
        "global_reliability_eligible",
        "gate_reason",
        "evidence_id",
    ]
    rows = []
    for key in CASE_ORDER:
        campaign = campaigns[key]
        for _, quality in campaign.quality.iterrows():
            row = {
                name: quality.get(name)
                for name in columns
                if name not in {"case", "evidence_id"}
            }
            row["case"] = key
            row["evidence_id"] = f"{_slug(key)}-CV-REPORT"
            rows.append(row)
    return rows


def _openmc_setting_rows(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    expected = {
        **OPENMC_RUN_SETTINGS,
        "active_histories": active_histories(),
    }
    rows = []
    for name, value in expected.items():
        row = {
            "setting": name,
            "source_config_value": value,
            "source_evidence_id": "SRC-SIMULATION-CONFIG",
        }
        all_match = True
        all_observed = True
        for key in CASE_ORDER:
            observed = campaigns[key].observed_openmc_settings.get(name)
            row[f"{key}_observed"] = observed
            if observed is None:
                all_observed = False
            elif observed != value:
                all_match = False
        row["execution_verification"] = (
            "verified_all_campaigns"
            if all_observed and all_match
            else "mismatch_detected"
            if not all_match
            else "needs_confirmation"
        )
        rows.append(row)
    return rows


def _campaign_overview_rows(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    rows = []
    for key in CASE_ORDER:
        campaign = campaigns[key]
        status = campaign.results_summary.get("status_counts", {})
        rows.append(
            {
                "case": key,
                "campaign_root": str(campaign.paths.campaign_root),
                "poison_type": campaign.sampling["poison_type"],
                "sampled_parameter_count": len(
                    campaign.sampling["parameter_names"]
                ),
                "results_rows": campaign.results_summary.get("rows"),
                "successful_rows": status.get("success"),
                "failed_rows": status.get("failed", 0),
                "duplicate_iterations": campaign.results_summary.get(
                    "duplicate_iterations"
                ),
                "sampling_batches": campaign.results_summary.get(
                    "sampling_batch_counts"
                ),
                "quality_status_counts": _status_counts(campaign.quality),
                "uq_mode": (
                    campaign.uq_manifest.get("mode")
                    if campaign.uq_manifest
                    else None
                ),
                "reliability_files": len(campaign.reliability),
                "warnings": campaign.warnings,
            }
        )
    return rows


def _shared_parameter_comparison(
    campaigns: dict[str, CampaignEvidence],
    keys: Iterable[str],
) -> tuple[list[str], list[dict[str, Any]]]:
    keys = list(keys)
    common = set(campaigns[keys[0]].sampling["parameter_names"])
    for key in keys[1:]:
        common &= set(campaigns[key].sampling["parameter_names"])
    ordered = [
        name
        for name in campaigns[keys[0]].sampling["parameter_names"]
        if name in common and name != "poison_concentration"
    ]
    mismatches = []
    for name in ordered:
        reference = campaigns[keys[0]].sampling
        for key in keys[1:]:
            candidate = campaigns[key].sampling
            for field_name in ("nominal", "std", "limits"):
                left = np.asarray(reference[field_name][name], dtype=float)
                right = np.asarray(candidate[field_name][name], dtype=float)
                if not np.allclose(
                    left, right, rtol=1.0e-12, atol=1.0e-14
                ):
                    mismatches.append(
                        {
                            "parameter": name,
                            "field": field_name,
                            "reference_case": keys[0],
                            "comparison_case": key,
                            "reference_value": _jsonable(
                                reference[field_name][name]
                            ),
                            "comparison_value": _jsonable(
                                candidate[field_name][name]
                            ),
                        }
                    )
    return ordered, mismatches


def _reliability_comparability(
    campaigns: dict[str, CampaignEvidence],
) -> list[dict[str, Any]]:
    by_output: dict[str, dict[str, dict[str, Any]]] = {}
    for key in CASE_ORDER:
        for record in campaigns[key].reliability:
            output = record.get("output")
            if output:
                by_output.setdefault(str(output), {})[key] = record
    rows = []
    for output, per_case in sorted(by_output.items()):
        complete = set(per_case) == set(CASE_ORDER)
        definitions = {
            (
                str(record.get("threshold")),
                str(record.get("direction")),
            )
            for record in per_case.values()
        }
        rows.append(
            {
                "output": output,
                "cases_available": sorted(per_case),
                "all_three_cases_available": complete,
                "identical_threshold_and_direction": (complete and len(definitions) == 1),
                "all_eligible_with_mc": complete and all(record.get("quality_eligible") and record.get("mc") for record in per_case.values()),
                "definitions": sorted(definitions),
            }
        )
    return rows


def _claim(
    claim_id: str,
    section: str,
    proposed_claim: str,
    evidence_ids: list[str],
    verification_method: str,
    status: str,
    notes: str = "",
) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "manuscript_section": section,
        "proposed_claim": proposed_claim,
        "evidence_ids": evidence_ids,
        "verification_method": verification_method,
        "status": status,
        "notes": notes,
    }


def _extra_sa_ready(
    campaigns: dict[str, CampaignEvidence],
    cases: Iterable[str],
    outputs: Iterable[str],
) -> bool:
    """Pastikan pasangan raw dan surrogate tersedia untuk lima metode."""
    cases = tuple(cases)
    outputs = tuple(outputs)
    return bool(outputs) and all(
        (
            campaigns[key].paths.sa_dir
            / f"{method}_{source}_{output}.csv"
        ).is_file()
        for key in cases
        for output in outputs
        for method in EXTRA_METHODS
        for source in ("raw", "surrogate")
    )


def _paper_1_claims(
    campaigns: dict[str, CampaignEvidence],
    shared_parameters: list[str],
    mismatches: list[dict[str, Any]],
    publication_config: dict[str, Any],
) -> list[dict[str, Any]]:
    none = campaigns["none"]
    gd = campaigns["gadolinia"]
    common_accepted = _common_outputs(
        campaigns, ("none", "gadolinia"), {"accepted"}
    )
    common_draft = _common_draft_context(
        campaigns, ("none", "gadolinia"), publication_config
    )
    provisional_priority = [
        output for output in common_draft if output not in common_accepted
    ]
    morris_sobol_ready = all(
        (campaigns[key].paths.sa_dir / f"morris_{output}.csv").is_file()
        and (campaigns[key].paths.sa_dir / f"sobol_{output}.csv").is_file()
        for key in ("none", "gadolinia")
        for output in common_accepted
    ) and bool(common_accepted)
    extra_sa_ready = _extra_sa_ready(
        campaigns, ("none", "gadolinia"), common_accepted
    )
    settings_status = {
        row["execution_verification"]
        for row in _openmc_setting_rows(campaigns)
    }
    return [
        _claim(
            "P1-METHOD-001",
            "Reference campaign",
            "The reference campaign contains no burnable poison.",
            ["NONE-SAMPLING-CONFIG", "NONE-OPENMC-RESULTS"],
            "Check poison_type in sampling metadata and result table.",
            "verified",
        ),
        _claim(
            "P1-METHOD-002",
            "Uncertainty model",
            (
                f"The none and gadolinia campaigns share "
                f"{len(shared_parameters)} sampled fabrication parameters."
            ),
            ["NONE-SAMPLING-CONFIG", "GADOLINIA-SAMPLING-CONFIG"],
            "Intersect parameter_names while excluding poison concentration.",
            "verified" if shared_parameters else "needs_confirmation",
        ),
        _claim(
            "P1-METHOD-003",
            "Uncertainty model",
            "Shared-input marginal distributions are identical across the two campaigns.",
            ["NONE-SAMPLING-CONFIG", "GADOLINIA-SAMPLING-CONFIG"],
            "Compare nominal, standard deviation, and truncation limits.",
            "verified" if not mismatches else "needs_confirmation",
            "" if not mismatches else f"{len(mismatches)} mismatches detected.",
        ),
        _claim(
            "P1-METHOD-004",
            "OpenMC calculation",
            (
                "Production calculations used 30,000 particles, 160 batches, "
                "40 inactive batches, and 5 generations per batch."
            ),
            [
                "SRC-SIMULATION-CONFIG",
                "NONE-OPENMC-RESULTS",
                "GADOLINIA-OPENMC-RESULTS",
            ],
            "Compare source settings with unique values stored in result CSVs.",
            (
                "verified"
                if settings_status == {"verified_all_campaigns"}
                else "needs_confirmation"
            ),
            "Source configuration is authoritative; executed CSV values must also agree.",
        ),
        _claim(
            "P1-VALID-001",
            "Surrogate validation",
            (
                "Surrogate acceptance combines cross-validated predictive-mean "
                "accuracy and OOF predictive-distribution calibration."
            ),
            [
                "SRC-TRAINING",
                "SRC-CALIBRATION",
                "SRC-QUALITY-GATE",
                "SRC-PUBLICATION-CONFIG",
            ],
            "Inspect training, calibration, and publication-gate implementations.",
            "verified",
        ),
        _claim(
            "P1-VALID-002",
            "Surrogate validation",
            (
                f"{len(common_accepted)} QoI pass the accepted quality gate in "
                "both none and gadolinia campaigns."
            ),
            ["NONE-CV-REPORT", "GADOLINIA-CV-REPORT"],
            "Intersect accepted GP outputs in both cv_report files.",
            "verified" if common_accepted else "needs_confirmation",
            "Accepted QoI: " + ", ".join(common_accepted),
        ),
        _claim(
            "P1-DRAFT-001",
            "Draft scope",
            (
                "The draft retains k_eff, max_ppf, pin_ppf, axial_ppf, and "
                "total_ppf_fq as priority QoI; any priority QoI not passing "
                "the accepted gate is "
                "explicitly provisional and excluded from confirmatory "
                "inference and reliability."
            ),
            ["SRC-DRAFT-SCOPE", "NONE-CV-REPORT", "GADOLINIA-CV-REPORT"],
            "Check draft_included, inference_eligible, and provisional flags.",
            "verified",
            "Provisional priority QoI: " + ", ".join(provisional_priority),
        ),
        _claim(
            "P1-UQ-001",
            "Uncertainty propagation",
            "Primary UQ uses input uncertainty propagated through the GP predictive mean.",
            ["NONE-UQ-MANIFEST", "GADOLINIA-UQ-MANIFEST"],
            "Verify mode=mean_only in both UQ manifests.",
            (
                "verified"
                if all(
                    campaign.uq_manifest
                    and campaign.uq_manifest.get("mode") == "mean_only"
                    for campaign in (none, gd)
                )
                else "needs_confirmation"
            ),
        ),
        _claim(
            "P1-SA-001",
            "Sensitivity analysis",
            (
                "Sobol is the primary global sensitivity method; Morris, "
                "Borgonovo delta, PAWN, RBD-FAST, RSA, and HSIC provide "
                "screening, distributional, regional, dependence, and "
                "raw-surrogate ranking diagnostics."
            ),
            [
                "SRC-SOBOL",
                "SRC-MORRIS",
                "NONE-SOBOL-RESULT",
                "NONE-MORRIS-RESULT",
                "GADOLINIA-SOBOL-RESULT",
                "GADOLINIA-MORRIS-RESULT",
                "SRC-EXTRA-SA",
                "SRC-HSIC",
                "NONE-DELTA-RESULT",
                "NONE-PAWN-RESULT",
                "NONE-RBD-FAST-RESULT",
                "NONE-RSA-RESULT",
                "NONE-HSIC-RESULT",
                "GADOLINIA-DELTA-RESULT",
                "GADOLINIA-PAWN-RESULT",
                "GADOLINIA-RBD-FAST-RESULT",
                "GADOLINIA-RSA-RESULT",
                "GADOLINIA-HSIC-RESULT",
            ],
            "Require all declared SA CSV pairs for every common accepted QoI.",
            (
                "verified"
                if morris_sobol_ready and extra_sa_ready
                else "needs_confirmation"
            ),
            "Applicable accepted QoI: " + ", ".join(common_accepted),
        ),
        _claim(
            "P1-INTERP-001",
            "Physical interpretation",
            "Gadolinia improves or degrades a reactor-physics QoI relative to the no-poison case.",
            [],
            "Requires numerical comparison, uncertainty interval, and reactor-physics interpretation.",
            "needs_confirmation",
            "Do not infer direction or causality from the methodology package alone.",
        ),
    ]


def _paper_2_claims(
    campaigns: dict[str, CampaignEvidence],
    shared_parameters: list[str],
    mismatches: list[dict[str, Any]],
    reliability_rows: list[dict[str, Any]],
    publication_config: dict[str, Any],
) -> list[dict[str, Any]]:
    common_accepted = _common_outputs(
        campaigns, CASE_ORDER, {"accepted"}
    )
    common_draft = _common_draft_context(
        campaigns, CASE_ORDER, publication_config
    )
    provisional_priority = [
        output for output in common_draft if output not in common_accepted
    ]
    morris_sobol_ready = all(
        (campaigns[key].paths.sa_dir / f"morris_{output}.csv").is_file()
        and (campaigns[key].paths.sa_dir / f"sobol_{output}.csv").is_file()
        for key in CASE_ORDER
        for output in common_accepted
    ) and bool(common_accepted)
    extra_sa_ready = _extra_sa_ready(campaigns, CASE_ORDER, common_accepted)
    model_ready = []
    for output in common_accepted:
        if all(
            (
                campaigns[key].paths.models_dir / f"gp_{output}.joblib"
            ).is_file()
            for key in CASE_ORDER
        ):
            model_ready.append(output)
    comparable_reliability = [
        row["output"]
        for row in reliability_rows
        if row["identical_threshold_and_direction"] and row.get("all_eligible_with_mc", False)
    ]
    return [
        _claim(
            "P2-METHOD-001",
            "Case definition",
            "The application study compares no-poison, gadolinia, and erbia campaigns.",
            [
                "NONE-SAMPLING-CONFIG",
                "GADOLINIA-SAMPLING-CONFIG",
                "ERBIA-SAMPLING-CONFIG",
            ],
            "Verify poison_type in all sampling configurations.",
            "verified",
        ),
        _claim(
            "P2-METHOD-002",
            "Matched-input comparison",
            (
                f"The three campaigns share {len(shared_parameters)} "
                "fabrication inputs for matched-input evaluation."
            ),
            [
                "NONE-SAMPLING-CONFIG",
                "GADOLINIA-SAMPLING-CONFIG",
                "ERBIA-SAMPLING-CONFIG",
            ],
            "Intersect sampled input names and exclude poison concentration.",
            "verified" if shared_parameters else "needs_confirmation",
        ),
        _claim(
            "P2-METHOD-003",
            "Matched-input comparison",
            "The common-input marginal distributions are identical across all campaigns.",
            [
                "NONE-SAMPLING-CONFIG",
                "GADOLINIA-SAMPLING-CONFIG",
                "ERBIA-SAMPLING-CONFIG",
            ],
            "Compare nominal, standard deviation, and limits.",
            "verified" if not mismatches else "needs_confirmation",
            "" if not mismatches else f"{len(mismatches)} mismatches detected.",
        ),
        _claim(
            "P2-VALID-001",
            "Surrogate eligibility",
            (
                f"{len(common_accepted)} QoI pass the accepted GP gate in all "
                "three campaigns."
            ),
            ["NONE-CV-REPORT", "GADOLINIA-CV-REPORT", "ERBIA-CV-REPORT"],
            "Intersect accepted outputs in three cv_report files.",
            "verified" if common_accepted else "needs_confirmation",
            "Accepted QoI: " + ", ".join(common_accepted),
        ),
        _claim(
            "P2-DRAFT-001",
            "Draft scope",
            (
                "The application-paper draft retains k_eff, max_ppf, pin_ppf, "
                "axial_ppf, and total_ppf_fq as priority QoI, while "
                "non-accepted results remain "
                "provisional and cannot support confirmatory or reliability claims."
            ),
            [
                "SRC-DRAFT-SCOPE", "NONE-CV-REPORT",
                "GADOLINIA-CV-REPORT", "ERBIA-CV-REPORT",
            ],
            "Check draft and inference eligibility across all campaigns.",
            "verified",
            "Provisional priority QoI: " + ", ".join(provisional_priority),
        ),
        _claim(
            "P2-COMP-001",
            "Matched-input comparison",
            (
                f"{len(model_ready)} accepted QoI have GP models in all three "
                "campaigns and are technically ready for matched-input evaluation."
            ),
            [
                "NONE-GP-MODEL",
                "GADOLINIA-GP-MODEL",
                "ERBIA-GP-MODEL",
            ],
            "Check one gp_<QoI>.joblib file per case and accepted QoI.",
            "verified" if model_ready else "needs_confirmation",
            "Model-ready QoI: " + ", ".join(model_ready),
        ),
        _claim(
            "P2-SA-001",
            "Sensitivity analysis",
            (
                "The three-case comparison uses Sobol as the primary global "
                "SA result and triangulates parameter rankings with Morris, "
                "Borgonovo delta, PAWN, RBD-FAST, RSA, and HSIC."
            ),
            [
                "SRC-SOBOL",
                "SRC-MORRIS",
                "NONE-SOBOL-RESULT",
                "NONE-MORRIS-RESULT",
                "GADOLINIA-SOBOL-RESULT",
                "GADOLINIA-MORRIS-RESULT",
                "ERBIA-SOBOL-RESULT",
                "ERBIA-MORRIS-RESULT",
                "SRC-EXTRA-SA",
                "SRC-HSIC",
                "NONE-DELTA-RESULT",
                "NONE-PAWN-RESULT",
                "NONE-RBD-FAST-RESULT",
                "NONE-RSA-RESULT",
                "NONE-HSIC-RESULT",
                "GADOLINIA-DELTA-RESULT",
                "GADOLINIA-PAWN-RESULT",
                "GADOLINIA-RBD-FAST-RESULT",
                "GADOLINIA-RSA-RESULT",
                "GADOLINIA-HSIC-RESULT",
                "ERBIA-DELTA-RESULT",
                "ERBIA-PAWN-RESULT",
                "ERBIA-RBD-FAST-RESULT",
                "ERBIA-RSA-RESULT",
                "ERBIA-HSIC-RESULT",
            ],
            "Require all declared SA CSV pairs for every common accepted QoI.",
            (
                "verified"
                if morris_sobol_ready and extra_sa_ready
                else "needs_confirmation"
            ),
            "Applicable accepted QoI: " + ", ".join(common_accepted),
        ),
        _claim(
            "P2-REL-001",
            "Reliability comparison",
            (
                f"{len(comparable_reliability)} QoI have an identical "
                "reliability threshold and direction across all three campaigns."
            ),
            [
                "NONE-RELIABILITY-RESULT",
                "GADOLINIA-RELIABILITY-RESULT",
                "ERBIA-RELIABILITY-RESULT",
            ],
            "Require all cases and compare output, threshold, and direction.",
            "verified" if comparable_reliability else "needs_confirmation",
            "Comparable QoI: " + ", ".join(comparable_reliability),
        ),
        _claim(
            "P2-INTERP-001",
            "Physical interpretation",
            "One burnable-poison material is physically superior to another.",
            [],
            "Requires QoI-specific evidence, uncertainty, trade-off definition, and literature.",
            "needs_confirmation",
            "A single global ranking must not be inferred from sensitivity indices alone.",
        ),
    ]


def _figure_catalog(
    campaigns: dict[str, CampaignEvidence],
    *,
    paper: str,
    publication_config: dict[str, Any],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(
        artifact_id: str,
        scope: str,
        case: str,
        qoi: str,
        kind: str,
        title: str,
        expected_output: str,
        generator: str,
        ready: bool,
        reason: str,
    ) -> None:
        rows.append(
            {
                "artifact_id": artifact_id,
                "paper": paper,
                "scope": scope,
                "case": case,
                "qoi": qoi,
                "artifact_kind": kind,
                "english_title_or_caption": title,
                "expected_output": expected_output,
                "generator": generator,
                "readiness": "ready" if ready else "needs_input",
                "readiness_reason": reason,
            }
        )

    if paper == "paper_1_methodology":
        none = campaigns["none"]
        for output in _draft_outputs(none):
            row = none.quality.loc[none.quality["output"] == output].iloc[0]
            provisional = bool(row["provisional"])
            prediction = none.paths.cv_dir / f"cv_predictions_{output}.csv"
            add(
                f"P1-REF-CV-{_slug(output)}",
                "one_case_reference",
                "none",
                output,
                "figure",
                (
                    f"Out-of-fold prediction and calibration for {output}"
                    + (" [PROVISIONAL DRAFT]." if provisional else ".")
                ),
                f"01_reference_none/figures/*/{output}*",
                "publication.build_publication",
                prediction.is_file(),
                "Requires cv_predictions_<QoI>.csv; provisional status follows the quality gate.",
            )
        two_outputs = _common_draft_context(
            campaigns, ("none", "gadolinia"), publication_config
        )
        for output in two_outputs:
            provisional = output not in _common_outputs(
                campaigns, ("none", "gadolinia"), {"accepted"}
            )
            suffix = " [PROVISIONAL DRAFT]" if provisional else ""
            uq_ready = all(
                (
                    campaigns[key].paths.uq_dir
                    / f"uq_propagation_{output}.csv"
                ).is_file()
                for key in ("none", "gadolinia")
            )
            model_ready = all(
                (
                    campaigns[key].paths.models_dir / f"gp_{output}.joblib"
                ).is_file()
                for key in ("none", "gadolinia")
            )
            morris_sobol_ready = all(
                (
                    campaigns[key].paths.sa_dir
                    / f"morris_{output}.csv"
                ).is_file()
                and (
                    campaigns[key].paths.sa_dir
                    / f"sobol_{output}.csv"
                ).is_file()
                for key in ("none", "gadolinia")
            )
            extra_sa_ready = _extra_sa_ready(
                campaigns, ("none", "gadolinia"), (output,)
            )
            add(
                f"P1-TWO-CDF-{_slug(output)}",
                "two_case_campaign_level",
                "none|gadolinia",
                output,
                "figure",
                f"Campaign-level distributions of {output}{suffix}.",
                "02_two_case_none_gadolinia/figures/campaign_level/",
                "publication.build_two_case_methodology",
                uq_ready,
                "Requires mean-only UQ CSV in both campaigns.",
            )
            add(
                f"P1-TWO-MATCHED-{_slug(output)}",
                "two_case_matched_input",
                "none|gadolinia",
                output,
                "figure",
                f"Matched-input paired differences in {output}{suffix}.",
                "02_two_case_none_gadolinia/figures/matched_input/",
                "publication.build_two_case_methodology",
                model_ready,
                "Requires a GP model in both campaigns; provisional models cannot support confirmatory inference.",
            )
            add(
                f"P1-TWO-SA-{_slug(output)}",
                "two_case_sensitivity",
                "none|gadolinia",
                output,
                "figure",
                f"Multi-method sensitivity triangulation for {output}{suffix}.",
                "02_two_case_none_gadolinia/figures/*/sensitivity/",
                "publication.build_two_case_methodology",
                morris_sobol_ready and extra_sa_ready,
                "Requires Sobol, Morris, and five raw/surrogate SA pairs in both campaigns.",
            )
    else:
        for key in CASE_ORDER:
            campaign = campaigns[key]
            for output in _draft_outputs(campaign):
                row = campaign.quality.loc[
                    campaign.quality["output"] == output
                ].iloc[0]
                suffix = (
                    " [PROVISIONAL DRAFT]" if bool(row["provisional"]) else ""
                )
                add(
                    f"P2-{_slug(key)}-CV-{_slug(output)}",
                    "individual_case",
                    key,
                    output,
                    "figure",
                    f"Surrogate validation and UQ for {key}: {output}{suffix}.",
                    f"01_individual_cases/{key}/figures/",
                    "publication.build_publication",
                    (
                        campaign.paths.cv_dir
                        / f"cv_predictions_{output}.csv"
                    ).is_file(),
                    "Requires per-QoI OOF prediction data.",
                )
        three_outputs = _common_draft_context(
            campaigns, CASE_ORDER, publication_config
        )
        for output in three_outputs:
            provisional = output not in _common_outputs(
                campaigns, CASE_ORDER, {"accepted"}
            )
            suffix = " [PROVISIONAL DRAFT]" if provisional else ""
            uq_ready = all(
                (
                    campaigns[key].paths.uq_dir
                    / f"uq_propagation_{output}.csv"
                ).is_file()
                for key in CASE_ORDER
            )
            model_ready = all(
                (
                    campaigns[key].paths.models_dir / f"gp_{output}.joblib"
                ).is_file()
                for key in CASE_ORDER
            )
            morris_sobol_ready = all(
                (
                    campaigns[key].paths.sa_dir
                    / f"morris_{output}.csv"
                ).is_file()
                and (
                    campaigns[key].paths.sa_dir
                    / f"sobol_{output}.csv"
                ).is_file()
                for key in CASE_ORDER
            )
            extra_sa_ready = _extra_sa_ready(
                campaigns, CASE_ORDER, (output,)
            )
            add(
                f"P2-THREE-CDF-{_slug(output)}",
                "three_case_campaign_level",
                "none|gadolinia|erbia",
                output,
                "figure",
                f"Campaign-level comparison of {output}{suffix}.",
                "02_three_case_comparison/figures/campaign_level/",
                "publication.build_three_case_comparison",
                uq_ready,
                "Requires mean-only UQ CSV in all campaigns.",
            )
            add(
                f"P2-THREE-MATCHED-{_slug(output)}",
                "three_case_matched_input",
                "none|gadolinia|erbia",
                output,
                "figure",
                f"Matched-input comparison of {output}{suffix}.",
                "02_three_case_comparison/figures/matched_input/",
                "publication.build_three_case_comparison",
                model_ready,
                "Requires a GP model in all campaigns; provisional models cannot support confirmatory inference.",
            )
            add(
                f"P2-THREE-SA-{_slug(output)}",
                "three_case_sensitivity",
                "none|gadolinia|erbia",
                output,
                "figure",
                f"Three-case multi-method sensitivity triangulation for {output}{suffix}.",
                "02_three_case_comparison/figures/supplementary/",
                "publication.build_three_case_comparison",
                morris_sobol_ready and extra_sa_ready,
                "Requires Sobol, Morris, and five raw/surrogate SA pairs in all campaigns.",
            )
    return rows


def _project_overview(
    campaign_rows: list[dict[str, Any]],
    warnings: list[str],
) -> str:
    columns = [
        "case",
        "poison_type",
        "sampled_parameter_count",
        "results_rows",
        "successful_rows",
        "failed_rows",
        "quality_status_counts",
        "uq_mode",
    ]
    warning_text = (
        "\n".join(f"- {warning}" for warning in warnings)
        if warnings
        else "- No generator warnings."
    )
    return f"""# Project overview

Generated: `{jakarta_timestamp()}`

This context pack covers the non-control-rod, BOL, soluble-boron-free flexBP
workflow. It separates Paper 1 (methodology and validation) from Paper 2
(three-case burnable-poison application). The campaign files remain the
authoritative numerical evidence; this document is an index, not a replacement.

## Campaigns

{_markdown_table(campaign_rows, columns)}

## Intended manuscript split

- **Paper 1:** `none` as the reference validation campaign, followed by a
  `none` versus gadolinia two-case methodological demonstration.
- **Paper 2:** individual and combined analysis of `none`, gadolinia, and
  erbia campaigns.

## Generator warnings

{warning_text}

Any warning or `needs_confirmation` entry must be resolved before its
corresponding statement is written as a factual manuscript claim.
"""


def _methodology_master() -> str:
    return """# Methodology master

## Scope

The implemented workflow propagates fabrication and material uncertainty
through a full-core OpenMC model and surrogate-assisted downstream analyses.
Moderator temperature, fuel temperature, and moderator pressure are fixed
operating conditions in this non-control-rod BOL study; they are not sampled
surrogate inputs.

## Evidence hierarchy

1. Executed campaign manifests, result CSV files, and analysis manifests.
2. Source code identified in `EVIDENCE_INVENTORY.csv`.
3. Generated summaries and claim-evidence matrices in this context pack.
4. Author explanations.
5. External literature.

Conflicts must be reported. A generated Markdown statement must not silently
override executed campaign metadata.

## Computational chain

1. Define a poison-specific sampling configuration.
2. Construct and validate a direct-sliced or augmented Latin hypercube in
   probability space.
3. Transform uniform LHS coordinates to truncated-normal physical inputs.
4. Run one OpenMC eigenvalue calculation per design point.
5. Extract reactor-physics QoI and Monte Carlo diagnostics.
6. Filter invalid/low-statistics samples without treating run settings as
   physical uncertain inputs.
7. Fit separate GP surrogates per QoI and optional PCE comparators.
8. Generate out-of-fold predictions and predictive-calibration diagnostics.
9. Apply a combined accuracy/calibration publication quality gate.
10. Propagate input uncertainty using the GP predictive mean as the primary
    UQ mode; keep GP predictive-uncertainty propagation separate.
11. Perform Sobol global SA and Morris screening for accepted QoI and the
    declared priority draft QoI; label every non-accepted priority result as
    provisional and keep it outside confirmatory inference and reliability.
12. Triangulate parameter rankings with Borgonovo delta, PAWN, RBD-FAST, RSA,
    and HSIC; compare raw OpenMC and surrogate rankings within a method/QoI.
13. Build campaign-level and matched-input poison comparisons.
14. Select auditable OpenMC statepoints and build reactor-physics diagnostics
    without treating one selected statepoint as a population UQ result.

## Interpretation boundary

The workflow can quantify prediction, uncertainty, sensitivity, and
limit-state metrics. It cannot by itself establish a universal physical
ranking of burnable-poison materials. Such claims require QoI-specific
trade-offs, uncertainty intervals, reactor-physics reasoning, and literature.
"""


def _workflow_algorithm() -> str:
    return """# Workflow algorithm

## Algorithm 1 — Campaign generation

1. Select `poison_type` from `none`, `gadolinia`, or `erbia`.
2. Load nominal values, truncation limits, and standard deviations.
3. Build either:
   - a two-slice direct LHS for a new campaign; or
   - a complementary augmented slice for a reconstructable legacy LHS.
4. Validate uniqueness, exact one-dimensional stratification, physical
   bounds, discrepancy, rank correlation, and nearest-neighbor spacing.
5. Assign a stable design ID and global iteration number.
6. Execute selected slices sequentially with resume protection.
7. Store one row per global iteration in the campaign results CSV.

## Algorithm 2 — OpenMC to QoI

1. Generate poison-specific materials and geometry.
2. Apply the centralized production run settings.
3. Run OpenMC and locate the final statepoint.
4. Read `k_eff`, fission, kappa-fission, heating-local, pin, hot-channel,
   leakage, and neutron-balance tallies.
5. Calculate the registered QoI.
6. Store Monte Carlo uncertainty and tally diagnostics separately from QoI.
7. Mark failures explicitly and preserve the global iteration identity.

## Algorithm 2a — Selected-state OpenMC diagnostics

1. Select each statepoint as nominal-nearest, exact matched-input, or a
   clearly labelled bounding state.
2. Extract entropy and generation-wise multiplication factor.
3. Compute batch means and the dynamic inactive boundary.
4. Estimate the late-inactive entropy slope with Theil–Sen regression.
5. Extract pin/axial power, hot channel, spectrum, group flux, neutron
   balance, and boundary leakage to compact CSV.
6. Record input rows and SHA-256 provenance in a manifest.
7. Generate English-captioned 600-dpi PNG and vector PDF figures under the
   appropriate Paper 1 or Paper 2 output directory.

## Algorithm 3 — Surrogate and validation

1. Load successful samples and the campaign sampling configuration.
2. Remove execution-control columns from the predictor set.
3. Fit one standardized-input GP per available physical QoI.
4. Use known heteroscedastic OpenMC observation noise for `k_eff`; otherwise
   fit a WhiteKernel observation-noise term.
5. Generate shuffled K-fold out-of-fold predictions.
6. Compute R2, RMSE, RMSE-to-Monte-Carlo-noise where available, standardized
   residuals, KS diagnostics, PIT, coverage, NLPD, and CRPS.
7. Evaluate directional batch holdout, repeated CV, and learning curves when
   their upstream tables are available.
8. Classify each QoI as accepted, conditional, rejected, or not available.

## Algorithm 4 — UQ, SA, and reliability

1. Propagate the prescribed inputs through the GP predictive mean.
2. Store this primary result under `05_uq/mean_only`.
3. If requested, propagate GP predictive uncertainty separately under
   `05_uq/with_gp_uncertainty` after calibration preflight.
4. Reuse mean-only mappings for Morris screening and Sobol variance-based SA.
5. Compare Morris `mu_star` ranking with Sobol `ST`; treat Morris `sigma` as
   an indication of nonlinearity and/or interaction, not interaction alone.
6. Add Delta, PAWN, RBD-FAST, RSA, and HSIC; audit raw--surrogate rankings and
   form consensus only from within-method percentile ranks.
7. Run reliability only for an engineering-defined limit state and a GP that
   passes the global-reliability quality gate.
   In the MC-first engine, evaluate independent input draws through a fixed
   GP mean, report event counts, signed margins and exact binomial bounds,
   then attempt optional FORM/SORM/Subset methods independently. A zero-event
   observation is not proof of zero probability. See RELIABILITY_FRAMING.md
   and RELIABILITY_SCREENING.csv for the actual execution and eligibility status.
8. Compare campaigns under:
   - campaign-level distributions; and
   - matched common inputs with poison concentration fixed at its nominal
     value in poisoned campaigns.
"""


def _openmc_model_document(
    setting_rows: list[dict[str, Any]],
    campaigns: dict[str, CampaignEvidence],
) -> str:
    case_rows = []
    for key in CASE_ORDER:
        sampling = campaigns[key].sampling
        case_rows.append(
            {
                "case": key,
                "poison_type": sampling["poison_type"],
                "nominal_poison_concentration_wt_percent": (
                    sampling.get("nominal", {}).get(
                        "poison_concentration", 0.0
                    )
                ),
                "sampled_parameters": len(sampling["parameter_names"]),
            }
        )
    return f"""# OpenMC model evidence

## Scope confirmed by the project

- Non-control-rod flexBP model.
- Beginning-of-life analysis.
- Soluble-boron-free model.
- Fixed operating conditions are recorded in `INPUT_PARAMETER_SPACE.csv`.

This file does not infer unrecorded dimensions, compositions, or boundary
conditions. Detailed geometry and material descriptions must be checked
against `SRC-BASE-MODEL` before being transferred to the manuscript.

## Reactor cases

{_markdown_table(case_rows, ["case", "poison_type", "nominal_poison_concentration_wt_percent", "sampled_parameters"])}

## Production settings

{_markdown_table(setting_rows, ["setting", "source_config_value", "none_observed", "gadolinia_observed", "erbia_observed", "execution_verification"])}

The source setting alone proves the current implementation. A claim about an
already executed campaign should additionally require matching values in the
result CSV or archived `settings.xml`.

## Tally-to-QoI traceability

See `QOI_DEFINITIONS.md`. The detailed tally construction is in
`SRC-BASE-MODEL`, while result extraction is in `SRC-RUN-LHS`.
"""


def _qoi_document(rows: list[dict[str, Any]]) -> str:
    return f"""# Quantities of interest

The table below separates implemented definitions from availability and
publication quality. `accepted` or `conditional` indicates surrogate status,
not physical importance.

{_markdown_table(rows, ["qoi", "label", "unit", "definition", "source", "none_availability", "gadolinia_availability", "erbia_availability"])}

Diagnostic columns such as hot-channel relative error and neutron
production-to-loss are not surrogate QoI. They support statistical or tally
consistency checks.
"""


def _surrogate_document(campaigns: dict[str, CampaignEvidence]) -> str:
    rows = []
    for key in CASE_ORDER:
        manifest = campaigns[key].training_manifest or {}
        rows.append(
            {
                "case": key,
                "parameters": manifest.get(
                    "parameters",
                    campaigns[key].sampling.get("parameter_names"),
                ),
                "outputs": manifest.get(
                    "outputs", _quality_outputs(campaigns[key])
                ),
                "cv_folds": manifest.get("cv_folds_requested"),
                "gp_restarts": manifest.get("gp_restarts"),
                "with_pce": manifest.get("with_pce"),
                "training_manifest_available": bool(
                    campaigns[key].training_manifest
                ),
            }
        )
    return f"""# Surrogate methods

## Gaussian process

The implementation standardizes input variables and fits a Gaussian process
with a constant kernel multiplied by an anisotropic Matern-5/2 kernel.
For `k_eff`, known per-sample OpenMC standard deviations are passed as
heteroscedastic observation variance. For QoI without a known per-sample
noise estimate, the GP includes a fitted WhiteKernel term.

## Cross-validation

Shuffled K-fold cross-validation produces one out-of-fold prediction for
every retained training sample. All predictive calibration diagnostics use
these OOF predictions rather than in-sample fitted values.

## Campaign training provenance

{_markdown_table(rows, ["case", "parameters", "outputs", "cv_folds", "gp_restarts", "with_pce", "training_manifest_available"])}

Missing training-manifest values must be confirmed from execution logs before
the corresponding hyperparameter is reported in the paper.
"""


def _validation_document(
    quality_rows: list[dict[str, Any]],
) -> str:
    return f"""# Validation and predictive calibration

## Predictive-mean accuracy

The workflow records fold-level RMSE and R2 summaries. For QoI with a known
OpenMC observation standard deviation, RMSE is additionally normalized by
the mean Monte Carlo noise.

## Predictive-distribution calibration

For each OOF sample:

`z_i = (y_i - yhat_i) / sigmahat_i`

The implementation reports the standardized-residual mean and standard
deviation, a nominal one-sample KS diagnostic against N(0,1), PIT values,
empirical coverage with Wilson intervals, NLPD, CRPS, and tail counts.
Because OOF residuals from multiple folds are not fully independent, the KS
p-value is not used alone.

## Quality summary

{_markdown_table(quality_rows, ["case", "output", "r2_mean", "rmse_mean", "rmse_over_mc_noise", "z_mean", "z_std", "ks_statistic", "ks_p_value_nominal", "coverage_95", "calibration_gate", "publication_status", "priority_qoi", "draft_included", "inference_eligible", "provisional", "improvement_required", "global_reliability_eligible"])}

The detailed gate reason remains available in `QUALITY_GATE_SUMMARY.csv`.
"""


def _uq_sa_reliability_document(
    campaigns: dict[str, CampaignEvidence],
    reliability_rows: list[dict[str, Any]],
) -> str:
    rows = []
    for key in CASE_ORDER:
        campaign = campaigns[key]
        draft_outputs = _draft_outputs(campaign)
        sobol_count = sum(
            (campaign.paths.sa_dir / f"sobol_{output}.csv").is_file()
            for output in draft_outputs
        )
        morris_count = sum(
            (campaign.paths.sa_dir / f"morris_{output}.csv").is_file()
            for output in draft_outputs
        )
        extra_counts = {
            method: sum(
                (
                    campaign.paths.sa_dir
                    / f"{method}_{source}_{output}.csv"
                ).is_file()
                for output in draft_outputs
                for source in ("raw", "surrogate")
            )
            for method in EXTRA_METHODS
        }
        rows.append(
            {
                "case": key,
                "uq_mode": (
                    campaign.uq_manifest.get("mode")
                    if campaign.uq_manifest
                    else None
                ),
                "uq_outputs": (
                    campaign.uq_manifest.get("outputs")
                    if campaign.uq_manifest
                    else []
                ),
                "uq_samples_per_output": (
                    campaign.uq_manifest.get("n_samples_per_output")
                    if campaign.uq_manifest
                    else None
                ),
                "sobol_files": sobol_count,
                "morris_files": morris_count,
                **{f"{method}_files": count for method, count in extra_counts.items()},
                "reliability_files": len(campaign.reliability),
            }
        )
    return f"""# UQ, sensitivity analysis, and reliability

## UQ modes

- `mean_only` propagates input uncertainty through the GP predictive mean.
  It is the primary physical-input UQ result and default mapping for SA.
- `with_gp_uncertainty` additionally samples GP predictive uncertainty. It
  must remain in a separate directory and requires calibration preflight.

## Campaign state

{_markdown_table(rows, ["case", "uq_mode", "uq_outputs", "uq_samples_per_output", "morris_files", "sobol_files", "delta_files", "pawn_files", "rbd_fast_files", "rsa_files", "hsic_files", "reliability_files"])}

## Sensitivity analysis

Sobol is the primary quantitative global SA method. Morris provides screening;
Borgonovo delta and PAWN provide moment-independent checks; RBD-FAST checks
first-order variance rankings; RSA targets output regions; and HSIC detects
general dependence. Raw OpenMC--surrogate rank agreement is reported for the
five complementary methods. Priority QoI may appear in the draft before the
accepted gate is reached, but they are marked provisional and cannot support
confirmatory inference or reliability. SA measures do not prove physical causality.

## Reliability comparability

{_markdown_table(reliability_rows, ["output", "cases_available", "all_three_cases_available", "identical_threshold_and_direction", "definitions"])}

Reliability results may be compared directly only when output, threshold,
direction, and quality eligibility are identical across cases.
"""


def _sensitivity_analysis_document(
    campaigns: dict[str, CampaignEvidence],
) -> str:
    """Ringkas triangulasi SA untuk scope draft dengan status eksplisit."""
    primary_rows: list[dict[str, Any]] = []
    extra_rows: list[dict[str, Any]] = []
    for key in CASE_ORDER:
        campaign = campaigns[key]
        outputs = _draft_outputs(campaign)
        morris = load_morris_collection(
            campaign.paths.sa_dir, outputs, case=key
        )
        sobol = load_sobol_collection(
            campaign.paths.sa_dir, outputs, case=key
        )
        agreement, _ = morris_sobol_agreement(
            morris, sobol, group_columns=("case",), top_k=3
        )
        for output in outputs:
            morris_rows = morris.loc[morris["output"] == output]
            sobol_rows = sobol.loc[sobol["output"] == output]
            agreement_rows = agreement.loc[agreement["output"] == output]
            record: dict[str, Any] = {
                "case": key,
                "output": output,
                "publication_status": campaign.quality.loc[
                    campaign.quality["output"] == output,
                    "publication_status",
                ].iloc[0],
                "inference_eligible": bool(
                    campaign.quality.loc[
                        campaign.quality["output"] == output,
                        "inference_eligible",
                    ].iloc[0]
                ),
                "provisional": bool(
                    campaign.quality.loc[
                        campaign.quality["output"] == output,
                        "provisional",
                    ].iloc[0]
                ),
                "morris_available": not morris_rows.empty,
                "sobol_available": not sobol_rows.empty,
                "top_morris_mu_star": (
                    morris_rows.iloc[0]["parameter"]
                    if not morris_rows.empty
                    else None
                ),
                "top_sobol_ST": (
                    sobol_rows.nlargest(1, "ST").iloc[0]["parameter"]
                    if not sobol_rows.empty
                    else None
                ),
                "spearman_rho_mu_star_vs_ST": None,
                "top_3_overlap_count": None,
                "morris_evidence_id": f"{_slug(key)}-MORRIS-RESULT",
                "sobol_evidence_id": f"{_slug(key)}-SOBOL-RESULT",
            }
            if not agreement_rows.empty:
                match = agreement_rows.iloc[0]
                record["spearman_rho_mu_star_vs_ST"] = match[
                    "spearman_rho_mu_star_vs_ST"
                ]
                record["top_3_overlap_count"] = match["top_k_overlap_count"]
            primary_rows.append(record)

        extra = load_extra_sa_collection(
            campaign.paths.sa_dir, outputs, case=key
        )
        extra_agreement, _ = raw_surrogate_agreement(
            extra, group_columns=("case",), top_k=3
        )
        for row in extra_agreement.itertuples():
            extra_rows.append(
                {
                    "case": key,
                    "output": row.output,
                    "publication_status": campaign.quality.loc[
                        campaign.quality["output"] == row.output,
                        "publication_status",
                    ].iloc[0],
                    "inference_eligible": bool(
                        campaign.quality.loc[
                            campaign.quality["output"] == row.output,
                            "inference_eligible",
                        ].iloc[0]
                    ),
                    "provisional": bool(
                        campaign.quality.loc[
                            campaign.quality["output"] == row.output,
                            "provisional",
                        ].iloc[0]
                    ),
                    "method": row.method_label,
                    "method_role": METHOD_ROLES[row.method],
                    "top_raw": row.top_raw,
                    "top_surrogate": row.top_surrogate,
                    "spearman_rho_raw_vs_surrogate": row.spearman_rho_raw_vs_surrogate,
                    "top_3_overlap_count": row.top_k_overlap_count,
                    "evidence_id": f"{_slug(key)}-{_slug(row.method)}-RESULT",
                }
            )

    return f"""# Sensitivity-analysis evidence

## Declared roles

- **Sobol** is the primary quantitative global sensitivity method. First-order
  and total-order indices attribute output variance under the prescribed input
  distributions.
- **Morris** is a screening and cross-method robustness diagnostic. `mu_star`
  ranks overall elementary-effect magnitude, while `sigma` may indicate
  nonlinearity and/or interactions.
- Morris `mu_star` is normalized within a QoI/campaign for cross-case plots.
  Raw `mu_star` values must not be compared across different QoI scales.
- Accepted supporting QoI and the five priority draft QoI appear below.
  Non-accepted priority rows are explicitly provisional and cannot support
  confirmatory inference or reliability.
- **Borgonovo delta** and **PAWN** are moment-independent distributional
  diagnostics; **RBD-FAST** checks first-order variance rankings; **RSA**
  identifies regional/tail drivers; and **HSIC** detects general dependence.
- Indices from different methods are not averaged numerically. Driver
  consensus uses within-method percentile ranks.
- Raw OpenMC--surrogate agreement is reported using Spearman correlation and
  top-three overlap within the same method, campaign, and QoI.

## Sobol--Morris evidence

{_markdown_table(primary_rows, ["case", "output", "publication_status", "inference_eligible", "provisional", "morris_available", "sobol_available", "top_morris_mu_star", "top_sobol_ST", "spearman_rho_mu_star_vs_ST", "top_3_overlap_count", "morris_evidence_id", "sobol_evidence_id"])}

## Complementary-method raw--surrogate evidence

{_markdown_table(extra_rows, ["case", "output", "publication_status", "inference_eligible", "provisional", "method", "method_role", "top_raw", "top_surrogate", "spearman_rho_raw_vs_surrogate", "top_3_overlap_count", "evidence_id"])}

Rank agreement supports robustness of parameter prioritization. Disagreement
is a diagnostic to investigate and may reflect Monte Carlo noise, finite
samples, surrogate error, nonlinear/nonmonotonic structure, or differences in
the sensitivity estimand. No SA method alone establishes physical causality.
"""


def _quality_gate_document(
    publication_config: dict[str, Any],
    campaigns: dict[str, CampaignEvidence],
) -> str:
    gates = publication_config["quality_gates"]
    calibration = gates.get("calibration", {})
    rows = [
        {"criterion": "accepted_r2_min", "value": gates["accepted_r2_min"]},
        {
            "criterion": "conditional_r2_min",
            "value": gates["conditional_r2_min"],
        },
    ]
    rows.extend(
        {"criterion": f"calibration.{name}", "value": value}
        for name, value in calibration.items()
    )
    counts = [
        {
            "case": key,
            **_status_counts(campaigns[key].quality),
        }
        for key in CASE_ORDER
    ]
    return f"""# Quality gates

These thresholds are transparent workflow criteria, not universal regulatory
acceptance limits.

## Configured thresholds

{_markdown_table(rows, ["criterion", "value"])}

## Classification rule

- `accepted`: R2 is at least the accepted threshold and calibration passes.
- `conditional`: R2 is at least the conditional threshold but either remains
  below accepted or calibration is failed/unavailable.
- `rejected`: R2 is below the conditional threshold.
- Global reliability and GP-uncertainty propagation require accepted R2 and
  passed calibration unless an explicitly recorded exploratory override is used.
- In draft stage, `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, and
  `total_ppf_fq` remain visible even when non-accepted. Such rows are marked
  `provisional`; visibility does not waive the quality gate or authorize a
  reliability calculation.

## Campaign counts

{_markdown_table(counts, ["case", "accepted", "conditional", "rejected", "not_available"])}
"""


def _software_provenance(
    campaigns: dict[str, CampaignEvidence],
    source_records: list[dict[str, Any]],
) -> str:
    campaign_rows = [
        {
            "case": key,
            "source_commit": campaigns[key].source_commit,
            "source_commit_status": (
                "recorded_optional"
                if campaigns[key].source_commit
                else "not_recorded_optional"
            ),
            "numerical_quality_impact": "none",
            "campaign_manifest_updated_at": campaigns[key].manifest.get(
                "updated_at"
            ),
            "campaign_root": str(campaigns[key].paths.campaign_root),
        }
        for key in CASE_ORDER
    ]
    source_rows = [
        {
            "evidence_id": record["evidence_id"],
            "relative_path": record["relative_path"],
            "sha256": record["sha256"],
        }
        for record in source_records
    ]
    return f"""# Software and data provenance

## Optional Git metadata

{_markdown_table(campaign_rows, ["case", "source_commit_status", "source_commit", "numerical_quality_impact", "campaign_manifest_updated_at", "campaign_root"])}

`source_commit` is optional version-control provenance. A missing value is not
a data-integrity defect, numerical-validity problem, quality-gate failure, or
publication blocker. It only means that exact commit-level reconstruction is
not available. Do not promote an absent optional commit to a critical audit
finding or `needs_confirmation` claim.

## Current source snapshot

{_markdown_table(source_rows, ["evidence_id", "relative_path", "sha256"])}

The hashes above identify the source used to build this context pack. They do
not retroactively identify the source used for older OpenMC production runs.
Numerical assessment instead relies on the archived OpenMC inputs, sampling
configuration, result-integrity checks, executed settings, and analysis
manifests. This distinction is optional reproducibility metadata and does not
weaken those numerical checks.
"""


def _reference_none_summary(campaign: CampaignEvidence) -> str:
    quality = [
        {
            "output": row.output,
            "r2_mean": getattr(row, "r2_mean", None),
            "calibration_gate": getattr(row, "calibration_gate", None),
            "publication_status": row.publication_status,
            "global_reliability_eligible": getattr(
                row, "global_reliability_eligible", None
            ),
        }
        for row in campaign.quality.itertuples()
    ]
    return f"""# Paper 1 reference campaign: none

## Dataset

- Campaign root: `{campaign.paths.campaign_root}`
- Result rows: `{campaign.results_summary.get("rows")}`
- Status counts: `{json.dumps(campaign.results_summary.get("status_counts", {}), sort_keys=True)}`
- Sampling batches: `{json.dumps(campaign.results_summary.get("sampling_batch_counts", {}), sort_keys=True)}`
- Sampled parameters: `{len(campaign.sampling["parameter_names"])}`
- UQ mode: `{campaign.uq_manifest.get("mode") if campaign.uq_manifest else "NEEDS_CONFIRMATION"}`

## Surrogate quality

{_markdown_table(quality, ["output", "r2_mean", "calibration_gate", "publication_status", "global_reliability_eligible"])}

## Permitted use

Use this campaign to demonstrate data integrity, GP/PCE construction,
out-of-fold validation, calibration diagnostics, learning behavior, UQ, and
SA. Do not conceal rejected QoI; report them as quality findings.
"""


def _two_case_summary(
    campaigns: dict[str, CampaignEvidence],
    shared: list[str],
    mismatches: list[dict[str, Any]],
) -> str:
    accepted = _common_outputs(
        campaigns, ("none", "gadolinia"), {"accepted"}
    )
    rows = _campaign_overview_rows(campaigns)
    rows = [row for row in rows if row["case"] in {"none", "gadolinia"}]
    return f"""# Paper 1 two-case summary: none versus gadolinia

## Campaign overview

{_markdown_table(rows, ["case", "sampled_parameter_count", "results_rows", "successful_rows", "failed_rows", "quality_status_counts", "uq_mode"])}

## Matched-input eligibility

- Shared fabrication parameters: `{", ".join(shared)}`
- Distribution mismatches: `{len(mismatches)}`
- QoI accepted in both campaigns: `{", ".join(accepted)}`

{_markdown_table(mismatches, ["parameter", "field", "reference_case", "comparison_case", "reference_value", "comparison_value"])}

Campaign-level comparisons retain each campaign's prescribed uncertainty
distribution. Matched-input comparisons evaluate both accepted GP models on
the shared reference inputs while holding gadolinia concentration at its
nominal value. These are distinct estimands and must not be merged in prose.
"""


def _three_case_summary(
    campaigns: dict[str, CampaignEvidence],
    shared: list[str],
    mismatches: list[dict[str, Any]],
    reliability_rows: list[dict[str, Any]],
) -> str:
    accepted = _common_outputs(campaigns, CASE_ORDER, {"accepted"})
    return f"""# Paper 2 three-case summary

## Campaign overview

{_markdown_table(_campaign_overview_rows(campaigns), ["case", "sampled_parameter_count", "results_rows", "successful_rows", "failed_rows", "quality_status_counts", "uq_mode", "reliability_files"])}

## Common comparison domain

- Shared fabrication parameters: `{", ".join(shared)}`
- Distribution mismatches: `{len(mismatches)}`
- QoI accepted in all three campaigns: `{", ".join(accepted)}`

{_markdown_table(mismatches, ["parameter", "field", "reference_case", "comparison_case", "reference_value", "comparison_value"])}

## Reliability

{_markdown_table(reliability_rows, ["output", "cases_available", "all_three_cases_available", "identical_threshold_and_direction", "definitions"])}

The application paper should present individual campaign results before the
three-case comparison. Campaign-level and matched-input comparisons answer
different questions and must remain visually and textually separated.
"""


def _context_readme(warnings: list[str]) -> str:
    warning_text = (
        "\n".join(f"- {warning}" for warning in warnings)
        if warnings
        else "- No warnings."
    )
    return f"""# Paper context package

Generated: `{jakarta_timestamp()}`

This directory is a compact, source-grounded context package for manuscript
writing. It contains no OpenMC statepoint and no trained-model binary.

## Upload to manuscript project 1

Upload:

- every file in `common/`;
- every file in `paper_1_methodology/`;
- this `README.md`;
- `context_manifest.json`.

## Upload to manuscript project 2

Upload:

- every file in `common/`;
- every file in `paper_2_application/`;
- this `README.md`;
- `context_manifest.json`.

Do not treat a Markdown summary as more authoritative than its referenced
campaign artifact. Resolve all `needs_confirmation` claims before drafting.

## Warnings

{warning_text}
"""


def build_paper_context(
    *,
    roots: dict[str, str | Path],
    output_dir: str | Path,
    publication_config_path: str | Path = DEFAULT_PUBLICATION_CONFIG,
    allow_incomplete: bool = False,
) -> dict[str, Any]:
    """Bangun paket common, Paper 1, dan Paper 2."""
    if set(roots) != set(CASE_ORDER):
        raise ValueError(
            "roots harus mempunyai tepat tiga key: none, gadolinia, erbia."
        )
    resolved_roots = {
        key: Path(roots[key]).expanduser().resolve() for key in CASE_ORDER
    }
    reverse_roots: dict[Path, list[str]] = {}
    for key, root in resolved_roots.items():
        reverse_roots.setdefault(root, []).append(key)
    duplicates = {
        root: keys for root, keys in reverse_roots.items() if len(keys) > 1
    }
    if duplicates:
        detail = "; ".join(
            f"{', '.join(keys)} -> {root}" for root, keys in duplicates.items()
        )
        raise ValueError(
            "Campaign root harus berbeda untuk tiap poison. Ditemukan root "
            f"duplikat ({detail}). Periksa apakah NONE_ROOT, GD_ROOT, dan "
            "ER_ROOT sudah didefinisikan pada shell aktif."
        )

    missing_roots = [
        (key, root) for key, root in resolved_roots.items() if not root.is_dir()
    ]
    if missing_roots:
        detail = "\n".join(f"- {key}: {root}" for key, root in missing_roots)
        raise FileNotFoundError(
            "Preflight Paper Context gagal: campaign root tidak ditemukan:\n"
            f"{detail}\nPeriksa nilai NONE_ROOT, GD_ROOT, dan ER_ROOT pada "
            "shell aktif sebelum menjalankan generator."
        )

    missing_manifests = [
        (key, root / "campaign_manifest.json")
        for key, root in resolved_roots.items()
        if not (root / "campaign_manifest.json").is_file()
    ]
    if missing_manifests and not allow_incomplete:
        missing_text = "\n".join(
            f"- {key}: {path}" for key, path in missing_manifests
        )
        repair_text = (
            "Cocokkan root tiap case dalam config/campaigns.json, lalu: "
            "python3 -m workflow prepare\n"
            "Untuk input yang belum diimpor sebagai symlink, gunakan workflow import dahulu."
        )
        raise FileNotFoundError(
            "Preflight Paper Context gagal: manifest campaign canonical belum "
            f"lengkap:\n{missing_text}\n\n"
            "Pastikan ketiga root di atas benar. Untuk campaign centralized "
            "lama yang root-nya sudah benar, jalankan dari root project:\n"
            f"{repair_text}\n\n"
            "Perintah ini hanya membuat/memperbarui struktur dan metadata; "
            "tidak menjalankan ulang OpenMC."
        )
    output_dir = Path(output_dir).expanduser().resolve()
    publication_config_path = (
        Path(publication_config_path).expanduser().resolve()
    )
    publication_config = _read_json(publication_config_path)

    campaigns = {
        key: load_campaign_evidence(
            key,
            resolved_roots[key],
            publication_config,
            allow_incomplete=allow_incomplete,
        )
        for key in CASE_ORDER
    }
    warnings = [
        f"{key}: {warning}"
        for key in CASE_ORDER
        for warning in campaigns[key].warnings
    ]
    source_records = _source_artifacts(publication_config_path)
    missing_source = [
        record["evidence_id"]
        for record in source_records
        if not record["exists"]
    ]
    if missing_source:
        raise FileNotFoundError(
            "Source evidence tidak lengkap: " + ", ".join(missing_source)
        )

    campaign_rows = _campaign_overview_rows(campaigns)
    parameter_rows = _parameter_rows(campaigns)
    qoi_rows = _qoi_rows(campaigns)
    quality_rows = _quality_rows(campaigns)
    setting_rows = _openmc_setting_rows(campaigns)
    reliability_rows = _reliability_comparability(campaigns)
    p1_shared, p1_mismatches = _shared_parameter_comparison(
        campaigns, ("none", "gadolinia")
    )
    p2_shared, p2_mismatches = _shared_parameter_comparison(
        campaigns, CASE_ORDER
    )
    p1_claims = _paper_1_claims(
        campaigns, p1_shared, p1_mismatches, publication_config
    )
    p2_claims = _paper_2_claims(
        campaigns,
        p2_shared,
        p2_mismatches,
        reliability_rows,
        publication_config,
    )
    p1_catalog = _figure_catalog(
        campaigns,
        paper="paper_1_methodology",
        publication_config=publication_config,
    )
    p2_catalog = _figure_catalog(
        campaigns,
        paper="paper_2_application",
        publication_config=publication_config,
    )

    common = output_dir / "common"
    paper_1 = output_dir / "paper_1_methodology"
    paper_2 = output_dir / "paper_2_application"
    for directory in (common, paper_1, paper_2):
        directory.mkdir(parents=True, exist_ok=True)

    all_artifacts = source_records + [
        artifact
        for key in CASE_ORDER
        for artifact in campaigns[key].artifacts
    ]
    inventory_columns = [
        "evidence_id",
        "scope",
        "role",
        "required",
        "exists",
        "relative_path",
        "absolute_path",
        "size_bytes",
        "sha256",
        "note",
    ]
    _write_csv(
        common / "EVIDENCE_INVENTORY.csv",
        all_artifacts,
        inventory_columns,
    )
    _write_csv(
        common / "INPUT_PARAMETER_SPACE.csv",
        parameter_rows,
        [
            "case",
            "parameter",
            "label",
            "role",
            "sampled",
            "distribution",
            "nominal",
            "standard_deviation",
            "lower_bound",
            "upper_bound",
            "unit",
            "definition_consistent_across_present_cases",
            "evidence_id",
            "verification_status",
        ],
    )
    _write_csv(
        common / "QUALITY_GATE_SUMMARY.csv",
        quality_rows,
        [
            "case",
            "output",
            "r2_mean",
            "r2_std",
            "rmse_mean",
            "rmse_std",
            "rmse_over_mc_noise",
            "z_mean",
            "z_std",
            "ks_statistic",
            "ks_p_value_nominal",
            "coverage_95",
            "calibration_gate",
            "publication_status",
            "priority_qoi",
            "draft_included",
            "inference_eligible",
            "provisional",
            "improvement_required",
            "publication_scope",
            "global_reliability_eligible",
            "gate_reason",
            "evidence_id",
        ],
    )

    _write_text(
        common / "PROJECT_OVERVIEW.md",
        _project_overview(campaign_rows, warnings),
    )
    _write_text(common / "METHODOLOGY_MASTER.md", _methodology_master())
    _write_text(common / "WORKFLOW_ALGORITHM.md", _workflow_algorithm())
    _write_text(
        common / "OPENMC_MODEL.md",
        _openmc_model_document(setting_rows, campaigns),
    )
    _write_text(common / "QOI_DEFINITIONS.md", _qoi_document(qoi_rows))
    _write_text(
        common / "SURROGATE_METHODS.md",
        _surrogate_document(campaigns),
    )
    _write_text(
        common / "VALIDATION_AND_CALIBRATION.md",
        _validation_document(quality_rows),
    )
    _write_text(
        common / "UQ_SA_RELIABILITY.md",
        _uq_sa_reliability_document(campaigns, reliability_rows),
    )
    _write_text(
        common / "SENSITIVITY_ANALYSIS.md",
        _sensitivity_analysis_document(campaigns),
    )
    _write_text(
        common / "QUALITY_GATES.md",
        _quality_gate_document(publication_config, campaigns),
    )
    _write_text(
        common / "SOFTWARE_PROVENANCE.md",
        _software_provenance(campaigns, source_records),
    )

    _write_text(
        paper_1 / "REFERENCE_NONE_SUMMARY.md",
        _reference_none_summary(campaigns["none"]),
    )
    _write_text(
        paper_1 / "NONE_VS_GADOLINIA_SUMMARY.md",
        _two_case_summary(campaigns, p1_shared, p1_mismatches),
    )
    _write_csv(
        paper_1 / "CLAIM_EVIDENCE_MATRIX.csv",
        p1_claims,
        [
            "claim_id",
            "manuscript_section",
            "proposed_claim",
            "evidence_ids",
            "verification_method",
            "status",
            "notes",
        ],
    )
    _write_csv(
        paper_1 / "FIGURE_TABLE_CATALOG.csv",
        p1_catalog,
        [
            "artifact_id",
            "paper",
            "scope",
            "case",
            "qoi",
            "artifact_kind",
            "english_title_or_caption",
            "expected_output",
            "generator",
            "readiness",
            "readiness_reason",
        ],
    )

    _write_text(
        paper_2 / "THREE_CASE_SUMMARY.md",
        _three_case_summary(
            campaigns,
            p2_shared,
            p2_mismatches,
            reliability_rows,
        ),
    )
    _write_csv(
        paper_2 / "CLAIM_EVIDENCE_MATRIX.csv",
        p2_claims,
        [
            "claim_id",
            "manuscript_section",
            "proposed_claim",
            "evidence_ids",
            "verification_method",
            "status",
            "notes",
        ],
    )
    _write_csv(
        paper_2 / "FIGURE_TABLE_CATALOG.csv",
        p2_catalog,
        [
            "artifact_id",
            "paper",
            "scope",
            "case",
            "qoi",
            "artifact_kind",
            "english_title_or_caption",
            "expected_output",
            "generator",
            "readiness",
            "readiness_reason",
        ],
    )
    _write_text(output_dir / "README.md", _context_readme(warnings))

    from publication.reliability_evidence import write_context
    write_context(resolved_roots, output_dir)

    generated_files = sorted(
        path.relative_to(output_dir).as_posix()
        for path in output_dir.rglob("*")
        if path.is_file() and path.name != "context_manifest.json"
    )
    manifest = {
        "schema_version": 1,
        "generated_at": jakarta_timestamp(),
        "generator": "publication.build_paper_context",
        "output_dir": str(output_dir),
        "allow_incomplete": allow_incomplete,
        "publication_config": str(publication_config_path),
        "publication_stage": publication_stage(publication_config),
        "priority_qoi": priority_qoi(publication_config),
        "campaigns": {
            key: {
                "root": str(campaigns[key].paths.campaign_root),
                "poison_type": campaigns[key].sampling["poison_type"],
                "results_rows": campaigns[key].results_summary.get("rows"),
                "source_commit": campaigns[key].source_commit,
                "source_commit_status": (
                    "recorded_optional"
                    if campaigns[key].source_commit
                    else "not_recorded_optional"
                ),
                "source_commit_required": False,
                "source_commit_numerical_quality_impact": "none",
                "warnings": campaigns[key].warnings,
            }
            for key in CASE_ORDER
        },
        "paper_1": {
            "reference_case": "none",
            "comparison_cases": ["none", "gadolinia"],
            "shared_parameters": p1_shared,
            "shared_parameter_mismatches": p1_mismatches,
            "common_accepted_outputs": _common_outputs(
                campaigns, ("none", "gadolinia"), {"accepted"}
            ),
            "draft_included_outputs": _common_draft_context(
                campaigns, ("none", "gadolinia"), publication_config
            ),
        },
        "paper_2": {
            "cases": list(CASE_ORDER),
            "shared_parameters": p2_shared,
            "shared_parameter_mismatches": p2_mismatches,
            "common_accepted_outputs": _common_outputs(
                campaigns, CASE_ORDER, {"accepted"}
            ),
            "draft_included_outputs": _common_draft_context(
                campaigns, CASE_ORDER, publication_config
            ),
        },
        "warnings": warnings,
        "generated_files": generated_files,
    }
    manifest_path = output_dir / "context_manifest.json"
    manifest_path.write_text(
        json.dumps(_jsonable(manifest), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--none-root", required=True, type=Path)
    parser.add_argument("--gadolinia-root", required=True, type=Path)
    parser.add_argument("--erbia-root", required=True, type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Default: publication_results/paper_context",
    )
    parser.add_argument(
        "--publication-config",
        type=Path,
        default=DEFAULT_PUBLICATION_CONFIG,
    )
    parser.add_argument(
        "--allow-incomplete",
        action="store_true",
        help=(
            "Tetap buat paket jika manifest/CSV/CV/UQ inti belum lengkap. "
            "Kekurangan dicatat sebagai warning dan needs_confirmation."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    manifest = build_paper_context(
        roots={
            "none": args.none_root,
            "gadolinia": args.gadolinia_root,
            "erbia": args.erbia_root,
        },
        output_dir=args.output_dir,
        publication_config_path=args.publication_config,
        allow_incomplete=args.allow_incomplete,
    )
    print(
        "[SUKSES] Paper context dibuat di "
        f"{Path(manifest['output_dir']).resolve()}"
    )
    print(
        "[INFO] Common accepted QoI Paper 1: "
        + ", ".join(manifest["paper_1"]["common_accepted_outputs"])
    )
    print(
        "[INFO] Common accepted QoI Paper 2: "
        + ", ".join(manifest["paper_2"]["common_accepted_outputs"])
    )
    if manifest["warnings"]:
        print(f"[PERINGATAN] {len(manifest['warnings'])} warning; periksa README.md.")


if __name__ == "__main__":
    main()
