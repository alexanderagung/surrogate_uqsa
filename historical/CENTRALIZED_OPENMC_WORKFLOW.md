<!-- Last updated: 2026-09-05 06:16:20 WIB -->

# Centralized OpenMC Statepoint Workflow

Dokumen ini adalah prosedur authoritative untuk memusatkan hasil OpenMC
`none`, gadolinia 10 wt%, dan erbia 10 wt% dari tiga server ke satu server
analisis. Data transport neutron dibuat dengan source bertimestamp
2026-07-27 03:26:43 WIB; analisis ulang memakai snapshot kode 20260831.

## 1. Prinsip provenance

- Ketiga campaign tetap berada dalam tiga root terpisah.
- CSV ketiga poison tidak pernah digabung menjadi satu surrogate.
- Statepoint, XML, dan CSV hasil OpenMC diperlakukan sebagai input immutable.
- Folder tahap 02–08 dibuat ulang dengan kode 20260831.
- Model joblib, CV, UQ, SA, reliability, dan plot lama boleh diarsipkan sebagai
  pembanding, tetapi tidak disalin ke direktori hasil aktif.
- Jangan menghapus data server sumber sebelum checksum dan deep audit lulus.

Nama campaign kanonik:

```text
none_direct_n2000
gadolinia_10wt_direct_n2000
erbia_10wt_direct_n2000
```

## 2. Inisialisasi server pusat

Upload folder source-only ini, aktifkan environment OpenMC, lalu jalankan:

```bash
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
conda activate openmc-env
python3 initialize_centralized_campaigns.py
```

Perintah hanya membuat struktur kosong beserta dua manifest yang mempunyai
fungsi berbeda:

- `centralization_manifest.json` mencatat provenance ingest lintas-server;
- `campaign_manifest.json` adalah identitas/layout kanonik yang dibaca oleh
  pipeline analisis dan generator publikasi.

Perintah tidak menjalankan OpenMC dan tidak menimpa payload yang sudah ada.
Pemanggilan ulang aman: metadata kanonik diperbarui, sedangkan konflik tag
atau `poison_type` dihentikan sebagai error. Campaign centralized yang dibuat
dengan versi lama dapat dimigrasikan cukup dengan menjalankan ulang command
di atas; tiga pemanggilan manual `init_campaign.py` tidak lagi diperlukan.

## 3. Inventaris dan checksum di setiap server sumber

Gunakan `openmc_transfer_manifest.py` dari snapshot ini pada folder run lama.
Contoh server `none`:

```bash
CASE=none
RUNS=/absolute/path/to/none/01_openmc/results
MANIFEST=$HOME/openmc_none_transfer_manifest.json

du -sh "$RUNS"
find "$RUNS" -maxdepth 1 -type d -name 'sample_*' | wc -l
find "$RUNS" -type f -name 'statepoint.*.h5' | wc -l
find "$RUNS" -type f -size 0 -print

nohup python3 openmc_transfer_manifest.py build \
  --runs-dir "$RUNS" --case "$CASE" \
  --output "$MANIFEST" --jobs 2 \
  > "$HOME/manifest_${CASE}.log" 2>&1 < /dev/null &
```

Ulangi dengan `CASE=gadolinia` dan `CASE=erbia`. Pembuatan SHA-256 membaca
seluruh payload dan dapat berlangsung lama. `jobs=2` konservatif agar disk
produksi tidak dibanjiri random I/O. Siapkan pula design CSV beserta sidecar
`.manifest.json` dan `.validation.json` untuk setiap campaign.

## 4. Transfer dengan rsync

### 4.1 Satu command untuk ketiga campaign — direkomendasikan

Jangan mengganti `CASE`, `TAG`, host, dan path berulang kali. Salin template
konfigurasi sekali di server pusat:

```bash
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
cp centralization_sources.example.json centralization_sources.json
chmod 600 centralization_sources.json
```

Edit `centralization_sources.json` satu kali dan isi hostname serta path
absolut sumber untuk ketiga campaign. Jangan menaruh password. Tersedia dua
mode autentikasi:

