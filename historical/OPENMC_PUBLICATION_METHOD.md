<!-- Last updated: 2026-07-29 11:30:00 WIB -->

# Metode Ekstraksi dan Visualisasi Fisika OpenMC untuk Publikasi

Dokumen ini mendeskripsikan alur yang dapat diaudit untuk menghasilkan plot
fisika reaktor dari statepoint OpenMC tanpa menyalin seluruh arsip statepoint
ke komputer lokal.

## 1. Unit analisis dan pemilihan statepoint

Satu gambar fisika OpenMC merepresentasikan satu statepoint terpilih dari
setiap campaign. Pemilihan harus direkam sebelum ekstraksi:

- `nominal-nearest`: jarak Euclidean minimum terhadap nominal di ruang input
  yang dinormalisasi oleh simpangan baku masing-masing parameter;
- `matched-input`: baris dengan sembilan parameter fabrikasi bersama yang
  identik setelah pembulatan terkontrol; mode ini wajib untuk klaim perbedaan
  berpasangan pada input yang sama;
- `bounding`: statepoint minimum atau maksimum suatu QoI, untuk diagnostik
  batas dan bukan representasi nominal.

Jika direct LHS ketiga campaign tidak memiliki exact matched point,
perbandingan `nominal-nearest` harus disebut *campaign-level comparison*.
Jangan menyebutnya paired atau controlled material-effect comparison.

## 2. Ekstraksi di server

`extract_openmc_publication_data.py` membaca statepoint terpilih, file
`pin_geometry_map.csv`, dan tally yang sudah tersedia. Keluaran kecilnya
terdiri dari:

- entropy dan `k_generation` per generation;
- rata-rata dan standard deviation per batch;
- pin-resolved fission, absorption, flux, dan heating;
- profil aksial fission, kappa-fission, local heating, dan hot channel;
- spektrum neutron aksial;
- flux kelompok thermal, epithermal, dan fast;
- neutron balance serta leakage per boundary dan energy group;
- manifest berisi input row, `k_eff`, setting konvergensi, daftar artefak,
  serta SHA-256 statepoint dan pin map.

Keluaran CSV/JSON ini yang dipindahkan ke komputer lokal. Statepoint asli
tidak diperlukan oleh generator gambar setelah ekstraksi selesai.

## 3. Diagnostik konvergensi

Batas akhir inactive dihitung dinamis:

\[
g_\mathrm{inactive}=N_\mathrm{inactive}\,G_\mathrm{batch}.
\]

Kurva tipis menunjukkan setiap generation. Kurva utama menggunakan rata-rata
per batch karena batch adalah unit agregasi alami OpenMC dan tidak
memperkenalkan korelasi overlap tambahan seperti moving average.

Indikator plateau adalah Theil–Sen slope dari rata-rata entropy pada 10 batch
inactive terakhir secara default. Estimator robust ini mengurangi pengaruh
satu nilai ekstrem. Ringkasan juga menyimpan interval slope dan perubahan
rata-rata entropy dari lima batch inactive terakhir ke lima batch active
pertama. Tidak ada threshold universal otomatis: plateau harus dibaca bersama
kurva entropy, kestabilan `k_generation`, distribusi tally, dan uncertainty
Monte Carlo.

## 4. Gambar utama

`publication.build_openmc_physics` menghasilkan PNG 600 dpi dan PDF vector:

1. Shannon entropy dan `k_generation`, dengan akhir inactive dan slope;
2. peta fission rate pin serta profil daya/heating aksial;
3. spektrum neutron per unit lethargy dan fraksi kelompok energi;
4. neutron balance dan boundary leakage.

Supplementary material memuat peta flux kelompok energi serta diagnostik
pin-resolved per kasus. Seluruh judul, axis label, caption, dan keterangan
tabel publikasi menggunakan bahasa Inggris.

## 5. Provenance dan batas interpretasi

`openmc_selected_samples.csv` adalah tabel authoritative untuk statepoint yang
ditampilkan. `openmc_publication_manifest.json` merekam basis perbandingan,
input data directory, manifest sumber, dan setiap artefak. Artifact index
paper menyimpan path, ukuran, dan SHA-256 hasil.

Plot ini merupakan pemeriksaan statepoint terpilih, bukan distribusi UQ dari
2.000 sampel. Klaim populasi tetap harus berasal dari campaign CSV,
surrogate yang lolos quality gate, UQ `mean_only`, dan analisis sensitivitas
yang sesuai. Perbedaan visual antar-statepoint tidak boleh ditafsirkan sebagai
efek poison murni kecuali shared inputs benar-benar matched.
