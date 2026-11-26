<!-- Last updated: 2026-09-11 17:48:00 WIB -->

# Panduan Praktis Hybrid LHS OpenMC–Surrogate

> **Snapshot aktif 20260831.** Folder ini ditujukan untuk memusatkan seluruh
> statepoint produksi `none`, gadolinia, dan erbia dari tiga server, kemudian
> mengulang analisis dengan diagnostik kalibrasi terbaru. Mulai migrasi dari
> `CENTRALIZED_OPENMC_WORKFLOW.md`; jangan mencampur model/CV/UQ lama dengan
> hasil aktif snapshot ini.

README ini adalah pintu masuk utama untuk menjalankan kampanye baru maupun
melanjutkan dataset lama. Implementasi di folder ini mendukung tiga kasus:

Riwayat perubahan yang tercatat di repository tersedia di `CHANGELOG.md`.

| Nilai CLI | Material lokasi burnable poison | Input acak | Default poison |
|---|---|---:|---:|
| `none` | U3Si2 tanpa burnable poison | 9 parameter | 0 wt% |
| `gadolinia` | U3Si2 + Gd2O3 natural | 10 parameter | 10 wt% |
| `erbia` | U3Si2 + Er2O3 natural | 10 parameter | 10 wt% |

Nama CLI yang benar adalah `gadolinia`, bukan `gadolinium`. Untuk gadolinia
dan erbia, konsentrasi adalah fraksi berat oksida di pelet campuran. Default
rentangnya adalah ±5% relatif terhadap nominal; untuk nominal 10 wt% berarti
9,5–10,5 wt%.

Jangan menggabungkan kasus `none`, `gadolinia`, dan `erbia` dalam satu CSV atau
satu surrogate. Setiap kasus harus mempunyai design, run directory, model, dan
hasil analisis sendiri.

## 1. Memilih mode kampanye

Gunakan salah satu mode berikut:

- **Direct-sliced**: untuk kampanye baru yang belum pernah dijalankan. Seluruh
  N titik, misalnya 2.000, disusun sejak awal lalu dijalankan per slice. Ini
  adalah pilihan utama untuk dataset baru.
- **Augmented**: untuk menambah dataset lama tanpa mengulang OpenMC. Misalnya
  1.000 titik lama dipertahankan dan ditambah 1.000 titik komplemen. Mode ini
  memerlukan CSV hasil lama dan seed LHS yang benar.

Kedua mode menghasilkan satu design gabungan tervalidasi. Menjalankan per
slice hanya membagi beban komputasi; tidak mengubah design statistiknya.

## 2. Persiapan environment

Masuk ke folder ini sebelum menjalankan perintah:

```bash
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
```

Pastikan Python, OpenMC, data cross section, dan variabel lingkungan OpenMC
sudah tersedia di server. Periksa instalasi:

```bash
python3 -c "import openmc; print(openmc.__version__)"
python3 -m pip install -r surrogate/requirements.txt
python3 -m unittest discover -s tests -v
```

Setting produksi OpenMC bersumber dari satu file,
`simulation_config.py`: 30.000 particles, 160 batches, 40 inactive batches,
dan 5 generations per batch. Total exposure aktif adalah 18.000.000 histories
per sampel. Jangan mengubah angka hanya di README atau di XML hasil run.

### 2.1 Centralization tiga campaign yang sudah selesai

Untuk hasil OpenMC yang sudah selesai di tiga server, jangan membuat ulang
design atau menjalankan `run_lhs.py`. Buat tiga tree ingest dengan:

```bash
python3 initialize_centralized_campaigns.py
```

Bangun manifest SHA-256 pada setiap server sumber, transfer seluruh folder
`sample_*` dengan `rsync --partial --append-verify`, lalu jalankan audit basic
dan deep. Perintah lengkap, daftar file, provenance, dan kriteria PASS ada di
`CENTRALIZED_OPENMC_WORKFLOW.md`.

Untuk menghindari penggantian command tiga kali, gunakan
`centralize_three_campaigns.py` dengan satu `centralization_sources.json`.
Mode `metadata` memindahkan design bundle dan log ketiga campaign; mode `all`
juga memindahkan serta memverifikasi seluruh results/statepoint.

Autentikasi default menggunakan SSH key. Bila key belum tersedia dan transfer
dijalankan langsung di terminal (bukan `nohup`), password dapat dimasukkan
manual tanpa disimpan:

```bash
python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component all \
  --interactive-password
```

Jangan memasukkan password ke JSON atau command line. Detail kedua mode,
termasuk dry-run, terdapat di `CENTRALIZED_OPENMC_WORKFLOW.md` Bagian 4.1.

Setelah ketiga transfer selesai, Langkah 6–8 centralization juga tidak perlu
diulang per case. Jalankan satu pipeline ber-resume melalui `nohup`:

```bash
mkdir -p centralization_runs
nohup python3 -u process_centralized_campaigns.py --resume \
  > centralization_runs/steps_6_8.log 2>&1 < /dev/null &
echo $! > centralization_runs/steps_6_8.pid
```

Pipeline menjalankan checksum, basic audit, deep audit, dan post-processing
untuk `none`, gadolinia, lalu erbia. Command monitoring dan log per stage ada
di `CENTRALIZED_OPENMC_WORKFLOW.md` Bagian 6.1.

### 2.2 Struktur hasil yang direkomendasikan

Bagian ini hanya memperkenalkan struktur hasil; **jangan menjalankan
`init_campaign.py` sebelum design bundle dibuat dan divalidasi pada Bagian
3.1**. Setelah itu, Bagian 3.2 memberikan perintah inisialisasi lengkap.
Hasil kampanye akan berada di `campaign_results/<TAG>/` dengan tahap bernomor:

```text
00_design/       design dan manifest
01_openmc/       CSV, statepoint terpilih, dan plot OpenMC
02_lhs_analysis/ statistik LHS mentah, tabel, dan plot
03_surrogate/    model, CV, dan diagnostik
04_validation/   holdout, repeated CV, learning curve, robustness
05_uq/           mean_only dan with_gp_uncertainty (terpisah)
06_sa/           Morris, Sobol, metode tambahan, dan cross-check
07_reliability/  hasil limit-state/reliability
08_report/       visualisasi terpadu
09_logs/         log eksekusi
```

CLI tetap menerima path folder gaya lama. Struktur baru dianjurkan karena
`init_campaign.py` menyalin design CSV beserta kedua sidecar JSON ke
`00_design/` dan menolak penggantian jika isinya berbeda. Setelah kampanye
diinisialisasi dan dijalankan, setiap artifact dapat ditemukan lewat:

```bash
python3 build_results_index.py \
  --campaign-root "campaign_results/<TAG>"
```

Jika path `cross_sections.xml` berbeda dari konfigurasi model, tambahkan
`--cross-sections /path/ke/cross_sections.xml` pada perintah `run_lhs.py`.

Opsional, uji dahulu pembuatan geometri/material tanpa menjalankan LHS:

```bash
python3 base_model.py --poison-type none --output-dir xml_none
python3 base_model.py --poison-type gadolinia --poison-concentration 10 --output-dir xml_gd
python3 base_model.py --poison-type erbia --poison-concentration 10 --output-dir xml_er
```

### 2.3 Notebook validasi manual OpenMC

Gunakan notebook berikut untuk memeriksa material, peta FA 15×15, peta core
9×9, potongan geometri XY/XZ, settings, tally, source convergence, dan QoI dari
satu kasus nominal:

```bash
conda activate openmc-env
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
jupyter lab notebooks/manual_openmc_model_validation.ipynb
```

Pilih kernel `Python (openmc-env)`. Notebook memakai
`base_model.generate_core_xmls()` dan fungsi post-processing campaign sehingga
tidak mempunyai salinan model fisika yang terpisah. Semua input, statepoint,
dan plot notebook ditulis ke `notebook_runs/<design_id>/`; folder tersebut
diabaikan Git.