1. **SSH key** (default, cocok untuk `nohup`): `BatchMode=yes` harus lulus
   untuk ketiga host.
2. **Password interaktif**: tambahkan `--interactive-password`, jalankan di
   terminal foreground, dan ketik password ketika diminta langsung oleh SSH.
   Nilai password tidak dibaca oleh Python dan tidak masuk konfigurasi, log,
   maupun run manifest. Opsi identity file dan `BatchMode=yes` dalam template
   otomatis diganti hanya untuk invocation ini.

Periksa konfigurasi dan command yang akan dijalankan tanpa menghubungi server:

```bash
python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component metadata \
  --dry-run
```

Untuk melihat command transport password yang telah disanitasi:

```bash
python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component all \
  --interactive-password \
  --dry-run
```

Jika statepoint/results telah ditransfer tersendiri dan Langkah 5 saja yang
ingin diselesaikan, satu invocation berikut memproses **design bundle dan log
none, gadolinia, serta erbia secara berurutan**:

```bash
nohup python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component metadata \
  > centralization_metadata.log 2>&1 < /dev/null &

echo $!
tail -f centralization_metadata.log
```

Jika seluruh results/statepoint juga belum ditransfer dan tiga transfer
manifest Langkah 3 sudah tersedia, gunakan satu invocation untuk semuanya:

```bash
nohup python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component all \
  > centralization_all.log 2>&1 < /dev/null &

echo $!
tail -f centralization_all.log
```

Jika SSH key belum tersedia dan Anda memilih memasukkan password secara
manual, jalankan ekuivalen berikut **tanpa `nohup`, `&`, pipe, atau redirection
stdin**:

```bash
python3 centralize_three_campaigns.py \
  --config centralization_sources.json \
  --component all \
  --interactive-password
```

Terminal harus tetap terbuka sampai selesai. SSH connection multiplexing
dipasang otomatis selama 600 detik sehingga normalnya password diminta satu
kali per server, walaupun kebijakan SSH atau putus-sambung jaringan dapat
menyebabkan prompt tambahan. Mode ini sengaja ditolak bila stdin bukan TTY.
Untuk metadata saja, ganti `--component all` menjadi `--component metadata`.

Baik mode key maupun password, `--component all` menjalankan results → design → logs untuk `none` →
gadolinia → erbia, kemudian memverifikasi manifest results. Eksekusi bersifat
fail-fast: kegagalan satu case menghentikan case berikutnya agar data tidak
terlihat seolah-olah lengkap. Status dan error disimpan di:

```text
centralization_runs/run_<timestamp>.json
```

Konfigurasi aktual dan run manifest diabaikan Git karena mengandung hostname
dan path lokal. Opsi komponen lain tersedia untuk debugging:

```text
--component results
--component design
--component logs
```

### 4.2 Command manual — fallback/debugging

Bagian manual di bawah hanya digunakan untuk diagnosis satu campaign apabila
orchestrator berhenti. Contoh `none`:

```bash
PROJECT=$HOME/pnbp/20260831-surrogate_flexBP_hybridLHS_calibrated_pub
DEST=$PROJECT/campaign_results/none_direct_n2000/01_openmc/results
mkdir -p "$DEST" "$PROJECT/transfer_manifests"

nohup rsync -aH --partial --append-verify --info=progress2 \
  USER@SERVER_NONE:/absolute/path/to/none/results/ \
  "$DEST/" \
  > "$PROJECT/campaign_results/none_direct_n2000/09_logs/transfer.log" \
  2>&1 < /dev/null &
```

Trailing slash pada path sumber wajib dipertahankan. Ulangi dengan tujuan:

```text
campaign_results/gadolinia_10wt_direct_n2000/01_openmc/results/
campaign_results/erbia_10wt_direct_n2000/01_openmc/results/
```

Salin manifest sumber, misalnya:

```bash
scp USER@SERVER_NONE:~/openmc_none_transfer_manifest.json \
  "$PROJECT/transfer_manifests/none.json"
```

Transfer secara berurutan atau maksimal dua campaign serentak. Jangan gunakan
`--delete` pada `rsync` untuk ingest ini.

