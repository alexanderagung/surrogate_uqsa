# Last updated: 2026-09-11 21:32:02 WIB

import argparse
import glob
import os
import sys
import numpy as np
import pandas as pd
import time
from pathlib import Path



from sampling.io import load_design_bundle
from sampling.runner import (
    add_design_runner_args,
    atomic_upsert_result,
    backfill_design_metadata,
    design_metadata,
    empty_settings_metadata,
    filter_resume_cases,
    initialize_run_directory,
    prepare_execution,
    read_settings_metadata,
)


# Keep progress logs current even when stdout/stderr are piped through ``tee``.
# This cannot prevent a reboot, but it avoids losing many completed log lines.
for stream in (sys.stdout, sys.stderr):
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(line_buffering=True)


parser = argparse.ArgumentParser(
    description="Jalankan LHS OpenMC untuk reaktor none/gadolinia/erbia."
)
parser.add_argument(
    "--poison-type",
    default=None,
    choices=("none", "gadolinia", "erbia"),
    help="Optional assertion; authoritative poison type comes from the design manifest.",
)
parser.add_argument(
    "--cross-sections",
    type=Path,
    default=None,
    help="Path cross_sections.xml OpenMC; defaults to base_model configuration.",
)
add_design_runner_args(parser, default_runs_dir=None)
args = parser.parse_args()

design_preview, manifest_preview = load_design_bundle(args.design_file.expanduser().resolve())
design_config = manifest_preview["config"]
manifest_poison_type = design_config["poison_type"]
if args.poison_type is not None and args.poison_type != manifest_poison_type:
    parser.error(
        f"--poison-type={args.poison_type} tidak cocok dengan manifest "
        f"({manifest_poison_type})"
    )
args.poison_type = manifest_poison_type
args.poison_concentration = design_config["nominal"].get("poison_concentration", 0.0)
args.poison_relative_range = float(design_config.get("poison_relative_range", 0.05))
args.samples = int(manifest_preview["n"])
args.seed = int(design_preview["design_seed"].iloc[0])
if args.runs_dir is None:
    args.runs_dir = Path(f"lhs_runs_{args.poison_type}")
if not args.dry_run:
    # Update 2026-09-11 WIB: jangan run/resume ke input campaign yang di-reuse.
    from workflow.entry_guard import guard_outputs
    guard_outputs(args, ["runs_dir", "results_csv"])

# Hitung waktu awal
start_time = time.perf_counter()

BASE_DIR = Path.cwd()
selected_design, design_manifest, RESULTS_CSV, existing_results = prepare_execution(args)
RUNS_DIR = args.runs_dir.expanduser().resolve()
selected_design, skipped_iterations = filter_resume_cases(
    selected_design,
    existing_results,
    resume=args.resume,
    retry_failed=args.retry_failed,
)
print(
    f"[INFO] design_id={design_manifest['design_id']} | poison_type={args.poison_type} | "
    f"selected={len(selected_design)} | skipped={len(skipped_iterations)}"
)
if selected_design.empty:
    print("[SUKSES] Tidak ada case yang perlu dijalankan.")
    raise SystemExit(0)
if args.dry_run:
    print("[DRY-RUN] Design valid; OpenMC tidak dijalankan dan hasil tidak diubah.")
    print(selected_design[["iteration", "sampling_batch"]].to_string(index=False))
    raise SystemExit(0)

# Delay OpenMC imports until after design-only validation.
import openmc
from reactor.base_model import DEFAULT_CROSS_SECTIONS, generate_core_xmls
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

args.cross_sections = (
    args.cross_sections.expanduser().resolve()
    if args.cross_sections is not None
    else Path(DEFAULT_CROSS_SECTIONS).expanduser().resolve()
)
initialize_run_directory(RUNS_DIR, design_manifest)
existing_results = backfill_design_metadata(existing_results, design_preview, RESULTS_CSV)


def fmt_value(x):
    return f"{x:.5f}".replace("-", "m").replace(".", "p")

