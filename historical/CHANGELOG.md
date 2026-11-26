<!-- Last updated: 2026-09-11 18:28:00 WIB -->

# Changelog

Semua timestamp menggunakan WIB (UTC+07:00). File ini mencatat perubahan yang
berada di dalam repository `gama-float-surrogate-hybridlhs`.

## 2026-09-11 18:28 WIB — Downgrade `source_commit` menjadi metadata opsional

- Menghapus absennya `09_logs/source_commit.txt` dari evidence inventory agar
  tidak salah diklasifikasikan sebagai cacat integritas atau temuan kritis.
- Mempertahankan nilai `source_commit` nullable untuk campaign yang memang
  merekam Git commit, dengan status `recorded_optional` atau
  `not_recorded_optional` pada Paper Context.
- Menetapkan secara eksplisit bahwa commit yang tidak tersedia mempunyai
  `numerical_quality_impact=none`, tidak memicu warning, `needs_confirmation`,
  quality gate, atau blocker publikasi.
- Memperbarui dokumentasi metode, README publikasi, HOWTO bilingual, serta
  regression test untuk memastikan kebijakan ini tidak berubah diam-diam.

## 2026-09-11 17:48 WIB — Perluasan QoI prioritas publikasi

- Menambahkan `axial_ppf` dan `total_ppf_fq` ke prioritas publikasi sehingga
  daftar authoritative menjadi `k_eff`, `max_ppf`, `pin_ppf`, `axial_ppf`,
  dan `total_ppf_fq`.
- Menetapkan bahwa istilah ringkas total PPF merujuk ke nama kolom aktual
  `total_ppf_fq`; tidak dibuat alias `total_ppf` agar schema dataset tetap
  kompatibel.
- Mempertahankan pemisahan antara keterlihatan QoI dalam draft dan kelayakan
  inferensi/reliability; QoI prioritas non-accepted tetap provisional.
- Menyinkronkan konfigurasi, generator Paper Context, caption tabel, HOWTO
  bilingual, dokumentasi SA, handoff, status implementasi, dan regression test.

## 2026-09-05 11:00 WIB — QoI prioritas tetap terlihat dalam draft

- Menetapkan `k_eff`, `max_ppf`, dan `pin_ppf` sebagai QoI prioritas naskah.
- Memisahkan `draft_included` dari `inference_eligible` tanpa mengubah hasil
  quality gate asli atau melonggarkan preflight reliability.
- Menandai QoI prioritas non-accepted sebagai `PROVISIONAL DRAFT` pada plot,
  tabel, manifest, claim matrix, dan figure catalog.
- Menerapkan kebijakan yang sama pada bundle individual, Paper 1 dua-kasus,
  Paper 2 tiga-kasus, seluruh metode SA, serta Paper Context.
- Menambahkan tabel status QoI prioritas dan dokumentasi kebijakan bilingual.
- Memperbarui regression test agar membuktikan QoI prioritas provisional tetap
  tampil tetapi tidak masuk daftar inferensi/reliability.

## 2026-09-05 10:15 WIB — Integrasi SA multi-metode ke publikasi

- Mengintegrasikan Borgonovo delta, PAWN, RBD-FAST, RSA, dan HSIC ke bundle
  individual, Paper 1 dua-kasus, dan Paper 2 tiga-kasus.
- Menambahkan standardisasi schema publication-only tanpa menyamakan skala
  indeks yang berbeda; konsensus driver menggunakan within-method percentile
  rank.
- Menambahkan audit ranking raw OpenMC–surrogate dengan Spearman, top-1, dan
  top-3 overlap/Jaccard untuk setiap metode, campaign, dan QoI accepted.
- Menetapkan maksimum CvM lintas percentile bin sebagai score ringkas RSA,
  sementara CSV per-bin tetap menjadi evidence regional authoritative.
- Menambahkan tabel indeks, agreement, konsensus, heatmap, dan plot driver
  comparison berbahasa Inggris untuk tiap struktur publikasi.
- Memperluas Paper Context, evidence inventory, claim matrix, figure catalog,
  workflow algorithm, serta dokumentasi metode bilingual.

## 2026-09-05 08:25 WIB — Integrasi Morris dan perbaikan identitas case