## 5. Payload wajib

Jika `centralize_three_campaigns.py --component metadata` atau `all` digunakan,
subbagian design dan log di bawah dikerjakan otomatis untuk ketiga campaign.
Rincian manual tetap diberikan agar setiap file dan quality check dapat
diaudit serta satu campaign dapat diperbaiki tanpa mengulang semuanya.

Di samping 2.000 folder `sample_*`, setiap `results/` harus memuat:

```text
lhs_sensitivity_results.csv
lhs_sensitivity_results_postprocessed.csv
axial_power_shapes_postprocessed.csv
sampling_config.json
```

Setiap folder sampel dipertahankan lengkap:

```text
statepoint.160.h5
summary.h5
geometry.xml
materials.xml
settings.xml
tallies.xml
pin_geometry_map.csv
tallies.out                 # jika tersedia
```

### 5.1 Design bundle: tiga file, dua lokasi

Design bundle **bukan** `sampling_config.json`. Satu bundle selalu terdiri
dari tiga file yang mempunyai basename sama:

```text
<design>.csv
<design>.manifest.json
<design>.validation.json
```

- CSV memuat seluruh 2.000 titik LHS.
- Manifest memuat `design_id`, SHA-256 CSV, poison type, definisi parameter,
  jumlah sampel, dan pembagian slice.
- Validation JSON membuktikan strata, bounds, finite values, serta pemeriksaan
  duplikasi telah lulus.

Nama yang diharapkan untuk tiga direct-sliced campaign adalah:

| Campaign tag | Design basename |
|---|---|
| `none_direct_n2000` | `none_direct_sliced_n2000` |
| `gadolinia_10wt_direct_n2000` | `gadolinia_10wt_direct_sliced_n2000` |
| `erbia_10wt_direct_n2000` | `erbia_10wt_direct_sliced_n2000` |

Jangan mengubah nama CSV saja: field `design_csv` di dalam manifest menunjuk
nama file yang tepat. Jangan pula meregenerasi design untuk campaign yang
sudah selesai; gunakan bundle asli yang menghasilkan statepoint tersebut.

Bundle yang sama disimpan sebagai dua salinan byte-identik:

```text
lhs_designs/<design>.*
campaign_results/<TAG>/00_design/<design>.*
```

Kedua lokasi mempunyai fungsi berbeda:

- `lhs_designs/` adalah katalog design tingkat proyek dan sumber reproduksi;
- `<campaign>/00_design/` adalah snapshot immutable yang melekat pada hasil
  campaign. **Lokasi kedua inilah yang dibaca secara default oleh
  `validate_centralized_openmc.py`.**

Ukuran bundle sangat kecil dibandingkan statepoint, sehingga gunakan salinan
biasa, bukan symlink. Urutan yang benar adalah **transfer dari server sumber →
staging server pusat → katalog `lhs_designs/` → snapshot campaign
`00_design/`**. Jangan langsung menjalankan `cp` sebelum bundle asli selesai
ditransfer dan checksum-nya lulus.

#### A. Temukan bundle asli dan buat checksum di server sumber

Bundle asli mungkin berada di salah satu lokasi berikut pada project lama:

```text
<project-lama>/lhs_designs/
<project-lama>/campaign_results/<TAG>/00_design/
```

Gunakan lokasi yang benar-benar berisi bundle pembentuk statepoint. Contoh
kasus `none`, dijalankan **di server sumber none**:

```bash
CASE=none
DESIGN=none_direct_sliced_n2000
SOURCE_DESIGN_DIR=/absolute/path/to/original/design_directory

ls -l "$SOURCE_DESIGN_DIR/$DESIGN".{csv,manifest.json,validation.json}

cd "$SOURCE_DESIGN_DIR"
sha256sum "$DESIGN".{csv,manifest.json,validation.json} \
  > "$HOME/${CASE}_design_bundle.sha256"
```

Jika satu file tidak ditemukan, hentikan proses dan cari bundle asli; jangan
merekonstruksi CSV dari hasil run.

#### B. Transfer ke staging di server pusat dan verifikasi

