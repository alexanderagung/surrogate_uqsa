# Last updated: 2026-11-15 10:00:00 WIB
"""Bangun XML OpenMC untuk perhitungan FTC, MTC, beta_eff, dan Lambda.

Geometri dan material diambil langsung dari reactor/base_model.py
(generate_core_xmls), jadi model identik dengan model LHS 20260911. Yang
diganti hanya settings.xml (partikel/batch lebih ringan, sumber kotak seragam
pada region fisil, IFP) dan tallies.xml (hanya tally yang dibutuhkan).

Case yang dibangun (lihat kinetics_config.json):
  nominal        Tf=900 K, Tm=571 K, + tally IFP (beta_eff, Lambda) dan tally laju
  ftc_TfXXXK     hanya suhu bahan bakar diubah (Doppler) -> FTC
  mtc_TmXXXK     suhu + densitas air (IAPWS97, P tetap) diubah -> MTC
  void_XXpct     densitas air pendingin teras diturunkan XX % (suhu tetap) -> koefisien void
  prompt         nominal dengan create_delayed_neutrons=False -> beta_eff (metode k_p)

Contoh:
  python3 kinetics_parameters/build_cases.py --profile standard
  python3 kinetics_parameters/build_cases.py --profile smoke \
      --cross-sections ~/openmc_data/endfb-viii.1-hdf5/cross_sections.xml
"""

from __future__ import annotations

import argparse
import inspect
import json
import os
import shutil
import sys
import warnings
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import openmc  # noqa: E402

from kinetics_common import (  # noqa: E402
    DEFAULT_RUNS_ROOT, PRODUCTION_ACTIVE_HISTORIES, active_histories,
    build_case_list, campaign_dir, latest_statepoint, load_config, run_settings,
)
from reactor.base_model import generate_core_xmls  # noqa: E402

DELAYED_GROUPS = list(range(1, 7))  # ENDF/B-VIII.x: 6 grup prekursor
_DEFAULTS = {k: v.default for k, v in
             inspect.signature(generate_core_xmls).parameters.items()}


def _core_half_width(pin_pitch: float, spacer_thickness: float = 0.1016) -> float:
    # Sama dengan core_lattice.lower_left di base_model.py
    return (pin_pitch * 15 + spacer_thickness * 2) * 4.5


def make_settings(case, prof: dict, cfg: dict) -> openmc.Settings:
    pin_pitch = _DEFAULTS["pin_pitch"]
    half = _core_half_width(pin_pitch)
    half_h = 200 / 2  # pin_height base_model

    s = openmc.Settings()
    s.run_mode = "eigenvalue"
    s.particles = int(prof["particles"])
    s.batches = int(prof["batches"])
    s.inactive = int(prof["inactive"])
    s.generations_per_batch = int(prof["generations_per_batch"])
    s.seed = int(cfg.get("seed", 1))
    s.temperature = {"method": "interpolation", "tolerance": 10}

    # Sumber seragam pada region fisil teras: konvergensi sumber jauh lebih
    # cepat daripada sumber titik (0,0,0) di model produksi, sehingga jumlah
    # batch inactive bisa dipangkas.
    s.source = openmc.IndependentSource(
        space=openmc.stats.Box((-half, -half, -half_h), (half, half, half_h)),
        constraints={"fissionable": True},
    )

    entropy_mesh = openmc.RegularMesh()
    entropy_mesh.lower_left = (-half, -half, -half_h)
    entropy_mesh.upper_right = (half, half, half_h)
    entropy_mesh.dimension = (9, 9, 20)
    s.entropy_mesh = entropy_mesh

    if case.ifp:
        s.ifp_n_generation = int(cfg.get("ifp_n_generation", 10))
    if not case.delayed_neutrons:
        s.create_delayed_neutrons = False
    s.output = {"tallies": False}
    return s