- Memperbaiki `_quality_rows()` agar identitas `case` authoritative tidak
  ditimpa oleh field kosong dari CV report. Perbaikan berlaku sekaligus pada
  `QUALITY_GATE_SUMMARY.csv` dan tabel `VALIDATION_AND_CALIBRATION.md`.
- Menambahkan utilitas tervalidasi `publication/morris_analysis.py` untuk
  membaca `morris_*.csv`, menghitung ranking/normalisasi `mu_star`, rasio
  `sigma/mu_star`, korelasi Spearman terhadap Sobol `ST`, serta top-three
  overlap/Jaccard.
- Menambahkan tabel dan plot Morris pada bundle individual dengan quality gate
  accepted-by-default; Sobol tetap menjadi metode SA kuantitatif utama.
- Menambahkan perbandingan normalized Morris pada shared parameters serta
  agreement Morris–Sobol untuk Paper 1 none–gadolinia dan Paper 2 tiga kasus.
  Parameter poison-specific dipertahankan dalam tabel lengkap tetapi tidak
  dipaksakan ke perbandingan dengan campaign `none`.
- Memperluas Paper Context dengan `SRC-MORRIS`, inventory `morris_*.csv`,
  claim-evidence SA, figure catalog, dan `common/SENSITIVITY_ANALYSIS.md`.
- Menambahkan `publication/MORRIS_PUBLICATION_METHOD.md`, memperbarui README,
  HOWTO Bahasa Indonesia/Inggris revision `2026-09-05-08`, serta regression
  test untuk individual, dua-kasus, tiga-kasus, dan Paper Context.

## 2026-09-05 06:16 WIB — Manifest canonical untuk alur centralized

- Mengubah `initialize_centralized_campaigns.py` agar setiap campaign
  otomatis memperoleh `campaign_manifest.json` dari `result_layout.py` di
  samping `centralization_manifest.json` untuk provenance ingest.
- Menjaga migrasi tree centralized lama tetap idempoten dan menghentikan
  proses jika manifest existing mempunyai konflik tag atau `poison_type`.
- Menambahkan preflight kolektif pada `publication.build_paper_context` untuk
  root yang tidak ada, root duplikat akibat variabel shell kosong, dan seluruh
  manifest canonical yang hilang, lengkap dengan command pemulihan.
- Memperbarui README, workflow centralization, metode Paper Context, serta
  HOWTO Bahasa Indonesia/Inggris agar variabel root diekspor, diperiksa lagi
  setelah terminal crash, dan legacy campaign dimigrasikan dengan satu
  pemanggilan initializer.
- Menambahkan regression test untuk kedua peran manifest, konflik identitas,
  root duplikat, dan pelaporan beberapa manifest yang hilang sekaligus.

## 2026-09-05 05:13 WIB — Dua opsi pengolahan paket publikasi

- Merevisi Bagian 13 README menjadi dua jalur eksplisit:
  `distributed/exchange` untuk campaign pada server berbeda dan
  `centralized/direct` ketika ketiga campaign sudah berada pada satu server.
- Menormalkan kedua jalur menjadi `NONE_ROOT`, `GD_ROOT`, dan `ER_ROOT`,
  sehingga generator Paper 1, Paper 2, fisika reaktor, serta paper context
  memakai command yang sama setelah tahap ingest.
- Menambahkan one-block preflight centralized, one-block pembuatan tiga
  bundle individual Paper 2, serta perintah terpisah untuk reference dan
  perbandingan metodologi Paper 1.
- Menjelaskan perbedaan ekstraksi compact OpenMC data untuk server
  distributed dan centralized, termasuk pembangunan plot dua-kasus dan
  tiga-kasus.
- Merevisi Langkah 14 agar reliability boleh dilewati sementara dengan status
  terbuka, sementara `report=PASS` dan paket publikasi non-reliability tetap
  dapat dilanjutkan.
- Menyinkronkan HOWTO publikasi Bahasa Indonesia dan Inggris pada revision
  `2026-09-05-06`.

## 2026-08-31 19:56 WIB — Pipeline analisis terpusat Langkah 7–12

### Orkestrasi tiga campaign

- Menambahkan `process_three_campaign_analysis.py` untuk menjalankan analisis
  LHS, validasi, training GP/PCE, dua mode UQ, Morris, Sobol GP/PCE, extra SA,
  HSIC, reliability, dan report pada `none`, gadolinia, serta erbia dari satu
  invocation.
