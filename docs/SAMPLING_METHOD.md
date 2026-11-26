<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Metode sampling hybrid LHS

Implementasi ada di sampling/design.py, sampling/io.py, sampling/runner.py
dan sampling/config.py. Instruksi eksekusi utama: [Campaign baru](NEW_CAMPAIGN.md).
Dokumen ini menjelaskan kontrak desain, bukan riwayat campaign 20260714.

## Direct-sliced

Bangun seluruh N titik sekaligus, dengan jumlah slice yang telah ditentukan.
Runner dapat mengeksekusi tiap slice atau seluruh desain. Bundle lengkap
dibuat sebelum OpenMC; slice berikutnya tidak menggambar desain baru.
Untuk kondisi none digunakan sembilan dimensi fabrikasi; BP menambahkan
poison_concentration. Parameter running OpenMC bukan input LHS/SA.

## Augmented

Pertahankan titik base yang sudah dihitung dan tambahkan titik baru tanpa
menduplikasi input lama. Jangan menganggap gabungan dua LHS independen otomatis
menjadi LHS sempurna. Validator desain mencatat kualitas stratifikasi,
duplikasi serta coverage; diagnostik statistika mengevaluasi holdout antar-batch,
learning curve, stabilitas model dan sensitivity.

Base CSV, seed asli dan config harus sesuai. Semua informasi aktual yang
tersimpan di bundle/hasil lebih authoritative daripada nama folder.
Menjalankan augment tidak mengganti OpenMC 1000 titik yang sudah ada.
Memakai desain baru pada hasil lama yang tidak cocok adalah invalid reuse.

## Bundle immutable

Setiap desain memerlukan tiga file dengan stem sama:

- desain.csv: parameter, iterasi dan identitas sampling batch;
- desain.manifest.json: input config, identitas desain dan checksum CSV;
- desain.validation.json: hasil pemeriksaan kualitas desain.

Simpan satu bundle authoritative di campaign_results/<tag>/00_design/.
Runner memverifikasi pasangan CSV/manifest sebelum seleksi start/stop/slice.
Jangan mengedit CSV manual atau membuat ulang seed baru untuk mengganti
bundle historis yang hilang; ambil bundle yang benar-benar dijalankan.

## Resume dan metadata

Resume menggunakan identitas input/desain dan status hasil, bukan hanya
jumlah folder sample. Kasus gagal/terputus perlu diperiksa dan diulang;
jumlah direktori sama dengan N tidak membuktikan N simulasi sukses.
Settings dan metadata poison berasal dari model/bundle aktual.

Konsentrasi BP default nominal 10 wt% dengan distribusi/rentang tersimpan
dalam sampling_config; none tidak menyertakan dimensi konsentrasi.
Default distribusi harus ditinjau terhadap toleransi engineering penelitian.

## Validasi setelah sampling

workflow analyze --phase pretrain memanggil surrogate.validate_augmentation.
Ini terpisah dari validasi bundle dan audit HDF5 OpenMC. Banyak fitting GP/PCE
diperlukan untuk repeated CV, directional holdout dan learning curves.
Hasil lama 04_validation dapat di-reuse setelah review kompatibilitas.
Threshold diagnostik stabilitas validasi bukan pengganti criterion reliability
di config/criteria.json. Reliability utama menggunakan engine MC-first.
