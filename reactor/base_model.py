# Last updated: 2026-09-11 21:32:02 WIB

import argparse
import os
from pathlib import Path

import openmc
import numpy as np
import pandas as pd
import re
from iapws import IAPWS97
from openmc.data import atomic_mass

from reactor.simulation_config import apply_openmc_run_settings

_LATTICE_PATH_RE = re.compile(r"l\d+\((-?\d+),(-?\d+)\)")


def _export_pin_geometry_map(fuel_cells_and_lattices, core_lattice, csv_path="pin_geometry_map.csv"):
    """For each fuel cell (one per fuel type A/B/C), resolve every
    DistribcellFilter instance (i.e. every physical pin of that type) back to
    a physical (x, y) position, using the path each instance's tally bin
    takes through the CSG tree (geometry.determine_paths() must already have
    been called). Saved once per sample so reactor/run_lhs.py can join it against
    that sample's pin-level fission tally without re-deriving the geometry.

    Path strings look like "u6->c5->l5(0,0)->u4->c4->l3(0,0)->u1->c1" -- the
    first "l<id>(i,j)" match is the position in core_lattice (which assembly),
    the second is the position in that assembly's own pin lattice (which pin).
    """
    records = []
    for fuel_cell, assembly_lattice, fuel_type in fuel_cells_and_lattices:
        for instance, cell_path in enumerate(fuel_cell.paths):
            matches = _LATTICE_PATH_RE.findall(cell_path)
            (core_i, core_j), (pin_i, pin_j) = matches[0], matches[1]
            core_i, core_j, pin_i, pin_j = int(core_i), int(core_j), int(pin_i), int(pin_j)

            x_core = core_lattice.lower_left[0] + (core_i + 0.5) * core_lattice.pitch[0]
            y_core = core_lattice.lower_left[1] + (core_j + 0.5) * core_lattice.pitch[1]
            x_pin_local = assembly_lattice.lower_left[0] + (pin_i + 0.5) * assembly_lattice.pitch[0]
            y_pin_local = assembly_lattice.lower_left[1] + (pin_j + 0.5) * assembly_lattice.pitch[1]

            records.append(
                {
                    "fuel_type": fuel_type,
                    "instance": instance,
                    "core_i": core_i,
                    "core_j": core_j,
                    "pin_i": pin_i,
                    "pin_j": pin_j,
                    "x": x_core + x_pin_local,
                    "y": y_core + y_pin_local,
                }
            )
    pd.DataFrame(records).to_csv(csv_path, index=False)


# Peta pin fuel assembly 15x15 -- identik untuk ketiga zona enrichment (A/B/C);
# yang berbeda antar zona hanya enrichment uranium pin F dan B.
#   F = pin bahan bakar tanpa burnable poison
#   B = lokasi pin burnable poison. Untuk reactor_type="none", lokasi ini
#       diisi pin F biasa; untuk gadolinia/erbia diisi bahan bakar ber-poison.
#   W = water pin / guide thimble
# Posisi W identik dengan layout guide-thimble desain sebelumnya (17 posisi).
ASSEMBLY_PIN_MAP = [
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
]

GD2O3_DENSITY = 7.407  # g/cc, densitas teoretis Gd2O3
ER2O3_DENSITY = 8.64  # g/cc, densitas teoretis Er2O3
REACTOR_TYPES = ("none", "gadolinia", "erbia")
DEFAULT_POISON_CONCENTRATION = {
    "none": 0.0,
    "gadolinia": 10.0,
    "erbia": 10.0,
}
DEFAULT_CROSS_SECTIONS = os.environ.get("OPENMC_CROSS_SECTIONS", "")


def _make_u3si2(name, enrichment, density, temperature,
                u234_to_u235_ratio=0.0089, u236_to_u235_ratio=0.0046):
    """U3Si2 dengan isotop uranium eksplisit (U-234/U-235/U-236/U-238).

    add_element('U', ..., enrichment=...) di openmc memakai asumsi rasio massa
    tetap U234/U235 = 0.0089 dan U236/U235 = 0.0046 (openmc 0.15, element.py),
    yang openmc sendiri peringatkan hanya tervalidasi untuk enrichment < ~5% --
    sedangkan enr_a/b/c di sini HALEU (6.4-6.9 wt%). Komposisi dibangun
    eksplisit di sini supaya asumsi rasionya terlihat dan bisa diganti dengan
    nilai spesifikasi bahan bakar ketika tersedia; nilai default mereproduksi
    persis perilaku add_element (diverifikasi terhadap
    get_nuclide_atom_densities).
    """
    w235 = enrichment / 100.0
    w234 = u234_to_u235_ratio * w235
    w236 = u236_to_u235_ratio * w235
    w238 = 1.0 - w234 - w235 - w236
    moles = {
        nuc: w / atomic_mass(nuc)
        for nuc, w in (("U234", w234), ("U235", w235), ("U236", w236), ("U238", w238))
    }
    total_moles = sum(moles.values())

    mat = openmc.Material(name=name)
    for nuc, n in moles.items():
        mat.add_nuclide(nuc, 3.0 * n / total_moles, "ao")
    mat.add_element("Si", 2.0, "ao")
    mat.set_density("g/cc", density)
    mat.temperature = temperature
    return mat