Mode default adalah `geometry_only` dan `RUN_OPENMC=False`, sehingga **Run All
tidak menjalankan transport neutron**. Untuk smoke test pilih `quick_check`;
hasilnya hanya diagnostik. Untuk hasil yang dapat dianalisis pilih `production`
dan aktifkan `RUN_OPENMC=True`. Panduan cell dan checklist lengkap tersedia di
`notebooks/README.md`.

Full-core statepoint menghasilkan `k_eff`, bukan `k_inf`. Perhitungan `k_inf`
memerlukan model infinite-FA dengan boundary reflective/periodic yang terpisah.

### 2.4 Notebook standalone engineering smoke test

Untuk audit yang sengaja dipisahkan dari model/campaign authoritative, gunakan:

```bash
conda activate openmc-env
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
jupyter lab notebooks/standalone_openmc_audit/manual_openmc_noncr_engineering_smoke_test.ipynb
```

Notebook standalone mendefinisikan material, geometri, settings, tally, dan
post-processing minimum secara inline. Ia tidak mengimpor `base_model.py`,
`run_lhs.py`, atau modul surrogate/UQ. Pilihan `none`, `gadolinia`, dan `erbia`
tersedia, tetapi semua hasil berstatus `AUDIT_ONLY`.

Ketiga guard `RUN_OPENMC_PLOTS`, `RUN_GEOMETRY_DEBUG`, dan `RUN_OPENMC`
bernilai `False` secara default. Artefak diisolasi berdasarkan fingerprint di
`notebooks/standalone_openmc_audit/artifacts/`. Petunjuk dan batas penggunaan
terdapat di `notebooks/standalone_openmc_audit/README.md`.

## 3. Mode direct-sliced: kampanye baru N=2.000

### 3.1 Membuat design

Pilih tepat satu perintah sesuai kasus.

Tanpa poison:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode direct-sliced \
  --config lhs_campaign_config.py \
  --poison-type none \
  --total-samples 2000 --slices 2 \
  --seed 20260714 --candidates 32 \
  --output lhs_designs/none_direct_sliced_n2000.csv
```

Gadolinia 10 wt%:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode direct-sliced \
  --config lhs_campaign_config.py \
  --poison-type gadolinia \
  --poison-concentration 10 --poison-relative-range 0.05 \
  --total-samples 2000 --slices 2 \
  --seed 20260714 --candidates 32 \
  --output lhs_designs/gadolinia_10wt_direct_sliced_n2000.csv
```

Erbia 10 wt%:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode direct-sliced \
  --config lhs_campaign_config.py \
  --poison-type erbia \
  --poison-concentration 10 --poison-relative-range 0.05 \
  --total-samples 2000 --slices 2 \
  --seed 20260714 --candidates 32 \
  --output lhs_designs/erbia_10wt_direct_sliced_n2000.csv
```

Setiap perintah membuat tiga file yang harus selalu diperlakukan sebagai satu
bundle:

```text
<nama>.csv
<nama>.manifest.json
<nama>.validation.json
```

Pastikan `validated` bernilai `true`:

```bash
python3 -c "import json; print(json.load(open('lhs_designs/erbia_10wt_direct_sliced_n2000.validation.json'))['validated'])"
```

Ganti nama file pada perintah pemeriksaan itu untuk kasus `none` atau
`gadolinia`. Jangan mengedit design CSV atau kedua JSON secara manual.

### 3.2 Menentukan nama kasus

Contoh berikut memakai Erbia dan struktur kampanye baru:

```bash
POISON=erbia
TAG=erbia_10wt_direct_n2000
DESIGN=lhs_designs/erbia_10wt_direct_sliced_n2000.csv
CAMPAIGN="campaign_results/$TAG"
RUNS="$CAMPAIGN/01_openmc/results"
LOGS="$CAMPAIGN/09_logs"

python3 init_campaign.py \
  --tag "$TAG" --poison-type "$POISON" --design-file "$DESIGN"
```

Pilihan lainnya:

| Kasus | `POISON` | `DESIGN` | `TAG` |
|---|---|---|---|
| Tanpa poison | `none` | `lhs_designs/none_direct_sliced_n2000.csv` | `none_direct_n2000` |
| Gadolinia | `gadolinia` | `lhs_designs/gadolinia_10wt_direct_sliced_n2000.csv` | `gadolinia_10wt_direct_n2000` |
| Erbia | `erbia` | `lhs_designs/erbia_10wt_direct_sliced_n2000.csv` | `erbia_10wt_direct_n2000` |

Setelah mengubah `POISON`, `DESIGN`, dan `TAG`, tetapkan kembali `CAMPAIGN`,
`RUNS`, dan `LOGS`, lalu jalankan `init_campaign.py`.

### 3.3 Dry-run dan eksekusi per slice

Lakukan dry-run kedua slice sebelum OpenMC:

```bash
python3 run_lhs.py --design-file "$DESIGN" --poison-type "$POISON" \
  --slice slice_1 --runs-dir "$RUNS" --resume --dry-run

python3 run_lhs.py --design-file "$DESIGN" --poison-type "$POISON" \
  --slice slice_2 --runs-dir "$RUNS" --resume --dry-run
```

Jalankan slice secara berurutan. `set -o pipefail` cukup diberikan sekali pada
shell yang sama, sebelum pipeline `tee` pertama:

```bash
set -o pipefail

python3 run_lhs.py --design-file "$DESIGN" --poison-type "$POISON" \
  --slice slice_1 --runs-dir "$RUNS" --resume \
  2>&1 | tee "$LOGS/openmc_slice1.log"

python3 run_lhs.py --design-file "$DESIGN" --poison-type "$POISON" \
  --slice slice_2 --runs-dir "$RUNS" --resume \
  2>&1 | tee "$LOGS/openmc_slice2.log"
```

Tanpa `--slice`, runner memilih seluruh 2.000 titik. Untuk kampanye besar,
eksekusi per slice lebih mudah dipantau dan dilanjutkan.

## 4. Mode augmented: menambah dataset lama

### 4.1 Syarat sebelum membuat design

Pastikan hal berikut diketahui dan tersedia:

- CSV mentah lama berisi iteration unik dan nilai input asli;
- `sampling_config.json` lama tersedia di folder yang sama;
- `--base-seed` sama dengan seed yang benar-benar dipakai untuk dataset lama;
- `--total-samples` adalah jumlah akhir, bukan jumlah tambahan;
- poison type, konsentrasi nominal, rentang, dan seluruh batas input sama
  dengan kampanye lama.

Untuk 1.000 titik lama + 1.000 titik baru, gunakan `--total-samples 2000`.

Tanpa poison:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode augment --config lhs_campaign_config.py \
  --poison-type none \
  --total-samples 2000 \
  --base-results lhs_runs_none/lhs_sensitivity_results.csv \
  --base-seed 54321 --augmentation-seed 98765 \
  --candidates 32 \
  --output lhs_designs/none_augmented_n2000.csv
```

Gadolinia 10 wt%:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode augment --config lhs_campaign_config.py \
  --poison-type gadolinia \
  --poison-concentration 10 --poison-relative-range 0.05 \
  --total-samples 2000 \
  --base-results lhs_runs_gadolinia/lhs_sensitivity_results.csv \
  --base-seed 54321 --augmentation-seed 98765 \
  --candidates 32 \
  --output lhs_designs/gadolinia_10wt_augmented_n2000.csv
