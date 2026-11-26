<!-- Last updated: 2026-09-11 21:32:02 WIB -->

# Notebook Validasi Manual OpenMC

Notebook `manual_openmc_model_validation.ipynb` digunakan untuk menelusuri satu
model flexBP non-control-rod dari input sampai QoI. Notebook bukan pengganti
`reactor/run_lhs.py` dan bukan generator dataset surrogate.

## Menjalankan notebook

```bash
conda activate openmc-env
cd 20260911-surrogate_flexBP_reliability_pub
jupyter lab notebooks/manual_openmc_model_validation.ipynb
```

Pilih kernel `Python (openmc-env)`. Bila kernel belum terdaftar:

```bash
conda activate openmc-env
python -m ipykernel install --user \
  --name openmc-env \
  --display-name "Python (openmc-env)"
```

## Mode eksekusi

| Mode | `RUN_OPENMC` | Tujuan | Interpretasi QoI |
|---|---:|---|---|
| `geometry_only` | `False` | Material, XML, tally, dan plot geometri | Tidak ada QoI transport |
| `quick_check` | `True` | Smoke test executable dan alur statepoint | Diagnostik saja |
| `production` | `True` | Evaluasi manual dengan setting resmi | Dapat dianalisis setelah QA |

`RUN_OPENMC=False` adalah nilai default. Pengguna harus mengaktifkan transport
secara eksplisit. Mode produksi membaca setting dari `reactor/simulation_config.py`:

- 30.000 particles;
- 160 batches;
- 40 inactive batches;
- 5 generations per batch.

## Struktur keluaran

```text
notebook_runs/
└── manual_<poison>_<design_id>/
    ├── materials.xml
    ├── geometry.xml
    ├── settings.xml
    ├── tallies.xml
    ├── pin_geometry_map.csv
    ├── manual_input_manifest.json
    ├── statepoint.*.h5
    └── manual_plots/
```

Design ID berasal dari parameter model, poison, run mode, cross-section path,
quick settings, dan hash source. Karena itu statepoint dari input atau versi
source berbeda tidak dipilih secara diam-diam.

## Pemeriksaan yang tersedia

- material, densitas, temperatur, dan daftar nuclide;
- settings dan active histories;
- daftar tally/filter/score;
- surface boundary dan bounding box;
- peta FA 15×15 dan core 9×9;
- plot XY pada elevasi spacer/non-spacer, XZ core, dan zoom FA;
- geometry-debug opsional;
- `k_eff` dan simpangan baku;
- assembly, pin, dan axial PPF;
- separable dan direct hot-channel Fq;
- Shannon entropy dan `k_generation`;
- power distribution, spektrum, group flux, reaction rate, leakage, dan
  neutron balance;
- checklist programatik serta checklist visual pengguna.

## Batas interpretasi

Full-core dengan boundary vacuum menghasilkan `k_eff`. Jangan menamainya
`k_inf`. Infinite multiplication factor membutuhkan model FA tersendiri dengan
boundary reflective atau periodic.

Hasil `quick_check` tidak boleh digunakan untuk publikasi, UQ/SA, reliability,
atau penetapan batas desain. Plot yang terlihat masuk akal juga belum cukup;
periksa geometry-debug, source convergence, tally relative error, dan definisi
QoI.

## Membangun ulang notebook

Notebook merupakan artefak generated. Setelah mengubah builder, bangun ulang:

```bash
conda activate openmc-env
python notebooks/build_manual_openmc_validation_notebook.py
```

Builder menjalankan `nbformat.validate()` sebelum menulis notebook.

## Notebook standalone engineering smoke test

Notebook utama di atas tetap terhubung ke model authoritative. Untuk audit
independen yang tidak mengimpor modul project, gunakan:

```text
standalone_openmc_audit/manual_openmc_noncr_engineering_smoke_test.ipynb
```

Notebook standalone menulis model audit secara inline, menggunakan quick
settings 5/30/10/5.000, dan mengisolasi semua output di subfolder
`standalone_openmc_audit/artifacts/`. Nilainya tidak boleh dipakai sebagai
hasil campaign atau publikasi. Petunjuk lengkap tersedia di
`standalone_openmc_audit/README.md`.
