#!/usr/bin/env python3
# Last updated: 2026-09-11 21:32:02 WIB
"""Bangun notebook validasi manual model OpenMC non-control-rod.

Notebook dihasilkan lewat script agar cell, metadata kernel, dan urutan analisis
dapat diperbarui secara reproducible. Script ini tidak menjalankan OpenMC.
"""

from __future__ import annotations

from pathlib import Path
import textwrap

import nbformat as nbf


HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "manual_openmc_model_validation.ipynb"


def md(text: str):
    return nbf.v4.new_markdown_cell(textwrap.dedent(text).strip())


def code(text: str):
    return nbf.v4.new_code_cell(textwrap.dedent(text).strip())


cells = [
    md(
        r"""
        # Validasi Manual Model OpenMC — flexBP non-Control-Rod

        **Last updated:** 2026-09-11 21:32:02 WIB  
        **Tujuan:** memeriksa material, geometri fuel assembly (FA), geometri core,
        settings, tally, konvergensi sumber, dan QoI dari model yang sama dengan
        campaign `reactor/run_lhs.py`.

        Notebook ini **tidak membangun model tandingan**. Input OpenMC dibuat oleh
        `base_model.generate_core_xmls()`, sedangkan post-processing memakai fungsi
        yang sama dengan pipeline campaign.

        > `RUN_OPENMC=False` secara default. Menjalankan **Run All** tidak akan
        > memulai transport neutron sampai pengguna mengaktifkannya secara eksplisit.
        """
    ),
    md(
        r"""
        ## Urutan penggunaan

        1. Aktifkan environment OpenMC dan pilih kernel yang sama.
        2. Jalankan cell import dan konfigurasi.
        3. Pilih `POISON_TYPE`: `none`, `gadolinia`, atau `erbia`.
        4. Gunakan `RUN_MODE="geometry_only"` untuk pemeriksaan input/geometri.
        5. Untuk smoke test, pilih `quick_check`; hasilnya **bukan hasil ilmiah**.
        6. Untuk hasil yang dapat dianalisis, pilih `production` dan set
           `RUN_OPENMC=True`.
        7. Periksa tabel QoI, plot konvergensi, peta daya, spektrum, dan checklist.

        Semua artefak ditulis ke `notebook_runs/<design_id>/`. Folder campaign LHS
        dan XML di root project tidak disentuh.
        """
    ),
    code(
        r"""
        # Import dan penemuan project root
        from __future__ import annotations

        import contextlib
        import hashlib
        import json
        import os
        import shutil
        import sys
        import warnings
        from pathlib import Path

        import matplotlib.pyplot as plt
        import numpy as np
        import pandas as pd
        import openmc
        from IPython.display import Image, Markdown, display


        def find_project_root(start: Path) -> Path:
            current = start.resolve()
            for candidate in (current, *current.parents):
                if (candidate / "reactor/base_model.py").is_file() and (candidate / "reactor/run_lhs.py").is_file():
                    return candidate
            raise FileNotFoundError(
                "Project root tidak ditemukan. Jalankan notebook dari folder project "
                "atau dari subfolder notebooks/."
            )


        PROJECT_ROOT = find_project_root(Path.cwd())
        if str(PROJECT_ROOT) not in sys.path:
            sys.path.insert(0, str(PROJECT_ROOT))

        from reactor.base_model import (
            ASSEMBLY_PIN_MAP,
            DEFAULT_CROSS_SECTIONS,
            DEFAULT_POISON_CONCENTRATION,
            REACTOR_TYPES,
            generate_core_xmls,
        )
        from reactor.neutron_spectrum import extract_axial_spectrum, plot_spectrum_suite
        from reactor.power_distribution import (
            compute_assembly_ppf,
            compute_axial_ppf,
            compute_axial_shape,
            compute_pin_ppf,
            compute_total_ppf_fq,
            plot_axial_shape,
            plot_pin_power_map,
            z_bin_centers,
        )
        from reactor.reactor_physics import analyze_reactor_physics, plot_reactor_physics_suite
        from reactor.simulation_config import OPENMC_RUN_SETTINGS, active_histories

        print(f"Project root : {PROJECT_ROOT}")
        print(f"Python       : {sys.executable}")
        print(f"OpenMC API   : {openmc.__version__}")
        """
    ),
    code(
        r"""
        # ================================================================
        # KONFIGURASI PENGGUNA — ubah hanya cell ini untuk kasus lain
        # ================================================================
        POISON_TYPE = "none"                 # none | gadolinia | erbia
        POISON_CONCENTRATION = None           # None -> default model (0/10/10 wt%)

        MODEL_PARAMETERS = {
            "fuel_rad": 0.3101,
            "pin_pitch": 1.23225404,
            "enr_a": 6.80,
            "enr_b": 6.65,
            "enr_c": 6.50,
            "fuel_dens": 11.468,
            "clad_dens": 2.58,
            "clad_thickness": 0.057,
            "gap_thickness": 0.009,
            "mod_temp": 571.0,
            "fuel_temp": 900.0,
            "water_pressure": 15.0,
            "pin_ppf_tally": True,
            "axial_mesh_bins": 41,
            "spectrum_energy_bins": 150,
            "hot_channel_axial_bins": 11,
        }

        # geometry_only: bangun dan plot input, tanpa transport neutron.
        # quick_check  : statistik rendah; hanya smoke test, bukan hasil ilmiah.
        # production   : setting resmi reactor/simulation_config.py.
        RUN_MODE = "geometry_only"
        RUN_OPENMC = False
        RUN_GEOMETRY_PLOTS = True
        GEOMETRY_DEBUG = False
        THREADS = None                         # None -> default OpenMC

        QUICK_SETTINGS = {
            "generations_per_batch": 1,
            "batches": 30,
            "inactive": 10,
            "particles": 5_000,
        }

        OUTPUT_ROOT = PROJECT_ROOT / "notebook_runs"
        """
    ),
    code(
        r"""
        # Resolusi executable, cross sections, konsentrasi, dan design ID
        def first_existing(paths):
            for value in paths:
                if not value:
                    continue
                path = Path(value).expanduser()
                if path.is_file():
                    return path.resolve()
            return None


        OPENMC_EXEC = first_existing([
            os.environ.get("OPENMC_EXEC"),
            Path(sys.executable).with_name("openmc"),
            shutil.which("openmc"),
        ])

        configured_xs = None
        try:
            configured_xs = openmc.config.get("cross_sections")
        except Exception:
            pass

        CROSS_SECTIONS = first_existing([
            os.environ.get("OPENMC_CROSS_SECTIONS"),
            configured_xs,
            Path.home() / "openmc_data/endfb-viii.1-hdf5/cross_sections.xml",
            Path.home() / "openmc_data/endfb-vii.1-hdf5/cross_sections.xml",
            DEFAULT_CROSS_SECTIONS,
        ])

        if POISON_TYPE not in REACTOR_TYPES:
            raise ValueError(f"POISON_TYPE harus salah satu dari {REACTOR_TYPES}")
        if RUN_MODE not in {"geometry_only", "quick_check", "production"}:
            raise ValueError("RUN_MODE harus geometry_only, quick_check, atau production")

        if POISON_CONCENTRATION is None:
            POISON_CONCENTRATION = DEFAULT_POISON_CONCENTRATION[POISON_TYPE]
        POISON_CONCENTRATION = float(POISON_CONCENTRATION)

        if POISON_TYPE == "none" and POISON_CONCENTRATION != 0.0:
            raise ValueError("Kasus none harus memakai poison concentration 0 wt%")
        if POISON_TYPE != "none" and not 0.0 < POISON_CONCENTRATION < 100.0:
            raise ValueError("Konsentrasi poison harus di antara 0 dan 100 wt%")

        source_hashes = {}
        for filename in ("reactor/base_model.py", "reactor/simulation_config.py", "reactor/power_distribution.py", "reactor/reactor_physics.py"):
            data = (PROJECT_ROOT / filename).read_bytes()
            source_hashes[filename] = hashlib.sha256(data).hexdigest()

        fingerprint_payload = {
            "poison_type": POISON_TYPE,
            "poison_concentration": POISON_CONCENTRATION,
            "model_parameters": MODEL_PARAMETERS,
            "run_mode": RUN_MODE,
            "quick_settings": QUICK_SETTINGS if RUN_MODE == "quick_check" else None,
            "cross_sections": str(CROSS_SECTIONS) if CROSS_SECTIONS else None,
            "source_hashes": source_hashes,
        }
        DESIGN_ID = hashlib.sha256(
            json.dumps(fingerprint_payload, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        RUN_DIR = OUTPUT_ROOT / f"manual_{POISON_TYPE}_{DESIGN_ID}"
        PLOT_DIR = RUN_DIR / "manual_plots"

        preflight = pd.DataFrame([
            {"item": "OpenMC Python API", "value": openmc.__version__, "status": "OK"},
            {"item": "OpenMC executable", "value": str(OPENMC_EXEC), "status": "OK" if OPENMC_EXEC else "MISSING"},
            {"item": "Cross sections", "value": str(CROSS_SECTIONS), "status": "OK" if CROSS_SECTIONS else "MISSING"},
            {"item": "Poison type", "value": POISON_TYPE, "status": "OK"},
            {"item": "Poison concentration (wt%)", "value": POISON_CONCENTRATION, "status": "OK"},
            {"item": "Run mode", "value": RUN_MODE, "status": "OK"},
            {"item": "Transport enabled", "value": RUN_OPENMC, "status": "ARMED" if RUN_OPENMC else "LOCKED"},
            {"item": "Design ID", "value": DESIGN_ID, "status": "OK"},
            {"item": "Run directory", "value": str(RUN_DIR), "status": "OK"},
        ])
        display(preflight)

        if CROSS_SECTIONS is None:
            raise FileNotFoundError(
                "cross_sections.xml tidak ditemukan. Set OPENMC_CROSS_SECTIONS "
                "atau ubah daftar kandidat pada cell konfigurasi."
            )
        if (RUN_OPENMC or RUN_GEOMETRY_PLOTS) and OPENMC_EXEC is None:
            raise FileNotFoundError(
                "Executable openmc tidak ditemukan. Pastikan kernel memakai environment openmc-env."
            )
        """
    ),
    md(
        r"""
        ## 1. Bangun input OpenMC

        Model dibangun di direktori terisolasi. Untuk `quick_check`, hanya
        `settings.xml` pada direktori notebook yang diturunkan statistiknya;
        `reactor/simulation_config.py` tidak diubah.
        """
    ),
    code(
        r"""
        @contextlib.contextmanager
        def pushd(path: Path):
            old = Path.cwd()
            path.mkdir(parents=True, exist_ok=True)
            os.chdir(path)
            try:
                yield
            finally:
                os.chdir(old)


        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with pushd(RUN_DIR):
            generate_core_xmls(
                **MODEL_PARAMETERS,
                reactor_type=POISON_TYPE,
                poison_concentration=POISON_CONCENTRATION,
                cross_sections=str(CROSS_SECTIONS),
            )

            if RUN_MODE == "quick_check":
                quick = openmc.Settings.from_xml("settings.xml")
                for key, value in QUICK_SETTINGS.items():
                    setattr(quick, key, value)
                quick.export_to_xml("settings.xml")

        manifest = {
            **fingerprint_payload,
            "design_id": DESIGN_ID,
            "project_root": str(PROJECT_ROOT),
            "run_directory": str(RUN_DIR),
            "python": sys.version,
            "python_executable": sys.executable,
            "openmc_version": openmc.__version__,
            "openmc_executable": str(OPENMC_EXEC),
        }
        (RUN_DIR / "manual_input_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
        )

        required_inputs = [
            "materials.xml", "geometry.xml", "settings.xml", "tallies.xml",
            "pin_geometry_map.csv", "manual_input_manifest.json",
        ]
        input_status = pd.DataFrame([
            {
                "file": name,
                "exists": (RUN_DIR / name).is_file(),
                "size_bytes": (RUN_DIR / name).stat().st_size if (RUN_DIR / name).is_file() else 0,
            }
            for name in required_inputs
        ])
        display(input_status)
        assert input_status["exists"].all(), "Input bundle tidak lengkap"
        """
    ),
    code(
        r"""
        # Muat kembali objek dari XML: yang diperiksa sama dengan input executable OpenMC.
        # ID objek yang sama memang masih tercatat dari tahap konstruksi di atas;
        # warning duplikasi ID ini ditekan hanya selama round-trip XML dilakukan.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", openmc.IDWarning)
            materials = openmc.Materials.from_xml(RUN_DIR / "materials.xml")
            geometry = openmc.Geometry.from_xml(RUN_DIR / "geometry.xml", materials=materials)
            settings = openmc.Settings.from_xml(RUN_DIR / "settings.xml")
            tallies = openmc.Tallies.from_xml(RUN_DIR / "tallies.xml")
        pin_geometry_df = pd.read_csv(RUN_DIR / "pin_geometry_map.csv")

        print(f"Materials : {len(materials)}")
        print(f"Cells     : {len(geometry.get_all_cells())}")
        print(f"Surfaces  : {len(geometry.get_all_surfaces())}")
        print(f"Universes : {len(geometry.get_all_universes())}")
        print(f"Lattices  : {len(geometry.get_all_lattices())}")
        print(f"Pin rows  : {len(pin_geometry_df):,}")
        """
    ),
    md("## 2. Audit material, settings, tally, dan struktur geometri"),
    code(
        r"""
        material_rows = []
        for material in materials:
            nuclides = ", ".join(name for name, *_ in material.nuclides)
            material_rows.append({
                "id": material.id,
                "name": material.name,
                "density": material.density,
                "density_units": material.density_units,
                "temperature_K": material.temperature,
                "n_nuclides": len(material.nuclides),
                "nuclides": nuclides,
            })
        materials_df = pd.DataFrame(material_rows).sort_values("id")
        display(materials_df)

        if materials_df["density"].isna().any() or (materials_df["density"] <= 0).any():
            raise ValueError("Ditemukan material tanpa densitas positif")
        """
    ),
    code(
        r"""
        setting_rows = [
            ("particles", settings.particles),
            ("batches", settings.batches),
            ("inactive", settings.inactive),
            ("generations_per_batch", settings.generations_per_batch),
            (
                "active_histories",
                settings.particles * settings.generations_per_batch * (settings.batches - settings.inactive),
            ),
            ("temperature_method", settings.temperature.get("method")),
            ("temperature_tolerance_K", settings.temperature.get("tolerance")),
        ]
        display(pd.DataFrame(setting_rows, columns=["setting", "value"]))

        tally_rows = []
        for tally in tallies:
            tally_rows.append({
                "id": tally.id,
                "name": tally.name,
                "filters": ", ".join(type(f).__name__ for f in tally.filters) or "none",
                "nuclides": ", ".join(tally.nuclides),
                "scores": ", ".join(tally.scores),
            })
        tallies_df = pd.DataFrame(tally_rows).sort_values("id")
        display(tallies_df)

        lattice_rows = []
        for lattice in geometry.get_all_lattices().values():
            lattice_rows.append({
                "id": lattice.id,
                "name": lattice.name,
                "type": type(lattice).__name__,
                "shape": tuple(lattice.shape) if hasattr(lattice, "shape") else None,
                "pitch": tuple(lattice.pitch) if hasattr(lattice, "pitch") else None,
                "lower_left": tuple(lattice.lower_left) if hasattr(lattice, "lower_left") else None,
            })
        lattices_df = pd.DataFrame(lattice_rows).sort_values("id")
        display(lattices_df)
        """
    ),
    code(
        r"""
        # Surface dan boundary-condition audit
        surface_rows = []
        for surface in geometry.get_all_surfaces().values():
            surface_rows.append({
                "id": surface.id,
                "name": surface.name,
                "type": type(surface).__name__,
                "boundary_type": surface.boundary_type,
            })
        surfaces_df = pd.DataFrame(surface_rows).sort_values("id")
        display(surfaces_df[surfaces_df["boundary_type"] != "transmission"])

        bbox = geometry.bounding_box
        bounding_box_df = pd.DataFrame(
            {"axis": ["x", "y", "z"], "lower_cm": bbox.lower_left, "upper_cm": bbox.upper_right}
        )
        display(bounding_box_df)
        """
    ),
    md("## 3. Peta simbolik fuel assembly dan core"),
    code(
        r"""
        # Peta FA langsung memakai ASSEMBLY_PIN_MAP dari reactor/base_model.py.
        fa_symbols = np.array([list(row) for row in ASSEMBLY_PIN_MAP])
        symbol_to_int = {"F": 0, "B": 1, "W": 2}
        fa_numeric = np.vectorize(symbol_to_int.get)(fa_symbols)

        fig, ax = plt.subplots(figsize=(7.2, 7.2))
        cmap = plt.matplotlib.colors.ListedColormap(["#E8B44B", "#C75B39", "#4DA6D8"])
        ax.imshow(fa_numeric, cmap=cmap, vmin=-0.5, vmax=2.5, origin="upper")
        for row in range(15):
            for col in range(15):
                ax.text(col, row, fa_symbols[row, col], ha="center", va="center", fontsize=7)
        ax.set_title(f"Fuel assembly 15×15 — poison type: {POISON_TYPE}")
        ax.set_xlabel("Column index")
        ax.set_ylabel("Row index")
        ax.set_xticks(range(15))
        ax.set_yticks(range(15))
        ax.grid(color="white", linewidth=0.35, alpha=0.65)
        plt.show()

        display(pd.DataFrame([
            {"symbol": symbol, "count": int(np.sum(fa_symbols == symbol))}
            for symbol in ("F", "B", "W")
        ]))
        """
    ),
    code(
        r"""
        # Temukan lattice core 9×9 dari geometry.xml dan klasifikasikan universe-nya.
        rect_lattices = [
            lattice for lattice in geometry.get_all_lattices().values()
            if isinstance(lattice, openmc.RectLattice)
        ]
        core_candidates = [lattice for lattice in rect_lattices if tuple(lattice.shape) == (9, 9)]
        if len(core_candidates) != 1:
            raise ValueError(f"Diharapkan satu lattice core 9×9, ditemukan {len(core_candidates)}")
        core_lattice = core_candidates[0]


        def assembly_label(universe):
            names = {cell.name.lower() for cell in universe.cells.values()}
            if "fuel assembly a" in names:
                return "A"
            if "fuel assembly b" in names:
                return "B"
            if "fuel assembly c" in names:
                return "C"
            if "water assembly" in names:
                return "W"
            return "?"


        core_labels = np.array([
            [assembly_label(universe) for universe in row]
            for row in core_lattice.universes
        ])
        core_symbol_to_int = {"W": 0, "A": 1, "B": 2, "C": 3, "?": 4}
        core_numeric = np.vectorize(core_symbol_to_int.get)(core_labels)

        fig, ax = plt.subplots(figsize=(7.2, 7.2))
        core_cmap = plt.matplotlib.colors.ListedColormap(
            ["#9DD7E5", "#3A7D44", "#E8B44B", "#C75B39", "#999999"]
        )
        ax.imshow(core_numeric, cmap=core_cmap, vmin=-0.5, vmax=4.5, origin="upper")
        for row in range(9):
            for col in range(9):
                ax.text(col, row, core_labels[row, col], ha="center", va="center", fontweight="bold")
        ax.set_title("Core loading map 9×9 yang dibaca dari geometry.xml")
        ax.set_xlabel("Column index")
        ax.set_ylabel("Row index")
        ax.set_xticks(range(9))
        ax.set_yticks(range(9))
        ax.grid(color="white", linewidth=0.6, alpha=0.8)
        plt.show()

        display(pd.DataFrame([
            {"assembly_type": symbol, "count": int(np.sum(core_labels == symbol))}
            for symbol in ("A", "B", "C", "W", "?")
        ]))
        """
    ),
    md(
        r"""
        ## 4. Plot geometri OpenMC

        Plot berikut dihasilkan oleh executable OpenMC dari XML yang sama dengan
        simulasi. Dua bidang XY dipakai untuk membandingkan elevasi spacer
        (`z=0 cm`) dan non-spacer (`z=10 cm`). Plot XZ memperlihatkan batas aktif
        serta moderator di atas/bawah core. Plot FA adalah zoom assembly pusat.
        """
    ),
    code(
        r"""
        def material_palette(materials):
            palette = {}
            for material in materials:
                name = material.name.lower()
                if "fuel" in name and ("gd" in name or "er" in name):
                    color = (190, 60, 45)
                elif "fuel" in name:
                    color = (232, 180, 75)
                elif name == "water":
                    color = (85, 165, 210)
                elif "cladding" in name:
                    color = (105, 105, 115)
                elif name == "gap":
                    color = (235, 235, 235)
                elif "spacer" in name:
                    color = (75, 120, 130)
                else:
                    color = (180, 180, 180)
                palette[material] = color
            return palette


        def make_plot(filename, basis, origin, width, pixels=(900, 900)):
            plot = openmc.Plot()
            plot.filename = filename
            plot.basis = basis
            plot.origin = origin
            plot.width = width
            plot.pixels = pixels
            plot.color_by = "material"
            plot.colors = material_palette(materials)
            return plot


        assembly_width = MODEL_PARAMETERS["pin_pitch"] * 15 + 2 * 0.1016
        geometry_plots = [
            make_plot("core_xy_non_spacer", "xy", (0.0, 0.0, 10.0), (250.0, 250.0)),
            make_plot("core_xy_spacer", "xy", (0.0, 0.0, 0.0), (250.0, 250.0)),
            make_plot("core_xz", "xz", (0.0, 0.0, 0.0), (250.0, 330.0), (1000, 900)),
            make_plot("central_fa_xy", "xy", (0.0, 0.0, 10.0), (assembly_width * 1.08, assembly_width * 1.08)),
        ]

        if RUN_GEOMETRY_PLOTS:
            openmc.plot_inline(
                geometry_plots,
                openmc_exec=str(OPENMC_EXEC),
                cwd=RUN_DIR,
            )
        else:
            print("RUN_GEOMETRY_PLOTS=False — plot OpenMC dilewati.")
        """
    ),
    md("## 5. Geometry-debug opsional"),
    code(
        r"""
        # Geometry-debug menjalankan transport pendek. Aktifkan hanya bila diperlukan.
        if GEOMETRY_DEBUG:
            if RUN_MODE == "production":
                raise ValueError(
                    "Untuk geometry-debug gunakan RUN_MODE='quick_check' agar tidak menjalankan budget produksi."
                )
            openmc.run(
                threads=THREADS,
                geometry_debug=True,
                output=True,
                cwd=RUN_DIR,
                openmc_exec=str(OPENMC_EXEC),
            )
        else:
            print("GEOMETRY_DEBUG=False — pemeriksaan ini belum dijalankan.")
        """
    ),
    md(
        r"""
        ## 6. Jalankan OpenMC

        - `geometry_only`: cell tidak akan menjalankan transport.
        - `quick_check`: hanya memeriksa alur dan tally; jangan gunakan angkanya
          untuk paper atau keputusan desain.
        - `production`: menggunakan 30.000 particles, 160 batches, 40 inactive,
          dan 5 generations per batch dari `reactor/simulation_config.py`.
        """
    ),
    code(
        r"""
        existing_statepoints = sorted(RUN_DIR.glob("statepoint.*.h5"))
        if existing_statepoints:
            print("Statepoint yang sudah ada:")
            for path in existing_statepoints:
                print(f"  {path.name} ({path.stat().st_size / 1e6:.1f} MB)")

        if RUN_OPENMC:
            if RUN_MODE == "geometry_only":
                raise ValueError(
                    "RUN_OPENMC=True tetapi RUN_MODE='geometry_only'. Pilih quick_check atau production."
                )
            print(f"Menjalankan OpenMC mode={RUN_MODE} di {RUN_DIR}")
            openmc.run(
                threads=THREADS,
                output=True,
                cwd=RUN_DIR,
                openmc_exec=str(OPENMC_EXEC),
            )
        else:
            print("RUN_OPENMC=False — transport neutron tidak dijalankan.")
        """
    ),
    md("## 7. Baca statepoint dan hitung QoI"),
    code(
        r"""
        statepoint_files = sorted(RUN_DIR.glob("statepoint.*.h5"))
        sp = None
        qoi_summary = None
        physics = None
        fission_grid_3d = None
        fission_grid_std = None
        spectrum_by_z_energy = None
        spectrum_energy_edges = None

        if not statepoint_files:
            display(Markdown(
                "**Belum ada statepoint.** Set `RUN_MODE` ke `quick_check` atau "
                "`production`, set `RUN_OPENMC=True`, lalu jalankan kembali cell konfigurasi "
                "hingga cell OpenMC run."
            ))
        else:
            statepoint_path = statepoint_files[-1]
            sp = openmc.StatePoint(statepoint_path)
            print(f"Statepoint: {statepoint_path}")

            fission_tally = sp.get_tally(name="fission_in_fuel_cells")
            kappa_tally = sp.get_tally(name="kappa_fission_mesh")
            heating_tally = sp.get_tally(name="heating_local_mesh")
            spectrum_tally = sp.get_tally(name="neutron_spectrum_axial")

            fission_grid_3d = fission_tally.get_reshaped_data(
                value="mean", expand_dims=True
            )[..., 0, 0]
            fission_grid_std = fission_tally.get_reshaped_data(
                value="std_dev", expand_dims=True
            )[..., 0, 0]
            kappa_grid_3d = kappa_tally.get_reshaped_data(
                value="mean", expand_dims=True
            )[..., 0, 0]
            heating_grid_3d = heating_tally.get_reshaped_data(
                value="mean", expand_dims=True
            )[..., 0, 0]

            assembly_ppf = compute_assembly_ppf(fission_grid_3d)
            axial_shape = compute_axial_shape(fission_grid_3d)
            axial_ppf = compute_axial_ppf(fission_grid_3d)
            kappa_axial_shape = compute_axial_shape(kappa_grid_3d)
            heating_axial_shape = compute_axial_shape(heating_grid_3d)

            physics = analyze_reactor_physics(sp, pin_geometry_df, pin_height=200.0)
            pin_df = physics["pin_df"]
            pin_ppf = compute_pin_ppf(pin_df)
            separable_fq = compute_total_ppf_fq(pin_ppf, axial_ppf)
            hot = physics.get("hot_channel")
            direct_fq = hot["joint_ppf"] if hot is not None else np.nan
            direct_fq_rel_error = hot["max_rel_err_percent"] if hot is not None else np.nan

            leakage = physics.get("leakage")
            leakage_total = float(np.sum(leakage["mean"])) if leakage is not None else np.nan
            radial_leakage_fraction = np.nan
            if leakage is not None and leakage_total > 0.0:
                radial_leakage_fraction = float(np.sum(leakage["mean"][0, :]) / leakage_total)
            balance = physics.get("balance")

            spectrum_by_z_energy, spectrum_energy_edges = extract_axial_spectrum(spectrum_tally)

            qoi_summary = pd.DataFrame([{
                "result_class": "production" if RUN_MODE == "production" else "diagnostic_only",
                "poison_type": POISON_TYPE,
                "poison_concentration_wt_percent": POISON_CONCENTRATION,
                "k_eff": sp.keff.nominal_value,
                "k_eff_std": sp.keff.std_dev,
                "assembly_ppf": assembly_ppf,
                "pin_ppf": pin_ppf,
                "axial_ppf": axial_ppf,
                "separable_fq": separable_fq,
                "direct_hot_channel_fq": direct_fq,
                "direct_hot_channel_rel_error_percent": direct_fq_rel_error,
                "kappa_fission_axial_ppf": compute_axial_ppf(kappa_grid_3d),
                "heating_local_axial_ppf": compute_axial_ppf(heating_grid_3d),
                "production_to_loss": balance["production_to_loss"] if balance else np.nan,
                "leakage_total": leakage_total,
                "radial_leakage_fraction": radial_leakage_fraction,
            }])
            display(qoi_summary.T.rename(columns={0: "value"}))

            if RUN_MODE != "production":
                display(Markdown(
                    "**PERINGATAN:** statepoint ini berasal dari mode non-production. "
                    "Nilai QoI hanya untuk memeriksa workflow dan tidak boleh dipublikasikan."
                ))
        """
    ),
    md(
        r"""
        ### Interpretasi eigenvalue

        Statepoint full-core ini memberikan **$k_{eff}$**, karena model mempunyai
        leakage dan boundary vacuum. Nilainya tidak boleh disebut $k_{\infty}$.
        Perhitungan $k_{\infty}$ membutuhkan model FA infinite-lattice terpisah
        dengan boundary reflective/periodic dan harus dilaporkan sebagai kasus lain.
        """
    ),
    code(
        r"""
        # Diagnostik konvergensi Shannon entropy dan k per generation.
        convergence_metrics = None
        if sp is None:
            print("Plot konvergensi dilewati: statepoint belum tersedia.")
        else:
            entropy = np.asarray(sp.entropy, dtype=float).ravel()
            k_generation = np.asarray([
                getattr(value, "nominal_value", value) for value in sp.k_generation
            ], dtype=float).ravel()
            n = min(len(entropy), len(k_generation))
            entropy = entropy[:n]
            k_generation = k_generation[:n]
            generation = np.arange(1, n + 1)
            inactive_end = settings.inactive * settings.generations_per_batch
            moving_window = max(5, 2 * settings.generations_per_batch)
            entropy_ma = pd.Series(entropy).rolling(moving_window, center=True, min_periods=1).mean()
            k_ma = pd.Series(k_generation).rolling(moving_window, center=True, min_periods=1).mean()

            plateau_n = max(5, min(50, inactive_end, len(entropy)))
            plateau_x = generation[max(0, inactive_end - plateau_n):inactive_end]
            plateau_y = entropy[max(0, inactive_end - plateau_n):inactive_end]
            plateau_slope = (
                float(np.polyfit(plateau_x, plateau_y, 1)[0])
                if len(plateau_x) >= 2 else np.nan
            )

            fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
            axes[0].plot(generation, entropy, color="#8AA6B8", alpha=0.5, linewidth=0.8, label="Per generation")
            axes[0].plot(generation, entropy_ma, color="#1F5A7A", linewidth=1.7, label=f"Moving average ({moving_window})")
            axes[0].axvline(inactive_end, color="#B33A3A", linestyle="--", label=f"End inactive = {inactive_end}")
            axes[0].set_ylabel("Shannon entropy")
            axes[0].set_title(f"Source convergence; late-inactive slope={plateau_slope:.3e}/generation")
            axes[0].legend()
            axes[0].grid(alpha=0.25)

            axes[1].plot(generation, k_generation, color="#9CB99C", alpha=0.5, linewidth=0.8, label="Per generation")
            axes[1].plot(generation, k_ma, color="#2F6B3C", linewidth=1.7, label=f"Moving average ({moving_window})")
            axes[1].axvline(inactive_end, color="#B33A3A", linestyle="--")
            axes[1].set_xlabel("Generation")
            axes[1].set_ylabel("k-generation")
            axes[1].legend()
            axes[1].grid(alpha=0.25)
            fig.tight_layout()
            plt.show()

            convergence_metrics = pd.DataFrame([{
                "n_generations": n,
                "inactive_end_generation": inactive_end,
                "moving_average_window": moving_window,
                "late_inactive_entropy_slope_per_generation": plateau_slope,
            }])
            display(convergence_metrics)
        """
    ),
    md("## 8. Plot daya, spektrum, reaction rate, leakage, dan neutron balance"),
    code(
        r"""
        def display_gallery(paths, columns=2, width=520):
            paths = [Path(path) for path in paths if Path(path).is_file()]
            for start in range(0, len(paths), columns):
                row = paths[start:start + columns]
                display(*[Image(filename=str(path), width=width) for path in row])


        generated_plots = []
        if sp is None:
            print("Plot hasil dilewati: statepoint belum tersedia.")
        else:
            PLOT_DIR.mkdir(parents=True, exist_ok=True)
            sample_label = f"manual_{POISON_TYPE}_{DESIGN_ID}"

            pin_path = PLOT_DIR / f"pin_power_map_{sample_label}.png"
            plot_pin_power_map(pin_df, pin_path, title="Pin-level relative fission power")
            generated_plots.append(pin_path)

            axial_path = PLOT_DIR / f"axial_shape_{sample_label}.png"
            plot_axial_shape(
                z_bin_centers(200.0, len(axial_shape)), axial_shape, axial_path,
                title="Core-averaged axial fission shape",
                x_label="Relative fission power",
            )
            generated_plots.append(axial_path)

            kappa_path = PLOT_DIR / f"axial_kappa_fission_{sample_label}.png"
            plot_axial_shape(
                z_bin_centers(200.0, len(kappa_axial_shape)), kappa_axial_shape, kappa_path,
                title="Core-averaged axial kappa-fission shape",
                x_label="Relative kappa-fission power",
            )
            generated_plots.append(kappa_path)

            heating_path = PLOT_DIR / f"axial_heating_local_{sample_label}.png"
            plot_axial_shape(
                z_bin_centers(200.0, len(heating_axial_shape)), heating_axial_shape, heating_path,
                title="Core-averaged axial heating-local shape",
                x_label="Relative heating-local power",
            )
            generated_plots.append(heating_path)

            spectrum_dir = PLOT_DIR / "neutron_spectrum"
            spectrum_dir.mkdir(parents=True, exist_ok=True)
            spectrum_generated = plot_spectrum_suite(
                spectrum_by_z_energy,
                spectrum_energy_edges,
                z_bin_centers(200.0, spectrum_by_z_energy.shape[0]),
                spectrum_dir,
                sample_label=sample_label,
            )
            if spectrum_generated:
                generated_plots.extend(spectrum_generated)

            physics_dir = PLOT_DIR / "reactor_physics"
            physics_generated = plot_reactor_physics_suite(
                physics,
                fission_grid_3d,
                fission_grid_std,
                physics_dir,
                sample_label=sample_label,
            )
            generated_plots.extend(physics_generated)

            print(f"Generated plots: {len(generated_plots)}")
            display_gallery(generated_plots[:12], columns=2, width=500)
            if len(generated_plots) > 12:
                print(f"{len(generated_plots) - 12} plot tambahan tersedia di {PLOT_DIR}")
        """
    ),
    md("## 9. Checklist programatik dan pemeriksaan manual"),
    code(
        r"""
        expected_water_pins = sum(row.count("W") for row in ASSEMBLY_PIN_MAP)
        expected_poison_positions = sum(row.count("B") for row in ASSEMBLY_PIN_MAP)
        production_settings_match = all(
            getattr(settings, key) == value for key, value in OPENMC_RUN_SETTINGS.items()
        )

        checks = [
            ("Input XML lengkap dan non-empty", bool((input_status["size_bytes"] > 0).all()), "Programmatic"),
            ("FA lattice 15×15 tersedia", any(tuple(x) == (15, 15) for x in lattices_df["shape"].dropna()), "Programmatic"),
            ("Core lattice 9×9 tunggal", len(core_candidates) == 1, "Programmatic"),
            ("Water-pin count pada map", expected_water_pins == 17, f"Observed={expected_water_pins}"),
            ("Poison-position map tersedia", expected_poison_positions > 0, f"Observed={expected_poison_positions}"),
            ("Tidak ada assembly tak dikenal", not np.any(core_labels == "?"), "Programmatic"),
            ("Semua densitas material positif", bool((materials_df["density"] > 0).all()), "Programmatic"),
            (
                "Settings sama dengan setting produksi",
                production_settings_match if RUN_MODE == "production" else None,
                "N/A untuk geometry_only/quick_check",
            ),
            ("Geometry-debug selesai", True if GEOMETRY_DEBUG else None, "Aktifkan GEOMETRY_DEBUG bila diperlukan"),
            (
                "Statepoint tersedia",
                (sp is not None) if RUN_OPENMC else None,
                "Diperlukan untuk QoI; N/A bila transport tidak dijalankan",
            ),
            (
                "QoI berhasil dihitung",
                (qoi_summary is not None) if RUN_OPENMC else None,
                "Diperlukan untuk analisis hasil; N/A bila transport tidak dijalankan",
            ),
        ]
        checklist_df = pd.DataFrame(checks, columns=["check", "passed", "evidence"])
        checklist_df["status"] = checklist_df["passed"].map({True: "PASS", False: "FAIL"}).fillna("NOT RUN")
        display(checklist_df[["check", "status", "evidence"]])
        """
    ),
    md(
        r"""
        ### Checklist visual yang harus dinilai pengguna

        - [ ] Fuel, gap, cladding, moderator, dan spacer memiliki urutan radial yang benar.
        - [ ] Peta FA 15×15 cocok dengan spesifikasi desain.
        - [ ] Semua posisi `W` dan `B` berada pada lokasi yang benar.
        - [ ] Peta core 9×9 dan orientasi row/column benar.
        - [ ] Plot `z=0 cm` memperlihatkan spacer; plot `z=10 cm` tidak.
        - [ ] Ketinggian aktif fuel dan moderator atas/bawah benar pada plot XZ.
        - [ ] Shannon entropy mencapai plateau sebelum akhir inactive generations.
        - [ ] $k_{generation}$ tidak menunjukkan drift sistematik pada bagian aktif.
        - [ ] Relative error tally pada lokasi puncak masih dapat diterima.
        - [ ] PPF assembly, pin, aksial, dan direct $F_q$ memiliki definisi yang dipahami.
        - [ ] Neutron balance dan leakage konsisten dengan eigenvalue calculation.
        - [ ] Hasil `quick_check` tidak dipakai sebagai hasil publikasi.

        Catat temuan manual dalam cell baru di bawah notebook atau dalam issue/record
        terpisah. Jangan memperbaiki model hanya berdasarkan plot tanpa menelusuri
        geometri, tally, dan definisi QoI terkait.
        """
    ),
    code(
        r"""
        # Tutup statepoint setelah seluruh analisis selesai.
        if sp is not None:
            sp.close()
            print("Statepoint ditutup.")
        """
    ),
]


notebook = nbf.v4.new_notebook(
    cells=cells,
    metadata={
        "kernelspec": {
            "display_name": "Python (openmc-env)",
            "language": "python",
            "name": "openmc-env",
        },
        "language_info": {
            "name": "python",
            "pygments_lexer": "ipython3",
        },
        "project": {
            "name": "flexBP non-control-rod manual OpenMC validation",
            "generated_by": Path(__file__).name,
            "last_updated": "2026-07-31 20:03 WIB",
        },
    },
)

nbf.validate(notebook)
nbf.write(notebook, OUTPUT)
print(f"Wrote {OUTPUT} ({len(cells)} cells)")