# Definisikan Parameter Nominal dan Standar Deviasi (Sesuai Batasan Nilai)
#
# Paper 1 (studi ini): murni ketidakpastian fabrikasi bahan bakar/kelongsong,
# 9 parameter untuk model tanpa poison dan 10 parameter untuk model dengan
# poison. mod_temp, fuel_temp, dan water_pressure SENGAJA tidak
# disampling di sini -- ketiganya adalah ketidakpastian kondisi operasi
# (bukan fabrikasi), dan mod_temp/fuel_temp secara khusus diperlukan sebagai
# variabel turunan FTC/MTC di studi deplesi lanjutan (Paper 2), bukan
# sebagai salah satu dari sekian parameter screening di sini. Ketiganya
# tetap dipakai sebagai nilai TETAP (nominal) saat generate_core_xmls
# dipanggil di bawah, dan tetap dicatat di CSV hasil (kolom konstan) untuk
# provenance -- tapi tidak masuk ke config.PARAM_NAMES, sehingga otomatis
# tidak ikut dilatih sebagai input surrogate/SA (lihat data.py).
nominal_pitch = 1.23225404
nominal_radius = 0.3101
nominal_enr_a = 6.80
nominal_enr_b = 6.65
nominal_enr_c = 6.50
nominal_fuel_density = 11.468
nominal_clad_density = 2.58
nominal_clad_thickness = 0.057
nominal_gap_thickness = 0.009
nominal_poison_concentration = float(args.poison_concentration)
if args.poison_type != "none" and not 0.0 < nominal_poison_concentration < 100.0:
    parser.error("--poison-concentration harus berada di antara 0 dan 100 wt%")

# Kondisi operasi -- TETAP di nominal untuk Paper 1 (lihat catatan di atas).
FIXED_MOD_TEMP = 571.0
FIXED_FUEL_TEMP = 900.0
FIXED_WATER_PRESSURE = 15.0

limit_pitch = [1.15, 1.31450808]  # batas bawah dan batas atas pitch
limit_radius = [0.25, 0.3702]  # batas bawah dan batas atas radius
limit_enr_a = [6.75, 6.85]   # batas bawah dan batas atas enrichment a
limit_enr_b = [6.55, 6.75]   # batas bawah dan batas atas enrichment b
limit_enr_c = [6.44, 6.56]   # batas bawah dan batas atas enrichment c
limit_fuel_density = [11.3, 11.636] # batas bawah dan batas atas fuel density
limit_clad_density = [2.3, 2.86] # batas bawah dan batas atas cladding density
limit_clad_thickness = [0.045, 0.069] #batas bawah dan batas atas cladding thickness
limit_gap_thickness = [nominal_gap_thickness * 0.9, nominal_gap_thickness * 1.1]  # +/- 10%
limit_poison_concentration = [
    nominal_poison_concentration * (1.0 - args.poison_relative_range),
    nominal_poison_concentration * (1.0 + args.poison_relative_range),
]

# Toleransi dianggap sebagai 3*sigma
std_pitch = (limit_pitch[1] - limit_pitch[0])/6
std_radius = (limit_radius[1] - limit_radius[0])/6
std_enr_a = (limit_enr_a[1] - limit_enr_a[0])/6
std_enr_b = (limit_enr_b[1] - limit_enr_b[0])/6
std_enr_c = (limit_enr_c[1] - limit_enr_c[0])/6
std_fuel_density = (limit_fuel_density[1] - limit_fuel_density[0])/6
std_clad_density = (limit_clad_density[1] - limit_clad_density[0])/6
std_clad_thickness = (limit_clad_thickness[1] - limit_clad_thickness[0])/6
std_gap_thickness = (limit_gap_thickness[1] - limit_gap_thickness[0])/6
std_poison_concentration = (
    (limit_poison_concentration[1] - limit_poison_concentration[0]) / 6
    if args.poison_type != "none"
    else 0.0
)


COMMON_PARAMETER_NAMES = [
    "pitch", "radius", "enrichment_a", "enrichment_b", "enrichment_c",
    "fuel_density", "clad_density", "clad_thickness", "gap_thickness",
]
parameter_names = COMMON_PARAMETER_NAMES + (
    ["poison_concentration"] if args.poison_type != "none" else []
)
nominal_by_parameter = {
    "pitch": nominal_pitch,
    "radius": nominal_radius,
    "enrichment_a": nominal_enr_a,
    "enrichment_b": nominal_enr_b,
    "enrichment_c": nominal_enr_c,
    "fuel_density": nominal_fuel_density,
    "clad_density": nominal_clad_density,
    "clad_thickness": nominal_clad_thickness,
    "gap_thickness": nominal_gap_thickness,
    "poison_concentration": nominal_poison_concentration,
}
limits_by_parameter = {
    "pitch": limit_pitch,
    "radius": limit_radius,
    "enrichment_a": limit_enr_a,
    "enrichment_b": limit_enr_b,
    "enrichment_c": limit_enr_c,
    "fuel_density": limit_fuel_density,
    "clad_density": limit_clad_density,
    "clad_thickness": limit_clad_thickness,
    "gap_thickness": limit_gap_thickness,
    "poison_concentration": limit_poison_concentration,
}
std_by_parameter = {
    "pitch": std_pitch,
    "radius": std_radius,
    "enrichment_a": std_enr_a,
    "enrichment_b": std_enr_b,
    "enrichment_c": std_enr_c,
    "fuel_density": std_fuel_density,
    "clad_density": std_clad_density,
    "clad_thickness": std_clad_thickness,
    "gap_thickness": std_gap_thickness,
    "poison_concentration": std_poison_concentration,
}
N_samples = len(selected_design)