Jalankan **di server pusat**:

```bash
PROJECT="$HOME/pnbp/20260831-surrogate_flexBP_hybridLHS_calibrated_pub"
CASE=none
TAG=none_direct_n2000
DESIGN=none_direct_sliced_n2000
REMOTE=USER@SERVER_NONE
SOURCE_DESIGN_DIR=/absolute/path/to/original/design_directory
REMOTE_CHECKSUM=/path/to/${CASE}_design_bundle.sha256
INCOMING="$PROJECT/incoming_design_bundles/$CASE"

mkdir -p "$INCOMING"

rsync -a --info=progress2 \
  "$REMOTE:$SOURCE_DESIGN_DIR/$DESIGN.csv" \
  "$REMOTE:$SOURCE_DESIGN_DIR/$DESIGN.manifest.json" \
  "$REMOTE:$SOURCE_DESIGN_DIR/$DESIGN.validation.json" \
  "$INCOMING/"

scp "$REMOTE:$REMOTE_CHECKSUM" \
  "$INCOMING/"

cd "$INCOMING"
sha256sum -c "${CASE}_design_bundle.sha256"
```

Sesuaikan `REMOTE_CHECKSUM` jika home directory user pada server sumber bukan
`/home/alex`.

Ketiga baris checksum harus menghasilkan `OK` sebelum pemasangan dilanjutkan.

#### C. Pasang dua salinan byte-identik di server pusat

Masih di server pusat:

```bash
CATALOG="$PROJECT/lhs_designs"
DEST_DESIGN="$PROJECT/campaign_results/$TAG/00_design"

mkdir -p "$CATALOG" "$DEST_DESIGN"

cp -p "$INCOMING/$DESIGN".{csv,manifest.json,validation.json} \
  "$CATALOG/"

cp -p "$CATALOG/$DESIGN".{csv,manifest.json,validation.json} \
  "$DEST_DESIGN/"
```

Verifikasi bahwa dua salinan benar-benar identik:

```bash
for EXT in csv manifest.json validation.json; do
  cmp "$CATALOG/$DESIGN.$EXT" \
      "$DEST_DESIGN/$DESIGN.$EXT" || exit 1
done
echo "DESIGN_BUNDLE_IDENTICAL"
```

Ulangi tahap A–C dengan pasangan `CASE`–`TAG`–`DESIGN` pada tabel untuk
gadolinia dan erbia serta hostname server sumber masing-masing. Jangan lanjut
ke statepoint audit jika transfer checksum atau `cmp` gagal.

`sampling_config.json` tetap berada di `01_openmc/results/`; validator akan
mencocokkan `design_id` dan `poison_type` dari file tersebut terhadap manifest
di `00_design/` serta menghitung ulang SHA-256 design CSV.

### 5.2 Log sumber

Log juga harus ditransfer dari server sumber; folder tujuan tidak membuat atau
menemukannya otomatis. Log bukan input numerik training dan ketiadaannya tidak
mengubah CSV/statepoint, tetapi log diperlukan untuk membuktikan urutan slice,
resume/rerun, error, exit status, dan versi environment saat investigasi.

Lakukan transfer setelah proses sumber benar-benar selesai agar file log tidak
berubah ketika checksum dibandingkan. Di server sumber, cari dahulu kandidat
log tanpa menelusuri ribuan folder sampel:

```bash
SOURCE_PROJECT=/absolute/path/to/old/project
SOURCE_CAMPAIGN=$SOURCE_PROJECT/campaign_results/<TAG>
SOURCE_RUNS=$SOURCE_CAMPAIGN/01_openmc/results

find "$SOURCE_PROJECT" -maxdepth 1 -type f \
  \( -name '*.log' -o -name 'nohup.out' -o -name '*.pid' \) -print

find "$SOURCE_CAMPAIGN/09_logs" -maxdepth 2 -type f -print 2>/dev/null

find "$SOURCE_RUNS" -maxdepth 1 -type f \
  \( -name '*.log' -o -name 'nohup.out' -o -name '*.pid' \) -print
```