- Menetapkan path campaign/design secara kanonik sehingga user tidak perlu
  mengetik ulang case, tag, atau directory untuk setiap server result.
- Menjalankan secara stage-major, sequential, dan fail-fast; tidak
  menggabungkan CSV, model, atau estimand lintas-poison.
- Menambahkan fase `pretrain`, `training`, `uq_sa`, `reliability`, `report`,
  dan `all`, beserta pemilihan stage individual, `--status`, `--dry-run`, dan
  evidence-aware `--resume`.
- Menambahkan marker per-stage, log per-case, run manifest bertimestamp, serta
  status lintas-campaign yang stabil.
- Memperkuat resume dengan fingerprint konfigurasi spesifik stage, input
  langsung, dan marker dependency upstream. Perubahan CSV/retraining kini
  menginvalidasi keluaran downstream, sementara perubahan limit reliability
  tidak menginvalidasi LHS/training yang tidak terkait.

### Quality gate dan konfigurasi

- Menambahkan `analysis_pipeline_config.example.json` dan mengabaikan salinan
  lokal `analysis_pipeline_config.json` dari Git.
- Memisahkan direktori UQ `mean_only` dari `with_gp_uncertainty`.
- Membatasi Mode B pada QoI yang lolos probabilistic-UQ accuracy/calibration
  gate; case tanpa QoI eligible ditandai `SKIP`, bukan memakai override diam-
  diam.
- Membiarkan `reliability.limits` kosong secara default dan menghentikan fase
  reliability sampai user memberikan threshold serta arah kegagalan yang
  eksplisit.
- Menambahkan validasi struktur, tipe, nilai numerik, model, solver, dan
  duplikasi QoI pada konfigurasi pipeline.

### Dokumentasi dan pengujian

- Menambahkan `CENTRALIZED_ANALYSIS_WORKFLOW.md` dalam bahasa Indonesia dengan
  preflight, setup konfigurasi, command `nohup`, checkpoint per fase, recovery,
  lokasi log/marker/evidence, interpretasi status, dan transisi ke paket
  publikasi.
- Menambahkan Bagian 6A README untuk memilih workflow terpusat dan menandai
  Bagian 7–12 lama sebagai workflow standalone/manual tanpa menghapusnya.
- Menambahkan delapan regression test untuk urutan fase, path kanonik,
  validasi limit, pemisahan UQ, quality-selected Mode B, fingerprint resume,
  dependency invalidation, dan dry-run tiga campaign.

## 2026-08-31 09:16 WIB — Snapshot calibrated dan centralization statepoint

### Isolasi versi

- Membuat folder source-only
  `20260831-surrogate_flexBP_hybridLHS_calibrated_pub` dari working tree
  20260726 terkini tanpa `.git`, campaign results, statepoint, model, plot,
  cache, notebook artifacts, atau output publikasi lama.
- Mencatat base commit dan perbedaan provenance source OpenMC 27 Juli versus
  analisis baru dalam `SOURCE_SNAPSHOT.md`.
- Menetapkan tiga tag kanonik `none_direct_n2000`,
  `gadolinia_10wt_direct_n2000`, dan `erbia_10wt_direct_n2000` tanpa
  menggabungkan CSV/surrogate lintas-poison.

### Transfer dan integritas data

- Menambahkan `initialize_centralized_campaigns.py` untuk membuat tiga tree
  campaign lengkap tanpa menjalankan OpenMC atau menimpa payload.
- Menambahkan `openmc_transfer_manifest.py build/verify` dengan hostname,
  source path, ukuran, portable relative path, dan SHA-256 setiap file.
- Menolak symlink/path tidak aman, mendeteksi missing, size mismatch, checksum
  mismatch, file ekstra opsional, serta menulis verification report JSON.
- Mendokumentasikan `rsync --partial --append-verify`, `nohup`, trailing slash,
  headroom storage, dan larangan menghapus sumber sebelum verifikasi.
- Menambahkan `centralize_three_campaigns.py` dan template konfigurasi untuk
  memproses none, gadolinia, serta erbia dari satu invocation. Mode `metadata`
  menangani design+logs; mode `all` juga menangani results/statepoint dan
  verifikasi manifest secara sequential fail-fast.