def _normalize_reactor_type(reactor_type):
    value = str(reactor_type).strip().lower()
    aliases = {
        "nogd": "none",
        "no-gd": "none",
        "no_poison": "none",
        "no-poison": "none",
        "gd": "gadolinia",
        "gadolinium": "gadolinia",
        "er": "erbia",
        "erbium": "erbia",
    }
    value = aliases.get(value, value)
    if value not in REACTOR_TYPES:
        raise ValueError(
            f"reactor_type={reactor_type!r} tidak valid; pilih salah satu: "
            f"{', '.join(REACTOR_TYPES)}"
        )
    return value


def _make_poison_oxide(reactor_type):
    """Return natural-isotopic Gd2O3 or Er2O3 for the selected model."""
    if reactor_type == "gadolinia":
        oxide = openmc.Material(name="Gd2O3")
        oxide.add_element("Gd", 2.0, "ao")
        oxide.set_density("g/cc", GD2O3_DENSITY)
    elif reactor_type == "erbia":
        oxide = openmc.Material(name="Er2O3")
        oxide.add_element("Er", 2.0, "ao")
        oxide.set_density("g/cc", ER2O3_DENSITY)
    else:
        return None
    oxide.add_nuclide("O16", 3.0, "ao")
    return oxide


# Memuat seluruh proses ke dalam fungsi dengan argumen parameter yang akan divariasikan
def generate_core_xmls(
    fuel_rad=0.3101, pin_pitch=1.23225404, enr_a=6.80, enr_b=6.65, enr_c=6.50,
    fuel_dens=11.468, clad_dens=2.58, clad_thickness=0.057, gap_thickness=0.009,
    mod_temp=571.0, fuel_temp=900.0, water_pressure=15.0,
    reactor_type="none", poison_concentration=None,
    pin_ppf_tally=True, axial_mesh_bins=20, spectrum_energy_bins=150,
    hot_channel_axial_bins=11, cross_sections=DEFAULT_CROSS_SECTIONS,
):

    reactor_type = _normalize_reactor_type(reactor_type)
    if poison_concentration is None:
        poison_concentration = DEFAULT_POISON_CONCENTRATION[reactor_type]
    poison_concentration = float(poison_concentration)
    if reactor_type == "none" and poison_concentration != 0.0:
        raise ValueError(
            "poison_concentration harus 0 untuk reactor_type='none'"
        )
    if reactor_type != "none" and not 0.0 < poison_concentration < 100.0:
        raise ValueError(
            "poison_concentration harus berada di antara 0 dan 100 wt% "
            "untuk reaktor dengan burnable poison"
        )

    # Define the static required variables
    pin_height = 200 #cm
    spacer_thickness = 0.1016 #cm
    core_radius = 121.4655689
    toppin_to_topcore = 60 #cm
    botpin_to_botcore = 60 #cm

    if fuel_rad + gap_thickness + clad_thickness >= pin_pitch/2 - spacer_thickness/2:
        raise ValueError("Invalid geometry: clad overlaps spacer inner box")
    if not isinstance(axial_mesh_bins, int) or axial_mesh_bins < 1:
        raise ValueError("axial_mesh_bins harus berupa integer positif")
    if not isinstance(spectrum_energy_bins, int) or spectrum_energy_bins < 1:
        raise ValueError("spectrum_energy_bins harus berupa integer positif")
    if not isinstance(hot_channel_axial_bins, int) or hot_channel_axial_bins < 1:
        raise ValueError("hot_channel_axial_bins harus berupa integer positif")

    # Limited temperature (clad/gap temperature kept fixed -- only mod_temp and
    # fuel_temp are varied for UQ/SA; see reactor/run_lhs.py)
    clad_temp = 600
    gap_temp = 600

    # DEFINE MATERIALS
    # Bahan bakar per zona enrichment; komposisi uranium eksplisit untuk HALEU
    # (lihat _make_u3si2 -- menggantikan add_element(..., enrichment=...))
    fuel_a = _make_u3si2('Fuel A', enr_a, fuel_dens, fuel_temp)
    fuel_b = _make_u3si2('Fuel B', enr_b, fuel_dens, fuel_temp)
    fuel_c = _make_u3si2('Fuel C', enr_c, fuel_dens, fuel_temp)

    # Burnable poison: campuran U3Si2 + Gd2O3/Er2O3. Uranium mengikuti
    # enrichment zona masing-masing; unsur poison memakai komposisi natural.
    # Densitas pelet ber-poison dihitung dari aturan campuran volume-aditif
    # (mix_materials 'wo': rho = 1/sum(w_i/rho_i)) sehingga otomatis ikut
    # terperturbasi ketika fuel_dens dan poison_concentration disampling.
    poison_materials = []
    if reactor_type == "none":
        fuel_poison_a, fuel_poison_b, fuel_poison_c = fuel_a, fuel_b, fuel_c
        poison_symbol = None
    else:
        poison_oxide = _make_poison_oxide(reactor_type)
        poison_wf = poison_concentration / 100.0
        poison_symbol = "Gd" if reactor_type == "gadolinia" else "Er"
        fuel_poison_a, fuel_poison_b, fuel_poison_c = [
            openmc.Material.mix_materials(
                [fuel, poison_oxide], [1.0 - poison_wf, poison_wf], "wo"
            )
            for fuel in (fuel_a, fuel_b, fuel_c)
        ]
        for zone, material in zip(
            ("A", "B", "C"),
            (fuel_poison_a, fuel_poison_b, fuel_poison_c),
        ):
            material.name = f"Fuel {zone} + {poison_symbol}"
            material.temperature = fuel_temp
        poison_materials = [fuel_poison_a, fuel_poison_b, fuel_poison_c]

    # Other Static Materials
    H2O = openmc.Material(name='water')
    H2O.add_nuclide('H1', 2.0,'ao')
    H2O.add_nuclide('O16', 1.0,'ao')
    water = IAPWS97(P=water_pressure, T=mod_temp)
    H2O.set_density('g/cc', water.rho/1000)
    H2O.add_s_alpha_beta('c_H_in_H2O')
    H2O.temperature = mod_temp

    SiC = openmc.Material(name='cladding')
    SiC.add_element('Si', 1.0)
