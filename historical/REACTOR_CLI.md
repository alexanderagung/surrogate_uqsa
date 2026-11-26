<!-- Last updated: 2026-07-26 18:20:45 WIB -->

# Pemilihan konfigurasi reaktor

Model terpadu menerima tiga nilai `--poison-type`:

- `none`: seluruh lokasi `B` pada `ASSEMBLY_PIN_MAP` memakai U3Si2 biasa.
- `gadolinia`: lokasi `B` memakai campuran U3Si2 + Gd2O3 natural.
- `erbia`: lokasi `B` memakai campuran U3Si2 + Er2O3 natural.

Guide thimble (`W`), pitch, dimensi teras, dan pembagian enrichment A/B/C
tetap sama untuk ketiga pilihan. Kadar poison dinyatakan sebagai fraksi berat
oksida dalam pelet campuran. Nilai default model adalah 10 wt% untuk Gd2O3
dan Er2O3; keduanya dapat diubah dan harus disesuaikan dengan design basis.

## Hanya membuat XML OpenMC

```bash
python base_model.py --poison-type none --output-dir xml_none
python base_model.py --poison-type gadolinia --poison-concentration 10 --output-dir xml_gd
python base_model.py --poison-type erbia --poison-concentration 10 --output-dir xml_er
```

Parameter geometri dan komposisi utama juga tersedia dari command line,
misalnya:

```bash
python base_model.py \
  --poison-type erbia \
  --poison-concentration 8.0 \
  --fuel-radius 0.3101 \
  --pin-pitch 1.23225404 \
  --enrichment-a 6.80 \
  --enrichment-b 6.65 \
  --enrichment-c 6.50 \
  --output-dir xml_er_8p0
```

Gunakan `python base_model.py --help` untuk daftar lengkap, termasuk densitas,
ketebalan gap/cladding, temperatur, tekanan, mesh, dan path cross section.

## Menjalankan LHS

Pada versi hybrid, `run_lhs.py` wajib membaca design tervalidasi. Pembuatan
design dan eksekusi OpenMC adalah dua tahap terpisah. Contoh direct-sliced
1.000 titik per slice untuk erbia:

```bash
python -m lhs_campaign_tools.prepare_design \
  --mode direct-sliced --config lhs_campaign_config.py \
  --poison-type erbia --poison-concentration 10 \
  --total-samples 2000 --slices 2 --seed 20260714 \
  --output lhs_designs/erbia_direct_sliced_n2000.csv

python run_lhs.py --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --slice slice_1 --runs-dir lhs_runs_erbia --resume --dry-run
python run_lhs.py --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --slice slice_1 --runs-dir lhs_runs_erbia --resume
```

`--poison-type` pada runner hanya assertion opsional. Jenis poison, urutan
parameter, nominal, batas, dan seed yang authoritative berasal dari manifest
design. Secara default runner memilih `lhs_runs_<poison-type>`; `--runs-dir`
dapat dipakai untuk lokasi eksplisit. Model `none` memiliki sembilan dimensi;
gadolinia/erbia memiliki sepuluh dimensi termasuk `poison_concentration`.

CSV hasil hanya menyimpan dua metadata burnable-poison:
`poison_type` dan `poison_concentration`. Jenis oksida menentukan arti
konsentrasi tersebut: Gd2O3 untuk `gadolinia`, Er2O3 untuk `erbia`, dan
0 untuk `none`.

Setiap folder run juga memiliki `sampling_config.json` yang ditulis dari
manifest. Pipeline surrogate membacanya otomatis; jangan memindahkan CSV tanpa
file konfigurasi ini. Panduan augment 1.000+1.000, direct-sliced, resume,
post-processing, dan audit statistik lengkap tersedia di `HYBRID_LHS.md`.

## Post-processing dan analisis LHS

Gunakan folder hasil secara eksplisit supaya kampanye tidak tertukar:

```bash
python postprocess_statepoints.py --poison-type erbia --runs-dir lhs_runs_erbia
python analyze_lhs_uq_results.py \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results_postprocessed.csv
```

Parameter analisis diambil dari `sampling_config.json`, bukan seluruh kolom
numerik CSV. Settings OpenMC, kondisi operasi tetap, QoI tambahan, serta
`sampling_batch`, `design_id`, `design_mode`, dan `design_seed` tidak dianggap
input sensitivitas. Analisis juga menulis ringkasan UQ/Spearman per batch dan
boxplot distribusi antar-slice.

## Pipeline surrogate per kasus

Contoh lengkap untuk erbia:

```bash
python -m surrogate.train_surrogates --poison-type erbia
python -m surrogate.validate_augmentation \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results_postprocessed.csv \
  --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --output-dir augmentation_validation_erbia --models gp pce
python -m surrogate.run_uq_propagation --poison-type erbia \
  --output-dir uq_results_erbia_mean_only
python -m surrogate.run_uq_propagation --poison-type erbia \
  --output-dir uq_results_erbia_with_gp_uncertainty \
  --include-surrogate-uncertainty
python -m surrogate.run_morris --poison-type erbia
python -m surrogate.run_sobol --poison-type erbia
python -m surrogate.run_extra_sa --poison-type erbia --source surrogate
python -m surrogate.run_extra_sa --poison-type erbia --source raw
python -m surrogate.run_hsic --poison-type erbia --source surrogate
python -m surrogate.visualize_results --poison-type erbia
```

Tambahkan `--with-pce` saat training jika PCE juga diperlukan, lalu jalankan:

```bash
python -m surrogate.run_sobol_pce --poison-type erbia
```

Default artefak dipisahkan otomatis:

```text
lhs_runs_erbia/
surrogate_models_erbia/
uq_results_erbia_mean_only/
uq_results_erbia_with_gp_uncertainty/
sa_results_erbia/
reliability_results_erbia/
report_erbia/
```

Gunakan folder `mean_only` untuk SA/HSIC. Mode
`with_gp_uncertainty` adalah analisis emulator uncertainty terpisah dan tidak
boleh menimpa hasil mean-only.

Ganti `erbia` dengan `none` atau `gadolinia` untuk kasus lain. Jangan melatih
satu surrogate dari gabungan ketiga tipe poison; masing-masing tipe memiliki
model dan distribusi input tersendiri. Model GP/PCE menyimpan salinan
konfigurasi inputnya sehingga propagasi UQ, Morris, Sobol, PCE, dan reliability
selalu memakai batas yang sama dengan LHS asalnya.