def make_tallies(case, cfg: dict) -> openmc.Tallies:
    tallies = []

    rates = openmc.Tally(name="kinetics_rates")
    rates.scores = ["nu-fission", "delayed-nu-fission", "prompt-nu-fission",
                    "inverse-velocity", "fission", "absorption"]
    tallies.append(rates)

    if case.role == "nominal":
        dg = openmc.Tally(name="delayed_groups")
        dg.filters = [openmc.DelayedGroupFilter(DELAYED_GROUPS)]
        dg.scores = ["delayed-nu-fission", "decay-rate"]
        tallies.append(dg)

    if case.ifp:
        ifp = openmc.Tally(name="ifp_kinetics")
        ifp.scores = ["ifp-time-numerator", "ifp-beta-numerator", "ifp-denominator"]
        tallies.append(ifp)
        if cfg.get("ifp_beta_per_group", False):
            ifpg = openmc.Tally(name="ifp_beta_groups")
            ifpg.filters = [openmc.DelayedGroupFilter(DELAYED_GROUPS)]
            ifpg.scores = ["ifp-beta-numerator"]
            tallies.append(ifpg)

    return openmc.Tallies(tallies)


# Sel berisi air yang berada di dalam fuel assembly (pendingin teras), menurut
# nama sel di base_model.py. Sel lain berisi air ('core water', 'moderator',
# 'spacer grid' di water assembly, 'water outside assembly', sel outer tanpa
# nama) adalah reflektor/air di luar assembly.
def _is_core_coolant_cell(name: str) -> bool:
    name = name or ""
    return ((name.startswith("mod_") and "_water_" in name)
            or name in ("water_pin_normal", "water_pin_spacer_w")
            or name.startswith("spacer water gap"))


def apply_void(void_pct: float, region: str = "core", reactor_type: str = "none") -> dict:
    """Turunkan densitas air sebesar void_pct % pada suhu tetap (di cwd).

    region='core': air di dalam fuel assembly dipindah ke material baru
    'coolant_voided'; reflektor tetap densitas nominal.
    region='all' : seluruh material air diturunkan densitasnya.
    """
    if not 0.0 < void_pct < 100.0:
        raise ValueError("void_pct harus di antara 0 dan 100")
    factor = 1.0 - void_pct / 100.0
    # Membaca ulang XML di proses yang sama memicu IDWarning (ID sudah dipakai
    # objek dari generate_core_xmls); ID di file tetap konsisten, jadi diredam.
    warnings.filterwarnings("ignore", category=openmc.IDWarning)
    mats = openmc.Materials.from_xml("materials.xml")
    water = next(m for m in mats if m.name == "water")
    if water.density_units != "g/cm3" and water.density_units != "g/cc":
        raise RuntimeError(f"satuan densitas air tak terduga: {water.density_units}")
    rho0 = float(water.density)
    info = {"void_pct": void_pct, "void_region": region,
            "water_density_nominal_g_cc": rho0,
            "water_density_voided_g_cc": rho0 * factor}

    if region == "all":
        water.set_density("g/cc", rho0 * factor)
        mats.export_to_xml()
        info["voided_cells"] = "semua sel berisi air"
        return info
    if region != "core":
        raise ValueError("void_region harus 'core' atau 'all'")

    coolant = water.clone()
    coolant.name = "coolant_voided"
    coolant.set_density("g/cc", rho0 * factor)
    mats.append(coolant)
    geom = openmc.Geometry.from_xml("geometry.xml", mats)
    changed = []
    for cell in geom.get_all_cells().values():
        if cell.fill is water and _is_core_coolant_cell(cell.name):
            cell.fill = coolant
            changed.append(cell.name)
    # 2 sel air per universe batang (3 zona; +3 batang beracun bila ada poison)
    # + 2 sel water pin + 3 celah spacer. Update 2026-11-22: model beracun = 17 sel.
    n_pin_universe = 3 if reactor_type == "none" else 6
    expected = 2 * n_pin_universe + 2 + 3
    if len(changed) != expected:
        raise RuntimeError(f"jumlah sel pendingin teras tak terduga ({len(changed)}, "
                           f"diharapkan {expected}): {sorted(changed)}")
    mats.export_to_xml()
    geom.export_to_xml()
    info["voided_cells"] = sorted(changed)
    return info


