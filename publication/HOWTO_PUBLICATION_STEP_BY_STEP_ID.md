<!-- Last updated: 2026-10-14 05:10:22 WIB -->
# Panduan publikasi langkah demi langkah — Bahasa Indonesia

Documentation revision: 20261014-publication-step-by-step-v2

Pasangan dokumen ini: [English version](HOWTO_PUBLICATION_STEP_BY_STEP_EN.md).
Panduan ringkas sebelumnya tetap tersedia di [HOWTO lama](HOWTO_PUBLICATION_ID.md).
Jika panduan ini diperbarui, perbarui versi ID dan EN bersama-sama, termasuk
revision, perintah, nama folder, dan makna penjelasannya.

## 1. Tujuan dan titik awal

Panduan ini mengubah hasil penelitian yang **sudah tersedia** menjadi gambar,
tabel, paket perbandingan, dan bahan penulisan Paper 1/Paper 2. Ini bukan
petunjuk memulai simulasi baru. Untuk init, import/prepare, audit dan review
reuse, gunakan [README project](../README.md) terlebih dahulu.

Asumsi jalur utama: hasil none, gadolinia, dan erbia sudah berada atau dapat
diakses pada satu komputer/server. Salinan lokal maupun symlink boleh digunakan
sesuai aturan reuse project. Jangan menulis melalui symlink hasil lama.

Tidak perlu mengulang OpenMC atau training hanya untuk menggabungkan hasil
publikasi yang masih kompatibel. Akan tetapi, compare melakukan evaluasi
surrogate baru dan physics membaca statepoint; keduanya bukan sekadar menyalin file.

| Perintah | Pekerjaan | Bukan pekerjaan perintah ini |
|---|---|---|
| `workflow compare` | Perbandingan surrogate pada input yang dipasangkan | Run pasangan OpenMC baru |
| `workflow analyze --phase report` | Laporan/visualisasi analisis per campaign | Training ulang |
| `workflow physics` | Ekstraksi statepoint representatif dan plot fisika | Run OpenMC baru |
| `workflow publish` | Paket publikasi dan paper_context | Menulis manuskrip final |

Paper 1 berfokus pada metodologi: reference none dan demonstrasi none–gadolinia.
Paper 2 berfokus pada efektivitas absorber: none–gadolinia–erbia, dalam cakupan
BOL dan kriteria kebutuhan yang sama. Hasil ini bukan evaluasi depletion, SDM,
atau sertifikasi keselamatan.

## 2. Masuk ke root project dan aktifkan environment

Contoh lokasi server berikut perlu disesuaikan jika project berada di tempat lain:

```bash
cd ~/pnbp/20260911-surrogate_flexBP_reliability_pub
```

Aktifkan environment yang sudah digunakan untuk analisis. Jika memakai conda
dengan nama yang digunakan di laptop:

```bash
conda activate openmc-env
```

Jika server menggunakan virtualenv/openmc_env, gunakan cara aktivasi server
tersebut, bukan memaksakan nama conda di atas. Physics memerlukan Python yang
dapat mengimpor OpenMC beserta dependensi ekstraksinya.

Root project berisi README.md, config/, workflow/, publication/, surrogate/,
dan campaign_results/. Jangan menjalankan contoh ini dari dalam publication/.
Lokasi campaign dibaca dari `config/campaigns.json`: tidak perlu NONE_ROOT,
GD_ROOT, atau ER_ROOT di shell. Nama tag pada contoh berikut adalah nama standar;
sesuaikan path perintah langsung jika tag dalam konfigurasi Anda berbeda.

## 3. Periksa kesiapan hasil

```bash
python3 -m workflow status
```

Ini menampilkan status tersimpan, bukan audit ulang seluruh isi. Untuk hasil
lama/import, pastikan audit dan review reuse yang diminta README telah selesai.
`needs_review` memerlukan pemeriksaan; jangan menyetujuinya hanya agar proses lanjut.

Sumber bukti per campaign:

| Bagian | Isi yang diperlukan |
|---|---|
| `00_design/` | Desain dan metadata sampling |
| `01_openmc/` | CSV hasil/postprocessed, sampling config, statepoint untuk physics |
| `03_surrogate/models/` | Model GP/PCE dan training manifest |
| `03_surrogate/cv/` | Prediksi OOF, metrik CV, diagnostik kalibrasi |
| `04_validation/` | Learning curve, repeated CV, batch holdout |
| `05_uq/mean_only/` | Hasil UQ untuk paket utama |
| `05_uq/with_gp_uncertainty/` | Hasil tambahan Mode B jika telah dihitung |
| `06_sa/` | Hasil Morris, Sobol, metode tambahan, HSIC |
| `07_reliability/` | Hasil atau status reliability |

Reliability blocked/failed bukan angka probabilitas nol. Draft dapat membahas
keterbatasan tersebut. Mode B tidak harus tersedia untuk semua QoI agar paket
mean-only dapat disusun. Bukti wajib lain yang hilang dapat menghentikan generator.

Lanjut jika identitas campaign, lokasi, dan kompatibilitas hasil telah jelas.
Tidak perlu menjalankan init/import lagi jika project sudah dikonfigurasi.

## 4. Hitung perbandingan antar-campaign

```bash
python3 -m workflow compare --dry-run
python3 -m workflow compare
```

Dry-run menunjukkan rencana saja. Run sebenarnya menggunakan model pada input
fabrikasi bersama (matched_input), mengikuti kebijakan dalam konfigurasi.
Ini membantu memisahkan pengaruh absorber dari variasi input yang tidak dipasangkan.

Untuk ketiga campaign, periksa `comparison.json` di:

```text
comparison_results/none_gadolinia/
comparison_results/none_gadolinia_erbia/
```

Lihat status, quality gate dan interpretasi provisional; folder terbentuk belum
berarti seluruh hasil dapat digunakan untuk reliability. Jika gagal, periksa
error pada `workflow_runs/compare_latest.json` sebelum menganggap perbandingan lengkap.

## 5. Perbarui laporan analisis per campaign

```bash
python3 -m workflow analyze --phase report --resume
```

Report menghimpun bukti analisis ke `08_report/` tiap campaign. Ini berbeda dari
paket publikasi yang disusun per paper. Resume dapat melewati pekerjaan yang
masih dinilai valid. Periksa status/log bila report gagal; jangan melatih ulang
model hanya karena satu gambar tidak dapat dibuat.

## 6. Buat gambar reactor physics

```bash
python3 -m workflow physics --dry-run
python3 -m workflow physics
```

Physics memilih sampel nominal-nearest dari CSV, membaca folder sampel tersebut,
mengekstrak data, lalu menghasilkan gambar. Tidak ada OpenMC run baru.
Dry-run masih dapat mendeteksi folder sampel terpilih yang tidak tersedia.

Jika statepoint terpilih belum ada, transfer folder sampel yang disebutkan dari
server sumber beserta file pendukung yang diperlukan ekstraktor, lalu ulangi.
Jangan mengganti sampel diam-diam dengan statepoint lain yang kebetulan tersedia.

Hasilnya:

```text
publication_results/openmc_data/sample_selection.json
publication_results/openmc_data/<case>/
publication_results/paper_1_methodology/04_reactor_physics/
publication_results/paper_2_application/04_reactor_physics/
```

Manifest ekstraksi bernama `openmc_publication_data_manifest.json`. Periksa juga
`workflow_runs/physics_latest.json`. Grafik bergantung pada tally yang tersedia;
ketiadaan tally bukan nilai nol. Nominal-nearest adalah perbandingan contoh
representatif campaign_level, **bukan matched_input**: input sampel antar-case
belum tentu identik. Cantumkan keterbatasan ini dalam caption/pembahasan.

## 7. Buat paket utama Paper 1 dan Paper 2

```bash
python3 -m workflow publish --paper both --dry-run
```

Periksa root sumber dan output. Dry-run belum membuat gambar, tabel, atau context.
Jika benar, jalankan melalui nohup agar tidak bergantung pada koneksi terminal:

```bash
mkdir -p workflow_runs/logs
nohup python3 -u -m workflow publish --paper both \
  > workflow_runs/logs/publication.log 2>&1 < /dev/null &
```

```bash
tail -f workflow_runs/logs/publication.log
```