```

Erbia 10 wt%:

```bash
python3 -m lhs_campaign_tools.prepare_design \
  --mode augment --config lhs_campaign_config.py \
  --poison-type erbia \
  --poison-concentration 10 --poison-relative-range 0.05 \
  --total-samples 2000 \
  --base-results lhs_runs_erbia/lhs_sensitivity_results.csv \
  --base-seed 54321 --augmentation-seed 98765 \
  --candidates 32 \
  --output lhs_designs/erbia_10wt_augmented_n2000.csv
```

Preparation sengaja berhenti jika titik lama tidak dapat direkonstruksi,
terdapat duplikasi, nilai keluar batas, atau strata LHS tidak valid. Jangan
memaksa melanjutkan jika validation JSON tidak menyatakan `true`.

### 4.2 Bundle augmented yang sudah siap

Erbia 10 wt% di folder ini sudah mempunyai bundle produksi tervalidasi:

```text
lhs_designs/erbia_10wt_augmented_n2000.csv
design_id: 69fa269d9d86b57d
SHA-256 : 945df985a3759e1245685f0272589d1d66b43e54fa81263511f894084c690cc3
```

Snapshot 20260831 tidak menyertakan bundle/data augmented lama. Bagian ini
hanya dipertahankan sebagai panduan campaign augmented historis. Bundle dan
CSV/config harus diimpor secara eksplisit sebelum menjalankan batch tambahan:

```bash
POISON=erbia
TAG=erbia_10wt_augmented_n2000
DESIGN=lhs_designs/erbia_10wt_augmented_n2000.csv
CAMPAIGN="campaign_results/$TAG"
RUNS="$CAMPAIGN/01_openmc/results"
LOGS="$CAMPAIGN/09_logs"

python3 init_campaign.py \
  --tag "$TAG" --poison-type "$POISON" --design-file "$DESIGN"

cp /path/to/old/lhs_runs_erbia/lhs_sensitivity_results.csv "$RUNS/"
cp /path/to/old/lhs_runs_erbia/sampling_config.json "$RUNS/"
```

Ganti `/path/to/old` dengan lokasi dataset lama yang benar. Verifikasi CSV
tetap 1.000 baris sukses sebelum lanjut. Jangan membuat ulang atau menimpa
bundle design. Jalankan hanya batch tambahan:

```bash
set -o pipefail

python3 run_lhs.py \
  --design-file "$DESIGN" \
  --poison-type erbia \
  --slice batch_2_augmented --start 1001 --stop 2000 \
  --runs-dir "$RUNS" \
  --results-csv "$RUNS/lhs_sensitivity_results.csv" \
  --resume --dry-run

python3 run_lhs.py \
  --design-file "$DESIGN" \
  --poison-type erbia \
  --slice batch_2_augmented --start 1001 --stop 2000 \
  --runs-dir "$RUNS" \
  --results-csv "$RUNS/lhs_sensitivity_results.csv" \
  --resume 2>&1 | tee "$LOGS/openmc_augmented_batch2.log"
```

Dataset Gd 1.000 + 1.000 yang sudah disiapkan berada di folder sibling
`../20260714-surrogate_parallel_Gd_hybridLHS`, dengan design
`lhs_designs/gd_augmented_n2000.csv`. Jalankan kampanye itu dari folder Gd
tersebut agar CSV lama, design ID, dan run directory tidak tercampur.

### 4.3 Resume, failed run, dan pembagian rentang

- `--resume` melewati iteration yang sudah berstatus `success` dan juga tidak
  mengulang baris `failed`.
- Untuk mengulang hanya iteration yang gagal, gunakan `--retry-failed`.
- `--start` dan `--stop` bersifat inklusif dan memakai nomor iteration global.
- Gunakan nama log berbeda per slice/rentang, atau `tee -a` jika memang ingin
  menambahkan output ke log lama.
- Runner membangun ulang XML untuk iteration yang dipilih dan tidak membaca
  `settings.xml` lama sebelum regenerasi. File XML kosong/parsial akibat reboot
  karena itu tidak lagi menghentikan resume.
- Gunakan `python3 -u` agar progres segera masuk ke log ketika dipipe melalui
  `tee`. Runner juga mengaktifkan line buffering sebagai lapisan tambahan.

Jangan menjalankan dua proses yang menulis `lhs_sensitivity_results.csv` yang
sama secara paralel. Masing-masing proses membaca lalu menulis ulang tabel;
dua writer dapat saling menimpa. Jalankan slice/rentang secara berurutan.

Contoh melanjutkan rentang tertentu:

```bash
python3 -u run_lhs.py --design-file "$DESIGN" --poison-type "$POISON" \
  --start 1251 --stop 1500 --runs-dir "$RUNS" --resume \
  2>&1 | tee "${RUNS}_1251_1500.log"
```

## 5. Pemeriksaan setelah OpenMC selesai

Periksa bahwa 2.000 iteration unik tersedia, tidak ada duplikasi, dan seluruh
run sukses. Sesuaikan nilai `RUNS` bila membuka shell baru:

```bash
python3 - "$RUNS/lhs_sensitivity_results.csv" <<'PY'
import sys
import pandas as pd

path = sys.argv[1]
df = pd.read_csv(path)
print("file              :", path)
print("rows              :", len(df))
print("unique iterations :", df["iteration"].nunique())
print("duplicate rows    :", int(df["iteration"].duplicated().sum()))
print("status            :")
print(df["status"].astype(str).str.lower().value_counts(dropna=False))
if "sampling_batch" in df:
    print("sampling batches  :")
    print(df["sampling_batch"].value_counts(dropna=False))
PY
```

Jangan lanjut ke surrogate ilmiah jika masih ada run gagal, QoI non-finite,
ketidakpastian tally terlalu besar, atau jumlah active histories tidak memenuhi
quality gate.

## 6. Post-processing statepoint

Post-processing paling baik dijalankan di server sebelum statepoint besar
dihapus atau tidak disalin ke lokal.

Seluruh statepoint:

```bash
python3 postprocess_statepoints.py \
  --poison-type "$POISON" --runs-dir "$RUNS" \
  --plots-dir "$CAMPAIGN/01_openmc/plots" \
  --plots none --spectrum-plots none --physics-plots none
```

Opsi `none` direkomendasikan untuk post-processing massal agar ribuan plot
tidak memenuhi storage. Jika diperlukan, ulangi hanya rentang sampel terpilih
dengan `--plots axial` atau `all`, `--spectrum-plots first`, dan
`--physics-plots first`.

Hanya batch augmented 1001–2000, tanpa membuat plot massal:

```bash
python3 postprocess_statepoints.py \
  --poison-type erbia --runs-dir lhs_runs_erbia \
  --iteration-min 1001 --iteration-max 2000 \
  --plots none --spectrum-plots none --physics-plots none
```

Postprocessor menggabungkan hasil baru secara inkremental dengan CSV asli dan
membuat:

```text
<RUNS>/lhs_sensitivity_results_postprocessed.csv
<RUNS>/axial_power_shapes_postprocessed.csv
```

Untuk workflow minimal tanpa centralization, salin file berikut:

- design CSV, manifest JSON, dan validation JSON;
- `lhs_sensitivity_results.csv`;
- `lhs_sensitivity_results_postprocessed.csv`;
- `sampling_config.json`;
- `axial_power_shapes_postprocessed.csv` jika analisis aksial diperlukan;
- log eksekusi.

Statepoint tidak diperlukan untuk training/UQ berbasis CSV. Namun snapshot
20260831 secara sengaja memakai **full-statepoint centralization** agar seluruh
konvergensi, tally, spektrum, distribusi daya, dan fisika reaktor dapat diaudit
ulang. Ikuti `CENTRALIZED_OPENMC_WORKFLOW.md`; jangan memakai daftar minimal
ini untuk migrasi tiga campaign yang sedang dilakukan.

## 6A. Memilih mode analisis Langkah 7–12

Jika hasil `none`, `gadolinia`, dan `erbia` sudah dipusatkan dan seluruh
Langkah 6–8 pada `process_centralized_campaigns.py --status` menunjukkan
`PASS`, gunakan orchestrator tiga campaign:

```bash
cp analysis_pipeline_config.example.json analysis_pipeline_config.json