- Menolak tag/design yang tertukar, konfigurasi yang menyimpan password, dan
  path remote non-absolut. Mode key tetap mewajibkan `BatchMode=yes`.
- Menambahkan `--interactive-password` untuk transfer foreground tanpa key.
  Python tidak membaca atau menyimpan password; opsi identity yang tidak ada
  dibuang, prompt ditangani SSH, koneksi per host dimultipleks, dan eksekusi
  non-TTY/`nohup` ditolak. Authentication mode dicatat tanpa credential pada
  run manifest bertimestamp.
- Menambahkan `process_centralized_campaigns.py` untuk menjalankan Langkah
  6–8 terhadap tiga campaign tanpa input case/path berulang. Pipeline menemukan
  manifest dari isi JSON, menjalankan verify → basic → deep → postprocess dalam
  urutan stage-major, menulis log per case/stage, menyediakan `--status`,
  `--dry-run`, serta evidence-aware `--resume`, dan mendukung satu job `nohup`.
- Membuat dry-run toleran terhadap transfer parsial: manifest yang belum ada
  dilaporkan sebagai `BLOCKED` per case tanpa traceback. Run aktual tetap
  fail-fast sehingga audit tidak dapat melewati manifest yang hilang.
- Membuat resume toleran terhadap manifest duplikat hanya untuk case yang
  sudah memiliki report verify PASS. Case yang masih perlu diverifikasi tetap
  menolak duplikasi agar tidak memilih provenance secara ambigu.
- Menghapus circular gate basic/deep terhadap keluaran Langkah 8. Cakupan CSV
  postprocessed/aksial yang belum lengkap kini dicatat sebagai warning sebelum
  postprocess, sementara raw payload tetap wajib PASS. Gate akhir pipeline
  tetap mensyaratkan 2.000 iterasi sukses dan 82.000 baris aksial; opsi
  `--require-complete-postprocessing` tersedia untuk audit manual ketat.

### Audit statepoint terpusat

- Menambahkan `validate_centralized_openmc.py` level basic untuk integritas
  CSV, poison/design ID, folder sampel, XML, HDF5 signature, auxiliary files,
  dan setting produksi 30.000/160/40/5.
- Menambahkan level deep berbasis OpenMC untuk mencocokkan `k_eff`, 800
  entropy/`k_generation`, dan sembilan tally produksi pada setiap statepoint.
- Menghasilkan inventory CSV serta report JSON/Markdown dan exit nonzero bila
  satu saja quality gate ingest gagal.
- Menambahkan regression test checksum tampering dan basic sample audit.

### Dokumentasi

- Menambahkan `CENTRALIZED_OPENMC_WORKFLOW.md` sebagai prosedur authoritative
  dari inventaris sumber, transfer, checksum, audit, post-processing, hingga
  analisis/calibration/publication baru.
- Memperbarui README untuk membedakan full-statepoint centralization dari
  archive ringkas `campaign_exchange.py` yang memang mengecualikan HDF5.
- Memperjelas bahwa design bundle adalah CSV + manifest + validation sidecar,
  membedakan katalog `lhs_designs/` dari snapshot campaign `00_design/`,
  menambahkan pemetaan nama ketiga bundle, command copy/`cmp`, dan menjelaskan
  bahwa validator membaca `00_design/` serta mencocokkannya dengan
  `sampling_config.json`.
- Menambahkan tahap yang sebelumnya terlewat: penemuan bundle asli dan
  SHA-256 di server sumber, transfer tiga file ke staging server pusat,
  verifikasi checksum, baru kemudian pemasangan ke dua lokasi kanonik.
- Memperjelas bahwa log juga harus diinventarisasi dan ditransfer dari server
  sumber, memisahkan log canonical/project-root/runs-root, mencegah duplikasi
  ribuan `tallies.out`, serta menambahkan verifikasi `rsync -acn`.

## 2026-08-02 19:06 WIB — Pertukaran hasil tiga server dan eksekusi tahan-putus

### Archive campaign

- Menambahkan `campaign_exchange.py` untuk `pack`, `verify`, dan `assemble`
  hasil `none`, gadolinia, dan erbia dari server terpisah.
- Menetapkan nama archive singkat `flexbp_<poison>.tar.gz` atau ZIP opsional,
  tanpa statepoint/HDF5 dan cache yang tidak diperlukan.
