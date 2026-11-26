<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# HOWTO publikasi — Bahasa Indonesia

Documentation revision: 20260911-streamlined-v2

## 1. Prasyarat dan scope

Jalankan dari root project. Selesaikan init, import/prepare, audit dan review
seperti README. Semua lokasi dibaca dari config/campaigns.json; tidak
diperlukan variabel ROOT shell. Periksa metadata dataset, design, sampling,
training/CV, kedua mode UQ, serta SA sebelum membangun paket.

Publikasi draft memprioritaskan k_eff, max_ppf, pin_ppf, axial_ppf,
total_ppf_fq. QoI yang conditional/rejected tetap dibahas sebagai provisional;
jangan mengubah quality gate untuk meloloskannya. Global quality tidak menjamin
akurasi dekat limit state. Reliability blocked/failed tetap merupakan
keterbatasan yang harus ditulis, bukan alasan mengarang hasil.

Paper 1: validasi metodologi dengan reference none, kemudian none–gadolinia.
Paper 2: efektivitas/robustness absorber untuk tiga case BOL dengan
criterion kebutuhan yang sama. Bukan evaluasi depletion, SDM, atau operasi
seluruh siklus. Lihat docs/RELIABILITY_METHOD.md.

## 2. Jalur centralized (atau setelah data standalone digabung)

```bash
python3 -m workflow status
python3 -m workflow compare
python3 -m workflow analyze --phase report --resume
python3 -m workflow physics --dry-run
python3 -m workflow physics
python3 -m workflow publish --paper both --dry-run
mkdir -p workflow_runs/logs
nohup python3 -u -m workflow publish --paper both \
  > workflow_runs/logs/publication.log 2>&1 < /dev/null &
```

Tunggu proses nohup selesai, periksa publication.log dan manifest. Perintah
compare menghasilkan none_gadolinia serta none_gadolinia_erbia. Physics
membaca statepoint nominal-nearest yang tersedia; tidak menjalankan OpenMC.
Jika tidak tersedia, unduh statepoint terpilih atau catat kebutuhan plot;
jangan mengganti sampel diam-diam. Nominal-nearest adalah campaign_level,
bukan matched_input.

## 3. Dua mode UQ: jangan overwrite

Hasil utama memakai 05_uq/mean_only untuk membandingkan variasi input pada
mean surrogate. with_gp_uncertainty hanya QoI yang eligible secara kalibrasi.
Untuk bundle pendukung epistemik gunakan folder berbeda, contoh satu case:

```bash
python3 -m publication.build_publication \
  --models-dir campaign_results/none_direct_n2000/03_surrogate/models \
  --cv-dir campaign_results/none_direct_n2000/03_surrogate/cv \
  --uq-dir campaign_results/none_direct_n2000/05_uq/with_gp_uncertainty \
  --output-dir publication_results/paper_1_methodology/05_uq_with_gp_uncertainty/none \
  --allow-epistemic-uq
```

Jangan hanya menambahkan --allow-epistemic-uq tanpa mengubah output-dir.
Bundle ini tambahan, bukan pengganti bundle utama. Metadata mode harus
tersedia pada uq_manifest.json. Inferensi reliability kini memakai fixed
predictive mean dan interval sampling MC; bukan posterior reliability GP.
Kelayakan memakai global_reliability_eligible dan diagnostik pada
docs/CALIBRATION_METHOD.md.

## 4. Struktur dan pemeriksaan output

- publication_results/paper_1_methodology/01_reference_none/
- publication_results/paper_1_methodology/02_two_case_none_gadolinia/
- publication_results/paper_2_application/01_individual_cases/<case>/
- publication_results/paper_2_application/02_three_case_comparison/
- Masing-masing paper: 03_reliability_screening/ dan 04_reactor_physics/.
- publication_results/openmc_data/<case>/ berisi tabel kecil hasil ekstraksi
  dan openmc_publication_data_manifest.json.
- publication_results/paper_context/{common,paper_1_methodology,paper_2_application}/.
- RESULTS_INDEX.csv serta paper_1_artifact_index.csv/paper_2_artifact_index.csv.

Generator menyediakan PNG resolusi publikasi dan PDF vektor sesuai style;
caption/label gambar dalam bahasa Inggris. Periksa secara visual rentang
sumbu, unit, label case, interval, sumber data dan status provisional.
Learning curve berasal dari 04_validation/plots/learning_curve dan tabel
validation, bukan dari satu training final. SA mencakup Morris, Sobol,
Borgonovo delta, PAWN, RBD-FAST, RSA dan HSIC; jangan menyamakan skala metrik.

## 5. Standalone dan penulisan naskah

`python3 -m workflow --cases none publish --paper 1` membuat reference
satu-case. `--cases gadolinia publish --paper 2` membuat paket individual.
Perbandingan dan konteks lengkap dibangun setelah ketiga case terpusat.
Tidak perlu membangun ulang OpenMC/training hanya untuk menggabungkan bukti.

```bash
python3 -m workflow index
python3 -m workflow status
python3 -m publication.check_howto_sync
```

Unggah file individual dari common/ dan folder paper yang dituju ke proyek naskah;
jangan mengasumsikan struktur folder ikut terbaca sebagai source project.
Minta draf yang memisahkan hasil accepted, provisional, missing/failed,
asumsi dan tindak lanjut. Missing source commit bersifat informasi provenance
opsional, bukan finding critical yang membatalkan hasil numerik.
Dokumentasi metodologi: docs/publication/PAPER_CONTEXT_METHOD.md.

## 6. Generator ilmiah di balik CLI

workflow publish memanggil publication.build_publication,
publication.build_two_case_methodology, publication.build_three_case_comparison,
dan publication.build_paper_context. Physics memanggil reactor.select_samples
(logika nominal_nearest), reactor.extract_publication dan
publication.build_openmc_physics. Detail ada di docs/OPENMC_PUBLICATION_METHOD.md.
Manifest two_case_comparison_manifest.json mencatat basis perbandingan.

HOWTO ini dan versi Inggris wajib diperbarui bersamaan. Checker memeriksa
revision, command blocks dan anchor; kesetaraan makna tetap perlu review manusia.
