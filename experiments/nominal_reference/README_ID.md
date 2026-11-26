<!-- Last updated: 2026-11-22 WIB -->
# Run acuan nominal dan kinetika poison

Workspace nonproduksi untuk laporan DTNTF-LT-2026-004 (model standar). Folder kampanye, model, dan hasil
produksi tidak disentuh.

## Isi

| Berkas | Fungsi |
|---|---|
| `run_nominal_acuan.py` | `prepare` / `run` / `post` untuk run nominal persis |
| `jalankan_nominal_dan_kinetika.sh` | menjalankan ketiga langkah, lalu kinetika gadolinia dan erbia |

## Desain run

- **Titik:** nilai nominal persis dari `reactor/run_lhs.py`. Saat `prepare`, nilai ini dicocokkan dengan
  `sampling_config.json` ketiga kampanye: pitch 1,23225404 cm, jari-jari 0,3101 cm, pengayaan
  6,80/6,65/6,50 %, densitas bahan bakar 11,468 g/cm³, densitas kelongsong 2,58 g/cm³, tebal kelongsong
  0,057 cm, celah 0,009 cm, racun 10 %berat (gadolinia/erbia), dan kondisi tetap 571 K / 900 K / 15 MPa.
- **Model:** `generate_core_xmls` dengan argumen yang sama dengan kampanye (`axial_mesh_bins=41`,
  `hot_channel_axial_bins=11`) dan ENDF/B-VIII.1.
- **Statistik:** setelan produksi kampanye: 30.000 × 160 batch (40 inactive) × 5 generasi, semua thread.
- **Seed:** 1, 2, 3 per kasus (9 run). Seed 1 tidak menulis `<seed>`, sehingga identik dengan cara kampanye
  dijalankan. Seed 2 dan 3 mengukur sebaran Monte Carlo pada titik nominal, terutama untuk faktor puncak.
- **Pascaproses:** `reactor/postprocess_statepoints.py` (QoI yang sama dengan kampanye) dan
  `reactor/extract_publication.py` (spektrum, konvergensi, data pin, kanal panas). Ringkasan rerata,
  simpangan antar-seed, dan nilai seed 1 per QoI ditulis ke `ringkasan_nominal.csv`.
- **Kinetika:** `kinetics_parameters/` profil `standard` untuk `--reactor-type gadolinia` dan `erbia`,
  setara dengan `runs/none_standard` yang sudah ada (FTC, MTC, void, β_eff, Λ).

## Menjalankan (server, root proyek 20260911)

```bash
conda activate openmc-env
# 1. siapkan XML dan rencana tanpa transport; periksa rencana.json (verifikasi_nominal harus COCOK)
python3 experiments/nominal_reference/run_nominal_acuan.py prepare \
    --output experiments/nominal_reference/runs/nominal_acuan_v1
# 2. jalankan semuanya (prepare dilewati karena rencana.json sudah ada)
mkdir -p experiments/nominal_reference/logs
nohup bash experiments/nominal_reference/jalankan_nominal_dan_kinetika.sh \
    > experiments/nominal_reference/logs/jalan_v1.log 2>&1 < /dev/null &
tail -f experiments/nominal_reference/logs/jalan_v1.log
```

Perkiraan waktu di server tanpa beban lain: 9 run × sekitar 4 menit, ditambah kinetika 2 × sekitar 5 menit;
total kurang dari satu jam.

Kalau terputus, jalankan ulang skrip pembungkus. Run yang sudah punya `completed.json` yang cocok akan
dilewati. Run dengan statepoint tanpa marker menghentikan skrip untuk ditinjau. XML yang berubah sesudah
`prepare` juga menghentikan skrip.

## Keluaran

```
runs/nominal_acuan_v1/
  rencana.json, status.json, ringkasan_nominal.csv
  <kasus>/sample_000N_seedN/   XML, openmc.log, statepoint, completed.json, input_nominal.json
  <kasus>/lhs_sensitivity_results_postprocessed.csv, axial_power_shapes_postprocessed.csv, plots/
  <kasus>/publication/<run>/   convergence, spectrum, pin, hot channel, leakage, neutron balance
kinetics_parameters/runs/{gadolinia,erbia}_standard/results/
```

Untuk dibawa ke Mac: `runs/nominal_acuan_v1/` tanpa `*.h5` dan `tallies.out` (cukup sha256 di
`completed.json`), ditambah `kinetics_parameters/runs/{gadolinia,erbia}_standard/` tanpa `*.h5`.

## Pemeriksaan geometri dan titik suhu pustaka (LT-2026-004 subbab 5.6 dan 6.5)

`periksa_geometri_suhu.py` memakai XML `runs/nominal_acuan_v1/<kasus>/sample_0001_seed1` tanpa mengubahnya
(XML disalin ke folder keluaran baru). Per kasus:

| Pemeriksaan | Isi | Waktu kira-kira (32 thread) |
|---|---|---|
| `plot` | 7 plot penampang warna per material: radial z = 25 cm dan z = 0 (spacer tengah), aksial y = 0, perangkat pusat (2 elevasi), sel batang (2 elevasi) | < 1 menit |
| `overlap` | run eigenvalue 4 batch × 20.000 partikel dengan `--geometry-debug`, tanpa tally | sekitar 1 menit |
| `volume` | volume stokastik setiap material, 10⁷ titik di kotak yang melingkupi silinder batas | beberapa menit |
| `suhu` | titik suhu HDF5 setiap nuklida dan data S(α,β) di `materials.xml`, beserta titik pengapit suhu material | detik |

```bash
cd ~/pnbp/20260911-surrogate_flexBP_reliability_pub
conda activate openmc-env
nohup python3 experiments/nominal_reference/periksa_geometri_suhu.py \
    --output experiments/nominal_reference/runs/pemeriksaan_geometri_suhu_v1 --threads 32 \
    > experiments/nominal_reference/logs/periksa_geometri_suhu_v1.log 2>&1 < /dev/null &
tail -f experiments/nominal_reference/logs/periksa_geometri_suhu_v1.log
```

Keluaran: `ringkasan.json` (status setiap pemeriksaan), `<kasus>/plot/*.png`, `<kasus>/overlap/openmc_overlap.log`,
`<kasus>/volume/volume_1.h5`, `<kasus>/suhu_pustaka.csv`. Statepoint run overlap dihapus otomatis (tidak diperlukan).
Untuk dibawa ke Mac cukup seluruh folder keluaran tanpa `*.h5` statepoint (berkas `volume_1.h5` ikut, ukurannya kecil).