PIN_POWER_PLOTS_DIR = RUNS_DIR / "pin_power_plots"
PIN_POWER_PLOTS_DIR.mkdir(exist_ok=True)

# Looping Utama Eksekusi Simulasi
for run_index, design_row in selected_design.iterrows():
    iteration = int(design_row["iteration"])
    print(
        f"\n=== Menjalankan Iterasi Global {iteration} "
        f"({run_index + 1}/{N_samples} pada seleksi ini) ==="
    )
    
    # Mengacak parameter menggunakan nilai LHS pada distribusi truncated normal
    # (9 parameter tanpa poison, 10 parameter dengan poison)
    current_pitch = float(design_row["pitch"])
    current_radius = float(design_row["radius"])
    current_enr_a = float(design_row["enrichment_a"])
    current_enr_b = float(design_row["enrichment_b"])
    current_enr_c = float(design_row["enrichment_c"])
    current_fuel_density = float(design_row["fuel_density"])
    current_clad_density = float(design_row["clad_density"])
    current_clad_thickness = float(design_row["clad_thickness"])
    current_gap_thickness = float(design_row["gap_thickness"])
    if args.poison_type == "none":
        current_poison_concentration = 0.0
    else:
        current_poison_concentration = float(design_row["poison_concentration"])

    # Kondisi operasi TETAP (tidak disampling) -- lihat catatan dimensi di atas
    current_mod_temp = FIXED_MOD_TEMP
    current_fuel_temp = FIXED_FUEL_TEMP
    current_water_pressure = FIXED_WATER_PRESSURE

    sample_name = (
        f"sample_{iteration:04d}"
        f"_p{fmt_value(current_pitch)}"
        f"_r{fmt_value(current_radius)}"
        f"_ea{fmt_value(current_enr_a)}"
        f"_eb{fmt_value(current_enr_b)}"
        f"_ec{fmt_value(current_enr_c)}"
        f"_fd{fmt_value(current_fuel_density)}"
        f"_cd{fmt_value(current_clad_density)}"
        f"_ct{fmt_value(current_clad_thickness)}"
        f"_gt{fmt_value(current_gap_thickness)}"
        + (
            f"_pc{fmt_value(current_poison_concentration)}"
            if args.poison_type != "none" else ""
        )
    )

    sample_dir = RUNS_DIR / sample_name
    sample_dir.mkdir(exist_ok=True)
    # Never parse settings.xml left by an interrupted attempt here. It may be
    # empty/partial, and generate_core_xmls() below will rebuild it anyway.
    run_settings = empty_settings_metadata()

#    sample_record = {
#        "iteration": i+1,
#        "pitch": current_pitch,
#        "radius": current_radius,
#        "enrichment_a": current_enr_a,
#        "enrichment_b": current_enr_b,
#        "enrichment_c": current_enr_c,
#    }
    
    old_cwd = os.getcwd()
    os.chdir(sample_dir)

    try:
#        # Simpan metadata input sample di folder sample ini
#        pd.DataFrame([sample_record]).to_csv("sample_info.csv", index=False)

        # Generate XML baru berdasarkan dimensi hasil acakan
        generate_core_xmls(
            fuel_rad=current_radius,
            pin_pitch=current_pitch,
            enr_a=current_enr_a,
            enr_b=current_enr_b,
            enr_c=current_enr_c,
            fuel_dens=current_fuel_density,
            clad_dens=current_clad_density,
            clad_thickness=current_clad_thickness,
            gap_thickness=current_gap_thickness,
            mod_temp=current_mod_temp,
            fuel_temp=current_fuel_temp,
            water_pressure=current_water_pressure,
            reactor_type=args.poison_type,
            poison_concentration=current_poison_concentration,
            axial_mesh_bins=41,
            hot_channel_axial_bins=11,
            cross_sections=args.cross_sections,
        )
        run_settings = read_settings_metadata("settings.xml")