Ctrl+C pada tail hanya menghentikan tampilan log, bukan proses nohup.
Tunggu proses selesai sebelum memeriksa/menyalin paket sebagai hasil final.
Periksa `workflow_runs/publish_latest.json` dan log generator individual
`workflow_runs/logs/publication_*.log`. Beberapa generator bisa berhasil sementara
yang lain gagal. Log utama di atas ditimpa saat command diulang; arsipkan atau
ganti nama log bila ingin mempertahankan riwayatnya. Jangan menjalankan dua
generator bersamaan ke direktori tujuan yang sama.

Publish memanggil build_publication, build_two_case_methodology,
build_three_case_comparison, build_paper_context, dan penyusunan bukti reliability.
Physics tetap dijalankan melalui langkah 6, bukan otomatis oleh publish.

## 8. Buka hasil berdasarkan paper, bukan berdasarkan nama script

```text
publication_results/
├── paper_1_methodology/
│   ├── 01_reference_none/
│   ├── 02_two_case_none_gadolinia/
│   ├── 03_reliability_screening/
│   └── 04_reactor_physics/
├── paper_2_application/
│   ├── 01_individual_cases/
│   │   ├── none/
│   │   ├── gadolinia/
│   │   └── erbia/
│   ├── 02_three_case_comparison/
│   ├── 03_reliability_screening/
│   └── 04_reactor_physics/
├── openmc_data/
└── paper_context/
```

Paper 1: mulai dari validasi none, kemudian perbandingan dua case untuk
mendemonstrasikan metode. Paper 2: mulai dari hasil individual, lalu tiga-case
untuk menjelaskan efektivitas absorber dan trade-off. Paket utama memisahkan
figures/main, figures/supplementary, dan tables jika dihasilkan generator terkait.
Tidak semua gambar perlu masuk badan utama paper.

PNG digunakan untuk inspeksi/pratinjau; PDF vektor dapat digunakan untuk tata
letak sesuai kebutuhan jurnal. Tetap periksa ukuran teks dan kualitas render.

## 9. Buat paket tambahan UQ Mode B tanpa menimpa paket utama

Paket utama memakai `05_uq/mean_only/`. Mode B harus sudah dihitung dan memiliki
`uq_manifest.json`; command di bawah hanya membuat publikasi dari hasil tersebut.

```bash
python3 -m publication.build_publication \
  --models-dir campaign_results/none_direct_n2000/03_surrogate/models \
  --cv-dir campaign_results/none_direct_n2000/03_surrogate/cv \
  --uq-dir campaign_results/none_direct_n2000/05_uq/with_gp_uncertainty \
  --output-dir publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/none \
  --allow-epistemic-uq
```

Ini contoh satu campaign dan paket tambahan, bukan paket lengkap tiga campaign.
Untuk case lain, ubah path sumber dan tujuan bersama-sama. Opsi tersebut mengizinkan
pembacaan mode UQ ini, bukan meluluskan kalibrasi. Jangan hanya menambahkan opsi
tanpa mengganti output-dir. Jangan menyebut seluruh predictive uncertainty sebagai
epistemik murni bila model memakai WhiteKernel. Reliability project saat ini
menggunakan fixed GP mean, bukan posterior reliability dari Mode B.

### 9.1. Paket Mode B individual untuk Paper 1

Jalankan dari root project setelah hasil Mode B beserta uq_manifest.json tersedia
untuk none dan gadolinia. Command ini hanya membuat gambar/tabel dari hasil UQ
existing, bukan menjalankan UQ atau OpenMC ulang.

```bash
for TAG in \
  none_direct_n2000 \
  gadolinia_10wt_direct_n2000
do
  CASE="${TAG%%_*}"
  ROOT="campaign_results/$TAG"

  python3 -m publication.build_publication \
    --models-dir "$ROOT/03_surrogate/models" \
    --cv-dir "$ROOT/03_surrogate/cv" \
    --uq-dir "$ROOT/05_uq/with_gp_uncertainty" \
    --output-dir "publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/$CASE" \
    --allow-epistemic-uq \
    || break
done
```

Hasil masing-masing case berada di
publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/<case>/.

### 9.2. Paket Mode B individual untuk Paper 2

Gunakan loop berikut untuk ketiga campaign. Pastikan tag sesuai konfigurasi Anda.

