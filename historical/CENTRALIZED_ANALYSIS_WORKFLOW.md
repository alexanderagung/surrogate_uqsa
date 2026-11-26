# Workflow Analisis Terpusat Tiga Campaign — Langkah 7–12

Last updated: 2026-08-31 19:56:00 WIB

Dokumen ini menjelaskan cara menjalankan analisis LHS, validasi, training
surrogate, UQ/SA, reliability, serta visualisasi untuk tiga campaign sekaligus:

- `none`;
- `gadolinia` 10 wt%;
- `erbia` 10 wt%.

Gunakan workflow ini setelah ketiga hasil OpenMC dipusatkan pada satu server.
Instruksi per-campaign pada Bagian 7–12 `README.md` tetap tersedia sebagai mode
**standalone/manual** untuk diagnosis, eksperimen satu kasus, atau recovery
khusus. Script terpusat tidak menggabungkan dataset atau model ketiga poison;
ia hanya menjalankan command yang sama secara konsisten pada path kanonik
masing-masing campaign.

## 1. Komponen dan prinsip kerja

Runner utama:

```text
process_three_campaign_analysis.py
```

Konfigurasi contoh yang version-controlled:

```text
analysis_pipeline_config.example.json
```

Konfigurasi lokal yang disarankan dan diabaikan Git:

```text
analysis_pipeline_config.json
```

Urutan stage bersifat tetap dan ilmiah:

```text
OpenMC Steps 6–8 PASS
  -> lhs
  -> validation
  -> training
  -> uq_mean
  -> uq_gp
  -> morris
  -> sobol_gp
  -> sobol_pce
  -> extra_sa
  -> hsic
  -> reliability
  -> report
```

Eksekusi bersifat:

- **stage-major**: satu stage diselesaikan untuk `none`, `gadolinia`, lalu
  `erbia` sebelum masuk stage berikutnya;
- **sequential**: runner tidak menjalankan tiga training berat secara paralel
  pada server yang sama;
- **fail-fast**: kegagalan satu command menghentikan pipeline agar kasus lain
  tidak diteruskan dengan keadaan yang tidak seragam;
- **resumable**: `--resume` melewati stage hanya jika marker, fingerprint
  konfigurasi stage, command, dan evidence keluaran semuanya masih cocok;
- **case-isolated**: CSV, model, CV, UQ, SA, reliability, dan report tetap
  berada di campaign masing-masing.

## 2. Prasyarat wajib

Masuk ke root project dan aktifkan environment:

```bash
cd ~/pnbp/20260831-surrogate_flexBP_hybridLHS_calibrated_pub
conda activate openmc_env
```

Pastikan Langkah 6–8 untuk centralization sudah PASS:

```bash
python3 process_centralized_campaigns.py --status
```

Keempat kolom berikut harus `PASS` untuk ketiga campaign:

```text
verify  basic  deep  postprocess
```

Runner Langkah 7–12 akan menolak eksekusi nyata jika salah satunya belum PASS.
`--dry-run` tetap diizinkan, tetapi menampilkan peringatan preflight.

Pastikan dependensi tersedia:

```bash
python3 -m pip install -r surrogate/requirements.txt
```

## 3. Path kanonik yang digunakan otomatis

Tidak perlu mengetik ulang `POISON`, `TAG`, `RESULTS`, `MODELS`, atau `CV`.
Runner menetapkan mapping berikut:

| Case | Campaign tag | Design name |
|---|---|---|
| `none` | `none_direct_n2000` | `none_direct_sliced_n2000` |
| `gadolinia` | `gadolinia_10wt_direct_n2000` | `gadolinia_10wt_direct_sliced_n2000` |
| `erbia` | `erbia_10wt_direct_n2000` | `erbia_10wt_direct_sliced_n2000` |

Di setiap `campaign_results/<TAG>/`, runner memakai:

```text
00_design/<DESIGN>.csv
01_openmc/results/lhs_sensitivity_results_postprocessed.csv
02_lhs_analysis/
03_surrogate/models/
03_surrogate/cv/
04_validation/
05_uq/mean_only/
05_uq/with_gp_uncertainty/
06_sa/results/
07_reliability/
08_report/
09_logs/analysis_pipeline/
```

## 4. Siapkan konfigurasi lokal

Salin konfigurasi contoh satu kali:

```bash
cp analysis_pipeline_config.example.json analysis_pipeline_config.json
```

Periksa isinya:

```bash
python3 -m json.tool analysis_pipeline_config.json >/dev/null
```

Parameter default mengikuti workflow yang terdokumentasi di `README.md`:

- validasi GP/PCE: 5-fold CV, 3 repeats, learning sizes hingga 2.000;
- training: GP dan PCE orde 2, `-j -1`;
- UQ: 50.000 sampel per QoI;
- Morris: 100 trajectories dan 4 levels;
- Sobol GP: base sample 1.024;
- Sobol PCE fallback: base sample 2.048;
- extra SA: 20.000 sampel;
- HSIC: maksimum 2.000 sampel.

`reliability.limits` sengaja kosong. Tidak ada threshold keselamatan atau
desain yang boleh diasumsikan oleh software.

