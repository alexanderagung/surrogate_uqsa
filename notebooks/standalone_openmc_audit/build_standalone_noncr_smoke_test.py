#!/usr/bin/env python3
# Last updated: 2026-09-11 21:32:02 WIB
"""Bangun notebook engineering smoke test OpenMC non-CR yang mandiri."""

from __future__ import annotations

from pathlib import Path
import textwrap

import nbformat as nbf


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "manual_openmc_noncr_engineering_smoke_test.ipynb"


def md(source: str):
    return nbf.v4.new_markdown_cell(textwrap.dedent(source).strip())


def code(source: str):
    return nbf.v4.new_code_cell(textwrap.dedent(source).strip())


cells = [
    md(
        r"""
        # Engineering Smoke Test Standalone OpenMC — flexBP non-Control-Rod

        **Last updated:** 2026-09-11 21:32:02 WIB  
        **Basis:** `AUDIT_ONLY_BOL_HFP_NO_XE_SM_NO_SOLUBLE_BORON`

        Notebook ini memeriksa material, geometri pin/FA/core, input XML,
        geometry-debug, executable OpenMC, tally minimum, dan hasil awal tanpa
        bergantung pada workflow campaign, LHS, surrogate, UQ, SA, atau
        reliability. Seluruh definisi model audit ditulis langsung di notebook.

        > Semua hasil berstatus engineering smoke test. Quick-run bukan hasil
        > produksi dan tidak boleh dipakai untuk publikasi.
        """
    ),
    md(
        r"""
        ## Cara menggunakan

        1. Jalankan seluruh cell dengan ketiga guard tetap `False` untuk audit
           statik, pembuatan XML, dan plot skematik.
        2. Periksa tabel material, peta FA/core, boundary, dan XML round-trip.
        3. Aktifkan `RUN_OPENMC_PLOTS` untuk raster geometri dari executable.
        4. Aktifkan `RUN_GEOMETRY_DEBUG` setelah geometri terlihat benar.
        5. Aktifkan `RUN_OPENMC` hanya untuk quick eigenvalue smoke test.
        6. Periksa $k_{eff}$, PPF, entropy, dan ketidakpastian tally.

        Artefak diisolasi di
        `notebooks/standalone_openmc_audit/artifacts/<RUN_TAG>_<AUDIT_ID>/`.
        """
    ),
    code(
        r"""
        from __future__ import annotations

        import hashlib
        import json
        import os
        import re
        import shutil
        import sys
        import warnings
        from pathlib import Path

        import matplotlib.pyplot as plt
        from matplotlib.colors import ListedColormap
        import numpy as np
        import pandas as pd
        from IPython.display import Image, display
        from iapws import IAPWS97
        import openmc
        from openmc.data import atomic_mass


        NOTEBOOK_NAME = "manual_openmc_noncr_engineering_smoke_test.ipynb"


        def locate_notebook_dir(start: Path) -> Path:
            for parent in (start.resolve(), *start.resolve().parents):
                for candidate in (
                    parent / "standalone_openmc_audit",
                    parent / "notebooks" / "standalone_openmc_audit",
                ):
                    if (candidate / NOTEBOOK_NAME).is_file():
                        return candidate
            raise FileNotFoundError("Folder standalone_openmc_audit tidak ditemukan")


        NOTEBOOK_DIR = locate_notebook_dir(Path.cwd())
        ARTIFACT_ROOT = NOTEBOOK_DIR / "artifacts"
        print(f"Notebook directory : {NOTEBOOK_DIR}")
        print(f"Python             : {sys.executable}")
        print(f"OpenMC API         : {openmc.__version__}")
        """
    ),
    md("## 1. Input audit dan guard eksekusi"),
    code(
        r"""
        # Pilihan kasus: none | gadolinia | erbia.
        POISON_TYPE = "none"
        POISON_CONCENTRATION_WT_PERCENT = 0.0
        RUN_TAG = f"nominal_{POISON_TYPE}_audit"

        # Guard wajib False pada notebook hasil builder.
        RUN_OPENMC_PLOTS = False
        RUN_GEOMETRY_DEBUG = False
        RUN_OPENMC = False
        THREADS = None

        environment_openmc = Path(sys.executable).with_name("openmc")
        OPENMC_EXEC = shutil.which("openmc") or (
            str(environment_openmc) if environment_openmc.is_file() else None
        )
        cross_section_candidates = [
            os.environ.get("OPENMC_CROSS_SECTIONS"),
            os.environ.get("CROSS_SECTIONS"),
            Path.home() / "openmc_data/endfb-viii.1-hdf5/cross_sections.xml",
            Path.home() / "openmc_data/endfb-vii.1-hdf5/cross_sections.xml",
        ]
        CROSS_SECTIONS = next(
            (
                str(Path(item).expanduser().resolve())
                for item in cross_section_candidates
                if item and Path(item).expanduser().is_file()
            ),
            None,
        )

        AUDIT_BASIS = "AUDIT_ONLY_BOL_HFP_NO_XE_SM_NO_SOLUBLE_BORON"
        FUEL_TEMPERATURE_K = 900.0
        MODERATOR_TEMPERATURE_K = 571.0
        CLAD_TEMPERATURE_K = 600.0
        GAP_TEMPERATURE_K = 600.0
        WATER_PRESSURE_MPA = 15.0

        FUEL_RADIUS_CM = 0.3101
        FUEL_DENSITY_G_CM3 = 11.468
        ENRICHMENT_WT_PERCENT = {"A": 6.80, "B": 6.65, "C": 6.50}
        PIN_PITCH_CM = 1.23225404
        GAP_THICKNESS_CM = 0.009
        CLAD_THICKNESS_CM = 0.057
        CLAD_DENSITY_G_CM3 = 2.58

        QUICK_SETTINGS = {
            "generations_per_batch": 5,
            "batches": 30,
            "inactive": 10,
            "particles": 5_000,
            "seed": 18012027,
        }
        PRODUCTION_SETTINGS_REFERENCE = {
            "generations_per_batch": 5,
            "batches": 160,
            "inactive": 40,
            "particles": 30_000,
        }
        AXIAL_MESH_BINS = 20

        POISON_TYPE = str(POISON_TYPE).strip().lower()
        if POISON_TYPE not in {"none", "gadolinia", "erbia"}:
            raise ValueError("POISON_TYPE harus none, gadolinia, atau erbia")
        if POISON_TYPE == "none" and float(POISON_CONCENTRATION_WT_PERCENT) != 0.0:
            raise ValueError("Konsentrasi poison harus 0 untuk POISON_TYPE='none'")
        if POISON_TYPE != "none" and not 0.0 < float(POISON_CONCENTRATION_WT_PERCENT) < 100.0:
            raise ValueError("Konsentrasi poison harus berada pada (0,100) wt%")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", RUN_TAG):
            raise ValueError("RUN_TAG hanya boleh berisi huruf, angka, underscore, atau hyphen")

        audit_identity = {
            "audit_model_revision": "standalone-noncr-v1",
            "audit_basis": AUDIT_BASIS,
            "poison_type": POISON_TYPE,
            "poison_concentration_wt_percent": float(POISON_CONCENTRATION_WT_PERCENT),
            "fuel_temperature_K": FUEL_TEMPERATURE_K,
            "moderator_temperature_K": MODERATOR_TEMPERATURE_K,
            "clad_temperature_K": CLAD_TEMPERATURE_K,
            "gap_temperature_K": GAP_TEMPERATURE_K,
            "water_pressure_MPa": WATER_PRESSURE_MPA,
            "enrichment_wt_percent": ENRICHMENT_WT_PERCENT,
            "fuel_density_g_cm3": FUEL_DENSITY_G_CM3,
            "clad_density_g_cm3": CLAD_DENSITY_G_CM3,
            "geometry_cm": {
                "fuel_radius": FUEL_RADIUS_CM,
                "pin_pitch": PIN_PITCH_CM,
                "gap_thickness": GAP_THICKNESS_CM,
                "clad_thickness": CLAD_THICKNESS_CM,
            },
            "axial_mesh_bins": AXIAL_MESH_BINS,
            "quick_settings": QUICK_SETTINGS,
            "openmc_version": openmc.__version__,
            "cross_sections": CROSS_SECTIONS,
            "notebook_sha256": hashlib.sha256(
                (NOTEBOOK_DIR / NOTEBOOK_NAME).read_bytes()
            ).hexdigest(),
        }
        AUDIT_ID = hashlib.sha256(
            json.dumps(audit_identity, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        RUN_DIR = ARTIFACT_ROOT / f"{RUN_TAG}_{AUDIT_ID}"
        RUN_DIR.mkdir(parents=True, exist_ok=True)

        preflight = pd.DataFrame([
            ("Audit basis", AUDIT_BASIS),
            ("Poison type", POISON_TYPE),
            ("Poison concentration [wt%]", POISON_CONCENTRATION_WT_PERCENT),
            ("Run directory", str(RUN_DIR)),
            ("OpenMC executable", OPENMC_EXEC or "NOT FOUND"),
            ("Cross sections", CROSS_SECTIONS or "NOT SET"),
            ("OpenMC plots", RUN_OPENMC_PLOTS),
            ("Geometry debug", RUN_GEOMETRY_DEBUG),
            ("Transport", RUN_OPENMC),
        ], columns=["item", "value"])
        display(preflight)
        """
    ),
    md("## 2. Peta fuel assembly dan loading core"),
    code(
        r"""
        # F=fuel, B=lokasi pin burnable poison, W=water pin.
        ASSEMBLY_PIN_MAP = (
            "FFFFFFFFFFFFFFF",
            "FFFFFFFFFFFFFFF",
            "FFBFWBFWFBWFBFF",
            "FFFFFBFFFBFFFFF",
            "FFWFBFFBFFBFWFF",
            "FFBBFWFFFWFBBFF",
            "FFFFFFBFBFFFFFF",
            "FFWFBFFWFFBFWFF",
            "FFFFFFBFBFFFFFF",
            "FFBBFWFFFWFBBFF",
            "FFWFBFFBFFBFWFF",
            "FFFFFBFFFBFFFFF",
            "FFBFWBFWFBWFBFF",
            "FFFFFFFFFFFFFFF",
            "FFFFFFFFFFFFFFF",
        )
        # Baris 0 = north/+y; kolom 0 = west/-x.
        CORE_FUEL_MAP = (
            ("water", "water", "C", "C", "C", "C", "C", "water", "water"),
            ("water", "C", "A", "B", "A", "B", "A", "C", "water"),
            ("C", "A", "B", "A", "B", "A", "B", "A", "C"),
            ("C", "B", "A", "B", "A", "B", "A", "B", "C"),
            ("C", "A", "B", "A", "B", "A", "B", "A", "C"),
            ("C", "B", "A", "B", "A", "B", "A", "B", "C"),
            ("C", "A", "B", "A", "B", "A", "B", "A", "C"),
            ("water", "C", "A", "B", "A", "B", "A", "C", "water"),
            ("water", "water", "C", "C", "C", "C", "C", "water", "water"),
        )
        pin_symbols = np.array([list(row) for row in ASSEMBLY_PIN_MAP])
        core_symbols = np.array(CORE_FUEL_MAP)
        if pin_symbols.shape != (15, 15) or core_symbols.shape != (9, 9):
            raise RuntimeError("Dimensi peta FA/core tidak valid")

        fig, axes = plt.subplots(1, 2, figsize=(12, 6), constrained_layout=True)
        pin_numeric = np.vectorize({"F": 0, "B": 1, "W": 2}.get)(pin_symbols)
        axes[0].imshow(
            pin_numeric, origin="upper",
            cmap=ListedColormap(["#E8B44B", "#C75B39", "#4DA6D8"]),
        )
        for row in range(15):
            for col in range(15):
                axes[0].text(col, row, pin_symbols[row, col], ha="center", va="center", fontsize=6)
        axes[0].set(title="Fuel assembly 15×15", xlabel="Column", ylabel="Row 0 = north/+y")

        core_numeric = np.vectorize({"water": 0, "A": 1, "B": 2, "C": 3}.get)(core_symbols)
        axes[1].imshow(
            core_numeric, origin="upper",
            cmap=ListedColormap(["#9BD7E8", "#F4D35E", "#EE964B", "#C14953"]),
        )
        for row in range(9):
            for col in range(9):
                axes[1].text(col, row, core_symbols[row, col], ha="center", va="center")
        axes[1].set(title="Core loading 9×9", xlabel="Column / +x", ylabel="Row 0 = north/+y")
        for axis in axes:
            axis.set_xticks(range(axis.images[0].get_array().shape[1]))
            axis.set_yticks(range(axis.images[0].get_array().shape[0]))
        plt.show()

        map_summary = pd.DataFrame([
            ("FA fuel positions", int(np.sum(pin_symbols == "F"))),
            ("FA poison positions", int(np.sum(pin_symbols == "B"))),
            ("FA water positions", int(np.sum(pin_symbols == "W"))),
            ("Core fuel assemblies", int(np.sum(core_symbols != "water"))),
            ("Core water assemblies", int(np.sum(core_symbols == "water"))),
        ], columns=["item", "count"])
        display(map_summary)
        """
    ),
    md("## 3. Material OpenMC inline"),
    code(
        r"""
        def make_u3si2(name, enrichment, density, temperature):
            w235 = float(enrichment) / 100.0
            uranium_wf = {
                "U234": 0.0089 * w235,
                "U235": w235,
                "U236": 0.0046 * w235,
            }
            uranium_wf["U238"] = 1.0 - sum(uranium_wf.values())
            moles = {nuc: fraction / atomic_mass(nuc) for nuc, fraction in uranium_wf.items()}
            total = sum(moles.values())
            material = openmc.Material(name=name)
            for nuclide, value in moles.items():
                material.add_nuclide(nuclide, 3.0 * value / total, "ao")
            material.add_element("Si", 2.0, "ao")
            material.set_density("g/cc", float(density))
            material.temperature = float(temperature)
            return material


        fuel_materials = {
            zone: make_u3si2(
                f"Fuel {zone} U3Si2", enrichment,
                FUEL_DENSITY_G_CM3, FUEL_TEMPERATURE_K,
            )
            for zone, enrichment in ENRICHMENT_WT_PERCENT.items()
        }
        poison_materials = {}
        if POISON_TYPE != "none":
            oxide = openmc.Material(name="Gd2O3" if POISON_TYPE == "gadolinia" else "Er2O3")
            oxide.add_element("Gd" if POISON_TYPE == "gadolinia" else "Er", 2.0, "ao")
            oxide.add_nuclide("O16", 3.0, "ao")
            oxide.set_density("g/cc", 7.407 if POISON_TYPE == "gadolinia" else 8.64)
            concentration = float(POISON_CONCENTRATION_WT_PERCENT) / 100.0
            for zone, fuel in fuel_materials.items():
                mixed = openmc.Material.mix_materials(
                    [fuel, oxide], [1.0 - concentration, concentration], "wo"
                )
                mixed.name = f"Fuel {zone} + {POISON_TYPE}"
                mixed.temperature = FUEL_TEMPERATURE_K
                poison_materials[zone] = mixed

        water_state = IAPWS97(P=WATER_PRESSURE_MPA, T=MODERATOR_TEMPERATURE_K)
        moderator = openmc.Material(name="Water moderator")
        moderator.add_nuclide("H1", 2.0, "ao")
        moderator.add_nuclide("O16", 1.0, "ao")
        moderator.set_density("g/cc", water_state.rho / 1000.0)
        moderator.add_s_alpha_beta("c_H_in_H2O")
        moderator.temperature = MODERATOR_TEMPERATURE_K

        cladding = openmc.Material(name="SiC cladding")
        cladding.add_element("Si", 1.0, "ao")
        cladding.add_nuclide("C12", 0.9893, "ao")
        cladding.add_nuclide("C13", 0.0107, "ao")
        cladding.set_density("g/cc", CLAD_DENSITY_G_CM3)
        cladding.add_s_alpha_beta("c_C_in_SiC")
        cladding.add_s_alpha_beta("c_Si_in_SiC")
        cladding.temperature = CLAD_TEMPERATURE_K

        helium = openmc.Material(name="Helium gap")
        helium.add_element("He", 1.0, "ao")
        helium.set_density("g/cc", 0.178e-3)
        helium.temperature = GAP_TEMPERATURE_K

        spacer = openmc.Material(name="Spacer zirconium alloy")
        spacer_fractions = {"Zr": 0.988, "Sn": 0.015, "Cr": 0.001, "Fe": 0.002}
        total_fraction = sum(spacer_fractions.values())
        for element, fraction in spacer_fractions.items():
            spacer.add_element(element, fraction / total_fraction, "wo")
        spacer.set_density("g/cc", 6.55)
        spacer.temperature = MODERATOR_TEMPERATURE_K

        materials = openmc.Materials([
            *fuel_materials.values(), *poison_materials.values(),
            moderator, cladding, helium, spacer,
        ])
        if CROSS_SECTIONS:
            materials.cross_sections = CROSS_SECTIONS

        material_rows = []
        for material in materials:
            material_rows.append({
                "id": material.id,
                "name": material.name,
                "density_g_cm3": material.density,
                "temperature_K": material.temperature,
                "nuclides": ", ".join(item[0] for item in material.nuclides),
            })
        material_df = pd.DataFrame(material_rows)
        material_df.to_csv(RUN_DIR / "material_audit.csv", index=False)
        display(material_df)
        """
    ),
    md("## 4. Geometri pin, fuel assembly, dan core"),
    code(
        r"""
        PIN_HEIGHT_CM = 200.0
        SPACER_THICKNESS_CM = 0.1016
        CORE_RADIUS_CM = 121.4655689
        AXIAL_REFLECTOR_CM = 60.0

        clad_outer_radius = FUEL_RADIUS_CM + GAP_THICKNESS_CM + CLAD_THICKNESS_CM
        available_half_pitch = PIN_PITCH_CM / 2.0 - SPACER_THICKNESS_CM / 2.0
        if clad_outer_radius >= available_half_pitch:
            raise ValueError("Fuel pin overlaps spacer inner box")

        pin_bottom = openmc.ZPlane(z0=-PIN_HEIGHT_CM / 2.0)
        pin_top = openmc.ZPlane(z0=PIN_HEIGHT_CM / 2.0)
        spacer_planes = [
            openmc.ZPlane(z0=z) for z in (-100, -96, -51, -47, -2, 2, 47, 51, 96, 100)
        ]
        spacer_axial_region = (
            (+spacer_planes[0] & -spacer_planes[1])
            | (+spacer_planes[2] & -spacer_planes[3])
            | (+spacer_planes[4] & -spacer_planes[5])
            | (+spacer_planes[6] & -spacer_planes[7])
            | (+spacer_planes[8] & -spacer_planes[9])
        )
        non_spacer_axial_region = ~spacer_axial_region

        fuel_cylinder = openmc.ZCylinder(r=FUEL_RADIUS_CM)
        gap_cylinder = openmc.ZCylinder(r=FUEL_RADIUS_CM + GAP_THICKNESS_CM)
        clad_cylinder = openmc.ZCylinder(r=clad_outer_radius)
        pin_box = openmc.model.RectangularParallelepiped(
            -PIN_PITCH_CM / 2, PIN_PITCH_CM / 2,
            -PIN_PITCH_CM / 2, PIN_PITCH_CM / 2,
            -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
        )
        inner_pin_box = openmc.model.RectangularParallelepiped(
            -PIN_PITCH_CM / 2 + SPACER_THICKNESS_CM / 2,
            PIN_PITCH_CM / 2 - SPACER_THICKNESS_CM / 2,
            -PIN_PITCH_CM / 2 + SPACER_THICKNESS_CM / 2,
            PIN_PITCH_CM / 2 - SPACER_THICKNESS_CM / 2,
            -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
        )

        fuel_region = -fuel_cylinder & +pin_bottom & -pin_top
        gap_region = +fuel_cylinder & -gap_cylinder & +pin_bottom & -pin_top
        clad_region = +gap_cylinder & -clad_cylinder & +pin_bottom & -pin_top
        normal_water_region = -pin_box & +clad_cylinder & non_spacer_axial_region
        spacer_water_region = -inner_pin_box & +clad_cylinder & spacer_axial_region
        spacer_metal_region = -pin_box & +inner_pin_box & spacer_axial_region

        fuel_cells_for_tally = []


        def make_fuel_pin(material, tag):
            fuel_cell = openmc.Cell(name=f"fuel_{tag}", fill=material, region=fuel_region)
            universe = openmc.Universe(name=f"fuel pin {tag}", cells=[
                fuel_cell,
                openmc.Cell(name=f"gap_{tag}", fill=helium, region=gap_region),
                openmc.Cell(name=f"clad_{tag}", fill=cladding, region=clad_region),
                openmc.Cell(name=f"water_{tag}", fill=moderator, region=normal_water_region),
                openmc.Cell(name=f"spacer_water_{tag}", fill=moderator, region=spacer_water_region),
                openmc.Cell(name=f"spacer_{tag}", fill=spacer, region=spacer_metal_region),
            ])
            fuel_cells_for_tally.append((fuel_cell, tag))
            return universe


        normal_pin_universes = {
            zone: make_fuel_pin(material, zone)
            for zone, material in fuel_materials.items()
        }
        if POISON_TYPE == "none":
            poison_pin_universes = normal_pin_universes.copy()
        else:
            prefix = "Gd" if POISON_TYPE == "gadolinia" else "Er"
            poison_pin_universes = {
                zone: make_fuel_pin(material, f"{prefix}{zone}")
                for zone, material in poison_materials.items()
            }
        water_pin_universe = openmc.Universe(name="water pin", cells=[
            openmc.Cell(name="water pin cell", fill=moderator, region=-pin_box)
        ])
        """
    ),
    code(
        r"""
        assembly_inner_half = PIN_PITCH_CM * 15 / 2.0
        assembly_outer_half = assembly_inner_half + SPACER_THICKNESS_CM
        assembly_pitch = 2.0 * assembly_outer_half
        assembly_box = openmc.model.RectangularParallelepiped(
            -assembly_inner_half, assembly_inner_half,
            -assembly_inner_half, assembly_inner_half,
            -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
        )
        spacer_box = openmc.model.RectangularParallelepiped(
            -assembly_outer_half, assembly_outer_half,
            -assembly_outer_half, assembly_outer_half,
            -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
        )
        assembly_region = -assembly_box
        radial_frame = +assembly_box & -spacer_box
        assembly_spacer_region = radial_frame & spacer_axial_region
        assembly_water_region = radial_frame & ~spacer_axial_region

        infinite_water_universe = openmc.Universe(cells=[
            openmc.Cell(name="infinite water", fill=moderator)
        ])
        assembly_lattices = {}
        assembly_universes = {}
        for zone in ("A", "B", "C"):
            rows = []
            for symbols in ASSEMBLY_PIN_MAP:
                row = []
                for symbol in symbols:
                    if symbol == "F":
                        row.append(normal_pin_universes[zone])
                    elif symbol == "B":
                        row.append(poison_pin_universes[zone])
                    elif symbol == "W":
                        row.append(water_pin_universe)
                    else:
                        raise ValueError(f"Simbol pin tidak dikenal: {symbol}")
                rows.append(row)
            lattice = openmc.RectLattice(name=f"assembly lattice {zone}")
            lattice.pitch = (PIN_PITCH_CM, PIN_PITCH_CM)
            lattice.lower_left = (-assembly_inner_half, -assembly_inner_half)
            lattice.universes = rows
            lattice.outer = infinite_water_universe
            assembly_lattices[zone] = lattice
            assembly_universes[zone] = openmc.Universe(
                name=f"fuel assembly {zone}", cells=[
                    openmc.Cell(name=f"assembly lattice {zone}", fill=lattice, region=assembly_region),
                    openmc.Cell(name=f"assembly spacer {zone}", fill=spacer, region=assembly_spacer_region),
                    openmc.Cell(name=f"assembly water gap {zone}", fill=moderator, region=assembly_water_region),
                ]
            )

        water_assembly_universe = openmc.Universe(name="water assembly", cells=[
            openmc.Cell(name="water assembly cell", fill=moderator, region=-spacer_box)
        ])
        core_lattice = openmc.RectLattice(name="core lattice 9x9")
        core_lattice.pitch = (assembly_pitch, assembly_pitch)
        core_lattice.lower_left = (-4.5 * assembly_pitch, -4.5 * assembly_pitch)
        core_lattice.universes = [
            [water_assembly_universe if value == "water" else assembly_universes[value] for value in row]
            for row in CORE_FUEL_MAP
        ]
        core_lattice.outer = infinite_water_universe

        core_half_width = 4.5 * assembly_pitch
        core_box = openmc.model.RectangularParallelepiped(
            -core_half_width, core_half_width,
            -core_half_width, core_half_width,
            -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
        )
        core_cylinder = openmc.ZCylinder(r=CORE_RADIUS_CM, boundary_type="vacuum")
        core_bottom = openmc.ZPlane(
            z0=-PIN_HEIGHT_CM / 2 - AXIAL_REFLECTOR_CM, boundary_type="vacuum"
        )
        core_top = openmc.ZPlane(
            z0=PIN_HEIGHT_CM / 2 + AXIAL_REFLECTOR_CM, boundary_type="vacuum"
        )
        active_core_region = -core_box & -core_cylinder & +pin_bottom & -pin_top
        reflector_region = +core_box & -core_cylinder & +core_bottom & -core_top
        root_universe = openmc.Universe(name="full core root", cells=[
            openmc.Cell(name="active core", fill=core_lattice, region=active_core_region),
            openmc.Cell(name="water reflector", fill=moderator, region=reflector_region),
        ])
        geometry = openmc.Geometry(root_universe)
        geometry.determine_paths()

        boundary_df = pd.DataFrame([
            {
                "id": surface.id,
                "type": type(surface).__name__,
                "boundary": surface.boundary_type,
            }
            for surface in geometry.get_all_surfaces().values()
            if surface.boundary_type != "transmission"
        ])
        display(boundary_df)
        """
    ),
    md("## 5. Settings dan tally minimum untuk quick run"),
    code(
        r"""
        source_box = openmc.stats.Box(
            (-core_half_width, -core_half_width, -PIN_HEIGHT_CM / 2),
            ( core_half_width,  core_half_width,  PIN_HEIGHT_CM / 2),
        )
        settings = openmc.Settings()
        settings.run_mode = "eigenvalue"
        settings.source = openmc.IndependentSource(
            space=source_box, constraints={"fissionable": True}
        )
        settings.generations_per_batch = QUICK_SETTINGS["generations_per_batch"]
        settings.batches = QUICK_SETTINGS["batches"]
        settings.inactive = QUICK_SETTINGS["inactive"]
        settings.particles = QUICK_SETTINGS["particles"]
        settings.seed = QUICK_SETTINGS["seed"]
        settings.temperature = {"method": "interpolation", "tolerance": 10.0}

        entropy_mesh = openmc.RegularMesh(name="entropy mesh")
        entropy_mesh.lower_left = (-core_half_width, -core_half_width, -PIN_HEIGHT_CM / 2)
        entropy_mesh.upper_right = (core_half_width, core_half_width, PIN_HEIGHT_CM / 2)
        entropy_mesh.dimension = (9, 9, AXIAL_MESH_BINS)
        settings.entropy_mesh = entropy_mesh

        radial_mesh = openmc.RegularMesh(name="assembly radial power")
        radial_mesh.lower_left = entropy_mesh.lower_left
        radial_mesh.upper_right = entropy_mesh.upper_right
        radial_mesh.dimension = (9, 9, 1)
        radial_tally = openmc.Tally(name="kappa_fission_radial")
        radial_tally.filters = [openmc.MeshFilter(radial_mesh)]
        radial_tally.scores = ["kappa-fission"]

        axial_mesh = openmc.RegularMesh(name="axial power")
        axial_mesh.lower_left = entropy_mesh.lower_left
        axial_mesh.upper_right = entropy_mesh.upper_right
        axial_mesh.dimension = (1, 1, AXIAL_MESH_BINS)
        axial_tally = openmc.Tally(name="kappa_fission_axial")
        axial_tally.filters = [openmc.MeshFilter(axial_mesh)]
        axial_tally.scores = ["kappa-fission"]

        pin_tallies = []
        for fuel_cell, tag in fuel_cells_for_tally:
            tally = openmc.Tally(name=f"fission_pin_{tag}")
            tally.filters = [openmc.DistribcellFilter(fuel_cell)]
            tally.scores = ["fission"]
            pin_tallies.append(tally)
        tallies = openmc.Tallies([radial_tally, axial_tally, *pin_tallies])
        model = openmc.Model(
            geometry=geometry, materials=materials, settings=settings, tallies=tallies
        )

        settings_df = pd.DataFrame([
            ("run_mode", settings.run_mode),
            ("generations_per_batch", settings.generations_per_batch),
            ("batches", settings.batches),
            ("inactive", settings.inactive),
            ("particles", settings.particles),
            ("seed", settings.seed),
            ("active_histories", (settings.batches - settings.inactive) * settings.generations_per_batch * settings.particles),
        ], columns=["setting", "value"])
        tally_df = pd.DataFrame([
            {
                "id": tally.id,
                "name": tally.name,
                "filters": ", ".join(type(item).__name__ for item in tally.filters),
                "scores": ", ".join(tally.scores),
            }
            for tally in tallies
        ])
        display(settings_df)
        display(tally_df)
        """
    ),
    md("## 6. Ekspor XML, pin map, provenance, dan round-trip"),
    code(
        r"""
        model.export_to_xml(directory=RUN_DIR)

        path_pattern = re.compile(r"l\d+\((-?\d+),(-?\d+)\)")
        pin_records = []
        for fuel_cell, tag in fuel_cells_for_tally:
            for instance, cell_path in enumerate(fuel_cell.paths):
                matches = path_pattern.findall(cell_path)
                if len(matches) < 2:
                    raise RuntimeError(f"Fuel path tidak memiliki dua lattice level: {cell_path}")
                (core_i, core_j), (pin_i, pin_j) = matches[:2]
                core_i, core_j, pin_i, pin_j = map(int, (core_i, core_j, pin_i, pin_j))
                x_core = core_lattice.lower_left[0] + (core_i + 0.5) * core_lattice.pitch[0]
                y_core = core_lattice.lower_left[1] + (core_j + 0.5) * core_lattice.pitch[1]
                x_pin = -assembly_inner_half + (pin_i + 0.5) * PIN_PITCH_CM
                y_pin = -assembly_inner_half + (pin_j + 0.5) * PIN_PITCH_CM
                pin_records.append({
                    "fuel_type": tag,
                    "instance": instance,
                    "core_i": core_i,
                    "core_j": core_j,
                    "pin_i": pin_i,
                    "pin_j": pin_j,
                    "x_cm": x_core + x_pin,
                    "y_cm": y_core + y_pin,
                })
        pin_geometry_df = pd.DataFrame(pin_records)
        pin_geometry_df.to_csv(RUN_DIR / "pin_geometry_map.csv", index=False)

        audit_identity["audit_id"] = AUDIT_ID
        audit_identity["production_settings_reference_not_used"] = PRODUCTION_SETTINGS_REFERENCE
        audit_identity["quick_run_not_for_publication"] = True
        (RUN_DIR / "audit_inputs.json").write_text(
            json.dumps(audit_identity, indent=2, sort_keys=True), encoding="utf-8"
        )

        xml_rows = []
        for filename in ("materials.xml", "geometry.xml", "settings.xml", "tallies.xml"):
            path = RUN_DIR / filename
            xml_rows.append({
                "file": filename,
                "exists": path.is_file(),
                "size_bytes": path.stat().st_size if path.is_file() else 0,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
            })
        xml_df = pd.DataFrame(xml_rows)
        xml_df.to_csv(RUN_DIR / "xml_inventory.csv", index=False)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", openmc.IDWarning)
            loaded_materials = openmc.Materials.from_xml(RUN_DIR / "materials.xml")
            loaded_geometry = openmc.Geometry.from_xml(
                RUN_DIR / "geometry.xml", materials=loaded_materials
            )
            loaded_settings = openmc.Settings.from_xml(RUN_DIR / "settings.xml")
            loaded_tallies = openmc.Tallies.from_xml(RUN_DIR / "tallies.xml")
        roundtrip_df = pd.DataFrame([
            ("materials", len(loaded_materials)),
            ("geometry_cells", len(loaded_geometry.get_all_cells())),
            ("geometry_surfaces", len(loaded_geometry.get_all_surfaces())),
            ("tallies", len(loaded_tallies)),
        ], columns=["object", "count"])
        roundtrip_df.to_csv(RUN_DIR / "xml_roundtrip.csv", index=False)
        display(xml_df)
        display(roundtrip_df)
        print(f"Input audit tersedia di: {RUN_DIR}")
        """
    ),
    md("## 7. Plot geometri OpenMC opsional"),
    code(
        r"""
        plots = []
        plot_specs = [
            # Pusat core adalah water pin; geser satu pitch agar fuel/gap/clad terlihat.
            (1, "pin_xy", "xy", (-PIN_PITCH_CM, 0, 10), (PIN_PITCH_CM, PIN_PITCH_CM), (800, 800)),
            (2, "assembly_xy", "xy", (0, 0, 10), (assembly_pitch, assembly_pitch), (1000, 1000)),
            (3, "core_xy_non_spacer", "xy", (0, 0, 10), (2 * CORE_RADIUS_CM, 2 * CORE_RADIUS_CM), (1200, 1200)),
            (4, "core_xy_spacer", "xy", (0, 0, 0), (2 * core_half_width, 2 * core_half_width), (1200, 1200)),
            (5, "core_xz", "xz", (0, 0, 0), (2 * CORE_RADIUS_CM, PIN_HEIGHT_CM + 2 * AXIAL_REFLECTOR_CM), (1200, 900)),
        ]
        for plot_id, name, basis, origin, width, pixels in plot_specs:
            plot = openmc.Plot(plot_id=plot_id)
            plot.name = name
            plot.filename = name
            plot.basis = basis
            plot.origin = origin
            plot.width = width
            plot.pixels = pixels
            plot.color_by = "material"
            plots.append(plot)
        openmc.Plots(plots).export_to_xml(RUN_DIR / "plots.xml")

        if RUN_OPENMC_PLOTS:
            if OPENMC_EXEC is None:
                raise FileNotFoundError("Executable openmc tidak ditemukan")
            openmc.plot_geometry(cwd=RUN_DIR, openmc_exec=OPENMC_EXEC, output=True)
            for _, name, *_ in plot_specs:
                path = RUN_DIR / f"{name}.png"
                if path.is_file():
                    display(Image(filename=str(path)))
        else:
            print("RUN_OPENMC_PLOTS=False — plots.xml dibuat, executable plot belum dijalankan")
        """
    ),
    md("## 8. Geometry-debug opsional"),
    code(
        r"""
        geometry_debug_passed = None
        if RUN_GEOMETRY_DEBUG:
            if OPENMC_EXEC is None:
                raise FileNotFoundError("Executable openmc tidak ditemukan")
            if not CROSS_SECTIONS or not Path(CROSS_SECTIONS).is_file():
                raise FileNotFoundError("Cross sections diperlukan untuk geometry-debug")
            openmc.run(
                cwd=RUN_DIR, openmc_exec=OPENMC_EXEC,
                threads=THREADS, geometry_debug=True, output=True,
            )
            geometry_debug_passed = True
        else:
            print("RUN_GEOMETRY_DEBUG=False — geometry-debug belum dijalankan")
        """
    ),
    md("## 9. Quick OpenMC run opsional"),
    code(
        r"""
        if RUN_OPENMC:
            if OPENMC_EXEC is None:
                raise FileNotFoundError("Executable openmc tidak ditemukan")
            if not CROSS_SECTIONS or not Path(CROSS_SECTIONS).is_file():
                raise FileNotFoundError("Cross sections diperlukan untuk transport")
            openmc.run(cwd=RUN_DIR, openmc_exec=OPENMC_EXEC, threads=THREADS, output=True)
        else:
            print("RUN_OPENMC=False — transport neutron tidak dijalankan")
        """
    ),
    md("## 10. Hasil quick run: k-effective, PPF, dan konvergensi"),
    code(
        r"""
        def statepoint_batch(path):
            match = re.search(r"statepoint\.(\d+)\.h5$", path.name)
            return int(match.group(1)) if match else -1


        statepoints = sorted(RUN_DIR.glob("statepoint.*.h5"), key=statepoint_batch)
        statepoint_path = statepoints[-1] if statepoints else None
        results_df = pd.DataFrame()
        pin_power_df = pd.DataFrame()
        radial_power = axial_power = entropy = k_generation = None

        if statepoint_path is None:
            print("Belum ada statepoint. Aktifkan RUN_OPENMC hanya setelah audit geometri selesai.")
        else:
            with openmc.StatePoint(statepoint_path) as statepoint:
                keff = statepoint.keff
                entropy = np.asarray(statepoint.entropy, dtype=float) if statepoint.entropy is not None else None
                k_generation = np.asarray(statepoint.k_generation, dtype=float)

                radial = statepoint.get_tally(name="kappa_fission_radial")
                radial_power = np.squeeze(
                    radial.get_reshaped_data(value="mean", expand_dims=True)
                )
                axial = statepoint.get_tally(name="kappa_fission_axial")
                axial_power = np.squeeze(
                    axial.get_reshaped_data(value="mean", expand_dims=True)
                )
                if radial_power.shape != (9, 9):
                    raise RuntimeError(f"Radial mesh harus (9,9), diperoleh {radial_power.shape}")
                if axial_power.shape != (AXIAL_MESH_BINS,):
                    raise RuntimeError(
                        f"Axial mesh harus ({AXIAL_MESH_BINS},), diperoleh {axial_power.shape}"
                    )

                pin_frames = []
                for fuel_cell, tag in fuel_cells_for_tally:
                    tally = statepoint.get_tally(name=f"fission_pin_{tag}")
                    means = np.ravel(tally.mean)
                    stds = np.ravel(tally.std_dev)
                    mapping = pin_geometry_df.loc[
                        pin_geometry_df.fuel_type == tag
                    ].sort_values("instance").copy()
                    if len(mapping) != len(means):
                        raise RuntimeError(f"Pin map/tally mismatch {tag}: {len(mapping)} != {len(means)}")
                    mapping["mean"] = means
                    mapping["std_dev"] = stds
                    pin_frames.append(mapping)
                pin_power_df = pd.concat(pin_frames, ignore_index=True)
                positive = pin_power_df["mean"] > 0
                mean_pin = pin_power_df.loc[positive, "mean"].mean()
                pin_power_df["relative_power"] = pin_power_df["mean"] / mean_pin
                pin_power_df["relative_uncertainty"] = (
                    pin_power_df["std_dev"] / pin_power_df["mean"].replace(0, np.nan)
                )
                radial_positive = radial_power[radial_power > 0]
                axial_positive = axial_power[axial_power > 0]
                results_df = pd.DataFrame([{
                    "statepoint": statepoint_path.name,
                    "keff": keff.nominal_value,
                    "keff_std_dev": keff.std_dev,
                    "keff_std_dev_pcm": keff.std_dev * 1e5,
                    "radial_ppf": np.nanmax(radial_positive) / np.nanmean(radial_positive),
                    "axial_ppf": np.nanmax(axial_positive) / np.nanmean(axial_positive),
                    "pin_ppf": pin_power_df["relative_power"].max(),
                    "max_pin_relative_uncertainty": pin_power_df["relative_uncertainty"].max(),
                    "quick_run_not_for_publication": True,
                }])
            results_df.to_csv(RUN_DIR / "quick_run_summary.csv", index=False)
            pin_power_df.to_csv(RUN_DIR / "pin_power_results.csv", index=False)
            display(results_df.T)
        """
    ),
    code(
        r"""
        if statepoint_path is not None:
            fig, axes = plt.subplots(2, 3, figsize=(18, 10), constrained_layout=True)
            image = axes[0, 0].imshow(radial_power, origin="lower", cmap="inferno")
            axes[0, 0].set(title="Assembly radial kappa-fission", xlabel="x bin", ylabel="y bin")
            fig.colorbar(image, ax=axes[0, 0])

            z_centres = np.linspace(
                -PIN_HEIGHT_CM / 2, PIN_HEIGHT_CM / 2,
                AXIAL_MESH_BINS, endpoint=False,
            ) + PIN_HEIGHT_CM / (2 * AXIAL_MESH_BINS)
            normalized_axial = axial_power / np.nanmean(axial_power[axial_power > 0])
            axes[0, 1].plot(z_centres, normalized_axial, marker="o")
            axes[0, 1].set(title="Normalized axial power", xlabel="z [cm]", ylabel="relative power")
            axes[0, 1].grid(alpha=0.3)

            scatter = axes[0, 2].scatter(
                pin_power_df.x_cm, pin_power_df.y_cm,
                c=pin_power_df.relative_power, s=8, cmap="turbo",
            )
            axes[0, 2].set(title="Pin relative fission", xlabel="x [cm]", ylabel="y [cm]", aspect="equal")
            fig.colorbar(scatter, ax=axes[0, 2], label="relative power")

            inactive_end = settings.inactive * settings.generations_per_batch
            if entropy is not None and entropy.size:
                axes[1, 0].plot(np.arange(1, entropy.size + 1), entropy)
                axes[1, 0].axvline(inactive_end, color="red", linestyle="--", label="active start")
                axes[1, 0].legend()
            axes[1, 0].set(title="Shannon entropy", xlabel="generation", ylabel="entropy")
            axes[1, 0].grid(alpha=0.3)

            if k_generation is not None and k_generation.size:
                axes[1, 1].plot(np.arange(1, k_generation.size + 1), k_generation, alpha=0.7)
                axes[1, 1].axvline(inactive_end, color="red", linestyle="--", label="active start")
                axes[1, 1].legend()
            axes[1, 1].set(title="k per generation", xlabel="generation", ylabel="k")
            axes[1, 1].grid(alpha=0.3)

            summary = results_df.iloc[0]
            axes[1, 2].axis("off")
            axes[1, 2].text(
                0.05, 0.95,
                f"Engineering smoke test\n\n"
                f"k-eff = {summary.keff:.6f} ± {summary.keff_std_dev:.6f}\n"
                f"Radial PPF = {summary.radial_ppf:.3f}\n"
                f"Axial PPF = {summary.axial_ppf:.3f}\n"
                f"Pin PPF = {summary.pin_ppf:.3f}\n\n"
                "NOT FOR PUBLICATION",
                va="top", family="monospace",
            )
            plt.show()
        """
    ),
    md("## 11. Checklist engineering"),
    code(
        r"""
        checks = [
            ("FA map 15×15", pin_symbols.shape == (15, 15), pin_symbols.shape),
            ("Core map 9×9", core_symbols.shape == (9, 9), core_symbols.shape),
            ("17 water-pin positions", int(np.sum(pin_symbols == "W")) == 17, int(np.sum(pin_symbols == "W"))),
            ("32 poison-pin positions", int(np.sum(pin_symbols == "B")) == 32, int(np.sum(pin_symbols == "B"))),
            ("12 water assemblies", int(np.sum(core_symbols == "water")) == 12, int(np.sum(core_symbols == "water"))),
            ("Material densities positive", bool((material_df.density_g_cm3 > 0).all()), len(material_df)),
            ("Three vacuum boundaries", len(boundary_df) == 3, len(boundary_df)),
            ("Four XML inputs exported", bool((xml_df.exists & (xml_df.size_bytes > 0)).all()), str(RUN_DIR)),
            ("XML round-trip readable", bool((roundtrip_df["count"] > 0).all()), len(roundtrip_df)),
            ("Pin geometry map non-empty", not pin_geometry_df.empty, len(pin_geometry_df)),
            (
                "OpenMC geometry plots",
                all((RUN_DIR / f"{name}.png").is_file() for _, name, *_ in plot_specs)
                if RUN_OPENMC_PLOTS else None,
                RUN_OPENMC_PLOTS,
            ),
            ("Geometry-debug passed", geometry_debug_passed, RUN_GEOMETRY_DEBUG),
            (
                "Statepoint available",
                statepoint_path is not None if RUN_OPENMC else None,
                statepoint_path.name if statepoint_path else None,
            ),
            (
                "Finite k-effective and PPF",
                bool(np.isfinite(results_df[["keff", "radial_ppf", "axial_ppf", "pin_ppf"]].to_numpy()).all())
                if not results_df.empty else None,
                "quick run",
            ),
        ]
        checklist_df = pd.DataFrame(checks, columns=["check", "passed", "evidence"])
        checklist_df["status"] = checklist_df.passed.map({True: "PASS", False: "FAIL"}).fillna("NOT RUN")
        checklist_df.to_csv(RUN_DIR / "audit_checklist.csv", index=False)
        display(checklist_df[["check", "status", "evidence"]])
        """
    ),
    md(
        r"""
        ## Batas interpretasi

        - Model ini merupakan salinan inline untuk audit independen; ia bukan
          single source of truth campaign dan dapat mengalami model drift.
        - Quick settings sengaja jauh lebih ringan daripada setting produksi.
        - Full-core dengan vacuum boundary memberikan $k_{eff}$, bukan $k_{inf}$.
        - Notebook tidak menggantikan convergence study, independent seeds,
          campaign LHS, surrogate validation, UQ/SA, reliability, maupun
          quality gate publikasi.
        - Sebelum menyimpulkan bahwa model produksi benar, bandingkan tabel
          asumsi, loading map, XML inventory, dan hasil nominal dengan model
          authoritative secara eksplisit.
        """
    ),
]


for index, cell in enumerate(cells):
    cell["id"] = f"cell-{index:02d}"

notebook = nbf.v4.new_notebook(
    cells=cells,
    metadata={
        "kernelspec": {
            "display_name": "Python (openmc-env)",
            "language": "python",
            "name": "openmc-env",
        },
        "language_info": {"name": "python", "pygments_lexer": "ipython3"},
    },
)

joined_code = "\n".join(cell.source for cell in cells if cell.cell_type == "code")
for guard in (
    "RUN_OPENMC_PLOTS = False",
    "RUN_GEOMETRY_DEBUG = False",
    "RUN_OPENMC = False",
):
    if guard not in joined_code:
        raise RuntimeError(f"Guard aman hilang dari notebook: {guard}")

nbf.validate(notebook)
nbf.write(notebook, OUTPUT)
print(f"Wrote {OUTPUT} ({len(cells)} cells)")