- Merekam hostname/FQDN sumber, user, OS, versi Python/library, status/commit
  Git, poison identity, mode UQ, timestamp, ukuran, dan SHA-256 dalam manifest.
- Memverifikasi silang payload, inventaris manifest, `checksums.sha256`, file
  wajib campaign, dan struktur path sebelum ekstraksi.
- Membuat profil `publication` fail-fast ketika bundle individual Bagian 13.1
  belum tersedia; profil `comparison` tetap tersedia untuk data tanpa bundle.
- Menolak archive rusak/duplikat, campuran case yang tidak lengkap, path atau
  link tidak aman, destination yang sudah ada, serta commit Git berbeda tanpa
  override eksplisit yang tercatat.

### Dokumentasi dan robustness operasional

- Menambahkan alur server–transfer–lokal secara eksplisit ke README Section
  13.2, termasuk root kanonik hasil assembly untuk Paper 1 dan Paper 2.
- Menambahkan rekomendasi `nohup`, log terpisah, dan PID file untuk validasi
  serta training GP/PCE yang berdurasi panjang.
- Menambahkan pengabaian Git untuk archive pertukaran dan staging hasil
  assembly agar artefak besar/lokal tidak ter-commit tanpa sengaja.

### Pengujian

- Menambahkan regression test untuk nama archive, provenance host, exclusion
  statepoint, mismatch poison, manipulasi checksum, assembly tiga case, dan
  overwrite protection.

## 2026-08-01 06:31 WIB — Standalone engineering smoke test OpenMC non-CR

### Isolasi dan model audit

- Menambahkan notebook standalone non-CR yang tidak mengimpor model campaign,
  LHS, surrogate, UQ, SA, atau reliability.
- Menuliskan inline material U3Si2 tiga zona, poison Gd2O3/Er2O3 opsional,
  moderator IAPWS, SiC, helium, spacer, pin/FA 15×15, dan core 9×9.
- Menetapkan basis eksplisit
  `AUDIT_ONLY_BOL_HFP_NO_XE_SM_NO_SOLUBLE_BORON` serta fingerprint seluruh
  input, versi OpenMC, nuclear-data path, dan SHA-256 notebook.

### Eksekusi dan audit

- Menambahkan guard terpisah untuk plot executable, geometry-debug, dan quick
  transport; ketiganya `False` pada notebook hasil builder.
- Menambahkan ekspor dan round-trip XML, SHA-256 inventory, pin geometry map,
  material/boundary/settings/tally audit, serta checklist PASS/FAIL/NOT RUN.
- Menambahkan tally minimum radial/aksial kappa-fission dan pin fission untuk
  `k_eff`, PPF, Shannon entropy, `k_generation`, dan relative tally error.
- Mengisolasi seluruh artefak ke
  `notebooks/standalone_openmc_audit/artifacts/<RUN_TAG>_<AUDIT_ID>/`.

### Reproducibility dan dokumentasi

- Menambahkan builder dengan stable cell IDs, nbformat validation, guard
  assertions, README khusus, dan `.gitignore` artefak.
- Memperbarui README utama, README notebook, implementation status, dan
  handoff untuk membedakan notebook authoritative dari smoke test standalone.

## 2026-07-31 20:35 WIB — Notebook validasi manual OpenMC non-CR

### Model dan visualisasi

- Menambahkan `notebooks/manual_openmc_model_validation.ipynb` dengan kernel
  `openmc-env` untuk pemeriksaan manual satu model nominal.
- Notebook memakai `base_model.generate_core_xmls()` sebagai single source of
  truth dan menulis seluruh input/hasil ke `notebook_runs/<design_id>/`.
- Menambahkan audit material, nuclide, densitas, temperatur, settings, tally,
  boundary surface, bounding box, lattice 15×15/9×9, serta pin map.
- Menambahkan peta simbolik FA/core dan plot geometri OpenMC untuk bidang XY
  spacer/non-spacer, bidang XZ, dan zoom FA pusat.

### Eksekusi dan post-processing

- Menambahkan mode `geometry_only`, `quick_check`, dan `production`, dengan
  `RUN_OPENMC=False` sebagai pengaman default.
- Menambahkan pemanggilan `openmc.run()`, geometry-debug opsional, pemilihan
  statepoint, dan perhitungan `k_eff`, assembly/pin/axial PPF, Fq separabel,
  direct hot-channel Fq, leakage, neutron balance, kappa-fission, dan
  heating-local.