## 5. Status dan dry-run awal

Tampilkan status seluruh stage:

```bash
python3 process_three_campaign_analysis.py --status
```

Uji command dua stage pertama tanpa menjalankannya:

```bash
python3 process_three_campaign_analysis.py \
  --phase pretrain --dry-run
```

Dry-run harus menampilkan enam command: `lhs` dan `validation` untuk masing-
masing tiga campaign. Dry-run tidak membuktikan data ilmiah valid; ia hanya
memeriksa resolusi path, konfigurasi, dan susunan command.

## 6. Menjalankan pipeline per fase

Validasi dan training dapat memerlukan waktu lama. Fase terpisah memberi
checkpoint yang lebih mudah diaudit daripada satu command monolitik.

### 6.1 Fase pretrain: analisis LHS dan validasi

```bash
mkdir -p centralization_runs

nohup python3 process_three_campaign_analysis.py \
  --phase pretrain --resume \
  > centralization_runs/analysis_pretrain.log 2>&1 < /dev/null &

echo $! | tee centralization_runs/analysis_pretrain.pid
```

Pantau:

```bash
tail -f centralization_runs/analysis_pretrain.log
ps -p "$(cat centralization_runs/analysis_pretrain.pid)" \
  -o pid,etime,%cpu,%mem,cmd
```

Setelah selesai:

```bash
python3 process_three_campaign_analysis.py --status
```

Pastikan `lhs` dan `validation` adalah `PASS` untuk ketiga case. Tinjau
learning curve, directional slice holdout, repeated CV, coverage GP, dan
stabilitas ranking sebelum training final.

### 6.2 Fase training GP/PCE dan diagnostik kalibrasi

```bash
nohup python3 process_three_campaign_analysis.py \
  --phase training --resume \
  > centralization_runs/analysis_training.log 2>&1 < /dev/null &

echo $! | tee centralization_runs/analysis_training.pid
```

Pantau log dan status seperti pada fase pretrain. Marker `training=PASS`
mensyaratkan antara lain:

- `training_manifest.json`;
- `cv_report.json`;
- model GP dan PCE untuk semua QoI yang dilatih;
- prediksi out-of-fold per QoI;
- diagnostik kalibrasi per QoI.

Jangan menilai kesiapan surrogate hanya dari R². Periksa juga RMSE, bias,
standardized residual, empirical coverage, KS diagnostic, NLPD, dan CRPS.
Metode lengkap dijelaskan di `CALIBRATION_METHOD.md`.

### 6.3 Fase UQ dan SA

Dry-run dahulu:

```bash
python3 process_three_campaign_analysis.py \
  --phase uq_sa --resume --dry-run
```

Jalankan:

```bash
nohup python3 process_three_campaign_analysis.py \
  --phase uq_sa --resume \
  > centralization_runs/analysis_uq_sa.log 2>&1 < /dev/null &

echo $! | tee centralization_runs/analysis_uq_sa.pid
```

Fase ini memisahkan dua mode UQ:

- `05_uq/mean_only`: propagasi ketidakpastian input melalui predictive mean;
- `05_uq/with_gp_uncertainty`: input uncertainty ditambah predictive GP
  uncertainty.

Mode B hanya dijalankan untuk QoI yang lolos accuracy dan probabilistic
calibration gate. Bila tidak ada QoI yang lolos pada suatu case, stage
ditandai `SKIP`, bukan dipaksakan dengan override. SA memakai hasil
`mean_only`, sehingga noise epistemik tidak tercampur ke indeks sensitivitas
default.

### 6.4 Fase reliability

Sebelum menjalankan fase ini, isi `reliability.limits` dalam
`analysis_pipeline_config.json` menggunakan limit desain/keselamatan yang
sudah disetujui. Bentuk konseptual setiap record adalah:

```text
{
  "output": "NAMA_QOI",
  "threshold": ANGKA_LIMIT_REKAYASA,
  "direction": "less_atau_greater"
}
```

Blok di atas bukan JSON siap pakai: `ANGKA_LIMIT_REKAYASA` dan arah harus
diganti dengan nilai yang sah. `less` berarti failure saat QoI di bawah
threshold; `greater` berarti failure saat QoI di atas threshold.

Validasi JSON lalu dry-run:

```bash
python3 -m json.tool analysis_pipeline_config.json >/dev/null
python3 process_three_campaign_analysis.py \
  --phase reliability --resume --dry-run
```

Jalankan hanya setelah limit dikonfirmasi:

```bash
nohup python3 process_three_campaign_analysis.py \
  --phase reliability --resume \
  > centralization_runs/analysis_reliability.log 2>&1 < /dev/null &

echo $! | tee centralization_runs/analysis_reliability.pid
```

Setiap QoI diproses dengan FORM/SORM dan, secara default, Subset Sampling.
Runner reliability sendiri menolak surrogate yang gagal global accuracy dan
calibration gate. Evidence gate pipeline juga mensyaratkan konvergensi
FORM/SORM dan hasil Subset Sampling finite bila metode tersebut diaktifkan.
Jangan memakai override untuk hasil publikasi atau keputusan keselamatan tanpa
analisis serta justifikasi terpisah.

