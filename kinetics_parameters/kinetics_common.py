# Last updated: 2026-11-15 10:00:00 WIB
"""Definisi bersama untuk run kinetika/koefisien reaktivitas (FTC, MTC, void, beta_eff, Lambda).

Modul ini dipakai oleh build_cases.py, run_cases.py, dan analyze_kinetics.py
agar daftar case, nama folder, dan setelan Monte Carlo tidak berbeda antar skrip.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_ROOT = HERE.parent  # 20260911-surrogate_flexBP_reliability_pub
DEFAULT_CONFIG = HERE / "kinetics_config.json"
DEFAULT_RUNS_ROOT = HERE / "runs"

# Setelan produksi LHS (reactor/simulation_config.py) hanya untuk pembanding.
PRODUCTION_ACTIVE_HISTORIES = 30_000 * 5 * (160 - 40)


@dataclass
class Case:
    name: str
    role: str  # nominal | ftc | mtc | void | prompt
    fuel_temp: float
    mod_temp: float
    water_pressure: float
    ifp: bool = False
    delayed_neutrons: bool = True
    void_pct: float = 0.0
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def load_config(path: Path | str | None = None) -> dict:
    path = Path(path) if path else DEFAULT_CONFIG
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    cfg["_config_path"] = str(Path(path).resolve())
    return cfg


def run_settings(cfg: dict, profile: str | None = None) -> dict:
    name = profile or cfg["profile"]
    if name not in cfg["profiles"]:
        raise KeyError(f"profil {name!r} tidak ada; pilihan: {list(cfg['profiles'])}")
    prof = dict(cfg["profiles"][name])
    prof["generations_per_batch"] = int(cfg.get("generations_per_batch", 1))
    prof["profile"] = name
    if cfg.get("ifp_n_generation", 10) > prof["inactive"]:
        raise ValueError("ifp_n_generation harus <= jumlah batch inactive")
    return prof


def active_histories(prof: dict) -> int:
    return int(prof["particles"] * prof["generations_per_batch"]
               * (prof["batches"] - prof["inactive"]))


def build_case_list(cfg: dict) -> list[Case]:
    nom = cfg["nominal"]
    tf0, tm0, p0 = float(nom["fuel_temp"]), float(nom["mod_temp"]), float(nom["water_pressure"])
    cases = [Case("nominal", "nominal", tf0, tm0, p0, ifp=bool(cfg.get("nominal_ifp", True)))]
    for tf in cfg.get("ftc_fuel_temps", []):
        cases.append(Case(f"ftc_Tf{float(tf):.0f}K", "ftc", float(tf), tm0, p0))
    for tm in cfg.get("mtc_mod_temps", []):
        cases.append(Case(f"mtc_Tm{float(tm):.0f}K", "mtc", tf0, float(tm), p0))
    for v in cfg.get("void_fractions_pct", []):
        cases.append(Case(f"void_{float(v):g}pct", "void", tf0, tm0, p0, void_pct=float(v)))
    if cfg.get("run_prompt_case", True):
        cases.append(Case("prompt", "prompt", tf0, tm0, p0, delayed_neutrons=False))
    return cases


def campaign_dir(runs_root: Path | str, cfg: dict, profile: str) -> Path:
    """runs/<reaktor>[_<campaign_tag>]_<profil>; tag memisahkan kondisi nominal lain."""
    tag = cfg.get("campaign_tag")
    parts = [cfg["reactor_type"], *([tag] if tag else []), profile]
    return Path(runs_root) / "_".join(parts)


def latest_statepoint(case_dir: Path) -> Path | None:
    sps = sorted(case_dir.glob("statepoint.*.h5"),
                 key=lambda p: int(p.stem.split(".")[1]))
    return sps[-1] if sps else None
