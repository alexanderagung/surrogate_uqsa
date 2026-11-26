<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Quickstart: hasil existing

Tujuan: memakai OpenMC/validasi/training lama yang kompatibel tanpa mengulang
komputasi mahal. Semua perintah dari root baru di server tujuan.

1. Aktifkan environment yang kompatibel dengan model tersimpan.
2. Jalankan `python3 -m workflow init --source-root /absolute/path/project_lama/campaign_results`.
3. Edit campaigns.json: sumber, root tujuan lokal, nama CSV desain tiap case.
4. Import semua 00–06 dengan `python3 -m workflow import`, atau pilih sebagian.
5. Audit dan tinjau checklist [Migration guide](MIGRATION_GUIDE.md).
6. Approve hanya section yang cocok; jalankan fase yang masih diperlukan.
7. Reliability/compare/report/publish memakai README baru.

Contoh **hanya** reuse desain, OpenMC dan validasi:

```bash
python3 -m workflow import --sections 00_design 01_openmc 04_validation
python3 -m workflow audit
python3 -m workflow approve-reuse \
  --sections 00_design 01_openmc 04_validation \
  --reviewer "Alexander Agung" \
  --reason "Bundle desain, CSV dan konfigurasi validasi telah diperiksa dan sesuai untuk reuse."
python3 -m workflow analyze --phase pretrain --resume --dry-run
```

Contoh tersebut menghitung LHS jika belum tersedia, tetapi melewati validasi
linked yang sudah direview. Setelah pretrain, lanjut training dan UQ/SA.
Validasi mahal berada di **04_validation**, bukan publication/output.
Models dan OOF/calibration berada bersama di **03_surrogate**.

Bila semua 00–06 diimpor dan direview, dapat langsung menuju reliability.
Source harus immutable selama reuse. Symlink bukan salinan dan tidak
otomatis read-only pada level OS; workflow menolak menulis melalui symlink.

Jangan memakai `ln -f` untuk symbolic link. Gunakan workflow import.
Untuk regenerasi output, pastikan dahulu `test -L PATH`, lalu lepaskan
**link saja**, bukan target. Training baru menuntut UQ/SA terkait diperbarui.
Input linked 01_openmc tidak boleh dipostprocess ulang di tempat; gunakan
salinan lokal bila perlu menghasilkan CSV baru.

Data yang sudah disalin fisik ke root baru menggunakan `workflow prepare`,
kemudian audit/review. Jangan prepare dahulu bila masih akan import symlink.