### 6.5 Fase report

```bash
nohup python3 process_three_campaign_analysis.py \
  --phase report --resume \
  > centralization_runs/analysis_report.log 2>&1 < /dev/null &

echo $! | tee centralization_runs/analysis_report.pid
```

Hasil per-case berada di `campaign_results/<TAG>/08_report/`. Setelah ketiga
report selesai dan diperiksa, lanjutkan Bagian 13 `README.md` untuk paket
publikasi individual dan perbandingan lintas-campaign.

## 7. Menjalankan seluruh fase sekaligus

Opsi berikut tersedia:

```bash
python3 process_three_campaign_analysis.py --phase all --resume --dry-run
```

Eksekusi nyata `--phase all` hanya layak jika:

- seluruh OpenMC preflight PASS;
- konfigurasi sudah final;
- `reliability.limits` tidak kosong dan telah disetujui;
- waktu server cukup panjang.

Untuk produksi, fase terpisah pada Bagian 6 lebih dianjurkan karena review
ilmiah dapat dilakukan di antara validasi, training, UQ/SA, dan reliability.

## 8. Menjalankan stage tertentu

Gunakan `--stage` untuk diagnosis atau recovery terarah. Opsi dapat diulang:

```bash
python3 process_three_campaign_analysis.py \
  --stage lhs --stage validation --resume --dry-run
```

Contoh menjalankan ulang hanya visualisasi ketiga campaign:

```bash
python3 process_three_campaign_analysis.py --stage report
```

Jangan menggabungkan `--phase` dan `--stage` dalam command yang sama.

## 9. Cara kerja `--resume`

Stage dilewati hanya jika semuanya terpenuhi:

1. marker stage berstatus `complete` atau skip quality gate yang masih sah;
2. command identik;
3. fingerprint konfigurasi khusus stage identik;
4. fingerprint input langsung dan marker stage upstream identik;
5. seluruh evidence file ada, nonkosong, dan metadata penting konsisten.

Karena fingerprint bersifat per-stage, menambahkan threshold reliability tidak
membatalkan marker LHS, validasi, atau training. Sebaliknya, mengubah jumlah
sampel UQ akan membuat hanya stage UQ terkait dianggap perlu dijalankan ulang.
Perubahan CSV hasil atau marker training juga menginvalidasi stage downstream
yang bergantung padanya.

Jika proses terhenti:

```bash
python3 process_three_campaign_analysis.py --status
python3 process_three_campaign_analysis.py \
  --phase NAMA_FASE --resume --dry-run
python3 process_three_campaign_analysis.py \
  --phase NAMA_FASE --resume
```

Jangan menghapus marker untuk memaksa PASS. Jika evidence rusak, perbaiki atau
arsipkan keluaran stage tersebut, lalu jalankan ulang stage secara eksplisit.

## 10. Log, marker, dan run manifest

Log rinci tiap campaign:

```text
campaign_results/<TAG>/09_logs/analysis_pipeline/
├── 07_lhs.log
├── 08_validation.log
├── 09_training.log
├── 10a_uq_mean.log
├── 10b_uq_gp.log
├── 10c_morris.log
├── 10d_sobol_gp.log
├── 10e_sobol_pce.log
├── 10f_extra_sa.log
├── 10g_hsic.log
├── 11_reliability.log
├── 12_report.log
└── status/<stage>.json
```

Manifest lintas-campaign:

```text
centralization_runs/analysis_7_12_<timestamp>.json
centralization_runs/analysis_7_12_status.json
```

File `analysis_7_12_status.json` adalah status run terakhir, sedangkan manifest
bertimestamp mempertahankan provenance setiap invocation.

## 11. Interpretasi status

```text
PASS       marker, konfigurasi, command, dan evidence valid
SKIP       stage sengaja dilewati oleh quality gate
RUNNING    marker dibuat tetapi proses belum selesai
FAILED     command mengembalikan exit code nonzero
FAILED_EVI command selesai tetapi evidence gate gagal
-          belum ada hasil yang dapat diterima
```

Pada kegagalan, periksa urutan berikut:

1. log stage di campaign yang gagal;
2. marker JSON stage;
3. run manifest `centralization_runs/analysis_7_12_*.json`;
4. file keluaran parsial stage;
5. preflight dan konfigurasi.

## 12. Hubungan dengan workflow standalone dan publikasi

- Gunakan dokumen ini untuk produksi terpusat tiga campaign.
- Gunakan Bagian 7–12 `README.md` untuk command manual satu campaign, audit
  masalah khusus, atau eksperimen parameter runner.
- Gunakan Bagian 13 `README.md` setelah report per-case selesai untuk menyusun
  artefak Paper 1/Paper 2 dan perbandingan `none`–`gadolinia`–`erbia`.
- Jangan menyalin model satu poison ke campaign lain. Perbandingan lintas-case
  dilakukan pada tingkat tabel/plot publikasi, bukan dengan mencampur data
  training.