Jangan memakai `find` rekursif untuk `*.out` di seluruh `results/`, karena
`tallies.out` per sampel sudah ikut payload statepoint dan dapat menghasilkan
ribuan duplikasi.

Pada server pusat, simpan log menurut asalnya:

```text
campaign_results/<TAG>/09_logs/source_run/
├── canonical_09_logs/
├── project_root/
└── runs_root/
```

Contoh kasus `none`, dijalankan di server pusat:

```bash
REMOTE=USER@SERVER_NONE
TAG=none_direct_n2000
SOURCE_PROJECT=/absolute/path/to/old/project
SOURCE_CAMPAIGN=$SOURCE_PROJECT/campaign_results/$TAG
SOURCE_RUNS=$SOURCE_CAMPAIGN/01_openmc/results
DEST_LOG="$PROJECT/campaign_results/$TAG/09_logs/source_run"

mkdir -p "$DEST_LOG"/{canonical_09_logs,project_root,runs_root}

{
  ssh "$REMOTE" "find '$SOURCE_PROJECT' -maxdepth 1 -type f \
    \( -name '*.log' -o -name 'nohup.out' -o -name '*.pid' \) -print"
  ssh "$REMOTE" "find '$SOURCE_CAMPAIGN/09_logs' -maxdepth 2 \
    -type f -print 2>/dev/null"
  ssh "$REMOTE" "find '$SOURCE_RUNS' -maxdepth 1 -type f \
    \( -name '*.log' -o -name 'nohup.out' -o -name '*.pid' \) -print"
} > "$DEST_LOG/source_log_inventory.txt"

# Jika canonical 09_logs tersedia, transfer seluruh isinya.
rsync -a --info=progress2 \
  "$REMOTE:$SOURCE_CAMPAIGN/09_logs/" \
  "$DEST_LOG/canonical_09_logs/"

# Transfer loose log dengan nama sebenarnya; contoh berikut harus disesuaikan
# dengan hasil perintah find di server sumber.
rsync -a --info=progress2 \
  "$REMOTE:$SOURCE_PROJECT/none_direct_n2000.log" \
  "$REMOTE:$SOURCE_PROJECT/none_slice2.log" \
  "$DEST_LOG/project_root/"
```

Jika suatu direktori atau nama log tidak ada, jangan menyalin contoh secara
literal. Gunakan hanya path yang ditemukan pada inventaris sumber. Log
postprocess yang berada di root `results/` disalin dengan pola yang sama ke
`$DEST_LOG/runs_root/`.

Verifikasi direktori canonical setelah transfer:

```bash
rsync -acn --itemize-changes \
  "$REMOTE:$SOURCE_CAMPAIGN/09_logs/" \
  "$DEST_LOG/canonical_09_logs/"
```

Tidak adanya daftar perubahan berarti file sumber dan tujuan identik menurut
checksum. Untuk loose logs, ulangi `rsync -acn` dengan daftar file yang sama
seperti saat transfer. File `source_log_inventory.txt` di atas mencatat daftar
log yang ditemukan pada saat ingest; ketiadaan log penting harus diberi catatan
manual, bukan ditutup-tutupi dengan membuat file kosong pengganti.

## 6. Verifikasi checksum dan orkestrasi Langkah 6–8

### 6.1 Satu command untuk ketiga campaign — direkomendasikan

Setelah transfer ketiga campaign selesai, jangan mengulang `--case`, tag, atau
path direktori. `process_centralized_campaigns.py` mengetahui tiga tag kanonik
dan menemukan manifest berdasarkan field `case` di dalam JSON. Nama file
manifest boleh berbeda dari contoh dokumentasi.

Aktifkan environment OpenMC, periksa dahulu status bukti yang sudah tersedia,
dan tampilkan seluruh command tanpa menjalankannya:

```bash
cd 20260831-surrogate_flexBP_hybridLHS_calibrated_pub
conda activate openmc-env

python3 process_centralized_campaigns.py --status
python3 process_centralized_campaigns.py --resume --dry-run
```

