<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Campaign baru: direct-sliced atau augmented

Jangan gunakan jalur ini bila hanya ingin memakai hasil lama. Dari root
project dengan environment OpenMC dan nuclear data tersedia:

```bash
python3 -m workflow init
```

Edit root/tag dan design_name di campaigns.json. Jika N bukan 2000, ubah
juga expected_samples di analysis.json. Contoh default 2000 sampel:

```bash
python3 -m workflow design --total-samples 2000 --slices 2 --dry-run
python3 -m workflow design --total-samples 2000 --slices 2
python3 -m workflow run-openmc --slice-id slice_1 --resume --dry-run
python3 -m workflow run-openmc --slice-id slice_1 --resume
python3 -m workflow run-openmc --slice-id slice_2 --resume
```

Desain disusun penuh di awal. Tanpa slice-id, run mencakup seluruh desain.
Pilih satu case dengan `--cases none` **sebelum subcommand**.
Opsi `--cross-sections /path/cross_sections.xml` diberikan ke run-openmc.
Hanya run-openmc menjalankan simulasi. Resume memakai bundle yang sama.

Nominal poison default: none=0; gadolinia/erbia=10 wt%. Untuk override,
tambahkan poison_concentration pada record campaign sebelum membuat desain.
Nilai aktual disampling menurut sampling/config.py: nominal 10 bukan berarti
seluruh sampel tepat 10. Produksi memakai reactor/simulation_config.py:
30000 particles, 160 batches, 40 inactive, 5 generations/batch.
openmc_audit_settings di analysis.json harus mencerminkan run aktual;
mengubahnya tidak mengubah sejarah setting run lama.

## Augment

Pilih tepat satu case dan root/tag baru yang belum mempunyai bundle:

```bash
python3 -m workflow --cases erbia design --mode augment \
  --total-samples 2000 --base-results /absolute/path/erbia/base_results.csv \
  --base-seed 54321 --seed 98765 --dry-run
```

Periksa base seed dan input config sumber, kemudian ulang tanpa dry-run.
Jangan menebak base seed. Desain baru tidak otomatis memindahkan hasil awal.
Siapkan hasil dasar/metadata dengan identitas yang konsisten sebelum
`run-openmc --start 1001 --stop 2000 --resume`.
Lihat [metode sampling](SAMPLING_METHOD.md) untuk kontrak bundle/identitas.

## Setelah run

```bash
python3 -m workflow check-openmc --level basic --jobs 4
python3 -m workflow check-openmc --level deep --jobs 4
python3 -m workflow postprocess
python3 -m workflow audit
```

Laporan audit: 09_logs/workflow/openmc_audit_basic atau openmc_audit_deep.
Tinjau status sampel dan perbaiki/resume kegagalan. Approve 01_openmc dengan
alasan berbasis audit sebelum pretrain. Artefak asli ada di 01_openmc;
CSV postprocessed tidak menggantikan kewajiban memeriksa sampel gagal.
