<!-- Last updated: 2026-09-11 18:28:00 WIB -->

# Metode generator `paper_context`

## Tujuan

`publication.build_paper_context` menghasilkan paket konteks ringkas dan dapat
diaudit untuk membantu penulisan dua paper tanpa mengunggah seluruh repository,
statepoint OpenMC, atau objek model biner ke proyek naskah.

Generator tidak membuat kesimpulan fisika secara otomatis. Ia melakukan empat
hal:

1. memvalidasi identitas dan struktur tiga campaign;
2. mengekstrak fakta metodologi dari source dan artefak eksekusi;
3. menghubungkan calon klaim paper dengan bukti yang dapat ditelusuri;
4. menandai informasi yang belum dapat dibuktikan sebagai
   `needs_confirmation`.

## Input authoritative

Setiap campaign harus memakai struktur kanonik dan mempunyai minimal:

```text
campaign_manifest.json
01_openmc/results/sampling_config.json
01_openmc/results/lhs_sensitivity_results*.csv
03_surrogate/cv/cv_report.json
05_uq/mean_only/uq_manifest.json
```

Input tambahan yang memperkaya konteks:

```text
00_design/*.manifest.json
00_design/*.validation.json
03_surrogate/models/training_manifest.json
03_surrogate/models/gp_*.joblib
03_surrogate/cv/cv_predictions_*.csv
03_surrogate/cv/calibration_*.json
04_validation/tables/learning_curve_metrics.csv
04_validation/tables/batch_holdout_metrics.csv
06_sa/results/sobol_*.csv
06_sa/results/morris_*.csv
07_reliability/reliability_*.json
09_logs/source_commit.txt  # metadata Git opsional, bukan evidence numerik
```

Tidak adanya `09_logs/source_commit.txt` tidak menghasilkan warning,
`needs_confirmation`, critical finding, atau kegagalan quality gate. Commit
Git hanya metadata version-control opsional. Validitas numerik dinilai dari
input OpenMC yang diarsipkan, konfigurasi sampling, kelengkapan hasil, setting
eksekusi, validasi surrogate, dan manifest analisis. Jika commit tersedia,
generator tetap merekamnya untuk mempermudah rekonstruksi versi source.

## Validasi preflight

Generator menghentikan proses secara default apabila:

- salah satu campaign root tidak ada;
- dua atau lebih slot poison menunjuk ke root yang sama, termasuk akibat
  variabel shell kosong;
- satu atau lebih `campaign_manifest.json` tidak tersedia; seluruh manifest
  yang hilang dilaporkan sekaligus beserta command migrasi centralized;
- `poison_type` tidak cocok dengan slot `none`, `gadolinia`, atau `erbia`;
- manifest campaign menyatakan poison type yang berbeda;
- CSV hasil mengandung identitas poison yang berbeda;
- konfigurasi sampling, CSV hasil, laporan CV, atau manifest UQ utama tidak
  tersedia;
- UQ utama bukan mode `mean_only`;
- source evidence yang dipakai generator tidak tersedia.

Opsi `--allow-incomplete` hanya untuk menyusun paket kerja awal. Kekurangan
tetap direkam sebagai warning dan tidak diubah menjadi fakta terverifikasi.

## Ekstraksi evidence

Setiap source dan artefak campaign diberi `evidence_id`. Inventory merekam:

- lingkup source/campaign;
- fungsi artefak;
- required/optional;
- keberadaan;
- path relatif dan absolut;
- ukuran;
- SHA-256 untuk file konkret.

Pattern collection seperti `gp_*.joblib` juga memperoleh evidence ID agregat
agar claim matrix dapat menunjuk satu kelompok artefak, sedangkan setiap file
yang cocok tetap dicatat secara individual.

## Ekstraksi parameter

Distribusi input dibaca dari `sampling_config.json`, bukan dari fallback
global. Untuk setiap parameter, generator mencatat:

- status sampled/fixed;
- distribusi;
- nilai nominal;
- simpangan baku;
- batas bawah dan atas;
- satuan;
- kesamaan definisi lintas-campaign;
- evidence ID;
- status verifikasi.

Fixed operating conditions yang tidak tertulis di sampling metadata diambil
dari source configuration tetapi ditandai
`needs_campaign_confirmation`.

## Ekstraksi kualitas surrogate

`cv_report.json` dibaca melalui quality gate publikasi yang sama dengan
generator gambar. Ringkasan mencakup:

- R² dan RMSE cross-validation;
- RMSE terhadap noise Monte Carlo bila tersedia;
- standardized-residual bias dan dispersion;
- KS statistic dan p-value nominal;
- empirical 95% coverage;
- calibration gate;
- publication status;
- priority-QoI, draft-inclusion, inference-eligibility, provisional, dan
  improvement-required status;
- global-reliability eligibility;
- alasan gate.

Dengan demikian paket konteks tidak memakai aturan penerimaan yang berbeda
dari bundle publikasi.

## Pemisahan dua paper

Paper 1:

- `none` sebagai reference validation campaign;
- `none`–gadolinia sebagai demonstrasi two-case;
- fokus pada sampling, validasi, kalibrasi, UQ/SA, dan dua estimand comparison.

Paper 2:

- `none`, gadolinia, dan erbia;
- bundle individual tetap dipertahankan;
- comparison campaign-level dan matched-input dipisahkan;
- reliability hanya dinyatakan comparable jika QoI, threshold, dan direction
  identik pada ketiga kasus.

## Claim-evidence matrix

Status klaim:

- `verified`: bukti mesin yang diperlukan tersedia dan lolos pemeriksaan;
- `needs_confirmation`: bukti tidak lengkap atau klaim memerlukan interpretasi
  penulis;
- status tersebut tidak menilai novelty atau kebenaran universal.

Klaim interpretatif seperti “material A lebih unggul” sengaja selalu
`needs_confirmation`. Generator tidak mengubah korelasi, indeks sensitivitas,
atau perbedaan mean menjadi kausalitas fisika.

## Reproducibility

`context_manifest.json` menyimpan:

- root setiap campaign;
- poison type;
- jumlah baris hasil;
- source commit opsional jika memang direkam saat campaign;
- warning;
- shared parameters;
- mismatch distribusi;
- QoI accepted bersama dan QoI prioritas yang dipertahankan dalam draft;
- availability evidence Sobol/Morris/Delta/PAWN/RBD-FAST/RSA/HSIC, agreement
  raw–surrogate, dan claim traceability;
- daftar file yang dihasilkan.

Jalankan ulang generator setiap kali campaign, quality gate, source code, atau
hasil analisis berubah. Jangan mengedit file generated secara manual untuk
menutupi konflik; perbaiki input authoritative dan bangun ulang paket.

`context_manifest.json` memberi `source_commit_status=not_recorded_optional`
dan `source_commit_numerical_quality_impact=none` ketika commit tidak tersedia.
Status tersebut tidak boleh diangkat menjadi temuan kritis oleh penulis atau
alat bantu penulisan.