- Menambahkan plot Shannon entropy, `k_generation`, moving average, akhir
  inactive generation, slope plateau, power distribution, spektrum, group
  flux, reaction rate, leakage, dan hot channel.
- Menegaskan bahwa full-core vacuum calculation menghasilkan `k_eff`; `k_inf`
  memerlukan model infinite-FA terpisah.

### Reproducibility dan dokumentasi

- Menambahkan builder notebook reproducible dan `notebooks/README.md`.
- Design ID memasukkan parameter, run mode, cross-section path, dan SHA-256
  source terkait untuk mencegah reuse statepoint yang tidak sepadan.
- Menambahkan `notebook_runs/` ke `.gitignore` dan petunjuk penggunaan pada
  README utama.

## 2026-07-29 11:30 WIB — Plot fisika OpenMC dan diagnostik konvergensi

### Ekstraksi dan provenance

- Menambahkan pemilih statepoint `nominal-nearest`, `matched-input`, dan
  `bounding` dari CSV campaign.
- Menambahkan extractor server-side untuk entropy, `k_generation`, pin
  quantities, profil aksial, hot channel, spektrum, group flux, neutron
  balance, dan boundary leakage.
- Manifest ekstraksi merekam input row, `k_eff`, setting konvergensi,
  SHA-256 statepoint dan pin map, serta daftar CSV.

### Gambar publication-ready

- Menambahkan generator gambar OpenMC individual, dua-kasus, dan tiga-kasus
  ke struktur Paper 1/Paper 2.
- Menambahkan PNG 600 dpi dan PDF vector untuk convergence, pin/axial power,
  spectrum/group flux, balance/leakage, serta supplementary flux/pin
  diagnostics.
- Batas inactive dibaca dinamis dari statepoint. Garis tren memakai rata-rata
  batch dan indikator plateau memakai robust Theil–Sen slope pada batch
  inactive terakhir.
- Menambahkan selected-state table, caption catalog, provenance manifest, dan
  pembaruan artifact index.

### Dokumentasi dan validasi

- Menambahkan `OPENMC_PUBLICATION_METHOD.md`; memperbarui README utama,
  README publikasi, HOWTO Inggris/Indonesia, status, dan handoff.
- Menambahkan regression test HDF5 sintetis untuk cutoff inactive, batch
  slope, JSON non-finite, nominal-nearest, dan matched-input.
- Ekstraksi dan generator tiga-kasus diuji pada statepoint lokal none,
  gadolinia, dan erbia; gambar representatif diperiksa visual.

## 2026-07-28 09:31 WIB — Generator konteks metodologi dua-paper

### Generator dan preflight

- Menambahkan `publication.build_paper_context` dengan tiga campaign root
  wajib: `none`, gadolinia, dan erbia.
- Memvalidasi struktur kanonik, identitas `poison_type` pada sampling config,
  campaign manifest, dan CSV hasil, serta memastikan UQ utama memakai
  `mean_only`.
- Menjadikan campaign manifest, sampling config, CSV hasil, CV report, dan UQ
  manifest sebagai evidence inti. Opsi `--allow-incomplete` tersedia hanya
  untuk paket kerja awal dan merekam seluruh kekurangan sebagai warning.
- Memeriksa kesamaan nominal, simpangan baku, dan limits shared-input untuk
  demonstrasi `none`–gadolinia dan comparison tiga-kasus.

### Keluaran paper context

- Menambahkan paket `common/` berisi overview, master methodology, algoritma,
  parameter space, OpenMC settings, definisi QoI, metode surrogate,
  validasi/kalibrasi, UQ/SA/reliability, quality gate, software provenance,
  ringkasan kualitas, dan evidence inventory SHA-256.
- Menambahkan konteks Paper 1 untuk reference `none` dan demonstrasi
  `none`–gadolinia.
- Menambahkan konteks Paper 2 untuk aplikasi `none`–gadolinia–erbia.
- Menambahkan `CLAIM_EVIDENCE_MATRIX.csv` yang mempertahankan klaim
  interpretatif sebagai `needs_confirmation`, serta
  `FIGURE_TABLE_CATALOG.csv` dengan judul/caption berbahasa Inggris.
