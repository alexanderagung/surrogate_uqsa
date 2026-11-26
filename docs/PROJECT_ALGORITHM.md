<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Algoritma project

```mermaid
flowchart TD
  C[Konfigurasi campaign dan criterion] --> D{Data existing?}
  D -->|Ya| I[Import symlink read-only]
  I --> A[Audit isi dan review kompatibilitas]
  D -->|Tidak| L[Direct-sliced atau augmented LHS]
  L --> O[OpenMC dan audit/postprocess]
  O --> V[Analisis LHS dan validasi]
  V --> T[Training GP/PCE, OOF dan kalibrasi]
  A -->|Reuse disetujui| U[UQ/SA existing atau baru]
  A -->|Tidak cukup bukti| H[Needs review, tidak rerun otomatis]
  T --> U
  U --> R[Loop per campaign dan criterion]
  R --> G{Gate reliability?}
  G -->|Gagal| B[Catat blocked, lanjut case lain]
  G -->|Lulus| M[MC iid pada predictive mean]
  M --> E[Event count, margin, interval eksak]
  E --> S[Metode tambahan opsional, error terisolasi]
  B --> P[Report dan publikasi draft]
  S --> P
  U --> X[Matched-input none versus BP]
  X --> P
  P --> P1[Paper 1: metodologi]
  P --> P2[Paper 2: efektivitas absorber]
  P1 --> PC[Paper Context dan indeks bukti]
  P2 --> PC
```

1. Baca `config/campaigns.json`, `config/analysis.json`, dan
   `config/criteria.json`; validasi case, root lokal, limit, budget, dan
   policy. Tidak infer case dari label plot atau shell variable kosong.
2. Import input existing tanpa menulis ke targetnya; catat origin dan manifest.
3. Audit fingerprint isi (path-independent) dan keterbatasan metadata; user
   mereview kompatibilitas ilmiah. Hash tidak menggantikan review.
4. Untuk setiap tahap analisis, jika output linked + reviewed, gunakan kembali;
   jika output lokal dan diminta eksplisit, jalankan `workflow.stages`. Simpan
   receipt config/input/output setelah exit code dan evidence check.
5. Pisahkan UQ mean-only dan UQ GP uncertainty. Jalankan SA pada pemetaan yang
   sesuai; Morris/Sobol/moment-independent/dependence tidak disamakan metriknya.
6. Untuk setiap campaign, untuk setiap criterion: periksa model/CV + gate,
   bangkitkan atau reuse prediksi MC, hitung statistik event dan margin, coba
   metode tambahan sesuai policy, tulis JSON atomik. Continue pada case berikut
   bila ada exception yang sudah dicatat.
7. Matched-input comparison: verifikasi marginals bersama, pasangkan quantiles,
   prediksi dua model, laporkan selisih lima QoI dan reduksi reaktivitas; tetap
   label provisional untuk QoI yang belum eligible.
8. Regenerasi report/publikasi ke output lokal, tidak ke output lama. Tampilkan
   status kualitas, batas probabilitas, scope estimand, serta langkah yang belum
   dijalankan. Tidak promosi provisional menjadi accepted demi melengkapi tabel.
9. Paper Context memuat kode/metode dan evidence, bukan hanya rencana; generator
   tidak boleh menyatakan hasil solver yang gagal sebagai bukti engineering.
10. Bangun `RESULTS_INDEX.csv` untuk menelusuri tabel/plot, termasuk learning curve.
