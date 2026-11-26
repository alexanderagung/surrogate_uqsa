# Last updated: 2026-09-11 21:32:02 WIB
"""Satu konfigurasi untuk standalone dan centralized."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .storage import write_json

PROJECT = Path(__file__).resolve().parents[1]
TAGS = {"none": "none_direct_n2000", "gadolinia": "gadolinia_10wt_direct_n2000", "erbia": "erbia_10wt_direct_n2000"}


EXAMPLES = Path(__file__).resolve().parents[1] / "config"


def _read(path):
    value = json.loads(Path(path).read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Konfigurasi harus object JSON: {path}")
    return value


def _compose(campaigns, analysis, criteria, quality_path):
    if analysis.get("schema_version") != 1 or criteria.get("schema_version") != 1:
        raise ValueError("Versi konfigurasi analisis/criteria tidak didukung")
    return {**campaigns, "analysis": analysis, "quality_config": str(quality_path),
            "reliability": {**analysis["reliability"], "limits": criteria["limits"]},
            "comparison": {**analysis["comparison"], "delta_rho_min": criteria["delta_rho_min"],
                           "joint_criteria": criteria["joint_criteria"]}}


def default_config(source=None):
    """Default in-memory untuk API/test; CLI menulis tiga file konfigurasi terpisah."""
    campaign = _read(EXAMPLES / "campaigns.example.json")
    if source:
        for case, row in campaign["campaigns"].items():
            row["source"] = str(Path(source).resolve() / TAGS[case])
    return _compose(campaign, _read(EXAMPLES / "analysis.example.json"),
                    _read(EXAMPLES / "criteria.example.json"), EXAMPLES / "publication.example.json")


def initialize(path, source=None):
    """Buat satu set konfigurasi tanpa menimpa file yang sudah ada."""
    path = Path(path).resolve()
    targets = [path, path.parent / "analysis.json", path.parent / "criteria.json"]
    if len(set(targets)) != len(targets):
        raise ValueError('Nama config campaign tidak boleh analysis.json atau criteria.json')
    if any(p.exists() or p.is_symlink() for p in targets):
        raise ValueError("Config sudah ada; tidak ditimpa. Edit file aktif yang bersangkutan.")
    campaign = _read(EXAMPLES / "campaigns.example.json")
    if source:
        for case, row in campaign["campaigns"].items():
            row["source"] = str(Path(source).resolve() / TAGS[case])
    import os
    campaign["quality_config"] = os.path.relpath(EXAMPLES / "publication.example.json", path.parent)
    for target in targets:
        from .storage import assert_writable
        assert_writable(target)
    write_json(targets[0], campaign)
    write_json(targets[1], _read(EXAMPLES / "analysis.example.json"))
    write_json(targets[2], _read(EXAMPLES / "criteria.example.json"))
    return targets


def load(path):
    path = Path(path).resolve()
    campaign = _read(path)
    if campaign.get("schema_version") != 2:
        raise ValueError("Gunakan config/campaigns.json versi 2; lihat docs/MIGRATION_GUIDE.md")
    def referenced(key):
        return (path.parent / campaign[key]).resolve()
    config = _compose(campaign, _read(referenced("analysis_config")),
                      _read(referenced("criteria_config")), referenced("quality_config"))
    _read(config["quality_config"])
    analysis = config['analysis']
    for key in ('seed', 'expected_samples'):
        if not isinstance(analysis[key], int) or isinstance(analysis[key], bool) or analysis[key] < (0 if key == 'seed' else 1):
            raise ValueError(f'analysis.{key} tidak valid')
    if set(analysis['validation']['models']) - {'gp', 'pce'}:
        raise ValueError('validation.models tidak valid')
    for group, keys in {'validation': ('cv_folds', 'repeats', 'pce_order', 'common_samples'),
                        'training': ('cv_folds', 'pce_order'),
                        'uq': ('n_samples',),
                        'sa': ('morris_trajectories', 'morris_num_levels', 'sobol_n_base', 'sobol_pce_n_base_fallback', 'extra_n_samples', 'hsic_max_n')}.items():
        for key in keys:
            value = analysis[group][key]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise ValueError(f'analysis.{group}.{key} harus integer positif')
    if not config.get("campaigns") or not set(config["campaigns"]) <= set(TAGS):
        raise ValueError("Campaign tidak valid")
    seen_roots = set()
    for row in config["campaigns"].values():
        candidate = PROJECT / row["root"]
        # Root harus container lokal, bukan symlink seluruh campaign lama.
        try:
            relative = candidate.resolve().relative_to(PROJECT / 'campaign_results')
            if not relative.parts:
                raise ValueError('Root harus subfolder campaign_results')
        except ValueError:
            raise ValueError("Root campaign harus subfolder campaign_results di project baru")
        if candidate.resolve() in seen_roots:
            raise ValueError('Root campaign harus unik')
        seen_roots.add(candidate.resolve())
        if candidate.is_symlink() or ".." in Path(row["root"]).parts:
            raise ValueError("Root campaign tidak boleh symlink atau traversal")
        if Path(row["design_name"]).name != row["design_name"]:
            raise ValueError("design_name harus nama file")
    rel = config["reliability"]
    for key in ("n_samples", "batch_size", "max_iterations", "max_calls"):
        if not isinstance(rel[key], int) or isinstance(rel[key], bool) or rel[key] < 1:
            raise ValueError(f"reliability.{key} harus integer positif")
    if not isinstance(rel["seed"], int) or rel["seed"] < 0:
        raise ValueError("Seed harus integer nonnegatif")
    if not 0 < rel["confidence"] < 1 or not 0 < rel["constraint_error"] < 1:
        raise ValueError("Confidence/toleransi tidak valid")
    if rel["max_interval_width"] is not None and not 0 < rel["max_interval_width"] < 1:
        raise ValueError("Lebar interval tidak valid")
    if not set(rel["methods"]) <= {"mc", "form", "sorm", "subset"} or "mc" not in rel["methods"]:
        raise ValueError("Metode harus mencakup mc")
    if rel["supplementary_policy"] not in {"mixed_only", "always"} or rel["solver"] not in {"cobyla", "abdo_rackwitz"}:
        raise ValueError("Kebijakan solver tidak valid")
    from surrogate.config import OUTPUT_NAMES
    seen = set()
    for row in rel["limits"]:
        if row["output"] not in OUTPUT_NAMES or row["output"] in seen or not math.isfinite(row["threshold"]) or row["direction"] not in {"greater", "less"}:
            raise ValueError("Limit invalid/duplikat")
        if not row.get("basis"):
            raise ValueError("Basis threshold harus dicatat")
        if row.get("target_pf") is not None and not 0 < row["target_pf"] < 1:
            raise ValueError("target_pf harus di antara 0 dan 1")
        seen.add(row["output"])
    if config["comparison"]["concentration_policy"] not in {"nominal", "sampled_shared_quantile"}:
        raise ValueError("Kebijakan konsentrasi salah")
    value = config["comparison"].get("delta_rho_min")
    if value is not None and not math.isfinite(value):
        raise ValueError("delta_rho_min harus finite, dalam delta-k/k (bukan pcm)")
    for item in config["comparison"].get("joint_criteria", []):
        if item["output"] not in {"k_eff", "max_ppf", "pin_ppf", "axial_ppf", "total_ppf_fq"} or not math.isfinite(item["threshold"]) or item["direction"] not in {"less", "greater"} or not item.get("basis"):
            raise ValueError("Joint criterion memerlukan output, threshold, direction dan basis yang valid")
    return config
