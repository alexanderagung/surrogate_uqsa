#!/usr/bin/env python3
# Last updated: 2026-11-22 WIB
"""Run acuan nominal OpenMC untuk laporan model DTNTF-LT-2026-004.

Satu titik nominal persis per kasus (none, gadolinia, erbia) dengan statistik produksi kampanye
(reactor/simulation_config.py: 30.000 partikel × 160 batch, 40 inactive, 5 generasi per batch) dan tiga seed.
XML dibangkitkan dengan reactor/base_model.generate_core_xmls dan argumen yang sama dengan reactor/run_lhs.py
(axial_mesh_bins=41, hot_channel_axial_bins=11, kondisi operasi tetap 571 K / 900 K / 15 MPa). Seed 1 tidak
menulis elemen <seed>, sama seperti kampanye (seed bawaan OpenMC = 1); seed 2 dan 3 menambahkan <seed>.

Subperintah (jalankan dari root proyek 20260911, environment OpenMC aktif):
  prepare  buat folder BARU, XML semua run, dan rencana.json (hash XML, kode, data nuklir). Tanpa transport.
  run      jalankan OpenMC serial per run; lewati run dengan completed.json yang cocok; berhenti bila ada
           statepoint tanpa marker (perlu ditinjau, tidak dihapus otomatis).
  post     pascaproses dengan reactor/postprocess_statepoints.py dan reactor/extract_publication.py,
           lalu ringkasan rerata/simpangan antar-seed per kasus.

Folder kampanye, model, dan hasil produksi tidak disentuh. Semua keluaran berada di bawah --output.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SKEMA = 1
KASUS = ("none", "gadolinia", "erbia")
TAG = {"none": "none_direct_n2000", "gadolinia": "gadolinia_10wt_direct_n2000",
       "erbia": "erbia_10wt_direct_n2000"}
# Nilai nominal identik dengan reactor/run_lhs.py dan sampling_config.json kampanye (diverifikasi saat prepare).
NOMINAL = {
    "pitch": 1.23225404, "radius": 0.3101, "enrichment_a": 6.80, "enrichment_b": 6.65, "enrichment_c": 6.50,
    "fuel_density": 11.468, "clad_density": 2.58, "clad_thickness": 0.057, "gap_thickness": 0.009,
}
RACUN_NOMINAL = {"none": 0.0, "gadolinia": 10.0, "erbia": 10.0}
KONDISI = {"mod_temp": 571.0, "fuel_temp": 900.0, "water_pressure": 15.0}
QOI = ("k_eff", "k_eff_std", "max_ppf", "pin_ppf", "axial_ppf", "total_ppf_fq", "kappa_fission_axial_ppf",
       "heating_local_axial_ppf", "direct_hot_channel_fq", "hot_channel_rel_err_percent",
       "leakage_total_per_source", "radial_leakage_fraction", "neutron_production_to_loss")
KODE = ("reactor/base_model.py", "reactor/simulation_config.py", "reactor/run_lhs.py",
        "reactor/postprocess_statepoints.py", "reactor/extract_publication.py", "reactor/power_distribution.py",
        "reactor/reactor_physics.py", "reactor/neutron_spectrum.py", "reactor/convergence.py")
XML = ("geometry.xml", "materials.xml", "settings.xml", "tallies.xml")


def waktu():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(8 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tulis_json(path, data):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def nama_run(seed):
    # Pola sample_<n> diperlukan reactor/postprocess_statepoints.py; nomor = seed.
    return f"sample_{seed:04d}_seed{seed}"


def keluaran_perintah(cmd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=60)
        return (r.stdout + r.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return f"GAGAL: {e}"


def verifikasi_nominal(kasus, campaign_results):
    """Bandingkan nilai nominal skrip dengan sampling_config.json kampanye."""
    cfg = Path(campaign_results) / TAG[kasus] / "01_openmc/results/sampling_config.json"
    if not cfg.is_file():
        return {"status": "TIDAK DIVERIFIKASI", "berkas": str(cfg)}
    d = json.loads(cfg.read_text())
    beda = {}
    for k, v in NOMINAL.items():
        if abs(float(d["nominal"][k]) - v) > 1e-12:
            beda[k] = (v, d["nominal"][k])
    if kasus != "none" and abs(float(d["nominal"].get("poison_concentration", -1)) - RACUN_NOMINAL[kasus]) > 1e-12:
        beda["poison_concentration"] = (RACUN_NOMINAL[kasus], d["nominal"].get("poison_concentration"))
    for k, v in KONDISI.items():
        if abs(float(d["fixed_operating_conditions"][k]) - v) > 1e-12:
            beda[k] = (v, d["fixed_operating_conditions"][k])
    return {"status": "COCOK" if not beda else "BEDA", "berkas": str(cfg), "sha256": sha256(cfg), "beda": beda}


# ------------------------------------------------------------------------------------------- prepare
def prepare(a):
    out = Path(a.output).expanduser().resolve()
    if out.exists():
        sys.exit(f"{out} sudah ada; pakai folder baru.")
    xs = Path(a.cross_sections).expanduser().resolve()
    if not xs.is_file():
        sys.exit(f"cross_sections.xml tidak ada: {xs}")
    if "endfb-viii.1" not in str(xs):
        sys.exit(f"Kampanye memakai ENDF/B-VIII.1; {xs} bukan pustaka itu.")

    verif = {k: verifikasi_nominal(k, a.campaign_results) for k in a.kasus}
    for k, v in verif.items():
        print(f"[nominal {k}] {v['status']} ({v['berkas']})")
        if v["status"] == "BEDA" or (v["status"] != "COCOK" and not a.izinkan_tanpa_verifikasi):
            sys.exit("Nilai nominal tidak terverifikasi terhadap sampling_config.json kampanye; berhenti. "
                     "Periksa --campaign-results atau pakai --izinkan-tanpa-verifikasi.")

    import openmc  # noqa: F401, PLC0415
    from reactor.base_model import generate_core_xmls  # noqa: PLC0415
    from reactor.simulation_config import OPENMC_RUN_SETTINGS  # noqa: PLC0415

    out.mkdir(parents=True)
    runs = []
    asal = os.getcwd()
    try:
        for kasus in a.kasus:
            for seed in a.seeds:
                d = out / kasus / nama_run(seed)
                d.mkdir(parents=True)
                os.chdir(d)
                generate_core_xmls(
                    fuel_rad=NOMINAL["radius"], pin_pitch=NOMINAL["pitch"],
                    enr_a=NOMINAL["enrichment_a"], enr_b=NOMINAL["enrichment_b"], enr_c=NOMINAL["enrichment_c"],
                    fuel_dens=NOMINAL["fuel_density"], clad_dens=NOMINAL["clad_density"],
                    clad_thickness=NOMINAL["clad_thickness"], gap_thickness=NOMINAL["gap_thickness"],
                    mod_temp=KONDISI["mod_temp"], fuel_temp=KONDISI["fuel_temp"],
                    water_pressure=KONDISI["water_pressure"],
                    reactor_type=kasus, poison_concentration=RACUN_NOMINAL[kasus],
                    axial_mesh_bins=41, hot_channel_axial_bins=11, cross_sections=xs,
                )
                if seed != 1:
                    tree = ET.parse("settings.xml")
                    akar = tree.getroot()
                    if akar.find("seed") is not None:
                        sys.exit(f"settings.xml sudah memuat <seed> di {d}; periksa generator.")
                    el = ET.SubElement(akar, "seed")
                    el.text = str(seed)
                    tree.write("settings.xml", encoding="utf-8", xml_declaration=True)
                os.chdir(asal)
                masukan = {"kasus": kasus, "seed": seed, "nominal": NOMINAL,
                           "poison_concentration": RACUN_NOMINAL[kasus], "kondisi_operasi": KONDISI,
                           "axial_mesh_bins": 41, "hot_channel_axial_bins": 11, "cross_sections": str(xs)}
                tulis_json(d / "input_nominal.json", masukan)
                runs.append({"kasus": kasus, "seed": seed, "folder": str(d.relative_to(out)),
                             "xml_sha256": {x: sha256(d / x) for x in XML if (d / x).is_file()},
                             "pin_geometry_map_sha256": sha256(d / "pin_geometry_map.csv")
                             if (d / "pin_geometry_map.csv").is_file() else None})
                print(f"[prepare] {kasus} seed {seed} -> {d}")
    finally:
        os.chdir(asal)

    git = keluaran_perintah(f"git -C '{ROOT}' rev-parse HEAD") if (ROOT / ".git").exists() else None
    rencana = {
        "skema": SKEMA, "dibuat": waktu(), "host": socket.gethostname(), "platform": platform.platform(),
        "python": sys.version.split()[0], "openmc_python": __import__("openmc").__version__,
        "openmc_executable": keluaran_perintah(f"{a.openmc_exec} --version"),
        "root_proyek": str(ROOT), "git_head": git,
        "git_status": keluaran_perintah(f"git -C '{ROOT}' status --short") if git else None,
        "cross_sections": {"path": str(xs), "sha256": sha256(xs)},
        "setelan_transport": OPENMC_RUN_SETTINGS, "seed": list(a.seeds), "kasus": list(a.kasus),
        "nominal": NOMINAL, "racun_nominal": RACUN_NOMINAL, "kondisi_operasi": KONDISI,
        "verifikasi_nominal": verif,
        "kode_sha256": {k: sha256(ROOT / k) for k in KODE if (ROOT / k).is_file()},
        "skrip_sha256": sha256(Path(__file__)),
        "runs": runs,
    }
    tulis_json(out / "rencana.json", rencana)
    tulis_json(out / "status.json", {"status": "prepared_no_transport", "waktu": waktu()})
    print(f"\nSelesai prepare: {len(runs)} run. Periksa {out / 'rencana.json'} sebelum 'run'.")


# ------------------------------------------------------------------------------------------- run
def muat_rencana(out):
    p = out / "rencana.json"
    if not p.is_file():
        sys.exit(f"{p} tidak ada; jalankan prepare dulu.")
    return json.loads(p.read_text())


def statepoint_terakhir(d):
    sps = sorted(d.glob("statepoint.*.h5"), key=lambda p: int(p.name.split(".")[1]))
    return sps[-1] if sps else None


def run(a):
    out = Path(a.output).expanduser().resolve()
    rencana = muat_rencana(out)
    n_total = len(rencana["runs"])
    for i, r in enumerate(rencana["runs"], 1):
        d = out / r["folder"]
        for x, h in r["xml_sha256"].items():
            if sha256(d / x) != h:
                sys.exit(f"{d / x} berubah sejak prepare; berhenti.")
        marker = d / "completed.json"
        sp = statepoint_terakhir(d)
        if marker.is_file():
            m = json.loads(marker.read_text())
            if sp is not None and sp.name == m["statepoint"] and sha256(sp) == m["statepoint_sha256"]:
                print(f"[{i}/{n_total}] {r['folder']}: sudah selesai, dilewati")
                continue
            sys.exit(f"{marker} tidak cocok dengan statepoint di {d}; tinjau manual.")
        if sp is not None:
            sys.exit(f"{d} memuat {sp.name} tanpa completed.json (run terputus?). Tinjau dulu; "
                     "berkas tidak dihapus otomatis.")
        cmd = [a.openmc_exec] + (["-s", str(a.threads)] if a.threads else [])
        print(f"[{i}/{n_total}] {r['folder']}: {' '.join(cmd)} ... ", end="", flush=True)
        mulai, t0 = waktu(), _dt.datetime.now().timestamp()
        with open(d / "openmc.log", "w", encoding="utf-8") as log:
            rc = subprocess.run(cmd, cwd=d, stdout=log, stderr=subprocess.STDOUT).returncode
        detik = _dt.datetime.now().timestamp() - t0
        sp = statepoint_terakhir(d)
        if rc != 0 or sp is None:
            sys.exit(f"GAGAL (exit {rc}); lihat {d / 'openmc.log'}")
        tulis_json(marker, {"statepoint": sp.name, "statepoint_sha256": sha256(sp), "bytes": sp.stat().st_size,
                            "mulai": mulai, "selesai": waktu(), "detik": round(detik, 1),
                            "threads": a.threads, "host": socket.gethostname(), "exit": rc})
        print(f"OK {detik:.0f} s")
    tulis_json(out / "status.json", {"status": "transport_complete", "waktu": waktu()})
    print("Semua run selesai.")


# ------------------------------------------------------------------------------------------- post
def post(a):
    import pandas as pd  # noqa: PLC0415

    out = Path(a.output).expanduser().resolve()
    rencana = muat_rencana(out)
    for r in rencana["runs"]:
        if not (out / r["folder"] / "completed.json").is_file():
            sys.exit(f"{r['folder']} belum selesai; jalankan 'run' dulu.")
    ringkas = []
    for kasus in rencana["kasus"]:
        kd = out / kasus
        cmd = [sys.executable, "-m", "reactor.postprocess_statepoints", "--poison-type", kasus,
               "--runs-dir", str(kd), "--plots-dir", str(kd / "plots"),
               "--plots", "all", "--spectrum-plots", "all", "--physics-plots", "all"]
        print("$", " ".join(cmd))
        if subprocess.run(cmd, cwd=ROOT).returncode != 0:
            sys.exit(f"postprocess {kasus} gagal")
        for r in rencana["runs"]:
            if r["kasus"] != kasus:
                continue
            sd = out / r["folder"]
            cmd = [sys.executable, "-m", "reactor.extract_publication", "--case", kasus,
                   "--sample-dir", str(sd), "--output-dir", str(kd / "publication" / sd.name)]
            print("$", " ".join(cmd))
            if subprocess.run(cmd, cwd=ROOT).returncode != 0:
                sys.exit(f"extract_publication {sd.name} gagal")
        df = pd.read_csv(kd / "lhs_sensitivity_results_postprocessed.csv")
        df = df[df["status"] == "success"] if "status" in df else df
        for q in QOI:
            if q not in df:
                continue
            s = pd.to_numeric(df[q], errors="coerce").dropna()
            seed1 = df.loc[pd.to_numeric(df["iteration"]) == 1, q]
            ringkas.append({
                "kasus": kasus, "qoi": q, "n_seed": int(s.size), "rerata": float(s.mean()),
                "sd_antar_seed": float(s.std(ddof=1)) if s.size > 1 else None,
                "se_rerata": float(s.std(ddof=1) / s.size ** 0.5) if s.size > 1 else None,
                "seed1": float(seed1.iloc[0]) if not seed1.empty else None,
                "min": float(s.min()), "maks": float(s.max()),
            })
    pd.DataFrame(ringkas).to_csv(out / "ringkasan_nominal.csv", index=False, float_format="%.8g")
    tulis_json(out / "status.json", {"status": "postprocessed", "waktu": waktu()})
    print(f"\nRingkasan: {out / 'ringkasan_nominal.csv'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="perintah", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--output", required=True)
    p.add_argument("--cross-sections", default=os.environ.get("OPENMC_CROSS_SECTIONS", ""))
    p.add_argument("--kasus", nargs="+", choices=KASUS, default=list(KASUS))
    p.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    p.add_argument("--campaign-results", default=str(ROOT / "campaign_results"),
                   help="folder campaign_results untuk verifikasi nilai nominal")
    p.add_argument("--izinkan-tanpa-verifikasi", action="store_true")
    p.add_argument("--openmc-exec", default="openmc")
    r = sub.add_parser("run")
    r.add_argument("--output", required=True)
    r.add_argument("--threads", type=int, default=None, help="bawaan: semua thread (sama dengan kampanye)")
    r.add_argument("--openmc-exec", default="openmc")
    q = sub.add_parser("post")
    q.add_argument("--output", required=True)
    a = ap.parse_args()
    {"prepare": prepare, "run": run, "post": post}[a.perintah](a)


if __name__ == "__main__":
    main()
