<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Model reaktor non-CR

Source: reactor/base_model.py. Ini model BOL soluble-boron-free tanpa
control rod, bukan fork CR. Pemilihan poison tidak mengubah posisi control rod.

- none: lokasi BP memakai fuel tanpa poison.
- gadolinia: campuran fuel dan Gd2O3 natural.
- erbia: campuran fuel dan Er2O3 natural.

Kadar poison adalah wt% oksida pada pelet campuran. Nominal default Gd2O3
dan Er2O3 10 wt%; distribusi campaign berasal dari bundle desain.
Pitch, water/guide-pin positions, serta pembagian enrichment A/B/C tetap
sesuai model existing. Refactor struktur tidak mengubah material/geometri.

## Engineering XML (bukan workflow campaign)

Dari root project:

```bash
python3 -m reactor.base_model --poison-type none --output-dir xml_none
python3 -m reactor.base_model --poison-type gadolinia --poison-concentration 10 --output-dir xml_gd
python3 -m reactor.base_model --poison-type erbia --poison-concentration 10 --output-dir xml_er
python3 -m reactor.base_model --help
```

Opsi mencakup geometri, enrichment, densitas, temperatur, tekanan dan path
cross sections. Pemilihan model manual bukan bukti model campaign telah
diperiksa; cocokkan XML aktual dengan bundle sebelum interpretasi.

## Produksi dan postprocess

Jalankan workflow design, run-openmc, check-openmc dan postprocess menurut
[NEW_CAMPAIGN.md](NEW_CAMPAIGN.md). Jangan mengeksekusi file Python dari dalam
folder reactor; gunakan bentuk modul agar import package konsisten.

Nilai produksi terpusat di reactor/simulation_config.py:
particles=30000, batches=160, inactive=40, generations_per_batch=5.
Total active histories nominal 18.000.000; kecukupan konvergensi tetap
harus ditinjau pada entropy/k_generation dan ketidakpastian tally.

Power distribution, spectrum, reactor physics dan convergence adalah modul
postprocess statepoint, bukan pemilihan ulang poison. Metadata statepoint,
materials.xml dan sampling_config adalah bukti konfigurasi yang dieksekusi.
Plot publikasi dibuat dengan workflow physics tanpa menjalankan OpenMC lagi.

Notebook di notebooks/ adalah engineering smoke test untuk pemeriksaan
manual. Notebook tidak membaca status pipeline dan tidak boleh menjalankan
output ke folder campaign yang di-reuse sebagai symlink.