#    SiC.add_nuclide('C0', 1.0, 'ao')
#    SiC.add_element('C', 1.0)
    SiC.add_nuclide('C12', 0.9893, 'ao')
    SiC.add_nuclide('C13', 0.0107, 'ao')
    SiC.set_density('g/cc', clad_dens)
    SiC.add_s_alpha_beta('c_C_in_SiC')
    SiC.add_s_alpha_beta('c_Si_in_SiC')
    SiC.temperature = clad_temp


    He = openmc.Material(name='gap')
    He.add_element('He', 1.0)
    He.set_density('g/cc', 0.178e-3)
    He.temperature = gap_temp

    Spac = openmc.Material(name='spacer')
    Spac.add_element('Zr', 0.988, 'wo')
    Spac.add_element('Sn', 0.015, 'wo')
    Spac.add_element('Cr', 0.001, 'wo')
    Spac.add_element('Fe', 0.002, 'wo')
    Spac.set_density('g/cc', 6.55)
    Spac.temperature = mod_temp

    # Export material to XML
    materials = openmc.Materials(
        [fuel_a, fuel_b, fuel_c, *poison_materials, H2O, SiC, He, Spac]
    )
    materials.cross_sections = str(cross_sections)
    materials.export_to_xml()
    pin_top = openmc.ZPlane(pin_height / 2)
    pin_bottom = openmc.ZPlane(-pin_height / 2)

    # Define Z-Plane for the 5 Spacer Grid
    z_planes = [
        openmc.ZPlane(z0=-100.0), openmc.ZPlane(z0=-96.0),  # Spacer 1
        openmc.ZPlane(z0=-51.0),  openmc.ZPlane(z0=-47.0),  # Spacer 2
        openmc.ZPlane(z0=-2.0),   openmc.ZPlane(z0=2.0),    # Spacer 3
        openmc.ZPlane(z0=47.0),   openmc.ZPlane(z0=51.0),   # Spacer 4
        openmc.ZPlane(z0=96.0),   openmc.ZPlane(z0=100.0)   # Spacer 5
    ]
    spacer_axial_region = (
        (+z_planes[0] & -z_planes[1]) |
        (+z_planes[2] & -z_planes[3]) |
        (+z_planes[4] & -z_planes[5]) |
        (+z_planes[6] & -z_planes[7]) |
        (+z_planes[8] & -z_planes[9])
    )
    non_spacer_axial_region = ~spacer_axial_region



    # Define Geometry For Fuel PIN (Dengan Spacer Grid Internal)
    fuel_cyl = openmc.ZCylinder(r = fuel_rad)
    gap_cyl = openmc.ZCylinder(r = fuel_rad + gap_thickness)
    clad_cyl = openmc.ZCylinder(r = fuel_rad + gap_thickness + clad_thickness)

    # Kotak pembatas terluar dari satu sel pin (Pitch)
    mod_box = openmc.model.RectangularParallelepiped(
        xmin = -pin_pitch/2, xmax = pin_pitch/2,
        ymin = -pin_pitch/2, ymax = pin_pitch/2,
        zmin = -pin_height/2, zmax = pin_height/2
    )

    # Kotak sub-sel bagian dalam (dikurangi setengah ketebalan spacer di setiap sisinya)
    inner_mod_box = openmc.model.RectangularParallelepiped(
        xmin = -pin_pitch/2 + spacer_thickness/2, xmax = pin_pitch/2 - spacer_thickness/2,
        ymin = -pin_pitch/2 + spacer_thickness/2, ymax = pin_pitch/2 - spacer_thickness/2,
        zmin = -pin_height/2, zmax = pin_height/2
    )

    # Wilayah fisis dasar pin
    fuel_region = -fuel_cyl & +pin_bottom & -pin_top
    gap_region = +fuel_cyl & -gap_cyl & +pin_bottom & -pin_top
    clad_region = +gap_cyl & -clad_cyl & +pin_bottom & -pin_top

    # Pembagian Wilayah Moderator/Spacer secara Aksial & Radial:
    # Skenario A: Di luar ketinggian spacer (Murni Air)
    mod_water_normal = -mod_box & +clad_cyl & non_spacer_axial_region

    # Skenario B: Di dalam ketinggian spacer (Tepi sel jadi spacer, dalam jadi air)
    mod_water_spacer_zone = -inner_mod_box & +clad_cyl & spacer_axial_region
    mod_spacer_grid_zone = -mod_box & +inner_mod_box & spacer_axial_region


    # Universe satu pin (fuel/gap/clad/moderator+spacer) untuk sebuah material
    # bahan bakar -- dipakai untuk pin fuel A/B/C dan, jika dipilih, pin
    # burnable-poison A/B/C. Tiap universe
    # butuh objek Cell sendiri (satu Cell hanya boleh dimiliki satu Universe).
    # fuel_cell dikembalikan karena dipakai untuk tally DistribcellFilter dan
    # pemetaan posisi pin (_export_pin_geometry_map).
    def make_pin_universe(fuel_material, tag):
        fuel_cell = openmc.Cell(name=f'fuel_{tag}', fill=fuel_material, region=fuel_region)
        gap_cell = openmc.Cell(name=f'gap_{tag}', fill=He, region=gap_region)
        clad_cell = openmc.Cell(name=f'clad_{tag}', fill=SiC, region=clad_region)
        mod_w1 = openmc.Cell(name=f'mod_{tag}_water_normal', fill=H2O, region=mod_water_normal)
        mod_w2 = openmc.Cell(name=f'mod_{tag}_water_spacer', fill=H2O, region=mod_water_spacer_zone)
        mod_s = openmc.Cell(name=f'mod_{tag}_spacer_grid', fill=Spac, region=mod_spacer_grid_zone)
        universe = openmc.Universe(cells=[fuel_cell, gap_cell, clad_cell, mod_w1, mod_w2, mod_s])
        return universe, fuel_cell

    universe_fuelpin_a, fuel_cell_a = make_pin_universe(fuel_a, 'a')
    universe_fuelpin_b, fuel_cell_b = make_pin_universe(fuel_b, 'b')
    universe_fuelpin_c, fuel_cell_c = make_pin_universe(fuel_c, 'c')
    if reactor_type == "none":
        universe_poisonpin_a, universe_poisonpin_b, universe_poisonpin_c = (
            universe_fuelpin_a, universe_fuelpin_b, universe_fuelpin_c
        )
        poison_pin_cells = []
    else:
        poison_tag = poison_symbol.lower()
        universe_poisonpin_a, fuel_cell_poison_a = make_pin_universe(
            fuel_poison_a, f'{poison_tag}_a'
        )
        universe_poisonpin_b, fuel_cell_poison_b = make_pin_universe(
            fuel_poison_b, f'{poison_tag}_b'
        )
        universe_poisonpin_c, fuel_cell_poison_c = make_pin_universe(
            fuel_poison_c, f'{poison_tag}_c'
        )
        poison_pin_cells = [
            (fuel_cell_poison_a, f'{poison_symbol}A'),
            (fuel_cell_poison_b, f'{poison_symbol}B'),
            (fuel_cell_poison_c, f'{poison_symbol}C'),
        ]

    # Define Geometry For Water PIN (Juga Dilewati Spacer Grid)
    water_pin_normal = -mod_box & non_spacer_axial_region
    water_pin_spacer_w = -inner_mod_box & spacer_axial_region
    water_pin_spacer_s = -mod_box & +inner_mod_box & spacer_axial_region

    w_cell_1 = openmc.Cell(name='water_pin_normal', fill=H2O, region=water_pin_normal)
    w_cell_2 = openmc.Cell(name='water_pin_spacer_w', fill=H2O, region=water_pin_spacer_w)
    w_cell_s = openmc.Cell(name='water_pin_spacer_grid', fill=Spac, region=water_pin_spacer_s)

    universe_controlpin = openmc.Universe(cells=[w_cell_1, w_cell_2, w_cell_s])

    # Define Fuel Assembly geometry using a lattice
    assembly_lattice_a = openmc.RectLattice()
    assembly_lattice_a.pitch = (pin_pitch, pin_pitch)
    assembly_lattice_a.lower_left = (-(pin_pitch*15)/2 ,-(pin_pitch*15)/2)

    assembly_lattice_b = openmc.RectLattice()
    assembly_lattice_b.pitch = (pin_pitch, pin_pitch)
    assembly_lattice_b.lower_left = (-(pin_pitch*15)/2 ,-(pin_pitch*15)/2)

    assembly_lattice_c = openmc.RectLattice()
    assembly_lattice_c.pitch = (pin_pitch, pin_pitch)
    assembly_lattice_c.lower_left = (-(pin_pitch*15)/2 ,-(pin_pitch*15)/2)

    # Isi kisi assembly dari ASSEMBLY_PIN_MAP (peta identik untuk ketiga zona;
    # yang berbeda hanya universe pin F/B yang mengikuti enrichment zonanya).
    def lattice_universes(zone_fuelpin, zone_gdpin):
        mapping = {'F': zone_fuelpin, 'B': zone_gdpin, 'W': universe_controlpin}
        return [[mapping[c] for c in row] for row in ASSEMBLY_PIN_MAP]

    assembly_lattice_a.universes = lattice_universes(universe_fuelpin_a, universe_poisonpin_a)
    assembly_lattice_b.universes = lattice_universes(universe_fuelpin_b, universe_poisonpin_b)
    assembly_lattice_c.universes = lattice_universes(universe_fuelpin_c, universe_poisonpin_c)

    outer_water_cell = openmc.Cell(name='water outside assembly', fill=H2O)
    outer_universe = openmc.Universe(cells=[outer_water_cell])
    assembly_lattice_a.outer = outer_universe
    assembly_lattice_b.outer = outer_universe
    assembly_lattice_c.outer = outer_universe

    assembly_box = openmc.model.RectangularParallelepiped(xmin=-(pin_pitch*15)/2, xmax=(pin_pitch*15)/2,
                                                        ymin=-(pin_pitch*15)/2, ymax=(pin_pitch*15)/2,
                                                        zmin=-pin_height/2, zmax=pin_height/2)
    # Assume the spacer grid is a rectangular box with homogeneous mixture of water and ...
    spacer_box = openmc.model.RectangularParallelepiped(xmin=-((pin_pitch*15)/2 + spacer_thickness), xmax=((pin_pitch*15)/2 + spacer_thickness),
                                                        ymin=-(pin_pitch*15)/2 - spacer_thickness, ymax=(pin_pitch*15)/2 + spacer_thickness,
                                                        zmin=-pin_height/2, zmax=pin_height/2)

    # Lattice moderator
    outer_moderator_cell = openmc.Cell(fill= H2O)
    outer_moderator = openmc.Universe(cells=[outer_moderator_cell])
    assembly_lattice_a.outer = outer_moderator
    assembly_lattice_b.outer = outer_moderator
    assembly_lattice_c.outer = outer_moderator


    # Define regions for fuel assembly, spacer grid, and the outer water

    # Define Regions With 5 Level Spacer Grid (Each 4 cm)
    assembly_region = -assembly_box
    radial_frame = +assembly_box & -spacer_box

    spacer_grid_region = radial_frame & spacer_axial_region
    spacer_water_region = radial_frame & ~spacer_axial_region

    # Define Cells For Fuel Assembly (Kisi Utama, Spacer Grid, dan Celah Air)
    assembly_cell_a = openmc.Cell(name='fuel assembly a', fill=assembly_lattice_a, region=assembly_region)
    assembly_cell_b = openmc.Cell(name='fuel assembly b', fill=assembly_lattice_b, region=assembly_region)
    assembly_cell_c = openmc.Cell(name='fuel assembly c', fill=assembly_lattice_c, region=assembly_region)

    # Cells for spacer 
    spacer_cell_a = openmc.Cell(name='spacer grid a', fill=Spac, region=spacer_grid_region)
    spacer_cell_b = openmc.Cell(name='spacer grid b', fill=Spac, region=spacer_grid_region)
    spacer_cell_c = openmc.Cell(name='spacer grid c', fill=Spac, region=spacer_grid_region)

    # Cells for water gap between spacer 
    spacer_water_cell_a = openmc.Cell(name='spacer water gap a', fill=H2O, region=spacer_water_region)
    spacer_water_cell_b = openmc.Cell(name='spacer water gap b', fill=H2O, region=spacer_water_region)
    spacer_water_cell_c = openmc.Cell(name='spacer water gap c', fill=H2O, region=spacer_water_region)


    # Define Universe Assembly
    universe_assembly_a = openmc.Universe(cells=[assembly_cell_a, spacer_cell_a, spacer_water_cell_a])
    universe_assembly_b = openmc.Universe(cells=[assembly_cell_b, spacer_cell_b, spacer_water_cell_b])
    universe_assembly_c = openmc.Universe(cells=[assembly_cell_c, spacer_cell_c, spacer_water_cell_c])

    # Define Geometry for water pin
    mod_box = openmc.model.RectangularParallelepiped(xmin = -pin_pitch/2,xmax = pin_pitch/2,
                                                    ymin = -pin_pitch/2,ymax = pin_pitch/2,
                                                    zmin = -pin_height/2,zmax = pin_height/2)

    # Define the regions for fuel, gap, cladding, and moderator
    mod_region = -mod_box

    # Define cells for fuel, gap, cladding, and moderator
    mod_cell = openmc.Cell(name='moderator', fill=H2O, region=mod_region)

    # Create a universe and add the cells
    universe_waterpin = openmc.Universe(cells=[mod_cell])

    # Define Water Assembly geometry using a lattice
    waterass_lattice = openmc.RectLattice()
    waterass_lattice.pitch = (pin_pitch, pin_pitch)
    waterass_lattice.lower_left = (-(pin_pitch*15)/2 ,-(pin_pitch*15)/2)
    waterass_lattice.universes = [[universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin],
                                [universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin, universe_waterpin]]
    waterass_lattice.outer = outer_universe  

    # Define regions for water assembly and water spacer
    waterass_region = -assembly_box 
    water_spacer_region = +assembly_box & -spacer_box

    # Define cells for water assembly amd water spacer
    waterass_cell = openmc.Cell(name='water assembly', fill=waterass_lattice, region=waterass_region)
    water_spacer_cell = openmc.Cell(name='spacer grid', fill=H2O, region=water_spacer_region)

    # Create a universe and add the cells
    universe_waterass = openmc.Universe(cells=[waterass_cell, water_spacer_cell])

    # Define Core with lattice
    core_lattice = openmc.RectLattice()
    core_lattice.pitch = (pin_pitch*15 + spacer_thickness*2, pin_pitch*15 + spacer_thickness*2)
    core_lattice.lower_left = (-(pin_pitch*15 + spacer_thickness*2)*4.5, -(pin_pitch*15 + spacer_thickness*2)*4.5)
    core_lattice.universes = [[universe_waterass, universe_waterass, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_waterass, universe_waterass],
                            [universe_waterass, universe_assembly_c, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_c, universe_waterass],
                            [universe_assembly_c, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_c],
                            [universe_assembly_c, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_c],
                            [universe_assembly_c, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_c],
                            [universe_assembly_c, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_c],
                            [universe_assembly_c, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_c],
                            [universe_waterass, universe_assembly_c, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_b, universe_assembly_a, universe_assembly_c, universe_waterass],
                            [universe_waterass, universe_waterass, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_assembly_c, universe_waterass, universe_waterass]]
    core_lattice.outer = outer_universe

    core_box = openmc.model.RectangularParallelepiped(xmin=-(pin_pitch*15 + spacer_thickness*2)*4.5, xmax=(pin_pitch*15 + spacer_thickness*2)*4.5,
                                                    ymin=-(pin_pitch*15 + spacer_thickness*2)*4.5, ymax=(pin_pitch*15 + spacer_thickness*2)*4.5,
                                                    zmin=-pin_height/2, zmax=pin_height/2)
    core_cyl = openmc.ZCylinder(r = core_radius, boundary_type='vacuum')
    core_top = openmc.ZPlane(pin_height/2 + toppin_to_topcore, boundary_type='vacuum')
    core_bottom = openmc.ZPlane(-pin_height/2 - botpin_to_botcore, boundary_type='vacuum')

    # Define regions for the core
    corebox_region = -core_box & - core_cyl & -pin_top & +pin_bottom
    core_water_region = +core_box & -core_cyl & -core_top & +core_bottom

    # Define cells for the core
    corebox_cell = openmc.Cell(name='core box', fill=core_lattice, region=corebox_region)
    core_water_cell = openmc.Cell(name='core water', fill=H2O, region=core_water_region)

    # Create a universe and add the cells
    universe_core = openmc.Universe(cells=[corebox_cell, core_water_cell])

    # Export geometry to XML
    geom = openmc.Geometry(universe_core)
    # Needed to resolve each DistribcellFilter instance (one per fuel pin) back
    # to a physical position for the pin-level PPF tally/post-processing below.
    geom.determine_paths()
    geom.export_to_xml()

    if pin_ppf_tally:
        geometry_map_cells = [
            (fuel_cell_a, assembly_lattice_a, 'A'),
            (fuel_cell_b, assembly_lattice_b, 'B'),
            (fuel_cell_c, assembly_lattice_c, 'C'),
        ]
        if reactor_type != "none":
            geometry_map_cells.extend(
                (cell, lattice, fuel_type)
                for (cell, fuel_type), lattice in zip(
                    poison_pin_cells,
                    (assembly_lattice_a, assembly_lattice_b, assembly_lattice_c),
                )
            )
        _export_pin_geometry_map(
            geometry_map_cells,
            core_lattice,
        )

    # Define simulation parameters
    point = openmc.stats.Point((0, 0, 0))
    source = openmc.IndependentSource(space=point)
    settings = openmc.Settings()
    entropy_mesh = openmc.RegularMesh()

    # Batas koordinat terendah (X, Y, Z) dari core reaktor
    entropy_mesh.lower_left = (-(pin_pitch*15 + spacer_thickness*2)*4.5, 
                            -(pin_pitch*15 + spacer_thickness*2)*4.5, 
                            -pin_height/2)

    # Batas koordinat tertinggi (X, Y, Z) dari core reaktor
    entropy_mesh.upper_right = ((pin_pitch*15 + spacer_thickness*2)*4.5, 
                                (pin_pitch*15 + spacer_thickness*2)*4.5, 
                                pin_height/2)

    # Grid pembagi teras (9x9 secara radial, dan dibagi menjadi 20 bagian secara aksial)
    entropy_mesh.dimension = (9, 9, 20)
    settings.entropy_mesh = entropy_mesh

    settings.temperature = {'method' : 'interpolation', 'tolerance':10}
    settings.source = source
    apply_openmc_run_settings(settings)
    settings.export_to_xml()

    # Mesh coordinate matching core_lattice radially (9x9, one bin per assembly
    # position), now also resolved axially (axial_mesh_bins bins spanning the
    # active fuel height) so an axial power/peaking shape can be extracted --
    # previously this mesh had no z resolution at all.
    mesh = openmc.RegularMesh()
    mesh.lower_left = (core_lattice.lower_left[0], core_lattice.lower_left[1], -pin_height / 2)
    mesh.upper_right = (
        core_lattice.lower_left[0] + core_lattice.pitch[0] * 9,
        core_lattice.lower_left[1] + core_lattice.pitch[1] * 9,
        pin_height / 2,
    )
    mesh.dimension = (9, 9, axial_mesh_bins)
    mesh_filter = openmc.MeshFilter(mesh)

    # A dedicated axially integrated radial mesh gives OpenMC a direct
    # standard deviation for each radial bin. Summing standard deviations
    # from the 3-D mesh would silently assume that all axial bins are
    # statistically independent.
    radial_mesh = openmc.RegularMesh()
    radial_mesh.lower_left = mesh.lower_left
    radial_mesh.upper_right = mesh.upper_right
    radial_mesh.dimension = (9, 9, 1)
    radial_mesh_filter = openmc.MeshFilter(radial_mesh)

    # Define Tally: assembly-radial x axial fission rate (for max_ppf, axial
    # peaking factor, and F_q = pin_ppf * axial_ppf in reactor/run_lhs.py)
    fission_tally = openmc.Tally(name='fission_in_fuel_cells')
    fission_tally.filters = [mesh_filter]
    fission_tally.scores = ['fission']

    fission_radial_tally = openmc.Tally(name='fission_radial_mesh')
    fission_radial_tally.filters = [radial_mesh_filter]
    fission_radial_tally.scores = ['fission']

    # Energy-based power proxies on the same spatial mesh. Keep these as
    # separate tallies (rather than three scores on one tally) so existing
    # post-processing of fission_in_fuel_cells remains backward compatible.
    # - kappa-fission: recoverable fission energy released locally.
    # - heating-local: total locally deposited heating from all reactions,
    #   using the local energy-deposition approximation.
    kappa_fission_tally = openmc.Tally(name='kappa_fission_mesh')
    kappa_fission_tally.filters = [mesh_filter]
    kappa_fission_tally.scores = ['kappa-fission']

    heating_local_tally = openmc.Tally(name='heating_local_mesh')
    heating_local_tally.filters = [mesh_filter]
    heating_local_tally.scores = ['heating-local']

    # Axially resolved neutron spectrum over the whole active-core footprint.
    # A 1x1 radial mesh keeps the tally compact while axial_mesh_bins resolves
    # spacer and non-spacer elevations. Log-spaced energy bins cover thermal
    # through fast neutrons; post-processing converts the integrated bin flux
    # to flux per unit lethargy before plotting.
    spectrum_mesh = openmc.RegularMesh()
    spectrum_mesh.lower_left = mesh.lower_left
    spectrum_mesh.upper_right = mesh.upper_right
    spectrum_mesh.dimension = (1, 1, axial_mesh_bins)
    spectrum_mesh_filter = openmc.MeshFilter(spectrum_mesh)

    spectrum_energy_edges = np.logspace(-5, np.log10(20.0e6), spectrum_energy_bins + 1)
    spectrum_energy_filter = openmc.EnergyFilter(spectrum_energy_edges)

    neutron_spectrum_tally = openmc.Tally(name='neutron_spectrum_axial')
    neutron_spectrum_tally.filters = [spectrum_mesh_filter, spectrum_energy_filter]
    neutron_spectrum_tally.scores = ['flux']

    # Three broad energy groups on the assembly-radial x axial mesh. These
    # support thermal/epithermal/fast flux maps and fast-to-thermal ratios.
    broad_energy_edges = [1.0e-5, 0.625, 1.0e5, 20.0e6]
    broad_energy_filter = openmc.EnergyFilter(broad_energy_edges)
    flux_group_tally = openmc.Tally(name='flux_energy_groups_mesh')
    flux_group_tally.filters = [mesh_filter, broad_energy_filter]
    flux_group_tally.scores = ['flux']

    flux_group_radial_tally = openmc.Tally(name='flux_energy_groups_radial')
    flux_group_radial_tally.filters = [radial_mesh_filter, broad_energy_filter]
    flux_group_radial_tally.scores = ['flux']

    # Outward neutron current through the vacuum-boundary surfaces. The
    # lower z-plane has a +z normal, so its outward current is negative and
    # is sign-corrected during post-processing.
    leakage_tally = openmc.Tally(name='boundary_leakage_current')
    leakage_tally.filters = [
        openmc.SurfaceFilter([core_cyl, core_top, core_bottom]),
        broad_energy_filter,
    ]
    leakage_tally.scores = ['current']

    # Whole-model production and absorption rates for neutron balance.
    balance_tally = openmc.Tally(name='neutron_balance')
    balance_tally.scores = ['nu-fission', 'absorption']

    tallies_list = [
        fission_tally,
        fission_radial_tally,
        kappa_fission_tally,
        heating_local_tally,
        neutron_spectrum_tally,
        flux_group_tally,
        flux_group_radial_tally,
        leakage_tally,
        balance_tally,
    ]

    if pin_ppf_tally:
        # Pin-resolved fission rate (radially, axially-integrated) via
        # DistribcellFilter -- one tally per fuel type, since a
        # DistribcellFilter can only bin on a single cell. Combined with
        # pin_geometry_map.csv in reactor/run_lhs.py to get the true pin-level power
        # peaking factor (not just assembly-averaged like the mesh tally
        # above).
        # Direct pin x axial kappa-fission tally. Eleven axial bins keep the
        # statepoint and per-bin variance manageable while removing the
        # separability assumption used by pin_ppf * axial_ppf.
        hot_axial_mesh = openmc.RegularMesh()
        hot_axial_mesh.lower_left = mesh.lower_left
        hot_axial_mesh.upper_right = mesh.upper_right
        hot_axial_mesh.dimension = (1, 1, hot_channel_axial_bins)
        hot_axial_filter = openmc.MeshFilter(hot_axial_mesh)

        pin_fuel_cells = [
            (fuel_cell_a, 'A'), (fuel_cell_b, 'B'), (fuel_cell_c, 'C'),
            *poison_pin_cells,
        ]
        for fuel_cell, fuel_type in pin_fuel_cells:
            distribcell_filter = openmc.DistribcellFilter(fuel_cell)

            pin_tally = openmc.Tally(name=f'fission_pin_{fuel_type}')
            pin_tally.filters = [distribcell_filter]
            pin_tally.scores = ['fission']
            tallies_list.append(pin_tally)

            reaction_tally = openmc.Tally(name=f'reaction_pin_{fuel_type}')
            reaction_tally.filters = [distribcell_filter]
            reaction_tally.nuclides = ['U235', 'U238']
            reaction_tally.scores = ['fission', '(n,gamma)']
            tallies_list.append(reaction_tally)

            hot_channel_tally = openmc.Tally(name=f'hot_channel_kappa_fission_{fuel_type}')
            hot_channel_tally.filters = [distribcell_filter, hot_axial_filter]
            hot_channel_tally.scores = ['kappa-fission']
            tallies_list.append(hot_channel_tally)

            if fuel_type.startswith('Gd'):
                gd_absorption_tally = openmc.Tally(name=f'gd_absorption_pin_{fuel_type}')
                gd_absorption_tally.filters = [distribcell_filter]
                gd_absorption_tally.nuclides = ['Gd155', 'Gd157', 'total']
                gd_absorption_tally.scores = ['absorption']
                tallies_list.append(gd_absorption_tally)
            elif fuel_type.startswith('Er'):
                er_absorption_tally = openmc.Tally(name=f'er_absorption_pin_{fuel_type}')
                er_absorption_tally.filters = [distribcell_filter]
                er_absorption_tally.nuclides = ['Er167', 'total']
                er_absorption_tally.scores = ['absorption']
                tallies_list.append(er_absorption_tally)

    # Export tallies to XML
    tallies = openmc.Tallies(tallies_list)
    tallies.export_to_xml()