python3 process_three_campaign_analysis.py --status
python3 process_three_campaign_analysis.py --phase pretrain --resume --dry-run
```

Panduan produksi lengkap, termasuk command `nohup`, checkpoint per fase,
quality gate UQ Mode B, konfigurasi reliability, mekanisme resume, serta lokasi
log dan evidence tersedia di `CENTRALIZED_ANALYSIS_WORKFLOW.md`.

Bagian 7–12 di bawah tetap dipertahankan sebagai workflow
**standalone/manual**. Gunakan bagian tersebut bila hanya satu campaign yang
tersedia, ketika mendiagnosis satu stage, atau saat melakukan eksperimen yang
tidak dimaksudkan untuk pipeline produksi tiga campaign.

## 7. Analisis LHS mentah — standalone/manual

Contoh berikut memakai hasil direct-sliced Erbia dari Bagian 3. Tetapkan semua
lokasi sekali jika membuka shell baru. Untuk augmented, ganti `TAG`, `DESIGN`,
dan `RUNS` ke kampanye augmented yang telah diinisialisasi dengan pola sama:

```bash
POISON=erbia
TAG=erbia_10wt_direct_n2000
DESIGN=lhs_designs/erbia_10wt_direct_sliced_n2000.csv
CAMPAIGN="campaign_results/$TAG"
RUNS="$CAMPAIGN/01_openmc/results"
RESULTS="$RUNS/lhs_sensitivity_results_postprocessed.csv"
MODELS="$CAMPAIGN/03_surrogate/models"
CV="$CAMPAIGN/03_surrogate/cv"
AUDIT="$CAMPAIGN/04_validation"
UQ_MEAN="$CAMPAIGN/05_uq/mean_only"
UQ_EPI="$CAMPAIGN/05_uq/with_gp_uncertainty"
SA="$CAMPAIGN/06_sa/results"
REL="$CAMPAIGN/07_reliability"
REPORT="$CAMPAIGN/08_report"
```

Untuk `none` atau `gadolinia`, ubah `POISON`, `TAG`, `DESIGN`, dan `RUNS`
secara konsisten. Jalankan analisis deskriptif, UQ empiris, korelasi,
Spearman, SRC, PRCC, dan plot scatter:

```bash
python3 analyze_lhs_uq_results.py \
  --poison-type "$POISON" \
  --results-csv "$RESULTS" \
  --output-dir "$CAMPAIGN/02_lhs_analysis"
```

Parameter OpenMC seperti `batches`, `inactive`, `particles`,
`generations_per_batch`, dan `active_histories` otomatis dikeluarkan dari
Spearman dan scatter. Daftar input fisik authoritative dibaca dari
`sampling_config.json`.

## 8. Audit validitas, reliabilitas, dan robustness antar-slice — standalone/manual

Jalankan audit ini sebelum menerima surrogate gabungan sebagai hasil akhir:

```bash
python3 -m surrogate.validate_augmentation \
  --results-csv "$RESULTS" \
  --design-file "$DESIGN" \
  --output-dir "$AUDIT" \
  --models gp pce \
  --cv-folds 5 --repeats 3 \
  --gp-restarts 1 --pce-order 2 \
  --common-samples 10000 \
  --learning-sizes 250,500,1000,1500,2000
```

Audit repeated CV, learning curve, GP, dan PCE dapat berjalan relatif lama.
Pada server jarak jauh, gunakan `nohup` agar proses tidak berhenti ketika
koneksi SSH terputus:

```bash
mkdir -p "$CAMPAIGN/09_logs"

nohup python3 -m surrogate.validate_augmentation \
  --results-csv "$RESULTS" \
  --design-file "$DESIGN" \
  --output-dir "$AUDIT" \
  --models gp pce \
  --cv-folds 5 --repeats 3 \
  --gp-restarts 1 --pce-order 2 \
  --common-samples 10000 \
  --learning-sizes 250,500,1000,1500,2000 \
  > "$CAMPAIGN/09_logs/validate_augmentation.log" 2>&1 < /dev/null &

echo $! | tee "$CAMPAIGN/09_logs/validate_augmentation.pid"
```

Pantau tanpa menghentikan proses:

```bash
tail -f "$CAMPAIGN/09_logs/validate_augmentation.log"
ps -p "$(cat "$CAMPAIGN/09_logs/validate_augmentation.pid")" -o pid,etime,%cpu,%mem,cmd
```

Keluar dari `tail -f` dengan `Ctrl-C`; proses validasi tetap berjalan. Jangan
menjalankan command kedua terhadap `AUDIT` yang sama sebelum memastikan PID
lama sudah selesai.

Jika `chaospy`/PCE belum tersedia, mulai dengan `--models gp`. Tambahkan
threshold hanya setelah limit rekayasa disetujui, misalnya dengan format:

```text
--threshold 'k_eff<nilai_limit' --threshold 'max_ppf>nilai_limit'
```

Teks `nilai_limit` harus diganti angka yang sah; jangan menyalin contoh ini
apa adanya. Audit menghasilkan:

- holdout dua arah: slice 1 melatih/slice 2 menguji dan sebaliknya;
- repeated shuffled cross-validation;
- learning curve terhadap jumlah sampel;
- stabilitas prediksi slice versus model gabungan;
- stabilitas ranking sensitivitas;
- stabilitas peluang melewati threshold beserta Wilson 95% CI;
- coverage interval prediksi GP.

Kriteria penerimaan harus terkait toleransi tiap QoI. Secara umum, cari RMSE
dan bias holdout yang kecil, R² yang konsisten dua arah, learning curve yang
mendatar, coverage GP yang masuk akal, ranking parameter stabil, dan hasil
reliability yang tidak berubah material antar-slice. Nilai
`rmse_over_mc_noise` mendekati 1 berarti error surrogate sudah sebanding dengan
noise Monte Carlo yang sulit dikurangi oleh model; nilai jauh di atas 1
menandakan masih ada error model/sampling yang perlu diperbaiki.

## 9. Training surrogate GP dan PCE — standalone/manual

Setelah dataset dan audit awal lulus:

```bash
python3 -m surrogate.train_surrogates \
  --poison-type "$POISON" \
  --results-csv "$RESULTS" \
  --models-dir "$MODELS" \
  --cv-dir "$CV" \
  --cv-folds 5 --gp-restarts 2 \
  --with-pce --pce-order 2 -j -1
```

Training GP/PCE, terutama repeated cross-validation dan optimasi hyperparameter
GP, juga dapat memerlukan waktu lama. Untuk server jarak jauh gunakan:

```bash
mkdir -p "$CAMPAIGN/09_logs"

nohup python3 -m surrogate.train_surrogates \
  --poison-type "$POISON" \
  --results-csv "$RESULTS" \
  --models-dir "$MODELS" \
  --cv-dir "$CV" \
  --cv-folds 5 --gp-restarts 2 \
  --with-pce --pce-order 2 -j -1 \
  > "$CAMPAIGN/09_logs/train_surrogates.log" 2>&1 < /dev/null &

