#!/usr/bin/env python3
# Last updated: 2026-11-22 WIB
"""Pemeriksaan geometri dan titik suhu pustaka model nominal (laporan DTNTF-LT-2026-004, subbab 5.6 dan 6.5).

Memakai XML run acuan nominal (runs/nominal_acuan_v1/<kasus>/sample_0001_seed1) tanpa mengubahnya; XML disalin ke
folder keluaran BARU lalu dijalankan di sana. Empat pemeriksaan per kasus (none, gadolinia, erbia):
  plot    penampang OpenMC (warna per material): radial z = 25 cm (di luar spacer) dan z = 0 (spacer tengah),
          aksial y = 0, satu perangkat pusat, dan satu sel batang pada kedua elevasi
  overlap run eigenvalue kecil dengan --geometry-debug (tanpa tally) untuk mendeteksi sel yang tumpang tindih
  volume  volume stokastik setiap material di kotak yang melingkupi silinder batas
  suhu    titik suhu pustaka (HDF5) setiap nuklida dan data S(α,β) di materials.xml, serta titik pengapit suhu material

Pemakaian (root proyek 20260911, environment OpenMC aktif):
  python3 experiments/nominal_reference/periksa_geometri_suhu.py \
      --output experiments/nominal_reference/runs/pemeriksaan_geometri_suhu_v1 --threads 32
Opsi --lewati plot overlap volume suhu untuk melewati sebagian pemeriksaan; --sampel mengatur titik volume.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import socket
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KASUS = ("none", "gadolinia", "erbia")
XML = ("geometry.xml", "materials.xml", "settings.xml")
WARNA = {  # warna plot per nama material (awalan)
    "Fuel A": (181, 82, 59), "Fuel B": (214, 120, 80), "Fuel C": (232, 170, 120),
    "Fuel A + Gd": (91, 63, 140), "Fuel B + Gd": (120, 90, 170), "Fuel C + Gd": (150, 125, 195),
    "Fuel A + Er": (40, 120, 70), "Fuel B + Er": (70, 150, 95), "Fuel C + Er": (110, 180, 130),
    "water": (190, 220, 240), "cladding": (60, 60, 60), "gap": (250, 245, 200), "spacer": (140, 140, 140),
}


def waktu():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def tulis_json(p, d):
    Path(p).write_text(json.dumps(d, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def jalankan(cmd, cwd, log):
    with open(log, "w", encoding="utf-8") as f:
        r = subprocess.run(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT)
    return r.returncode


def siapkan(src, dst, tanpa_tally=True):
    dst.mkdir(parents=True)
    for x in XML:
        shutil.copy2(src / x, dst / x)
    for x in ("pin_geometry_map.csv", "input_nominal.json"):
        if (src / x).is_file():
            shutil.copy2(src / x, dst / x)
    return dst


def input_nominal(src):
    return json.loads((src / "input_nominal.json").read_text())


# ------------------------------------------------------------------------------------------------ plot
def periksa_plot(src, out, a):
    import openmc
    d = siapkan(src, out / "plot")
    nom = input_nominal(src)["nominal"]
    p = nom["pitch"]
    mats = openmc.Materials.from_xml(str(d / "materials.xml"))
    warna = {m: WARNA[m.name] for m in mats if m.name in WARNA}
    # pin bahan bakar di sebelah batang air pusat perangkat pusat: kolom 8, baris 7 kisi 15x15 -> x = +p, y = 0
    rencana = [
        ("radial_z25", "xy", (0, 0, 25.0), (250, 250), (2400, 2400)),
        ("radial_z0", "xy", (0, 0, 0.0), (250, 250), (2400, 2400)),
        ("aksial_y0", "xz", (0, 0, 0.0), (250, 330), (1800, 2376)),
        ("perangkat_pusat_z25", "xy", (0, 0, 25.0), (20, 20), (2000, 2000)),
        ("perangkat_pusat_z0", "xy", (0, 0, 0.0), (20, 20), (2000, 2000)),
        ("sel_batang_z25", "xy", (p, 0, 25.0), (1.3 * p, 1.3 * p), (1600, 1600)),
        ("sel_batang_z0", "xy", (p, 0, 0.0), (1.3 * p, 1.3 * p), (1600, 1600)),
    ]
    plots = []
    for nama, basis, asal, lebar, piksel in rencana:
        pl = getattr(openmc, "SlicePlot", openmc.Plot)(name=nama)
        pl.filename = nama
        pl.basis = basis
        pl.origin = asal
        pl.width = lebar
        pl.pixels = piksel
        pl.color_by = "material"
        pl.colors = warna
        pl.background = (255, 255, 255)
        plots.append(pl)
    openmc.Plots(plots).export_to_xml(str(d / "plots.xml"))
    rc = jalankan([a.openmc_exec, "-p"], d, d / "openmc_plot.log")
    berkas = sorted(x.name for x in d.glob("*.png")) + sorted(x.name for x in d.glob("*.ppm"))
    return {"exit": rc, "berkas": berkas, "rencana": [r[:4] for r in rencana]}


# ------------------------------------------------------------------------------------------------ overlap
def periksa_overlap(src, out, a):
    d = siapkan(src, out / "overlap")
    s = ET.parse(d / "settings.xml")
    akar = s.getroot()
    for tag, nilai in (("particles", str(a.partikel_overlap)), ("batches", "4"), ("inactive", "2")):
        el = akar.find(tag)
        el.text = nilai
    gpb = akar.find("generations_per_batch")
    if gpb is not None:
        gpb.text = "1"
    s.write(d / "settings.xml", encoding="utf-8", xml_declaration=True)
    cmd = [a.openmc_exec, "--geometry-debug"] + (["-s", str(a.threads)] if a.threads else [])
    rc = jalankan(cmd, d, d / "openmc_overlap.log")
    teks = (d / "openmc_overlap.log").read_text(errors="replace")
    baris = [b for b in teks.splitlines() if "overlap" in b.lower()]
    for h5 in d.glob("*.h5"):
        h5.unlink()  # statepoint uji tidak diperlukan
    return {"exit": rc, "partikel_per_batch": a.partikel_overlap, "batch": 4, "histori_total": 4 * a.partikel_overlap,
            "baris_overlap": baris[:50], "jumlah_baris_overlap": len(baris)}


# ------------------------------------------------------------------------------------------------ volume
def periksa_volume(src, out, a):
    import openmc
    d = siapkan(src, out / "volume")
    geom_root = ET.parse(d / "geometry.xml").getroot()
    r_batas = None
    z_batas = []
    for srf in geom_root.findall("surface"):
        if srf.get("boundary") == "vacuum":
            c = [float(x) for x in srf.get("coeffs").split()]
            if srf.get("type") == "z-cylinder":
                r_batas = c[-1]
            elif srf.get("type") == "z-plane":
                z_batas.append(c[0])
    mats = openmc.Materials.from_xml(str(d / "materials.xml"))
    vc = openmc.VolumeCalculation(list(mats), int(a.sampel),
                                  lower_left=(-r_batas, -r_batas, min(z_batas)),
                                  upper_right=(r_batas, r_batas, max(z_batas)))
    st = openmc.Settings.from_xml(str(d / "settings.xml"))
    st.volume_calculations = [vc]
    st.run_mode = "volume"
    st.export_to_xml(str(d / "settings.xml"))
    cmd = [a.openmc_exec, "--volume"] + (["-s", str(a.threads)] if a.threads else [])
    rc = jalankan(cmd, d, d / "openmc_volume.log")
    hasil = {"exit": rc, "sampel": int(a.sampel), "kotak": {"r": r_batas, "z": [min(z_batas), max(z_batas)]}, "material": []}
    vh = sorted(d.glob("volume_*.h5"))
    if rc == 0 and vh:
        v = openmc.VolumeCalculation.from_hdf5(str(vh[0]))
        nama = {m.id: m.name for m in mats}
        for mid, vol in sorted(v.volumes.items()):
            hasil["material"].append({"id": mid, "nama": nama.get(mid), "volume_cm3": vol.nominal_value,
                                      "std_cm3": vol.std_dev})
    return hasil


# ------------------------------------------------------------------------------------------------ suhu
def periksa_suhu(src, out, a, cache):
    import h5py
    mroot = ET.parse(src / "materials.xml").getroot()
    xs = Path(mroot.findtext("cross_sections") or os.environ.get("OPENMC_CROSS_SECTIONS", ""))
    lib = {}
    for el in ET.parse(xs).getroot().findall("library"):
        for mat in el.get("materials").split():
            lib[(el.get("type"), mat)] = xs.parent / el.get("path")

    def suhu_di(path, nama):
        if (path, nama) in cache:
            return cache[(path, nama)]
        with h5py.File(path, "r") as f:
            g = f[nama]["kTs"] if nama in f and "kTs" in f[nama] else None
            ts = sorted(int(k.rstrip("K")) for k in g.keys()) if g is not None else []
        cache[(path, nama)] = ts
        return ts

    def apit(ts, t):
        bawah = [x for x in ts if x <= t]
        atas = [x for x in ts if x >= t]
        return (max(bawah) if bawah else None), (min(atas) if atas else None)

    baris = []
    for m in mroot.findall("material"):
        t = float(m.get("temperature"))
        entri = [("neutron", n.get("name")) for n in m.findall("nuclide")]
        entri += [("thermal", s.get("name")) for s in m.findall("sab")]
        for jenis, nama in entri:
            path = lib.get((jenis, nama))
            ts = suhu_di(path, nama) if path else []
            lo, hi = apit(ts, t)
            baris.append({"material": m.get("name"), "suhu_material_K": t, "jenis": jenis, "nama": nama,
                          "berkas": path.name if path else None, "titik_suhu_K": ts, "apit_bawah_K": lo,
                          "apit_atas_K": hi, "tepat": t in ts, "dalam_rentang": lo is not None and hi is not None})
    import csv
    with open(out / "suhu_pustaka.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(baris[0]))
        w.writeheader()
        for b in baris:
            w.writerow({**b, "titik_suhu_K": ";".join(map(str, b["titik_suhu_K"]))})
    return {"cross_sections": str(xs), "entri": len(baris),
            "di_luar_rentang": [b for b in baris if not b["dalam_rentang"]][:20]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", required=True)
    ap.add_argument("--runs", default=str(ROOT / "experiments/nominal_reference/runs/nominal_acuan_v1"))
    ap.add_argument("--kasus", nargs="+", choices=KASUS, default=list(KASUS))
    ap.add_argument("--sampel", type=float, default=1e7, help="titik volume stokastik per kasus (bawaan 1e7)")
    ap.add_argument("--partikel-overlap", type=int, default=20000, help="partikel per batch run geometry-debug")
    ap.add_argument("--threads", type=int, default=None)
    ap.add_argument("--openmc-exec", default="openmc")
    ap.add_argument("--lewati", nargs="*", default=[], choices=("plot", "overlap", "volume", "suhu"))
    a = ap.parse_args()

    out = Path(a.output).expanduser().resolve()
    if out.exists():
        sys.exit(f"{out} sudah ada; pakai folder baru.")
    runs = Path(a.runs).expanduser().resolve()
    import openmc
    out.mkdir(parents=True)
    ringkas = {"dibuat": waktu(), "host": socket.gethostname(), "openmc": openmc.__version__, "runs": str(runs),
               "argumen": vars(a), "kasus": {}}
    cache = {}
    for k in a.kasus:
        src = runs / k / "sample_0001_seed1"
        if not all((src / x).is_file() for x in XML):
            sys.exit(f"XML run acuan tidak lengkap: {src}")
        ko = out / k
        ko.mkdir()
        r = {"sumber": str(src)}
        for nama, fn in (("plot", periksa_plot), ("overlap", periksa_overlap), ("volume", periksa_volume)):
            if nama in a.lewati:
                continue
            print(f"[{waktu()}] {k}: {nama} ...", flush=True)
            try:
                r[nama] = fn(src, ko, a)
            except Exception as e:  # noqa: BLE001
                r[nama] = {"galat": f"{type(e).__name__}: {e}"}
            print(f"    -> {json.dumps(r[nama], default=str)[:300]}", flush=True)
        if "suhu" not in a.lewati:
            print(f"[{waktu()}] {k}: suhu ...", flush=True)
            try:
                r["suhu"] = periksa_suhu(src, ko, a, cache)
            except Exception as e:  # noqa: BLE001
                r["suhu"] = {"galat": f"{type(e).__name__}: {e}"}
        ringkas["kasus"][k] = r
        tulis_json(out / "ringkasan.json", ringkas)
    ringkas["selesai"] = waktu()
    tulis_json(out / "ringkasan.json", ringkas)
    print(f"Selesai: {out / 'ringkasan.json'}")


if __name__ == "__main__":
    main()
