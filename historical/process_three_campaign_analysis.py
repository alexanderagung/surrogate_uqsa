#!/usr/bin/env python3
# Last updated: 2026-08-31 19:56:00 WIB

"""Orkestrasi Langkah 7--12 untuk none, gadolinia, dan erbia.

Path campaign ditetapkan secara kanonik. Eksekusi stage-major, sequential,
fail-fast, dan mempunyai marker berbasis command+evidence untuk ``--resume``.
Tidak ada model atau dataset yang digabung antar-poison.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shlex
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from process_centralized_campaigns import CentralizedPipeline
from surrogate.config import OUTPUT_NAMES


SCHEMA_VERSION = 1
CASES = {
    "none": ("none_direct_n2000", "none_direct_sliced_n2000"),
    "gadolinia": (
        "gadolinia_10wt_direct_n2000",
        "gadolinia_10wt_direct_sliced_n2000",
    ),
    "erbia": (
        "erbia_10wt_direct_n2000",
        "erbia_10wt_direct_sliced_n2000",
    ),
}
STAGES = (
    "lhs",
    "validation",
    "training",
    "uq_mean",
    "uq_gp",
    "morris",
    "sobol_gp",
    "sobol_pce",
    "extra_sa",
    "hsic",
    "reliability",
    "report",
)
PHASES = {
    "pretrain": ("lhs", "validation"),
    "training": ("training",),
    "uq_sa": (
        "uq_mean",
        "uq_gp",
        "morris",
        "sobol_gp",
        "sobol_pce",
        "extra_sa",
        "hsic",
    ),
    "reliability": ("reliability",),
    "report": ("report",),
    "all": STAGES,
}
STAGE_NUMBERS = {
    "lhs": "07",
    "validation": "08",
    "training": "09",
    "uq_mean": "10a",
    "uq_gp": "10b",
    "morris": "10c",
    "sobol_gp": "10d",
    "sobol_pce": "10e",
    "extra_sa": "10f",
    "hsic": "10g",
    "reliability": "11",
    "report": "12",
}
STAGE_DEPENDENCIES = {
    "uq_mean": ("training",),
    "uq_gp": ("training",),
    "morris": ("training",),
    "sobol_gp": ("training",),
    "sobol_pce": ("training",),
    "extra_sa": ("training", "uq_mean"),
    "hsic": ("training", "uq_mean"),
    "reliability": ("training",),
    "report": (
        "validation", "training", "uq_mean", "morris", "sobol_gp",
        "sobol_pce", "extra_sa", "hsic", "reliability",
    ),
}


def now_wib() -> str:
    return datetime.now(ZoneInfo("Asia/Jakarta")).isoformat(timespec="seconds")


def atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def nonempty(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def file_fingerprint(path: Path) -> dict | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"size": path.stat().st_size, "sha256": digest.hexdigest()}


def default_config() -> dict:
    return {
        "schema_version": SCHEMA_VERSION,
        "seed": 20260714,
        "expected_samples": 2000,
        "validation": {
            "models": ["gp", "pce"],
            "cv_folds": 5,
            "repeats": 3,
            "gp_restarts": 1,
            "pce_order": 2,
            "common_samples": 10000,
            "learning_sizes": "250,500,1000,1500,2000",
        },
        "training": {
            "cv_folds": 5,
            "gp_restarts": 2,
            "with_pce": True,
            "pce_order": 2,
            "jobs": -1,
        },
        "uq": {"n_samples": 50000, "jobs": -1, "eligible_only_mode_b": True},
        "sa": {
            "jobs": -1,
            "morris_trajectories": 100,
            "morris_num_levels": 4,
            "sobol_n_base": 1024,
            "sobol_pce_n_base_fallback": 2048,
            "extra_n_samples": 20000,
            "hsic_max_n": 2000,
        },
        "reliability": {
            "limits": [],
            "solver": "cobyla",
            "max_iterations": 2000,
            "max_calls": 5000,
            "constraint_error": 0.0001,
            "subset_sampling": True,
        },
    }


def validate_config(config: dict) -> dict:
    if not isinstance(config, dict):
        raise ValueError("Konfigurasi analysis pipeline harus berupa object JSON")
    if config.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("schema_version analysis pipeline tidak didukung")
    if int(config.get("expected_samples", 0)) < 1:
        raise ValueError("expected_samples harus positif")
    if not isinstance(config.get("seed"), int):
        raise ValueError("seed harus integer")

    required_keys = {
        "validation": {
            "models", "cv_folds", "repeats", "gp_restarts", "pce_order",
            "common_samples", "learning_sizes",
        },
        "training": {"cv_folds", "gp_restarts", "with_pce", "pce_order", "jobs"},
        "uq": {"n_samples", "jobs", "eligible_only_mode_b"},
        "sa": {
            "jobs", "morris_trajectories", "morris_num_levels", "sobol_n_base",
            "sobol_pce_n_base_fallback", "extra_n_samples", "hsic_max_n",
        },
        "reliability": {
            "limits", "solver", "max_iterations", "max_calls",
            "constraint_error", "subset_sampling",
        },
    }
    for section, keys in required_keys.items():
        value = config.get(section)
        if not isinstance(value, dict):
            raise ValueError(f"{section} harus berupa object JSON")
        missing = sorted(keys - value.keys())
        if missing:
            raise ValueError(f"{section} tidak memiliki field: {', '.join(missing)}")

    models = config["validation"]["models"]
    if not isinstance(models, list) or not models or not set(models) <= {"gp", "pce"}:
        raise ValueError("validation.models harus list nonkosong berisi gp/pce")
    if len(models) != len(set(models)):
        raise ValueError("validation.models tidak boleh duplikat")
    if not isinstance(config["validation"]["learning_sizes"], str):
        raise ValueError("validation.learning_sizes harus string dipisahkan koma")
    for section, keys in {
        "validation": ("cv_folds", "repeats", "common_samples"),
        "training": ("cv_folds", "pce_order"),
        "uq": ("n_samples",),
        "sa": (
            "morris_trajectories", "morris_num_levels", "sobol_n_base",
            "sobol_pce_n_base_fallback", "extra_n_samples", "hsic_max_n",
        ),
        "reliability": ("max_iterations", "max_calls"),
    }.items():
        for key in keys:
            value = config[section][key]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f"{section}.{key} harus integer positif")
    if not isinstance(config["validation"]["pce_order"], int) or config["validation"]["pce_order"] < 1:
        raise ValueError("validation.pce_order harus integer positif")
    for section in ("validation", "training"):
        if not isinstance(config[section]["gp_restarts"], int) or config[section]["gp_restarts"] < 0:
            raise ValueError(f"{section}.gp_restarts harus integer nonnegatif")
    for section, key in (
        ("training", "with_pce"), ("uq", "eligible_only_mode_b"),
        ("reliability", "subset_sampling"),
    ):
        if not isinstance(config[section][key], bool):
            raise ValueError(f"{section}.{key} harus boolean")
    for section in ("training", "uq", "sa"):
        jobs = config[section]["jobs"]
        if not isinstance(jobs, int) or isinstance(jobs, bool) or jobs == 0 or jobs < -1:
            raise ValueError(f"{section}.jobs harus -1 atau integer positif")
    if config["reliability"]["solver"] not in {"cobyla", "abdo_rackwitz"}:
        raise ValueError("reliability.solver harus cobyla/abdo_rackwitz")
    constraint_error = config["reliability"]["constraint_error"]
    if (
        not isinstance(constraint_error, (int, float))
        or isinstance(constraint_error, bool)
        or not math.isfinite(constraint_error)
        or constraint_error <= 0
    ):
        raise ValueError("reliability.constraint_error harus finite dan positif")

    limits = config["reliability"]["limits"]
    if not isinstance(limits, list):
        raise ValueError("reliability.limits harus list")
    seen = set()
    for index, row in enumerate(limits):
        output = row.get("output") if isinstance(row, dict) else None
        threshold = row.get("threshold") if isinstance(row, dict) else None
        direction = row.get("direction") if isinstance(row, dict) else None
        if not output or output in seen:
            raise ValueError(
                f"reliability limit #{index + 1}: output kosong/duplikat"
            )
        seen.add(output)
        if output not in OUTPUT_NAMES:
            raise ValueError(
                f"reliability limit {output}: QoI tidak dikenal; pilih dari {OUTPUT_NAMES}"
            )
        if (
            not isinstance(threshold, (int, float))
            or isinstance(threshold, bool)
            or not math.isfinite(threshold)
        ):
            raise ValueError(
                f"reliability limit {output}: threshold harus finite"
            )
        if direction not in {"greater", "less"}:
            raise ValueError(
                f"reliability limit {output}: direction harus greater/less"
            )
    return config


def load_config(project: Path, requested: Path | None) -> tuple[dict, Path]:
    if requested is not None:
        path = requested.expanduser().resolve()
    else:
        private = project / "analysis_pipeline_config.json"
        path = private if private.is_file() else project / "analysis_pipeline_config.example.json"
    if not path.is_file():
        return validate_config(default_config()), path
    payload = json.loads(path.read_text(encoding="utf-8"))
    return validate_config(payload), path


def config_sha256(config: dict) -> str:
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def stage_config(stage: str, config: dict) -> dict:
    """Ambil hanya konfigurasi yang benar-benar memengaruhi suatu stage.

    Fingerprint per-stage mencegah perubahan limit reliability membuat marker
    LHS, validasi, atau training yang masih sah menjadi invalid.
    """
    payload = {"schema_version": config["schema_version"]}
    if stage == "lhs":
        payload["expected_samples"] = config["expected_samples"]
    elif stage == "validation":
        payload.update(seed=config["seed"], validation=config["validation"])
    elif stage == "training":
        payload["training"] = config["training"]
    elif stage in {"uq_mean", "uq_gp"}:
        payload.update(seed=config["seed"], uq=config["uq"])
    elif stage in {"morris", "sobol_gp", "sobol_pce", "extra_sa", "hsic"}:
        payload.update(seed=config["seed"], sa=config["sa"])
        if stage == "sobol_pce":
            payload["with_pce"] = config["training"]["with_pce"]
    elif stage == "reliability":
        payload.update(seed=config["seed"], reliability=config["reliability"])
    elif stage != "report":
        raise ValueError(f"Stage tidak dikenali: {stage}")
    return payload


def stage_config_sha256(stage: str, config: dict) -> str:
    return config_sha256(stage_config(stage, config))


def select_stages(phases: list[str] | None, stages: list[str] | None) -> list[str]:
    if phases and stages:
        raise ValueError("Gunakan --phase atau --stage, bukan keduanya")
    if stages:
        requested = set(stages)
    else:
        requested = {
            stage for phase in (phases or ["pretrain"]) for stage in PHASES[phase]
        }
    return [stage for stage in STAGES if stage in requested]


class AnalysisPipeline:
    def __init__(self, project: Path, config: dict, *, dry_run: bool = False):
        self.project = project.resolve()
        self.config = config
        self.dry_run = dry_run
        self.python = sys.executable

    def paths(self, case: str) -> dict[str, Path]:
        tag, design = CASES[case]
        campaign = self.project / "campaign_results" / tag
        return {
            "tag": Path(tag),
            "design_name": Path(design),
            "campaign": campaign,
            "design": campaign / "00_design" / f"{design}.csv",
            "runs": campaign / "01_openmc" / "results",
            "results": campaign / "01_openmc" / "results" / "lhs_sensitivity_results_postprocessed.csv",
            "lhs": campaign / "02_lhs_analysis",
            "models": campaign / "03_surrogate" / "models",
            "cv": campaign / "03_surrogate" / "cv",
            "validation": campaign / "04_validation",
            "uq_mean": campaign / "05_uq" / "mean_only",
            "uq_gp": campaign / "05_uq" / "with_gp_uncertainty",
            "sa": campaign / "06_sa" / "results",
            "reliability": campaign / "07_reliability",
            "report": campaign / "08_report",
            "logs": campaign / "09_logs" / "analysis_pipeline",
            "markers": campaign / "09_logs" / "analysis_pipeline" / "status",
        }

    def training_manifest(self, case: str) -> dict | None:
        return read_json(self.paths(case)["models"] / "training_manifest.json")

    def trained_outputs(self, case: str, prefix: str = "gp") -> list[str]:
        paths = self.paths(case)
        manifest = self.training_manifest(case) or {}
        return [
            output
            for output in manifest.get("outputs", [])
            if (paths["models"] / f"{prefix}_{output}.joblib").is_file()
        ]

    def eligible_mode_b_outputs(self, case: str) -> list[str]:
        paths = self.paths(case)
        outputs = self.trained_outputs(case, "gp")
        if not outputs:
            return []
        from publication.quality_gates import preferred_gp_quality

        quality_config = json.loads(
            (self.project / "publication" / "publication_config.json").read_text(
                encoding="utf-8"
            )
        )
        quality = preferred_gp_quality(paths["cv"], quality_config)
        eligible = set(
            quality.loc[quality["probabilistic_uq_eligible"], "output"].astype(str)
        )
        return [output for output in outputs if output in eligible]

    def selected_mode_b_outputs(self, case: str) -> list[str]:
        if self.config["uq"]["eligible_only_mode_b"]:
            return self.eligible_mode_b_outputs(case)
        return self.trained_outputs(case, "gp")

    def marker_path(self, case: str, stage: str) -> Path:
        return self.paths(case)["markers"] / f"{stage}.json"

    def input_fingerprints(self, case: str, stage: str) -> dict:
        """Fingerprint data langsung dan marker upstream suatu stage."""
        p = self.paths(case)
        direct: list[Path] = []
        if stage in {"lhs", "training"}:
            direct = [p["results"], p["runs"] / "sampling_config.json"]
        elif stage == "validation":
            direct = [p["results"], p["design"]]
        elif stage in {"uq_gp", "reliability"}:
            direct = [self.project / "publication" / "publication_config.json"]
        elif stage == "report":
            direct = [p["results"]]
        fingerprints = {
            "files": {
                str(path.relative_to(self.project)): file_fingerprint(path)
                for path in direct
            },
            "stage_markers": {
                dependency: file_fingerprint(self.marker_path(case, dependency))
                for dependency in STAGE_DEPENDENCIES.get(stage, ())
            },
        }
        return fingerprints

    def commands(self, case: str, stage: str) -> list[list[str]]:
        p = self.paths(case)
        seed = str(self.config["seed"])
        validation = self.config["validation"]
        training = self.config["training"]
        uq = self.config["uq"]
        sa = self.config["sa"]
        if stage == "lhs":
            return [[
                self.python, str(self.project / "analyze_lhs_uq_results.py"),
                "--poison-type", case, "--results-csv", str(p["results"]),
                "--output-dir", str(p["lhs"]),
            ]]
        if stage == "validation":
            return [[
                self.python, "-m", "surrogate.validate_augmentation",
                "--results-csv", str(p["results"]), "--design-file", str(p["design"]),
                "--output-dir", str(p["validation"]), "--models", *validation["models"],
                "--cv-folds", str(validation["cv_folds"]), "--repeats", str(validation["repeats"]),
                "--gp-restarts", str(validation["gp_restarts"]), "--pce-order", str(validation["pce_order"]),
                "--common-samples", str(validation["common_samples"]),
                "--learning-sizes", str(validation["learning_sizes"]), "--seed", seed,
            ]]
        if stage == "training":
            command = [
                self.python, "-m", "surrogate.train_surrogates", "--poison-type", case,
                "--results-csv", str(p["results"]), "--models-dir", str(p["models"]),
                "--cv-dir", str(p["cv"]), "--cv-folds", str(training["cv_folds"]),
                "--gp-restarts", str(training["gp_restarts"]), "--pce-order", str(training["pce_order"]),
                "-j", str(training["jobs"]),
            ]
            if training["with_pce"]:
                command.append("--with-pce")
            return [command]
        if stage in {"uq_mean", "uq_gp"}:
            output_dir = p[stage]
            command = [
                self.python, "-m", "surrogate.run_uq_propagation", "--poison-type", case,
                "--models-dir", str(p["models"]), "--output-dir", str(output_dir),
                "--n-samples", str(uq["n_samples"]), "--seed", seed, "-j", str(uq["jobs"]),
            ]
            if stage == "uq_gp":
                command += ["--cv-dir", str(p["cv"]), "--include-surrogate-uncertainty"]
                selected = self.selected_mode_b_outputs(case)
                if selected:
                    command += ["--outputs", *selected]
            return [command]
        common_sa = ["--poison-type", case, "--models-dir", str(p["models"]), "--output-dir", str(p["sa"]), "--seed", seed, "-j", str(sa["jobs"])]
        if stage == "morris":
            return [[self.python, "-m", "surrogate.run_morris", *common_sa, "--trajectories", str(sa["morris_trajectories"]), "--num-levels", str(sa["morris_num_levels"])]]
        if stage == "sobol_gp":
            return [[self.python, "-m", "surrogate.run_sobol", *common_sa, "--n-base", str(sa["sobol_n_base"])]]
        if stage == "sobol_pce":
            return [[self.python, "-m", "surrogate.run_sobol_pce", *common_sa, "--n-base-fallback", str(sa["sobol_pce_n_base_fallback"])]]
        if stage == "extra_sa":
            base = [self.python, "-m", "surrogate.run_extra_sa", "--poison-type", case, "--output-dir", str(p["sa"]), "--seed", seed, "-j", str(sa["jobs"])]
            return [
                [*base, "--source", "surrogate", "--models-dir", str(p["models"]), "--uq-dir", str(p["uq_mean"]), "--n-samples", str(sa["extra_n_samples"])],
                [*base, "--source", "raw", "--results-csv", str(p["results"])],
            ]
        if stage == "hsic":
            base = [self.python, "-m", "surrogate.run_hsic", "--poison-type", case, "--output-dir", str(p["sa"]), "--seed", seed, "-j", str(sa["jobs"]), "--max-n", str(sa["hsic_max_n"])]
            return [
                [*base, "--source", "surrogate", "--models-dir", str(p["models"]), "--uq-dir", str(p["uq_mean"])],
                [*base, "--source", "raw", "--results-csv", str(p["results"])],
            ]
        if stage == "reliability":
            rel = self.config["reliability"]
            commands = []
            for limit in rel["limits"]:
                command = [
                    self.python, "-m", "surrogate.run_reliability", "--poison-type", case,
                    "--output", limit["output"], "--threshold", str(limit["threshold"]),
                    "--direction", limit["direction"], "--models-dir", str(p["models"]),
                    "--cv-dir", str(p["cv"]), "--output-dir", str(p["reliability"]),
                    "--solver", rel["solver"], "--max-iterations", str(rel["max_iterations"]),
                    "--max-calls", str(rel["max_calls"]), "--constraint-error", str(rel["constraint_error"]),
                    "--seed", seed,
                ]
                if not rel["subset_sampling"]:
                    command.append("--no-subset-sampling")
                commands.append(command)
            return commands
        if stage == "report":
            return [[
                self.python, "-m", "surrogate.visualize_results", "--poison-type", case,
                "--models-dir", str(p["models"]), "--cv-dir", str(p["cv"]),
                "--sa-dir", str(p["sa"]), "--uq-dir", str(p["uq_mean"]),
                "--raw-results-csv", str(p["results"]), "--validation-dir", str(p["validation"]),
                "--reliability-dir", str(p["reliability"]), "--report-dir", str(p["report"]),
            ]]
        raise ValueError(f"Stage tidak dikenali: {stage}")

    def stage_skip_reason(self, case: str, stage: str) -> str | None:
        if stage == "uq_gp" and self.config["uq"]["eligible_only_mode_b"]:
            if self.training_manifest(case) and not self.eligible_mode_b_outputs(case):
                return "Tidak ada QoI yang lolos probabilistic-UQ quality gate."
        if stage == "sobol_pce" and not self.config["training"]["with_pce"]:
            return "Training PCE dinonaktifkan dalam konfigurasi."
        return None

    def evidence_passes(self, case: str, stage: str) -> bool:
        p = self.paths(case)
        outputs = self.trained_outputs(case, "gp")
        if stage == "lhs":
            required = [p["lhs"] / "lhs_uq_interpretation_report.md"] + [
                p["lhs"] / "tables" / name for name in (
                    "uq_summary.csv", "batch_uq_summary.csv", "parameter_summary.csv",
                    "pearson_correlations.csv", "spearman_correlations.csv",
                    "standardized_regression_coefficients.csv", "partial_rank_correlations.csv",
                    "batch_spearman_correlations.csv",
                )
            ]
            return all(nonempty(path) for path in required)
        if stage == "validation":
            summary = read_json(p["validation"] / "validation_summary.json") or {}
            return bool(summary.get("outputs")) and nonempty(p["validation"] / "validation_report.md")
        if stage == "training":
            manifest = self.training_manifest(case) or {}
            if manifest.get("poison_type") != case or not manifest.get("outputs"):
                return False
            if bool(manifest.get("with_pce")) != bool(self.config["training"]["with_pce"]):
                return False
            required = [p["cv"] / "cv_report.json"]
            for output in manifest["outputs"]:
                required += [
                    p["models"] / f"gp_{output}.joblib",
                    p["cv"] / f"cv_predictions_{output}.csv",
                    p["cv"] / f"calibration_{output}.json",
                ]
                if self.config["training"]["with_pce"]:
                    required.append(p["models"] / f"pce_{output}.joblib")
            return all(nonempty(path) for path in required)
        if stage in {"uq_mean", "uq_gp"}:
            directory = p[stage]
            manifest = read_json(directory / "uq_manifest.json") or {}
            expected_mode = "mean_only" if stage == "uq_mean" else "with_gp_uncertainty"
            expected_outputs = outputs if stage == "uq_mean" else self.selected_mode_b_outputs(case)
            return (
                manifest.get("status") == "complete"
                and manifest.get("mode") == expected_mode
                and manifest.get("poison_type") == case
                and manifest.get("outputs") == expected_outputs
                and int(manifest.get("n_samples_per_output", -1)) == int(self.config["uq"]["n_samples"])
                and all(nonempty(directory / f"uq_propagation_{output}.csv") for output in expected_outputs)
            )
        if not outputs and stage in {"morris", "sobol_gp", "extra_sa", "hsic", "report"}:
            return False
        sa = p["sa"]
        patterns = {
            "morris": ["morris_{o}.csv"],
            "sobol_gp": ["sobol_{o}.csv", "sobol_second_order_{o}.csv"],
            "sobol_pce": ["sobol_pce_{o}.csv", "sobol_pce_second_order_{o}.csv"],
            "extra_sa": [
                "rbd_fast_surrogate_{o}.csv", "delta_surrogate_{o}.csv", "pawn_surrogate_{o}.csv", "rsa_surrogate_{o}.csv",
                "rbd_fast_raw_{o}.csv", "delta_raw_{o}.csv", "pawn_raw_{o}.csv", "rsa_raw_{o}.csv",
            ],
            "hsic": ["hsic_surrogate_{o}.csv", "hsic_raw_{o}.csv"],
        }
        if stage in patterns:
            selected = outputs if stage != "sobol_pce" else self.trained_outputs(case, "pce")
            return bool(selected) and all(
                nonempty(sa / pattern.format(o=output))
                for output in selected for pattern in patterns[stage]
            )
        if stage == "reliability":
            limits = self.config["reliability"]["limits"]
            if not limits:
                return False
            for limit in limits:
                result = read_json(p["reliability"] / f"reliability_{limit['output']}.json") or {}
                if result.get("threshold") != limit["threshold"] or result.get("direction") != limit["direction"]:
                    return False
                preflight = result.get("surrogate_quality_preflight", {})
                if preflight.get("global_gate_passed") is not True or preflight.get("override_used"):
                    return False
                if result.get("form_sorm_converged") is not True:
                    return False
                if self.config["reliability"]["subset_sampling"]:
                    probability = result.get("pf_subset_sampling")
                    coefficient = result.get("pf_subset_sampling_cov")
                    if not all(
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and math.isfinite(value)
                        for value in (probability, coefficient)
                    ):
                        return False
            return True
        if stage == "report":
            return nonempty(p["report"] / "visualization_report.md") and any(
                path.stat().st_size > 0 for path in (p["report"] / "plots").rglob("*.png")
            )
        return False

    def resume_passes(self, case: str, stage: str, commands: list[list[str]]) -> bool:
        marker = read_json(self.marker_path(case, stage)) or {}
        if marker.get("status") == "skipped_quality_gate":
            return (
                self.stage_skip_reason(case, stage) == marker.get("reason")
                and marker.get("stage_config_sha256")
                == stage_config_sha256(stage, self.config)
                and marker.get("input_fingerprints")
                == self.input_fingerprints(case, stage)
            )
        return (
            marker.get("status") == "complete"
            and marker.get("commands") == commands
            and marker.get("stage_config_sha256")
            == stage_config_sha256(stage, self.config)
            and marker.get("input_fingerprints")
            == self.input_fingerprints(case, stage)
            and self.evidence_passes(case, stage)
        )

    def run_stage(self, case: str, stage: str, commands: list[list[str]]) -> Path:
        p = self.paths(case)
        p["logs"].mkdir(parents=True, exist_ok=True)
        p["markers"].mkdir(parents=True, exist_ok=True)
        log_path = p["logs"] / f"{STAGE_NUMBERS[stage]}_{stage}.log"
        marker_path = self.marker_path(case, stage)
        marker = {
            "schema_version": 1, "case": case, "tag": str(p["tag"]), "stage": stage,
            "status": "dry_run" if self.dry_run else "running", "started_at_wib": now_wib(),
            "commands": commands,
            "stage_config_sha256": stage_config_sha256(stage, self.config),
            "input_fingerprints": self.input_fingerprints(case, stage),
            "log": str(log_path),
        }
        if not self.dry_run:
            atomic_json(marker_path, marker)
        for index, command in enumerate(commands, start=1):
            print(f"[{now_wib()}] {stage.upper():12s} {case:10s} ({index}/{len(commands)})", flush=True)
            print("+", shlex.join(command), flush=True)
            if self.dry_run:
                continue
            with log_path.open("a", encoding="utf-8") as log:
                log.write(f"\n=== {now_wib()} | {case} | {stage} | command {index}/{len(commands)} ===\n")
                log.write("+ " + shlex.join(command) + "\n")
                log.flush()
                result = subprocess.run(command, cwd=self.project, stdout=log, stderr=subprocess.STDOUT, text=True)
                log.write(f"=== exit_code={result.returncode} | {now_wib()} ===\n")
            if result.returncode != 0:
                marker.update({"status": "failed", "failed_command_index": index, "finished_at_wib": now_wib()})
                atomic_json(marker_path, marker)
                raise subprocess.CalledProcessError(result.returncode, command)
        if not self.dry_run:
            if not self.evidence_passes(case, stage):
                marker.update({"status": "failed_evidence", "finished_at_wib": now_wib()})
                atomic_json(marker_path, marker)
                raise ValueError(f"{case}/{stage}: command selesai tetapi evidence gate gagal")
            marker.update({"status": "complete", "finished_at_wib": now_wib()})
            atomic_json(marker_path, marker)
        return log_path


def openmc_preflight(project: Path, expected_samples: int) -> dict[str, dict[str, bool]]:
    checker = CentralizedPipeline(project, expected_samples=expected_samples, verify_jobs=1, basic_jobs=1, deep_jobs=1, dry_run=True)
    return {
        case: {stage: checker.output_passes(stage, case) for stage in ("verify", "basic", "deep", "postprocess")}
        for case in CASES
    }


def print_status(pipeline: AnalysisPipeline) -> None:
    print("case        " + "  ".join(f"{stage[:10]:10s}" for stage in STAGES))
    for case in CASES:
        values = []
        for stage in STAGES:
            commands = pipeline.commands(case, stage)
            marker = read_json(pipeline.marker_path(case, stage)) or {}
            if marker.get("status") == "skipped_quality_gate" and pipeline.resume_passes(case, stage, commands):
                value = "SKIP"
            elif pipeline.resume_passes(case, stage, commands):
                value = "PASS"
            elif marker.get("status") in {"running", "failed", "failed_evidence"}:
                value = marker["status"].upper()[:10]
            else:
                value = "-"
            values.append(f"{value:10s}")
        print(f"{case:11s} " + "  ".join(values))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", action="append", choices=tuple(PHASES))
    parser.add_argument("--stage", action="append", choices=STAGES)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--project-root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()
    project = args.project_root.expanduser().resolve()
    try:
        stages = select_stages(args.phase, args.stage)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        config, config_path = load_config(project, args.config)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        parser.error(f"Konfigurasi analysis pipeline tidak valid: {exc}")
    pipeline = AnalysisPipeline(project, config, dry_run=args.dry_run)
    if args.status:
        print_status(pipeline)
        return

    preflight = openmc_preflight(project, int(config["expected_samples"]))
    incomplete = {
        case: [stage for stage, passed in values.items() if not passed]
        for case, values in preflight.items() if not all(values.values())
    }
    if incomplete and not args.dry_run:
        parser.error(
            "Langkah OpenMC 6--8 belum PASS untuk semua campaign: "
            + "; ".join(f"{case}={stages}" for case, stages in incomplete.items())
        )
    if incomplete:
        print(f"[DRY-RUN WARNING] OpenMC preflight belum lengkap: {incomplete}", flush=True)

    run_id = datetime.now(ZoneInfo("Asia/Jakarta")).strftime("%Y%m%dT%H%M%S%z")
    run_manifest = project / "centralization_runs" / f"analysis_7_12_{run_id}.json"
    stable = project / "centralization_runs" / "analysis_7_12_status.json"
    summary = {
        "schema_version": 1, "run_id": run_id, "started_at_wib": now_wib(), "finished_at_wib": None,
        "hostname": socket.gethostname(), "project": str(project), "config": str(config_path),
        "config_sha256": config_sha256(config), "stages": stages, "case_order": list(CASES),
        "resume": args.resume, "dry_run": args.dry_run, "openmc_preflight": preflight,
        "status": "running", "campaigns": {case: {} for case in CASES},
    }
    atomic_json(run_manifest, summary)
    atomic_json(stable, summary)
    state = None
    try:
        for stage in stages:
            for case in CASES:
                commands = pipeline.commands(case, stage)
                state = summary["campaigns"][case].setdefault(stage, {})
                reason = pipeline.stage_skip_reason(case, stage)
                if stage == "reliability" and not commands:
                    message = "reliability.limits masih kosong; tetapkan limit rekayasa eksplisit"
                    state.update({"status": "blocked_configuration", "error": message, "checked_at_wib": now_wib()})
                    atomic_json(run_manifest, summary); atomic_json(stable, summary)
                    if args.dry_run:
                        print(f"[BLOCKED] {case}/{stage}: {message}", flush=True)
                        continue
                    raise ValueError(message)
                if reason:
                    state.update({"status": "skipped_quality_gate", "reason": reason, "checked_at_wib": now_wib()})
                    if not args.dry_run:
                        atomic_json(pipeline.marker_path(case, stage), {
                            "schema_version": 1, "case": case, "stage": stage,
                            "status": "skipped_quality_gate", "reason": reason,
                            "stage_config_sha256": stage_config_sha256(stage, config),
                            "input_fingerprints": pipeline.input_fingerprints(case, stage),
                            "updated_at_wib": now_wib(),
                        })
                    print(f"[SKIP QUALITY] {case}/{stage}: {reason}", flush=True)
                elif args.resume and pipeline.resume_passes(case, stage, commands):
                    state.update({"status": "skipped_pass", "checked_at_wib": now_wib()})
                    print(f"[SKIP PASS] {stage:12s} {case}", flush=True)
                else:
                    state.update({"status": "running", "started_at_wib": now_wib()})
                    atomic_json(run_manifest, summary); atomic_json(stable, summary)
                    log_path = pipeline.run_stage(case, stage, commands)
                    state.update({"status": "dry_run" if args.dry_run else "complete", "finished_at_wib": now_wib(), "log": str(log_path), "commands": commands})
                atomic_json(run_manifest, summary); atomic_json(stable, summary)
        blocked = any(
            item.get("status") == "blocked_configuration"
            for case_state in summary["campaigns"].values() for item in case_state.values()
        )
        summary["status"] = "dry_run_incomplete" if args.dry_run and (incomplete or blocked) else "dry_run" if args.dry_run else "complete"
    except Exception as exc:
        if state is not None:
            state.update({"status": "failed", "error": f"{type(exc).__name__}: {exc}", "finished_at_wib": now_wib()})
        summary["status"] = "failed"
        summary["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        summary["finished_at_wib"] = now_wib()
        atomic_json(run_manifest, summary); atomic_json(stable, summary)
        print(f"Run manifest : {run_manifest}", flush=True)
        print(f"Status       : {stable}", flush=True)


if __name__ == "__main__":
    main()