echo $! | tee "$CAMPAIGN/09_logs/train_surrogates.pid"
tail -f "$CAMPAIGN/09_logs/train_surrogates.log"
```

Setelah login ulang, periksa PID dan log sebelum melakukan resume atau
menjalankan training baru. Selesainya proses tetap harus dikonfirmasi dari
exit/log akhir serta keberadaan `training_manifest.json` dan `cv_report.json`;
hilangnya PID saja tidak membuktikan training berhasil.

Training otomatis memilih semua QoI fisik yang tersedia dan finite. Core QoI
adalah `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`, dan `total_ppf_fq`;
extended QoI ikut dilatih jika tersedia. Periksa:

```text
<CV>/cv_report.json
<CV>/cv_predictions_<QoI>.csv
<CV>/calibration_<QoI>.json
<MODELS>/training_manifest.json
```

Bandingkan GP dan PCE berdasarkan prediksi out-of-fold, bukan hanya kecocokan
training. Naikkan orde PCE atau `--gp-restarts` hanya jika CV/learning curve
mendukung dan waktu komputasi memadai.

Training GP juga menghitung standardized residual, PIT, empirical coverage,
KS diagnostic, NLPD, dan CRPS. Untuk `k_eff`, penyebut standardized residual
menggabungkan ketidakpastian latent GP dan `k_eff_std` OpenMC. Jangan lanjut
ke UQ yang memasukkan GP uncertainty atau reliability hanya berdasarkan R².
Metode, rumus, batas default, dan interpretasi lengkap tersedia di
`CALIBRATION_METHOD.md`.

## 10. Propagasi UQ dan sensitivity analysis — standalone/manual

### 10.1 Mode A: UQ input/aleatory melalui GP mean

Mode ini adalah hasil fisik utama dan satu-satunya direktori UQ yang secara
default boleh dipakai kembali oleh SA/HSIC:

```bash
python3 -m surrogate.run_uq_propagation \
  --poison-type "$POISON" --models-dir "$MODELS" \
  --output-dir "$UQ_MEAN" \
  --n-samples 50000 --seed 20260714 -j -1
```

### 10.2 Mode B: UQ input plus ketidakpastian prediktif GP

Gunakan nama folder yang berbeda secara eksplisit:

```bash
python3 -m surrogate.run_uq_propagation \
  --poison-type "$POISON" --models-dir "$MODELS" \
  --cv-dir "$CV" \
  --output-dir "$UQ_EPI" \
  --n-samples 50000 --seed 20260714 \
  --include-surrogate-uncertainty -j -1
```

Setiap folder memperoleh `uq_manifest.json`. Runner menghentikan proses jika
folder yang sama pernah digunakan untuk mode lain. Jangan menambahkan
`--include-surrogate-uncertainty` dengan menyalin command Mode A tanpa
mengganti `--output-dir`. Mode B juga dihentikan jika salah satu QoI yang
dipilih belum lolos accuracy dan calibration gate. Status per-QoI serta
penggunaan override dicatat dalam `uq_manifest.json`. Opsi
`--allow-uncalibrated-gp-uncertainty` hanya untuk eksplorasi yang diberi label
jelas, bukan hasil publikasi atau keputusan keselamatan.

### 10.3 Morris dan Sobol GP

Gunakan satu folder SA bersama agar visualizer dapat menemukan semua hasil:

```bash
python3 -m surrogate.run_morris \
  --poison-type "$POISON" --models-dir "$MODELS" \
  --output-dir "$SA" --trajectories 100 --num-levels 4 \
  --seed 20260714 -j -1

python3 -m surrogate.run_sobol \
  --poison-type "$POISON" --models-dir "$MODELS" \
  --output-dir "$SA" --n-base 1024 \
  --seed 20260714 -j -1
```

Ulangi Sobol dengan `--n-base 2048` atau lebih dan bandingkan S1, ST, interval
kepercayaan, serta S2 untuk memeriksa konvergensi numerik.

### 10.4 Sobol PCE

Jalankan jika training memakai `--with-pce`:

```bash
python3 -m surrogate.run_sobol_pce \
  --poison-type "$POISON" --models-dir "$MODELS" \
  --output-dir "$SA" --n-base-fallback 2048 \
  --seed 20260714 -j -1
```

### 10.5 RBD-FAST, Delta, PAWN, RSA, dan HSIC

Bandingkan sumber raw OpenMC dengan prediksi surrogate:

```bash
python3 -m surrogate.run_extra_sa \
  --poison-type "$POISON" --source surrogate \
  --models-dir "$MODELS" --uq-dir "$UQ_MEAN" --output-dir "$SA" \
  --n-samples 20000 --seed 20260714 -j -1

python3 -m surrogate.run_extra_sa \
  --poison-type "$POISON" --source raw \
  --results-csv "$RESULTS" --output-dir "$SA" \
  --seed 20260714 -j -1

python3 -m surrogate.run_hsic \
  --poison-type "$POISON" --source surrogate \
  --models-dir "$MODELS" --uq-dir "$UQ_MEAN" --output-dir "$SA" \
  --max-n 2000 --seed 20260714 -j -1

python3 -m surrogate.run_hsic \
  --poison-type "$POISON" --source raw \
  --results-csv "$RESULTS" --output-dir "$SA" \
  --max-n 2000 --seed 20260714 -j -1
```

Jika ranking raw dan surrogate berbeda jauh, jangan langsung menerima hasil
SA surrogate; periksa CV, batch holdout, noise tally, dan kecukupan sampel.

## 11. Structural reliability — standalone/manual

`run_reliability` memproses satu QoI per perintah dan sengaja tidak mempunyai
threshold default. Gunakan limit keselamatan/desain yang disetujui.

Template—ganti `ANGKA_LIMIT_REKAYASA` dengan angka nyata sebelum dijalankan:

```bash
python3 -m surrogate.run_reliability \
  --poison-type "$POISON" \
  --output k_eff \
  --threshold ANGKA_LIMIT_REKAYASA \
  --direction greater \
  --models-dir "$MODELS" --cv-dir "$CV" \
  --output-dir "$REL" \
  --seed 20260714
```

Ulangi untuk setiap QoI dan arah kegagalan yang relevan. Bandingkan FORM/SORM
dengan Subset Sampling. Jika hasilnya berbeda besar, permukaan limit-state
kemungkinan nonlinear dan hasil Subset Sampling perlu lebih diutamakan.
Perintah berhenti otomatis apabila R² belum accepted, diagnostik kalibrasi
belum tersedia, atau calibration gate gagal. Opsi
`--allow-unvalidated-surrogate` hanya untuk eksperimen dan override-nya
dicatat dalam JSON; jangan gunakan sebagai hasil publikasi/keselamatan.

## 12. Visualisasi dan laporan akhir — standalone/manual

Setelah CV, UQ, SA, dan reliability tersedia:

```bash
python3 -m surrogate.visualize_results \
  --poison-type "$POISON" \
  --models-dir "$MODELS" \
  --cv-dir "$CV" \
  --sa-dir "$SA" --uq-dir "$UQ_MEAN" \
  --raw-results-csv "$RESULTS" \
  --validation-dir "$AUDIT" \
  --reliability-dir "$REL" \
  --report-dir "$REPORT"