def _build_cli_parser():
    parser = argparse.ArgumentParser(
        description=(
            "Bangun materials.xml, geometry.xml, settings.xml, dan tallies.xml "
            "untuk teras tanpa poison, gadolinia, atau erbia."
        )
    )
    parser.add_argument(
        "--poison-type",
        choices=REACTOR_TYPES,
        default="none",
        help="Jenis burnable poison (default: none).",
    )
    parser.add_argument(
        "--poison-concentration",
        type=float,
        default=None,
        metavar="WT_PERCENT",
        help=(
            "Kadar Gd2O3/Er2O3 dalam pin B (wt%%). Default model: "
            "10 untuk gadolinia, 10 untuk erbia, 0 untuk none."
        ),
    )
    parser.add_argument("--fuel-radius", type=float, default=0.3101, metavar="CM")
    parser.add_argument("--pin-pitch", type=float, default=1.23225404, metavar="CM")
    parser.add_argument("--enrichment-a", type=float, default=6.80, metavar="WT_PERCENT")
    parser.add_argument("--enrichment-b", type=float, default=6.65, metavar="WT_PERCENT")
    parser.add_argument("--enrichment-c", type=float, default=6.50, metavar="WT_PERCENT")
    parser.add_argument("--fuel-density", type=float, default=11.468, metavar="G_CM3")
    parser.add_argument("--clad-density", type=float, default=2.58, metavar="G_CM3")
    parser.add_argument("--clad-thickness", type=float, default=0.057, metavar="CM")
    parser.add_argument("--gap-thickness", type=float, default=0.009, metavar="CM")
    parser.add_argument("--moderator-temperature", type=float, default=571.0, metavar="K")
    parser.add_argument("--fuel-temperature", type=float, default=900.0, metavar="K")
    parser.add_argument("--water-pressure", type=float, default=15.0, metavar="MPA")
    parser.add_argument("--axial-mesh-bins", type=int, default=20)
    parser.add_argument("--spectrum-energy-bins", type=int, default=150)
    parser.add_argument("--hot-channel-axial-bins", type=int, default=11)
    parser.add_argument(
        "--cross-sections",
        type=Path,
        default=Path(DEFAULT_CROSS_SECTIONS),
        help="Path cross_sections.xml OpenMC.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("."),
        help="Folder keluaran XML (default: current directory).",
    )
    parser.add_argument(
        "--no-pin-ppf-tally",
        action="store_true",
        help="Nonaktifkan tally dan peta daya level pin.",
    )
    return parser