Dry-run tetap dapat digunakan ketika transfer baru selesai sebagian. Case
yang manifestnya belum tersedia ditampilkan sebagai `BLOCKED` dan dicatat
`blocked_missing_manifest`, bukan menghasilkan traceback. Ini hanya perilaku
preview: eksekusi aktual tetap berhenti sebelum verify bila manifest hilang.
Dengan `--resume`, manifest duplikat pada case yang bukti verifikasinya sudah
PASS tidak menghambat preview atau run karena tidak dibaca kembali. Duplikasi
pada case yang masih harus diverifikasi tetap ditolak sebagai ambiguitas.

Jalankan seluruh Langkah 6–8 sebagai satu job tahan-putus:

```bash
mkdir -p centralization_runs

nohup python3 -u process_centralized_campaigns.py --resume \
  > centralization_runs/steps_6_8.log 2>&1 < /dev/null &

echo $! > centralization_runs/steps_6_8.pid
cat centralization_runs/steps_6_8.pid
```

Urutan gate dibuat stage-major agar tidak ada campaign yang masuk audit deep
sebelum checksum dan basic audit ketiganya selesai:

```text
verify      : none -> gadolinia -> erbia
basic       : none -> gadolinia -> erbia
deep        : none -> gadolinia -> erbia
postprocess : none -> gadolinia -> erbia
```

Pantau parent job dan status bukti dari shell lain:

```bash
tail -f centralization_runs/steps_6_8.log
python3 process_centralized_campaigns.py --status
```

Detail tiap subprocess disimpan terpisah agar mudah ditelusuri:

```text
campaign_results/<TAG>/09_logs/centralized_steps_6_8/
├── 06_verify.log
├── 07a_basic.log
├── 07b_deep.log
└── 08_postprocess.log
```

Pipeline bersifat fail-fast. Jika satu gate gagal, lihat log case/stage tersebut,
perbaiki penyebabnya, kemudian jalankan kembali command `nohup` yang sama.
`--resume` tidak hanya membaca status lama: stage dilewati hanya jika report
JSON masih menyatakan PASS atau cakupan CSV postprocess masih lengkap. Hasil
`transfer_results` dari Langkah 4 yang telah terverifikasi juga dikenali,
sehingga checksum tidak dihitung ulang tanpa alasan.

Untuk menjalankan subset tertentu pada semua campaign, misalnya hanya audit
deep, gunakan:

```bash
nohup python3 -u process_centralized_campaigns.py \
  --stage deep --resume \
  > centralization_runs/deep_only.log 2>&1 < /dev/null &
```

Default konservatif adalah `verify-jobs=2`, `basic-jobs=8`, dan `deep-jobs=4`.
Nilai dapat diubah sekali untuk ketiga campaign melalui `--verify-jobs`,
`--basic-jobs`, dan `--deep-jobs` tanpa menyentuh path case.

### 6.2 Command checksum manual — fallback/debugging

Setelah `rsync` selesai:

```bash
python3 openmc_transfer_manifest.py verify \
  --runs-dir campaign_results/none_direct_n2000/01_openmc/results \
  --manifest transfer_manifests/none.json \
  --jobs 2 \
  --report campaign_results/none_direct_n2000/01_openmc/statepoint_audit/transfer_verification.json
```

Command manual ini harus diulangi untuk gadolinia dan erbia. Jangan memakai `--strict-extra` setelah
post-processing baru menghasilkan file tambahan; gunakan opsi tersebut hanya
segera setelah ingest bersih.

## 7. Audit basic dan deep — detail/manual fallback

Audit basic tidak memerlukan OpenMC dan mendeteksi folder hilang, file kosong,
XML rusak, signature HDF5 salah, serta setting tidak cocok:

```bash
python3 validate_centralized_openmc.py \
  --case none \
  --runs-dir campaign_results/none_direct_n2000/01_openmc/results \
  --output-dir campaign_results/none_direct_n2000/01_openmc/statepoint_audit/basic \
  --expected-samples 2000 --check-level basic --jobs 8
```

Audit deep membuka seluruh statepoint dengan OpenMC, mencocokkan `k_eff`,
memeriksa 800 entropy/`k_generation`, dan memastikan sembilan tally produksi:

