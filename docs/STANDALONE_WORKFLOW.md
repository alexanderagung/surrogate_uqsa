<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Standalone: satu campaign

Standalone adalah pilihan case, bukan engine berbeda:

```bash
python3 -m workflow --cases gadolinia import
python3 -m workflow --cases gadolinia audit
python3 -m workflow --cases gadolinia analyze --phase pretrain --resume --dry-run
python3 -m workflow --cases gadolinia analyze --phase training --resume
python3 -m workflow --cases gadolinia analyze --phase uq_sa --resume
python3 -m workflow --cases gadolinia reliability --resume
python3 -m workflow --cases gadolinia analyze --phase report --resume
python3 -m workflow --cases gadolinia physics
python3 -m workflow --cases gadolinia publish --paper 2
```

Terapkan prasyarat dan approve-reuse dari README sebelum analisis.
Paket satu-case tidak membuat perbandingan tiga-case atau paper_context.
Untuk kedua paper, gabungkan hasil case lain dahulu pada server pusat.

Utility opsional:
`python3 -m workflow.exchange --help` untuk arsip hasil;
`python3 -m workflow.transfer --help` untuk transfer SSH.
Keduanya mengangkut data, bukan menjalankan engine analisis alternatif.