def build_case(case, case_dir: Path, prof: dict, cfg: dict, cross_sections: str) -> None:
    case_dir.mkdir(parents=True, exist_ok=True)
    old = Path.cwd()
    try:
        os.chdir(case_dir)
        generate_core_xmls(
            fuel_temp=case.fuel_temp,
            mod_temp=case.mod_temp,
            water_pressure=case.water_pressure,
            reactor_type=cfg["reactor_type"],
            poison_concentration=cfg.get("poison_concentration"),
            pin_ppf_tally=False,
            cross_sections=cross_sections,
        )
        void_info = None
        if case.void_pct > 0:
            void_info = apply_void(case.void_pct, cfg.get("void_region", "core"), cfg["reactor_type"])
        # Timpa settings/tallies produksi dengan versi kinetika yang ringan.
        make_settings(case, prof, cfg).export_to_xml()
        make_tallies(case, cfg).export_to_xml()
    finally:
        os.chdir(old)

    manifest = {
        "case": case.to_dict(),
        "void": void_info,
        "reactor_type": cfg["reactor_type"],
        "poison_concentration": cfg.get("poison_concentration"),
        "run_settings": prof,
        "active_histories": active_histories(prof),
        "production_active_histories": PRODUCTION_ACTIVE_HISTORIES,
        "ifp_n_generation": cfg.get("ifp_n_generation", 10) if case.ifp else None,
        "cross_sections": cross_sections,
        "base_model": "reactor/base_model.py::generate_core_xmls",
        "built_at": datetime.now().isoformat(timespec="seconds"),
        "openmc_version": openmc.__version__,
    }
    (case_dir / "case_manifest.json").write_text(json.dumps(manifest, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=None)
    ap.add_argument("--profile", default=None, help="smoke/quick/standard/fine")
    ap.add_argument("--reactor-type", choices=["none", "gadolinia", "erbia"], default=None)
    ap.add_argument("--cross-sections", default=None,
                    help="override path cross_sections.xml (default dari config)")
    ap.add_argument("--runs-root", type=Path, default=DEFAULT_RUNS_ROOT)
    ap.add_argument("--only", nargs="*", default=None, help="nama case tertentu saja")
    ap.add_argument("--force", action="store_true",
                    help="bangun ulang walaupun statepoint sudah ada (statepoint dihapus)")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.reactor_type:
        cfg["reactor_type"] = args.reactor_type
        if args.reactor_type == "none":
            cfg["poison_concentration"] = None
    prof = run_settings(cfg, args.profile)
    xs = str(Path(os.path.expandvars(os.path.expanduser(args.cross_sections or cfg["cross_sections"]))))
    if not Path(xs).exists():
        print(f"[PERINGATAN] cross_sections tidak ditemukan di mesin ini: {xs}")

    root = campaign_dir(args.runs_root, cfg, prof["profile"])
    root.mkdir(parents=True, exist_ok=True)
    cases = build_case_list(cfg)
    if args.only:
        cases = [c for c in cases if c.name in set(args.only)]

    print(f"Profil {prof['profile']}: {prof['particles']} partikel x "
          f"{prof['batches']} batch ({prof['inactive']} inactive) -> "
          f"{active_histories(prof):,} history aktif/run "
          f"(produksi: {PRODUCTION_ACTIVE_HISTORIES:,}).")
    for case in cases:
        cdir = root / case.name
        if latest_statepoint(cdir) and not args.force:
            print(f"[LEWATI] {case.name}: statepoint sudah ada (pakai --force untuk ulang)")
            continue
        if args.force and cdir.exists():
            shutil.rmtree(cdir)
        build_case(case, cdir, prof, cfg, xs)
        print(f"[OK] {case.name}: Tf={case.fuel_temp:g} K, Tm={case.mod_temp:g} K, "
              f"void={case.void_pct:g}%, IFP={case.ifp}, "
              f"delayed={case.delayed_neutrons} -> {cdir}")

    (root / "campaign_config_used.json").write_text(json.dumps(
        {"config": cfg, "run_settings": prof,
         "cases": [c.to_dict() for c in build_case_list(cfg)]}, indent=2))


if __name__ == "__main__":
    main()