```bash
for TAG in \
  none_direct_n2000 \
  gadolinia_10wt_direct_n2000 \
  erbia_10wt_direct_n2000
do
  CASE="${TAG%%_*}"
  ROOT="campaign_results/$TAG"

  python3 -m publication.build_publication \
    --models-dir "$ROOT/03_surrogate/models" \
    --cv-dir "$ROOT/03_surrogate/cv" \
    --uq-dir "$ROOT/05_uq/with_gp_uncertainty" \
    --output-dir "publication_results/paper_2_application/05_uq_with_gp_uncertainty/$CASE" \
    --allow-epistemic-uq \
    || break
done
```

Hasil masing-masing case berada di
publication_results/paper_2_application/05_uq_with_gp_uncertainty/<case>/.
Kedua loop berhenti pada kegagalan pertama agar error diperiksa. Keberhasilan
pembuatan gambar tidak berarti model lolos gate; --allow-epistemic-uq bukan
pengesampingan quality gate. Pertahankan label provisional jika relevan.

**Kedua loop menghasilkan paket individual, bukan figur gabungan antar-case
atau perbandingan mean-only versus Mode B.** Folder berbeda menjaga paket utama
mean-only tetap utuh. Jangan jalankan ulang ke folder hasil final tanpa meninjau
artefak yang akan diperbarui.

### 9.3. Smoke test figur gabungan dua/tiga campaign — mean-only

Generator perbandingan saat ini membaca 05_uq/mean_only dan memeriksa mode UQ.
Belum ada opsi untuk menumpuk mean-only dan Mode B dalam figur perbandingan
antar-campaign. Jangan mengarahkan generator ini ke Mode B atau mengganti manifest
untuk melewati pemeriksaan. Dukungan itu memerlukan perubahan kode terpisah.

Command berikut menguji apakah tool yang ada menghasilkan figur perbandingan
**mean-only**. Gunakan QoI yang bukti CV terkininya lolos gate pada case terkait;
contoh mengikuti hasil terakhir yang dibahas, bukan jaminan status di server.
Tidak digunakan --include-conditional atau override gate. Jumlah matched samples
1000 dan bootstrap 100 diperkecil untuk uji teknis, bukan hasil final publikasi.

Paper 1 — none dan gadolinia, k_eff:

```bash
python3 -m publication.build_two_case_methodology \
  --case-a-root campaign_results/none_direct_n2000 \
  --case-b-root campaign_results/gadolinia_10wt_direct_n2000 \
  --outputs k_eff \
  --matched-samples 1000 \
  --bootstrap-resamples 100 \
  --bootstrap-max-points 500 \
  --output-dir publication_results/smoke_tests/paper_1_none_gadolinia
```

Paper 2 — none, gadolinia, erbia, dua QoI leakage:

```bash
python3 -m publication.build_three_case_comparison \
  --none-root campaign_results/none_direct_n2000 \
  --gadolinia-root campaign_results/gadolinia_10wt_direct_n2000 \
  --erbia-root campaign_results/erbia_10wt_direct_n2000 \
  --outputs leakage_total_per_source radial_leakage_fraction \
  --matched-samples 1000 \
  --bootstrap-resamples 100 \
  --bootstrap-max-points 500 \
  --output-dir publication_results/smoke_tests/paper_2_three_campaigns
```

Periksa gambar yang dihasilkan:

```bash
find publication_results/smoke_tests \
  -type f \( -name '*.png' -o -name '*.pdf' \)
```

Cari nama dasar fig_two_case_campaign_cdf dan fig_three_case_campaign_cdf.
Buka PNG/PDF dan periksa jumlah case, QoI, kurva, legenda, dan label. Periksa pula
log serta manifest perbandingan; keberadaan file saja belum membuktikan run sukses.
Folder smoke_tests terpisah dari paket utama. Sampling yang lebih kecil tidak
mengurangi CSV UQ existing dan tidak menjamin semua bagian generator berjalan cepat.
Untuk analisis final, gunakan konfigurasi produksi yang telah disetujui, evaluasi
kestabilan sampling/bootstrap, dan tulis ke folder final yang berbeda.

## 10. Checklist sebelum memakai artefak dalam manuskrip

- Nama case, QoI, satuan, jumlah sampel dan konfigurasi sesuai data run sebenarnya.
- Learning curve bersumber dari validasi, bukan satu fitting model final.
- Mode UQ dan makna interval dijelaskan; interval kuantil bukan CI untuk mean/Pf.
- SA mencantumkan metode dan sumber raw/surrogate; jangan menyamakan skala indeks.
- QoI prioritas k_eff, max_ppf, pin_ppf, axial_ppf, total_ppf_fq tetap dibahas
  meskipun provisional; conditional/rejected tidak disulap menjadi validated.