```bash
nohup python3 validate_centralized_openmc.py \
  --case none \
  --runs-dir campaign_results/none_direct_n2000/01_openmc/results \
  --output-dir campaign_results/none_direct_n2000/01_openmc/statepoint_audit/deep \
  --expected-samples 2000 --check-level deep --jobs 4 \
  > campaign_results/none_direct_n2000/09_logs/statepoint_deep_audit.log \
  2>&1 < /dev/null &
```

Gunakan `jobs=2–4` untuk deep audit karena bottleneck utamanya disk/HDF5, bukan
CPU. Exit code 0 dan `passed=true` pada JSON wajib sebelum analisis ilmiah.
Keluaran audit adalah `statepoint_inventory.csv`,
`statepoint_validation_report.json`, dan `statepoint_validation_report.md`.

CSV `lhs_sensitivity_results_postprocessed.csv` dan
`axial_power_shapes_postprocessed.csv` adalah **keluaran turunan Langkah 8**.
Sebelum Langkah 8, file yang hilang atau baru mencakup beberapa statepoint
dicatat pada `warnings`, bukan `global_failures`; raw CSV, 2.000 direktori,
XML/HDF5, settings, design identity, dan tally tetap menjadi gate wajib.
Setelah Langkah 8, pipeline menerapkan gate ketat tersendiri: tepat 2.000
iterasi postprocess sukses dan 82.000 baris aksial. Untuk audit manual ketat
setelah postprocess, tambahkan `--require-complete-postprocessing`.

## 8. Post-processing dan plotting — detail/manual fallback

Postprocess massal seluruh statepoint tanpa membuat ribuan gambar:

```bash
python3 postprocess_statepoints.py \
  --poison-type none \
  --runs-dir campaign_results/none_direct_n2000/01_openmc/results \
  --plots-dir campaign_results/none_direct_n2000/01_openmc/plots \
  --plots none --spectrum-plots none --physics-plots none
```

Command tersebut adalah ekuivalen manual untuk satu case. Orchestrator Bagian
6.1 menjalankannya otomatis untuk ketiga campaign dan menolak status selesai
bila bukan 2.000 iterasi sukses serta 82.000 baris aksial per campaign.

Gunakan statepoint lengkap untuk dua tingkat analisis:

1. Audit seluruh 6.000 sampel: entropy plateau, slope akhir inactive,
   `k_generation`, tally availability, relative error, dan outlier.
2. Plot rinci: `nominal-nearest`, matched/nearest-input, median, bounding QoI,
   atau outlier yang dipilih melalui aturan eksplisit.

Jangan otomatis membuat plot resolusi publikasi untuk seluruh 6.000 sampel.
Pilih sampel dengan `select_openmc_publication_samples.py`, ekstrak tabel kecil
menggunakan `extract_openmc_publication_data.py`, lalu bangun plot memakai
`publication.build_openmc_physics`.

## 9. Analisis baru dan pemisahan hasil lama

Urutan aktif setelah semua audit lulus:

```text
02_lhs_analysis  -> analisis LHS baru
03_surrogate     -> GP/PCE dan CV OOF baru
04_validation    -> robustness/learning curve/holdout baru
05_uq            -> mean_only dan calibrated predictive uncertainty
06_sa            -> Morris/Sobol/HSIC/metode tambahan
07_reliability   -> hanya QoI yang lolos accuracy + calibration gate
08_report        -> visualisasi terpadu
publication      -> Paper 1 dan Paper 2
```

Hasil sebelum calibration-aware workflow disimpan, jika diperlukan, di
`legacy_outputs_20260727/`; jangan disalin ke direktori aktif di atas.

## 10. Kriteria selesai

Centralization selesai hanya jika tiga manifest transfer lulus SHA-256;
masing-masing campaign mempunyai 2.000 iterasi sukses, folder sampel, dan
statepoint; tidak ada file nol byte; basic/deep audit lulus; design ID dan
poison type konsisten; setting 30.000/160/40/5 terkonfirmasi; dan data server
sumber belum dihapus sebelum seluruh bukti ini tersimpan.
