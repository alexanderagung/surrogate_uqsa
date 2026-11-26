<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Centralized: tiga campaign pada satu server

1. Siapkan source/environment di server pusat.
2. Jika belum terpusat, transfer bundle desain CSV+manifest+validation,
   01_openmc lengkap, serta section analisis yang ingin di-reuse.
3. Init config, edit sumber tiap case sekali, import dan review seperti quickstart.
4. Jalankan fase README tanpa --cases: semua case config diproses.
5. Reliability case-major menyelesaikan MC/opsional per campaign sebelum berikutnya.
6. Compare menghasilkan dua-case dan tiga-case. Report/physics/publish/index
   melengkapi output kedua paper.

Data yang telah disalin fisik langsung ke root baru dapat memakai
`python3 -m workflow prepare` untuk manifest/tree, lalu audit dan review.
Salinan data bukan simulasi baru. Untuk symlink gunakan import; jangan prepare
terlebih dahulu.

## Transfer opsional

Salin config/transfer.example.json ke config/transfer.json, isi host/path:

```bash
python3 -m workflow.transfer --config config/transfer.json --component all --dry-run
python3 -m workflow.transfer --config config/transfer.json --component all --interactive-password
```

Helper transfer memakai tag canonical template. Jika tag/root kustom, gunakan
rsync ke lokasi campaigns.json; jangan biarkan dua config menunjuk lokasi
berbeda. Tidak perlu transfer ulang data yang sudah terpusat.
Password manual memerlukan foreground, bukan nohup. Untuk transfer background
gunakan SSH key yang sudah diuji. Manifest transfer mengecek integritas
salinan, bukan validitas fisika; check-openmc membaca HDF5 secara terpisah.

## Proses panjang

```bash
mkdir -p workflow_runs/logs
nohup python3 -u -m workflow analyze --phase training --resume \
  > workflow_runs/logs/training.log 2>&1 < /dev/null &
tail -f workflow_runs/logs/training.log
```

Ctrl-C pada tail hanya menutup pemantau. Tunggu training selesai sebelum uq_sa.
Status baru: `python3 -m workflow status`. Baca juga log dan manifest
workflow_runs; status bukan pengganti review scientific quality.