```

Visualizer tetap berjalan bila sebagian analisis belum tersedia, tetapi akan
menandai plot yang dilewati. Plot dikelompokkan menjadi
`surrogate/cv_parity`, `validation/learning_curve`,
`validation/batch_holdout`, `uq/distributions`, `sa/*`, `reliability`, dan
`reactivity`, seluruhnya di bawah `<REPORT>/plots/`.

## 13. Paket khusus publikasi

Keluaran dipisahkan menurut pertanyaan ilmiah paper:

```text
publication/output/
├── paper_1_methodology/
│   ├── 01_reference_none/
│   └── 02_two_case_none_gadolinia/
└── paper_2_application/
    ├── 01_individual_cases/{none,gadolinia,erbia}/
    └── 02_three_case_comparison/
```

Setiap paper memperoleh `paper_*_artifact_index.csv` berisi path, tipe,
scope, ukuran, dan SHA-256 artefak.

Bagian 13 menyediakan dua opsi lokasi data:

1. **Opsi 1 — distributed/exchange**: ketiga campaign masih berada pada
   server berbeda. Bundle individual dibuat di server sumber, dikemas,
   dipindahkan, diverifikasi, lalu dirakit di satu mesin.
2. **Opsi 2 — centralized/direct**: seluruh tree `campaign_results/`, termasuk
   hasil analisis, sudah berada pada satu server. Tidak perlu membuat archive
   atau menjalankan `assemble`; generator membaca campaign root langsung.

Kedua opsi harus berakhir dengan tiga variabel root yang sama:

```bash
NONE_ROOT=...
GD_ROOT=...
ER_ROOT=...
```

Setelah variabel tersebut benar, perintah Paper 1, Paper 2, fisika reaktor,
dan paper context pada Bagian 13.3–13.6 identik. Reliability boleh dilewati
sementara. Generator publikasi hanya boleh menampilkan reliability jika
artefaknya tersedia dan interpretasinya sudah disetujui; status reliability
yang gagal/tidak tersedia tidak membatalkan hasil LHS, validasi, training,
UQ, SA, report, atau paket publikasi lainnya.

### 13.1 Opsi 1 — campaign berada pada server yang berbeda

Pada masing-masing server, tentukan `POISON` dan tag campaign. Jalankan satu
blok berikut setelah analisis dan report kasus tersebut selesai:

```bash
set -euo pipefail

# Isi tepat satu nilai pada masing-masing server: none/gadolinia/erbia.
POISON=none

case "$POISON" in
  none)       TAG=none_direct_n2000 ;;
  gadolinia)  TAG=gadolinia_10wt_direct_n2000 ;;
  erbia)      TAG=erbia_10wt_direct_n2000 ;;
  *) echo "POISON tidak valid: $POISON" >&2; exit 2 ;;
esac

CAMPAIGN="$PWD/campaign_results/$TAG"

python3 -m publication.build_publication \
  --models-dir "$CAMPAIGN/03_surrogate/models" \
  --cv-dir "$CAMPAIGN/03_surrogate/cv" \
  --validation-dir "$CAMPAIGN/04_validation" \
  --sampling-config "$CAMPAIGN/01_openmc/results/sampling_config.json" \
  --uq-dir "$CAMPAIGN/05_uq/mean_only" \
  --sa-dir "$CAMPAIGN/06_sa/results" \
  --output-dir "publication/output/paper_2_application/01_individual_cases/$POISON"

if [ "$POISON" = none ]; then
  python3 -m publication.build_publication \
    --models-dir "$CAMPAIGN/03_surrogate/models" \
    --cv-dir "$CAMPAIGN/03_surrogate/cv" \
    --validation-dir "$CAMPAIGN/04_validation" \
    --sampling-config "$CAMPAIGN/01_openmc/results/sampling_config.json" \
    --uq-dir "$CAMPAIGN/05_uq/mean_only" \
    --sa-dir "$CAMPAIGN/06_sa/results" \
    --output-dir publication/output/paper_1_methodology/01_reference_none
fi

python3 campaign_exchange.py pack \
  --case "$POISON" \
  --campaign-root "$CAMPAIGN" \
  --profile publication \
  --output-dir exchange_archives

python3 campaign_exchange.py verify \
  "exchange_archives/flexbp_${POISON}.tar.gz"
```

Archive yang dihasilkan adalah `flexbp_none.tar.gz`,
`flexbp_gadolinia.tar.gz`, dan `flexbp_erbia.tar.gz`. Manifest internal
mencatat host sumber, environment, Git provenance, poison identity, file,
ukuran, dan SHA-256. Archive tidak memuat raw HDF5; gunakan workflow
centralization OpenMC jika statepoint lengkap juga perlu dipindahkan.

Unduh ketiga archive ke mesin pengolah publikasi, lalu verifikasi dan rakit:

```bash
mkdir -p downloads/flexbp
scp user@server-none:/path/exchange_archives/flexbp_none.tar.gz downloads/flexbp/
scp user@server-gd:/path/exchange_archives/flexbp_gadolinia.tar.gz downloads/flexbp/
scp user@server-er:/path/exchange_archives/flexbp_erbia.tar.gz downloads/flexbp/

python3 campaign_exchange.py verify downloads/flexbp/flexbp_none.tar.gz
python3 campaign_exchange.py verify downloads/flexbp/flexbp_gadolinia.tar.gz
python3 campaign_exchange.py verify downloads/flexbp/flexbp_erbia.tar.gz

python3 campaign_exchange.py assemble \
  --archive downloads/flexbp/flexbp_none.tar.gz \
  --archive downloads/flexbp/flexbp_gadolinia.tar.gz \
  --archive downloads/flexbp/flexbp_erbia.tar.gz \
  --destination combined_campaigns

export NONE_ROOT="$PWD/combined_campaigns/cases/none/campaign"
export GD_ROOT="$PWD/combined_campaigns/cases/gadolinia/campaign"
export ER_ROOT="$PWD/combined_campaigns/cases/erbia/campaign"
```

Gunakan destination baru jika assembly perlu diulang. Jangan meneruskan jika
`verify` atau `assemble` melaporkan checksum, poison identity, atau Git
provenance yang tidak konsisten.

### 13.2 Opsi 2 — seluruh campaign sudah centralized pada satu server

Jalankan dari root project terpusat. Tidak perlu `campaign_exchange pack`,
transfer archive, atau `assemble`:

```bash
set -euo pipefail

export NONE_ROOT="$PWD/campaign_results/none_direct_n2000"
export GD_ROOT="$PWD/campaign_results/gadolinia_10wt_direct_n2000"
export ER_ROOT="$PWD/campaign_results/erbia_10wt_direct_n2000"

# Variabel export hanya bertahan pada shell aktif; ulangi setelah membuka
# terminal baru atau setelah terminal crash.
printf 'NONE_ROOT=%s\nGD_ROOT=%s\nER_ROOT=%s\n' \
  "$NONE_ROOT" "$GD_ROOT" "$ER_ROOT"

check_campaign() {
  case_name="$1"
  campaign_root="$2"
  test -f "$campaign_root/campaign_manifest.json"
  test -f "$campaign_root/01_openmc/results/lhs_sensitivity_results_postprocessed.csv"
  test -f "$campaign_root/01_openmc/results/sampling_config.json"
  test -f "$campaign_root/03_surrogate/models/training_manifest.json"
  test -f "$campaign_root/03_surrogate/cv/cv_report.json"
  test -f "$campaign_root/05_uq/mean_only/uq_manifest.json"
  test -d "$campaign_root/06_sa/results"
  test -d "$campaign_root/08_report"
  echo "[READY] $case_name -> $campaign_root"
}

check_campaign none "$NONE_ROOT"
check_campaign gadolinia "$GD_ROOT"
check_campaign erbia "$ER_ROOT"

python3 process_three_campaign_analysis.py --status
```

`initialize_centralized_campaigns.py` versi sekarang otomatis membuat
`campaign_manifest.json` dan `centralization_manifest.json`. Jika tree
centralized dibuat memakai source lama dan manifest kanonik belum ada,
jalankan ulang initializer berikut satu kali:

```bash
python3 initialize_centralized_campaigns.py --root campaign_results
```

Perintah tersebut tidak menjalankan ulang OpenMC. Alternatif migrasi manual
per campaign tetap tersedia melalui `init_campaign.py`, tetapi tidak lagi
diperlukan untuk inisialisasi centralized baru.

Status `report=PASS` untuk ketiga campaign cukup untuk melanjutkan paket
publikasi non-reliability. Jika kolom reliability berisi `FAILED` atau `-`,
catat bahwa tahap tersebut dikeluarkan sementara dari klaim dan tabel utama;
jangan memakai override untuk membuatnya tampak selesai.

Variabel `NONE_ROOT`, `GD_ROOT`, dan `ER_ROOT` hanya berlaku pada shell yang
sama. Jika membuka terminal baru, jalankan kembali tiga assignment tersebut.

### 13.3 Paper 1 — reference `none` dan demonstrasi `none`–`gadolinia`

Bagian ini berlaku untuk kedua opsi setelah tiga root ditetapkan. Buat ulang
reference bundle di mesin final agar artifact index Paper 1 berada pada satu
lokasi:

```bash
python3 -m publication.build_publication \
  --models-dir "$NONE_ROOT/03_surrogate/models" \
  --cv-dir "$NONE_ROOT/03_surrogate/cv" \
  --validation-dir "$NONE_ROOT/04_validation" \
  --sampling-config "$NONE_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$NONE_ROOT/05_uq/mean_only" \
  --sa-dir "$NONE_ROOT/06_sa/results" \
  --output-dir publication/output/paper_1_methodology/01_reference_none

python3 -m publication.build_two_case_methodology \
  --case-a-root "$NONE_ROOT" \
  --case-b-root "$GD_ROOT" \
  --case-a-key none --case-b-key gadolinia \
  --output-dir publication/output/paper_1_methodology/02_two_case_none_gadolinia
```

Entry point lama tetap dapat digunakan:

```bash
python3 illustrate_two_case_comparison.py --help
```

Dalam status naskah `draft`, generator mempertahankan `k_eff`, `max_ppf`,
`pin_ppf`, `axial_ppf`, dan `total_ppf_fq` sebagai QoI prioritas walaupun belum
accepted pada salah satu campaign. Hasil tersebut diberi label `PROVISIONAL
DRAFT` dan tidak masuk
inferensi konfirmatori maupun reliability. QoI pendukung tetap harus accepted.
Generator juga memverifikasi UQ `mean_only` dan kesamaan definisi shared-input.
Generator
menghasilkan tabel quality/campaign/matched, CDF, interval, paired-difference,
scatter, perbandingan normalized Morris `mu_star`, diagnostik ranking
Morris–Sobol, agreement raw–surrogate untuk Delta/PAWN/RBD-FAST/RSA/HSIC,
konsensus ranking lima metode, serta manifest. Sobol tetap menjadi SA global
utama; metode lain digunakan sebagai triangulasi. Bootstrap interval pada campaign-level adalah
interval numerik finite propagated sample, bukan keseluruhan epistemic atau
model-form uncertainty.

### 13.4 Paper 2 — tiga bundle individual dan perbandingan tiga-kasus

Gunakan satu blok berikut pada mesin final. Fungsi shell mengurangi pengulangan
path dan salah ketik untuk tiga campaign:

```bash
set -euo pipefail

build_individual() {
  case_name="$1"
  campaign_root="$2"
  python3 -m publication.build_publication \
    --models-dir "$campaign_root/03_surrogate/models" \
    --cv-dir "$campaign_root/03_surrogate/cv" \
    --validation-dir "$campaign_root/04_validation" \
    --sampling-config "$campaign_root/01_openmc/results/sampling_config.json" \
    --uq-dir "$campaign_root/05_uq/mean_only" \
    --sa-dir "$campaign_root/06_sa/results" \
    --output-dir "publication/output/paper_2_application/01_individual_cases/$case_name"
}

build_individual none "$NONE_ROOT"
build_individual gadolinia "$GD_ROOT"
build_individual erbia "$ER_ROOT"

python3 -m publication.build_three_case_comparison \
  --none-root "$NONE_ROOT" \
  --gadolinia-root "$GD_ROOT" \
  --erbia-root "$ER_ROOT" \
  --output-dir publication/output/paper_2_application/02_three_case_comparison
```

Keluaran wajib tetap terpisah:

```text
publication/output/paper_2_application/01_individual_cases/none
publication/output/paper_2_application/01_individual_cases/gadolinia
publication/output/paper_2_application/01_individual_cases/erbia
publication/output/paper_2_application/02_three_case_comparison
```

Generator membedakan `campaign_level` dan `matched_input`. Bundle tiga-kasus
tidak menggantikan quality gate dan diagnostik bundle individual. Tabel
Morris mempertahankan seluruh parameter, sedangkan plot lintas-campaign
menormalkan `mu_star` pada parameter bersama. Detail interpretasi tersedia di
`publication/MORRIS_PUBLICATION_METHOD.md` dan
`publication/MULTIMETHOD_SA_PUBLICATION_ID.md`.

### 13.5 Plot fisika reaktor dan konvergensi OpenMC untuk kedua paper

Pilih statepoint representatif menggunakan root yang telah ditetapkan:

```bash
python3 select_openmc_publication_samples.py \
  --case none="$NONE_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --case gadolinia="$GD_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --case erbia="$ER_ROOT/01_openmc/results/lhs_sensitivity_results.csv" \
  --mode nominal-nearest \
  --output openmc_sample_selection_nominal_nearest.json
```

Untuk **Opsi 1**, baca `sample_name` dari JSON, jalankan extractor pada server
sumber yang menyimpan statepoint, lalu transfer hanya folder compact
`openmc_publication_data/` ke mesin final.

Untuk **Opsi 2**, seluruh statepoint sudah berada pada server yang sama.
Ekstrak ketiga kasus dengan satu blok berikut:

```bash
SELECTION=openmc_sample_selection_nominal_nearest.json

NONE_SAMPLE=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(next(x["sample_name"] for x in d["selections"] if x["case"]=="none"))' "$SELECTION")
GD_SAMPLE=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(next(x["sample_name"] for x in d["selections"] if x["case"]=="gadolinia"))' "$SELECTION")
ER_SAMPLE=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(next(x["sample_name"] for x in d["selections"] if x["case"]=="erbia"))' "$SELECTION")

python3 extract_openmc_publication_data.py \
  --case none \
  --sample-dir "$NONE_ROOT/01_openmc/results/$NONE_SAMPLE" \
  --output-dir openmc_publication_data/nominal_nearest/none

python3 extract_openmc_publication_data.py \
  --case gadolinia \
  --sample-dir "$GD_ROOT/01_openmc/results/$GD_SAMPLE" \
  --output-dir openmc_publication_data/nominal_nearest/gadolinia

python3 extract_openmc_publication_data.py \
  --case erbia \
  --sample-dir "$ER_ROOT/01_openmc/results/$ER_SAMPLE" \
  --output-dir openmc_publication_data/nominal_nearest/erbia
```

Setelah compact data ketiga kasus tersedia pada mesin final, regenerasi bundle
individual Paper 2 beserta gambar fisika reaktor:

```bash
build_individual_with_openmc() {
  case_name="$1"
  campaign_root="$2"
  python3 -m publication.build_publication \
    --models-dir "$campaign_root/03_surrogate/models" \
    --cv-dir "$campaign_root/03_surrogate/cv" \
    --validation-dir "$campaign_root/04_validation" \
    --sampling-config "$campaign_root/01_openmc/results/sampling_config.json" \
    --uq-dir "$campaign_root/05_uq/mean_only" \
    --sa-dir "$campaign_root/06_sa/results" \
    --openmc-data-dir "openmc_publication_data/nominal_nearest/$case_name" \
    --case-label "$case_name" \
    --openmc-selection-basis nominal-nearest \
    --output-dir "publication/output/paper_2_application/01_individual_cases/$case_name"
}

build_individual_with_openmc none "$NONE_ROOT"
build_individual_with_openmc gadolinia "$GD_ROOT"
build_individual_with_openmc erbia "$ER_ROOT"
```

Buat ulang reference `none` Paper 1 dengan compact OpenMC data:

```bash
python3 -m publication.build_publication \
  --models-dir "$NONE_ROOT/03_surrogate/models" \
  --cv-dir "$NONE_ROOT/03_surrogate/cv" \
  --validation-dir "$NONE_ROOT/04_validation" \
  --sampling-config "$NONE_ROOT/01_openmc/results/sampling_config.json" \
  --uq-dir "$NONE_ROOT/05_uq/mean_only" \
  --sa-dir "$NONE_ROOT/06_sa/results" \
  --openmc-data-dir openmc_publication_data/nominal_nearest/none \
  --case-label none --openmc-selection-basis nominal-nearest \
  --output-dir publication/output/paper_1_methodology/01_reference_none
```

Tambahkan perbandingan fisika reaktor `none`–gadolinia ke Paper 1:

```bash
python3 -m publication.build_openmc_physics \
  --case-data none=openmc_publication_data/nominal_nearest/none \
  --case-data gadolinia=openmc_publication_data/nominal_nearest/gadolinia \
  --comparison-basis nominal-nearest \
  --output-dir publication/output/paper_1_methodology/02_two_case_none_gadolinia
```

Tambahkan perbandingan `none`–gadolinia–erbia ke Paper 2:

```bash
python3 -m publication.build_openmc_physics \
  --case-data none=openmc_publication_data/nominal_nearest/none \
  --case-data gadolinia=openmc_publication_data/nominal_nearest/gadolinia \
  --case-data erbia=openmc_publication_data/nominal_nearest/erbia \
  --comparison-basis nominal-nearest \
  --output-dir publication/output/paper_2_application/02_three_case_comparison
```

Keluaran utama mencakup Shannon entropy dan `k_generation`, peta pin power,
profil aksial/hot-channel, spektrum neutron, flux group, neutron balance, dan
boundary leakage. PNG disimpan pada 600 dpi dan selalu disertai PDF vector.
Metode seleksi, slope plateau, provenance, dan batas interpretasinya tersedia
di `OPENMC_PUBLICATION_METHOD.md`.

### 13.6 Paket konteks untuk penulisan naskah

Setelah Bagian 13.3–13.5 selesai, buat paket konteks source-grounded dari tiga
root yang sama. Command ini berlaku untuk Opsi 1 maupun Opsi 2. Karena
variabel shell hilang ketika terminal ditutup/crash, lakukan preflight tepat
sebelum generator dijalankan:

```bash
: "${NONE_ROOT:?NONE_ROOT belum ditentukan pada shell aktif}"
: "${GD_ROOT:?GD_ROOT belum ditentukan pada shell aktif}"
: "${ER_ROOT:?ER_ROOT belum ditentukan pada shell aktif}"

for root in "$NONE_ROOT" "$GD_ROOT" "$ER_ROOT"; do
  test -d "$root"
  test -f "$root/campaign_manifest.json"
done
```

Kemudian jalankan:

```bash
python3 -m publication.build_paper_context \
  --none-root "$NONE_ROOT" \
  --gadolinia-root "$GD_ROOT" \
  --erbia-root "$ER_ROOT" \
  --output-dir publication/paper_context
```

Untuk manuscript project Paper 1, unggah `publication/paper_context/common/`
bersama `paper_1_methodology/`. Untuk Paper 2, unggah folder `common/`
bersama `paper_2_application/`. Periksa seluruh baris
`needs_confirmation` pada `CLAIM_EVIDENCE_MATRIX.csv` sebelum penulisan.
Gunakan `common/SENSITIVITY_ANALYSIS.md` sebagai evidence ringkas peran Sobol,
Morris, ranking agreement, dan batas interpretasinya.

Generator secara default berhenti jika sampling config, CSV hasil, CV report,
atau UQ manifest utama tidak lengkap. `--allow-incomplete` hanya dipakai untuk
draft paket awal; warning yang dihasilkan bukan izin menjadikan informasi
tersebut sebagai klaim. Metode lengkap tersedia di
`publication/PAPER_CONTEXT_METHOD.md`.

QoI pendukung hanya masuk plot utama jika GP cross-validated R² >= 0,90
**dan** calibration gate lulus. Lima QoI prioritas tetap tampil dalam draft;
yang belum accepted diberi label provisional dan wajib diperbaiki sebelum
klaim final. `--include-conditional` hanya untuk QoI nonprioritas eksploratif
berlabel jelas. Panduan lengkap tersedia di
`publication/HOWTO_PUBLICATION_ID.md` dan
`publication/HOWTO_PUBLICATION.md`.

Periksa paket final untuk kedua paper:

```bash
test -f publication/output/paper_1_methodology/paper_1_artifact_index.csv
test -f publication/output/paper_2_application/paper_2_artifact_index.csv
test -f publication/paper_context/context_manifest.json
```

Setiap perubahan prosedur publikasi harus diterapkan pada kedua HOWTO. Periksa
sinkronisasinya dengan:

```bash
python3 -m publication.check_howto_sync
```

## 14. Urutan kerja yang direkomendasikan

1. Pilih satu poison type dan satu mode kampanye.
2. Buat atau gunakan bundle design tervalidasi; simpan ketiga file bundle.
3. Jalankan dry-run setiap slice/batch.
4. Jalankan OpenMC secara berurutan dengan `--resume` dan log terpisah.
5. Pastikan 2.000 iteration unik sukses dan batch count benar.
6. Postprocess seluruh statepoint di server.
7. Salin CSV, config, design bundle, dan log ke lokal.
8. Jalankan analisis LHS mentah.
9. Jalankan audit antar-slice untuk validitas/reliabilitas/robustness.
10. Latih GP dan PCE lalu telaah CV serta `rmse_over_mc_noise`.
11. Jalankan UQ `mean_only`; jalankan UQ uncertainty-aware ke folder lain.
12. Jalankan beberapa metode SA memakai UQ `mean_only`; gunakan Sobol sebagai
    hasil global utama dan Morris sebagai screening/cross-check ranking.
13. Jalankan reliability hanya jika limit-state sah dan memotong domain.
    Reliability boleh dilewati sementara; catat `FAILED`/`-` dan jangan buat
    klaim reliability dari artefak yang belum valid.
14. Jalankan tahap report. Pastikan `report=PASS` untuk `none`, gadolinia, dan
    erbia, walaupun status reliability dapat berbeda.
15. Pilih tepat satu jalur publikasi:
    - **Opsi 1 distributed**: buat bundle individual di tiap server, pack,
      verify, transfer, lalu assemble ke `combined_campaigns/`;
    - **Opsi 2 centralized**: gunakan langsung tiga root kanonik di
      `campaign_results/` tanpa archive dan assembly.
16. Tetapkan `NONE_ROOT`, `GD_ROOT`, dan `ER_ROOT`, lalu jalankan preflight
    file campaign.
17. Bangun Paper 1: reference `none` dan perbandingan metodologi
    `none`–gadolinia.
18. Bangun Paper 2: tiga bundle individual dan perbandingan aplikasi
    `none`–gadolinia–erbia.
19. Pilih statepoint representatif. Pada Opsi 1, ekstrak compact data di
    masing-masing server; pada Opsi 2, ekstrak ketiganya langsung di server
    terpusat.
20. Regenerasi bundle individual yang menyertakan fisika reaktor, lalu buat
    plot perbandingan OpenMC untuk Paper 1 dan Paper 2.
21. Buat `publication/paper_context`, periksa seluruh
    `needs_confirmation`, lalu unggah konteks Paper 1 dan Paper 2 ke proyek naskah
    Project yang terpisah.
22. Periksa artifact index, manifest, PDF/PNG, dan tabel authoritative; bangun
    `results_index.md` serta dokumentasikan keputusan penerimaan setiap QoI.

Dokumentasi lebih teknis tersedia di `HYBRID_LHS.md`; konfigurasi poison dan
contoh pembuatan XML tersedia di `REACTOR_CLI.md`. Status bundle produksi ada
di `IMPLEMENTATION_STATUS.md` dan `HANDOFF.md`.