- Reliability blocked/failed tidak diganti nol; complete bukan pernyataan aman.
- Caption physics mencatat sampel representatif dan dasar perbandingannya.
- Sumbu, legenda, panel, caption berbahasa Inggris, dan angka terbaca.

```bash
python3 -m workflow index
```

Buka `RESULTS_INDEX.csv` untuk mencari lokasi artefak. Indeks bukan audit validitas
ilmiah. Jika angka atau status berubah, regenerasi paket/context yang terdampak;
jangan hanya mengubah teks manuskrip sementara tabel masih versi lama.

## 11. Gunakan paper_context untuk penulisan

Context lengkap dibuat saat tiga root tersedia. Periksa README, warning, dan
`context_manifest.json` di `publication_results/paper_context/`.

| Bahan | Fungsi |
|---|---|
| `common/METHODOLOGY_MASTER.md` | Uraian metode bersama |
| `common/QUALITY_GATE_SUMMARY.csv` | Kualitas per campaign/QoI |
| `common/VALIDATION_AND_CALIBRATION.md` | Bukti evaluasi |
| Folder paper: `CLAIM_EVIDENCE_MATRIX.csv` | Hubungan klaim dan bukti |
| Folder paper: `FIGURE_TABLE_CATALOG.csv` | Rencana gambar/tabel |

Untuk Paper 1 gunakan common dan paper_1_methodology; untuk Paper 2 gunakan common
dan paper_2_application. Unggah file individual yang relevan beserta gambar/tabel
ke ruang penulisan yang terpisah. Pastikan file benar-benar terbaca, bukan
mengasumsikan hierarki folder ikut terbaca.

Minta draft membedakan hasil accepted, provisional, missing/failed, asumsi, dan
tindak lanjut. Verifikasi referensi, angka dan interpretasi sebelum dipakai.
Context bukan manuskrip final. Ketiadaan source commit merupakan keterbatasan
provenance opsional, bukan otomatis pembatal hasil numerik; jangan mengklaim
kesamaan source historis yang tidak dapat dibuktikan.

## 12. Jika data masih tersebar di server berbeda

Di server none, buat reference Paper 1:

```bash
python3 -m workflow --cases none publish --paper 1
```

Di server gadolinia, contoh paket individual Paper 2:

```bash
python3 -m workflow --cases gadolinia publish --paper 2
```

Untuk erbia gunakan opsi case erbia. Setelah data analisis dikumpulkan dan root
dikonfigurasi di server pusat, jalankan langkah 3–11. Menyalin gambar saja tidak
cukup untuk generator comparison/context: sumber model, CV, validasi, UQ, SA,
metadata, dan bukti lain yang diminta harus tersedia. Statepoint diperlukan
khusus untuk ekstraksi physics. Tidak perlu rerun OpenMC hanya untuk sentralisasi.

## 13. Bila ada masalah

| Gejala | Pemeriksaan pertama / tindakan |
|---|---|
| needs_review | Review audit reuse; jangan bypass tanpa memeriksa bukti |
| campaign_manifest hilang | Periksa konfigurasi dan prosedur import/prepare README |
| physics: sampel tidak tersedia | Transfer sampel yang dipilih, bukan sampel acak lain |
| Plot learning curve hilang | Periksa tabel/plot di 04_validation dan log generator |
| Mode UQ tidak cocok | Periksa uq_manifest dan pilih output-dir terpisah |
| Sebagian paket ada tetapi command gagal | Periksa publish_latest.json dan log individual |
| Reliability blocked | Cantumkan keterbatasan; jangan isi probabilitas buatan |
| Context tidak lengkap | Baca warning, lengkapi bukti; incomplete bukan validated |

Detail metode: [kalibrasi](../docs/CALIBRATION_METHOD.md),
[reliability](../docs/RELIABILITY_METHOD.md),
[reactor physics](../docs/OPENMC_PUBLICATION_METHOD.md), dan
[paper context](../docs/publication/PAPER_CONTEXT_METHOD.md).

Urutan praktis: **review data → compare → report → physics → publish →
inspeksi artefak/context → penulisan → review ilmiah dan submission**.