#        openmc.run(threads=8,output=False)    
        openmc.run(output=False)    
    
        # Post-Processing Data Statepoint Iterasi Saat Ini
        statepoint_file = sorted(glob.glob("statepoint.*.h5"))[-1]
    
        with openmc.StatePoint(statepoint_file) as sp:
            tally = sp.get_tally(name="fission_in_fuel_cells")
            kappa_tally = sp.get_tally(name="kappa_fission_mesh")
            heating_tally = sp.get_tally(name="heating_local_mesh")
            spectrum_tally = sp.get_tally(name="neutron_spectrum_axial")
            k_eff_mean = sp.keff.nominal_value
            k_eff_std = sp.keff.std_dev

            # --- QoI lama: PPF level-assembly (radial, dijumlah aksial dulu) ---
            #fission_grid_3d = tally.mean.reshape((9, 9, -1))
            fission_grid_3d = tally.get_reshaped_data(
                value="mean",
                expand_dims=True,
            )[..., 0, 0]
            fission_grid_std = tally.get_reshaped_data(
                value="std_dev",
                expand_dims=True,
            )[..., 0, 0]
            max_ppf = compute_assembly_ppf(fission_grid_3d)

            # --- QoI baru: PPF aksial + F_q ---
            axial_shape = compute_axial_shape(fission_grid_3d)
            axial_ppf = compute_axial_ppf(fission_grid_3d)

            kappa_grid_3d = kappa_tally.get_reshaped_data(
                value="mean",
                expand_dims=True,
            )[..., 0, 0]
            heating_grid_3d = heating_tally.get_reshaped_data(
                value="mean",
                expand_dims=True,
            )[..., 0, 0]
            kappa_axial_shape = compute_axial_shape(kappa_grid_3d)
            heating_axial_shape = compute_axial_shape(heating_grid_3d)
            kappa_fission_axial_ppf = compute_axial_ppf(kappa_grid_3d)
            heating_local_axial_ppf = compute_axial_ppf(heating_grid_3d)
            spectrum_by_z_energy, spectrum_energy_edges = extract_axial_spectrum(spectrum_tally)

            # --- QoI baru: PPF level-pin (DistribcellFilter) ---
            pin_geometry_df = pd.read_csv("pin_geometry_map.csv")
            physics = analyze_reactor_physics(
                sp,
                pin_geometry_df,
                pin_height=200.0,
            )
            pin_df = physics["pin_df"]
            pin_ppf = compute_pin_ppf(pin_df)
            total_ppf_fq = compute_total_ppf_fq(pin_ppf, axial_ppf)

            hot_channel = physics.get("hot_channel")
            direct_hot_channel_fq = (
                hot_channel["joint_ppf"] if hot_channel is not None else np.nan
            )
            hot_channel_rel_err_percent = (
                hot_channel["max_rel_err_percent"]
                if hot_channel is not None else np.nan
            )

            leakage = physics.get("leakage")
            if leakage is not None:
                leakage_by_boundary = np.sum(leakage["mean"], axis=1)
                leakage_total = float(np.sum(leakage_by_boundary))
                radial_leakage_fraction = (
                    float(leakage_by_boundary[0] / leakage_total)
                    if leakage_total > 0.0 else np.nan
                )
            else:
                leakage_total = radial_leakage_fraction = np.nan

            balance = physics.get("balance")
            production_to_loss = (
                balance["production_to_loss"] if balance is not None else np.nan
            )

        if run_index == 0:
            # Sanity-check plot untuk sample pertama saja -- lihat catatan di
            # reactor/power_distribution.py soal kenapa tidak semua sample diplot
            # (biaya dan gunanya kecil untuk plot per-sample sebanyak itu).
            plot_pin_power_map(pin_df, PIN_POWER_PLOTS_DIR / f"pin_power_map_{sample_name}.png")
            plot_axial_shape(
                z_bin_centers(200, len(axial_shape)), axial_shape,
                PIN_POWER_PLOTS_DIR / f"axial_shape_{sample_name}.png",
            )
            plot_axial_shape(
                z_bin_centers(200, len(kappa_axial_shape)), kappa_axial_shape,
                PIN_POWER_PLOTS_DIR / f"axial_kappa_fission_{sample_name}.png",
                title="Bentuk daya aksial kappa-fission (rerata teras)",
                x_label="Daya relatif (kappa-fission/rerata)",
            )
            plot_axial_shape(
                z_bin_centers(200, len(heating_axial_shape)), heating_axial_shape,
                PIN_POWER_PLOTS_DIR / f"axial_heating_local_{sample_name}.png",
                title="Bentuk daya aksial heating-local (rerata teras)",
                x_label="Daya relatif (heating-local/rerata)",
            )
            plot_spectrum_suite(
                spectrum_by_z_energy,
                spectrum_energy_edges,
                z_bin_centers(200, spectrum_by_z_energy.shape[0]),
                PIN_POWER_PLOTS_DIR / "neutron_spectrum",
                sample_label=f"sample_{iteration:04d}",
            )
            plot_reactor_physics_suite(
                physics,
                fission_grid_3d,
                fission_grid_std,
                PIN_POWER_PLOTS_DIR / "reactor_physics",
                sample_label=f"sample_{iteration:04d}",
            )
            print(
                f"[INFO] Plot sanity-check daya, spektrum, flux grup energi, "
                f"reaction rate, leakage, neutron balance, dan hot channel "
                f"disimpan di {PIN_POWER_PLOTS_DIR}"
            )

        print(
            f"Hasil Iterasi {iteration} -> Pitch: {current_pitch:.5f}, Rad: {current_radius:.5f}, "
            f"K-eff: {k_eff_mean:.5f} +/- {k_eff_std:.5f}, Max PPF (assembly): {max_ppf:.4f}, "
            f"PPF pin: {pin_ppf:.4f}, PPF aksial: {axial_ppf:.4f}, "
            f"F_q separabel: {total_ppf_fq:.4f}, F_q langsung: {direct_hot_channel_fq:.4f}"
        )
        run_status, run_error = "success", ""

    except Exception as exc:
        # Jangan biarkan satu sampel gagal (mis. geometri invalid: fuel_rad
        # + gap + clad menabrak batas spacer, lihat ValueError di
        # reactor/base_model.py) menghentikan seluruh 200 iterasi. analyze_lhs_uq_
        # results.py dan data.py (surrogate pipeline) sudah mengantisipasi
        # kolom "status"/"error" ini -- baris gagal otomatis difilter keluar
        # dari data training/analisis, tidak perlu penanganan manual lagi.
        print(f"[GAGAL] Sample {iteration} ({sample_name}): {exc}")
        k_eff_mean = k_eff_std = max_ppf = pin_ppf = axial_ppf = total_ppf_fq = float("nan")
        direct_hot_channel_fq = hot_channel_rel_err_percent = float("nan")
        leakage_total = radial_leakage_fraction = production_to_loss = float("nan")
        kappa_fission_axial_ppf = heating_local_axial_ppf = float("nan")
        run_status, run_error = "failed", str(exc)

    finally:
        os.chdir(old_cwd)

    # Simpan data input dan output untuk analisis korelasi/sensitivitas
    result_record = {
        'iteration': iteration,
        'sample_name': sample_name,
        **design_metadata(design_row),
        'pitch': current_pitch,
        'radius': current_radius,
        'enrichment_a': current_enr_a,
        'enrichment_b': current_enr_b,
        'enrichment_c': current_enr_c,
        'fuel_density': current_fuel_density,
        'clad_density': current_clad_density,
        'clad_thickness': current_clad_thickness,
        'gap_thickness': current_gap_thickness,
        'mod_temp': current_mod_temp,
        'fuel_temp': current_fuel_temp,
        'water_pressure': current_water_pressure,
        'poison_type': args.poison_type,
        'poison_concentration': current_poison_concentration,
        **run_settings,
        'max_ppf': max_ppf,
        'pin_ppf': pin_ppf,
        'axial_ppf': axial_ppf,
        'total_ppf_fq': total_ppf_fq,
        'kappa_fission_axial_ppf': kappa_fission_axial_ppf,
        'heating_local_axial_ppf': heating_local_axial_ppf,
        'direct_hot_channel_fq': direct_hot_channel_fq,
        'hot_channel_rel_err_percent': hot_channel_rel_err_percent,
        'leakage_total_per_source': leakage_total,
        'radial_leakage_fraction': radial_leakage_fraction,
        'neutron_production_to_loss': production_to_loss,
        'k_eff': k_eff_mean,
        'k_eff_std': k_eff_std,
        'status': run_status,
        'error': run_error,
    }
    
    # Simpan  data ke file CSV
    existing_results = atomic_upsert_result(RESULTS_CSV, existing_results, result_record)
    ## Bersihkan file statepoint dan summary lama biar ga menumpuk di folder
    #os.remove(statepoint_file)
    #if os.path.exists("summary.h5"):
    #    os.remove("summary.h5")


# Eksport Seluruh Rangkuman Data Hasil Sampling untuk Analisis Sensitivitas
#df_analysis = pd.DataFrame(results_data)
#df_analysis.to_csv("lhs_sensitivity_results.csv", index=False)
print(f"\n[SUKSES] Seluruh iterasi terpilih selesai. Data disimpan di {RESULTS_CSV}")

stop_time = time.perf_counter()
elapsed_time = stop_time - start_time
print(f"Elapsed time : {elapsed_time:.6f} seconds") 