def main(argv=None):
    args = _build_cli_parser().parse_args(argv)
    output_dir = args.output_dir.expanduser().resolve()
    cross_sections = args.cross_sections.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    old_cwd = Path.cwd()
    try:
        # OpenMC exports XML to the current directory.
        os.chdir(output_dir)
        generate_core_xmls(
            fuel_rad=args.fuel_radius,
            pin_pitch=args.pin_pitch,
            enr_a=args.enrichment_a,
            enr_b=args.enrichment_b,
            enr_c=args.enrichment_c,
            fuel_dens=args.fuel_density,
            clad_dens=args.clad_density,
            clad_thickness=args.clad_thickness,
            gap_thickness=args.gap_thickness,
            mod_temp=args.moderator_temperature,
            fuel_temp=args.fuel_temperature,
            water_pressure=args.water_pressure,
            reactor_type=args.poison_type,
            poison_concentration=args.poison_concentration,
            pin_ppf_tally=not args.no_pin_ppf_tally,
            axial_mesh_bins=args.axial_mesh_bins,
            spectrum_energy_bins=args.spectrum_energy_bins,
            hot_channel_axial_bins=args.hot_channel_axial_bins,
            cross_sections=cross_sections,
        )
    finally:
        os.chdir(old_cwd)
    concentration = (
        DEFAULT_POISON_CONCENTRATION[args.poison_type]
        if args.poison_concentration is None
        else args.poison_concentration
    )
    print(
        f"[SUKSES] XML reaktor dengan poison {args.poison_type} dibuat di {output_dir} "
        f"(poison={concentration:g} wt%)."
    )


if __name__ == "__main__":
    main()
