<!-- Last updated: 2026-08-31 09:16:00 WIB -->

# Hybrid LHS Workflow — flexBP

Folder ini adalah snapshot source-only 20260831 yang meneruskan implementasi
20260726. Folder sumber dan baseline tidak diubah. `poison_type` dan
seluruh distribusi input disimpan di manifest design; runner tidak membuat
ulang LHS atau menebak konfigurasi dari command line.

Untuk ingest tiga campaign OpenMC yang sudah selesai, gunakan
`CENTRALIZED_OPENMC_WORKFLOW.md`, bukan bagian augmented historis di bawah.

Untuk eksekusi baru, gunakan struktur `campaign_results/<TAG>/` yang dibuat
oleh `init_campaign.py`. Dua mode UQ harus disimpan terpisah di
`05_uq/mean_only` dan `05_uq/with_gp_uncertainty`; SA/HSIC memakai
`mean_only`. Contoh end-to-end authoritative berada di `README.md`, sedangkan
generator jurnal dijelaskan di `publication/HOWTO_PUBLICATION.md`.

## Augment dataset erbia 10 wt% yang telah selesai

Dataset `lhs_runs_erbia` berisi 1.000 sampel Er2O3 nominal 10 wt%, rentang
9,5–10,5 wt%, dan seed `54321`. Rekonstruksi lokal cocok 1.000/1.000 baris.
Nama production bundle historis adalah:

```text
lhs_designs/erbia_10wt_augmented_n2000.csv
lhs_designs/erbia_10wt_augmented_n2000.manifest.json
lhs_designs/erbia_10wt_augmented_n2000.validation.json
```

Design ID adalah `69fa269d9d86b57d` dan checksum CSV adalah
`945df985a3759e1245685f0272589d1d66b43e54fa81263511f894084c690cc3`.
Bundle tidak disertakan dalam snapshot source-only 20260831 dan harus diimpor
dari arsip tervalidasi bila workflow augmented hendak direproduksi. Command
pembuatannya dipertahankan sebagai provenance, bukan instruksi default:

```bash
python -m lhs_campaign_tools.prepare_design \
  --mode augment \
  --config lhs_campaign_config.py \
  --poison-type erbia \
  --poison-concentration 10.0 \
  --poison-relative-range 0.05 \
  --total-samples 2000 \
  --base-results lhs_runs_erbia/lhs_sensitivity_results.csv \
  --base-seed 54321 --augmentation-seed 98765 \
  --candidates 32 \
  --output lhs_designs/erbia_10wt_augmented_n2000.csv
```

Proses preparation akan berhenti jika titik lama tidak dapat direkonstruksi,
ada duplikasi eksak/5-desimal, nilai keluar batas, atau strata batch/union tidak
eksak. Jangan melanjutkan bila validation JSON tidak menyatakan
`"validated": true`.

Dry-run dan eksekusi hanya batch tambahan:

```bash
python run_lhs.py \
  --design-file lhs_designs/erbia_10wt_augmented_n2000.csv \
  --poison-type erbia \
  --slice batch_2_augmented --start 1001 --stop 2000 \
  --runs-dir lhs_runs_erbia \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results.csv \
  --resume --dry-run

python run_lhs.py \
  --design-file lhs_designs/erbia_10wt_augmented_n2000.csv \
  --poison-type erbia \
  --slice batch_2_augmented --start 1001 --stop 2000 \
  --runs-dir lhs_runs_erbia \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results.csv \
  --resume
```

`--poison-type` pada runner bersifat assertion opsional. Jika diberikan dan
berbeda dari manifest, runner berhenti. Untuk `none` atau `erbia`, ganti nilai
poison dan nama folder/design secara konsisten. Untuk konsentrasi nominal atau
rentang poison nondefault, tambahkan `--poison-concentration` dan
`--poison-relative-range` saat menyiapkan design.

Post-processing inkremental hanya statepoint tambahan:

```bash
python postprocess_statepoints.py \
  --poison-type erbia --runs-dir lhs_runs_erbia \
  --iteration-min 1001 --iteration-max 2000
```

## Kampanye baru: direct-sliced N

Untuk kampanye yang belum dimulai, susun N titik sejak awal dan jalankan dua
slice sama besar. Contoh 2.000 titik erbia:

```bash
python -m lhs_campaign_tools.prepare_design \
  --mode direct-sliced \
  --config lhs_campaign_config.py \
  --poison-type erbia --poison-concentration 10.0 \
  --total-samples 2000 --slices 2 --seed 20260714 \
  --candidates 32 \
  --output lhs_designs/erbia_direct_sliced_n2000.csv

python run_lhs.py --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --slice slice_1 --runs-dir lhs_runs_erbia_direct_n2000 --resume --dry-run
python run_lhs.py --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --slice slice_1 --runs-dir lhs_runs_erbia_direct_n2000 --resume
python run_lhs.py --design-file lhs_designs/erbia_direct_sliced_n2000.csv \
  --slice slice_2 --runs-dir lhs_runs_erbia_direct_n2000 --resume
```

Artefak `lhs_designs/test_direct_sliced_n32.*` adalah smoke-test gadolinia,
bukan design produksi.

## Validitas, reliability, dan robustness

Sesudah CSV gabungan siap:

```bash
python -m surrogate.train_surrogates \
  --poison-type erbia \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results_postprocessed.csv \
  --models-dir surrogate_models_erbia_10wt_n2000 \
  --with-pce --gp-restarts 2 -j -1

python -m surrogate.validate_augmentation \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results_postprocessed.csv \
  --design-file lhs_designs/erbia_10wt_augmented_n2000.csv \
  --output-dir augmentation_validation_erbia_10wt \
  --models gp pce --cv-folds 5 --repeats 3 \
  --threshold 'k_eff<1.0' --threshold 'max_ppf>1.5'

python analyze_lhs_uq_results.py \
  --results-csv lhs_runs_erbia/lhs_sensitivity_results_postprocessed.csv \
  --output-dir lhs_runs_erbia/lhs_analysis_n2000
```

Validator memisahkan shuffled CV dari holdout antar-slice, menilai learning
curve, kalibrasi interval GP, stabilitas prediksi/ranking sensitivitas, dan
failure probability dengan Wilson 95% CI. Threshold di atas hanyalah contoh;
gunakan limit rekayasa yang benar. Setelah combined surrogate lolos audit,
jalankan `surrogate.run_reliability` untuk FORM/SORM/Subset Sampling.

Jangan mengedit design CSV manual. Checksum manifest sengaja membuat runner
menolak design yang berubah.