- Menambahkan `context_manifest.json` yang merekam input campaign, shared
  parameters, mismatch, QoI accepted bersama, warning, dan daftar output.
- Mengabaikan `publication/paper_context/` dari Git karena paket generated
  berisi path lokal dan hash campaign; source generator dan dokumentasinya
  tetap tercatat.

### Dokumentasi dan validasi

- Menambahkan `publication/PAPER_CONTEXT_METHOD.md`.
- Memperbarui README utama, README publikasi, HOWTO Inggris/Indonesia,
  implementation status, handoff, dan pemeriksaan sinkronisasi bilingual.
- Menambahkan tiga regression test: end-to-end context generation, penolakan
  mismatch poison, dan explicit incomplete-input override.

## 2026-07-28 05:54–08:20 WIB — Calibration-aware surrogate dan struktur publikasi dua-paper

### Diagnostik kalibrasi surrogate

- Menambahkan standardized residual berbasis prediksi GP out-of-fold.
- Menambahkan PIT, KS nominal, bias/dispersi residual terstandarisasi,
  empirical coverage 68/90/95/99% dengan Wilson interval, NLPD, CRPS, dan
  tail diagnostics.
- Menggabungkan latent GP uncertainty dan `k_eff_std` OpenMC secara
  kuadratur untuk `k_eff`.
- Mencegah double-counting noise untuk QoI yang memakai `WhiteKernel`.
- Menghasilkan `calibration_<QoI>.json` dan memperkaya
  `cv_predictions_<QoI>.csv` dengan predictive uncertainty, residual,
  PIT, score, dan fold ID.
- Menambahkan plot Q–Q, PIT, coverage, serta repeated-CV calibration
  stability.

### Quality gate dan downstream analysis

- Mengubah publication gate dari R²-only menjadi kombinasi accuracy dan
  calibration.
- R² accepted tanpa kalibrasi yang lulus diklasifikasikan `conditional`.
- Reliability secara default ditolak jika
  `global_reliability_eligible=false`.
- UQ `with_gp_uncertainty` secara default ditolak jika salah satu QoI belum
  lolos accuracy/calibration gate.
- Override eksploratif tetap tersedia, tetapi direkam dalam manifest hasil.

### Paper 1 — methodology

- Menambahkan bundle one-case reference `none`.
- Menambahkan generator authoritative
  `publication.build_two_case_methodology` untuk demonstrasi
  `none`–`gadolinia`.
- Memverifikasi quality gate kedua campaign dan manifest UQ `mean_only`.
- Mempertahankan urutan shared input dari reference campaign dan memeriksa
  kecocokan nominal, simpangan baku, serta bounds antar-campaign.
- Menghasilkan tabel CSV/Markdown/LaTeX, gambar PNG 600 dpi/PDF vector, dan
  `two_case_comparison_manifest.json`.
- Mempertahankan `illustrate_two_case_comparison.py` sebagai entry point
  kompatibel.

### Paper 2 — application

- Mempertahankan bundle individual `none`, `gadolinia`, dan `erbia`.
- Memindahkan bundle perbandingan tiga-kasus ke struktur Paper 2.
- Mempertahankan pemisahan estimand `campaign_level` dan `matched_input`.

### Struktur keluaran dan provenance

```text
publication/output/
├── paper_1_methodology/
│   ├── 01_reference_none/
│   └── 02_two_case_none_gadolinia/
└── paper_2_application/
    ├── 01_individual_cases/{none,gadolinia,erbia}/
    └── 02_three_case_comparison/
```

- Menambahkan artifact index per paper dengan stable ID, ukuran file, dan
  SHA-256.
- Menjadikan `--output-dir` wajib untuk generator individual agar output
  tidak tercampur di root publikasi.
- Memperbarui README utama, HOWTO publikasi bilingual, handoff, status
  implementasi, dan dokumentasi metode kalibrasi.

### Validasi

- Seluruh 32 unit test lulus.
- Smoke test sintetis one-case, two-case, dan three-case lulus.
- Gambar CDF dan matched-difference dua-kasus diperiksa secara visual.
- Compile check dan `git diff --check` lulus.
- HOWTO Inggris/Indonesia sinkron pada revision `2026-07-28-03`.
- Simulasi OpenMC produksi tidak dijalankan dalam perubahan ini.
