<!-- Last updated: 2026-09-11 21:32:02 WIB -->

# Standalone OpenMC Engineering Smoke Test — non-CR

`manual_openmc_noncr_engineering_smoke_test.ipynb` adalah notebook mandiri
untuk memeriksa material, geometri pin/FA/core, XML round-trip,
geometry-debug, quick transport, serta hasil awal model flexBP tanpa control
rod.

Notebook tidak mengimpor `reactor/base_model.py`, `reactor/run_lhs.py`, konfigurasi campaign,
atau modul surrogate/UQ. Semua definisi audit ditulis inline dan diberi basis
`AUDIT_ONLY_BOL_HFP_NO_XE_SM_NO_SOLUBLE_BORON`.

## Menjalankan

```bash
conda activate openmc-env
cd 20260911-surrogate_flexBP_reliability_pub
jupyter lab notebooks/standalone_openmc_audit/manual_openmc_noncr_engineering_smoke_test.ipynb
```

Simpan notebook setelah mengubah input atau kode inline dan sebelum
menjalankan cell ekspor. SHA-256 file notebook ikut direkam dalam fingerprint
artefak.

Jika nuclear data tidak ditemukan otomatis, tetapkan:

```bash
export OPENMC_CROSS_SECTIONS=/path/to/cross_sections.xml
```

## Pengaman

Notebook hasil builder selalu dimulai dengan:

```python
RUN_OPENMC_PLOTS = False
RUN_GEOMETRY_DEBUG = False
RUN_OPENMC = False
```

Jalankan audit statik dahulu. Aktifkan plot executable, kemudian
geometry-debug, dan terakhir quick transport secara bertahap. Quick settings
adalah 5 generations/batch, 30 batches, 10 inactive batches, dan 5.000
particles; hasilnya bukan hasil produksi atau publikasi.

Kasus yang tersedia:

```python
POISON_TYPE = "none"       # concentration = 0
POISON_TYPE = "gadolinia"  # misalnya concentration = 10
POISON_TYPE = "erbia"      # misalnya concentration = 10
```

## Artefak

Setiap konfigurasi mempunyai fingerprint 12 karakter. Output ditulis ke:

```text
notebooks/standalone_openmc_audit/artifacts/
└── <RUN_TAG>_<AUDIT_ID>/
    ├── audit_inputs.json
    ├── material_audit.csv
    ├── pin_geometry_map.csv
    ├── materials.xml
    ├── geometry.xml
    ├── settings.xml
    ├── tallies.xml
    ├── plots.xml
    ├── xml_inventory.csv
    ├── xml_roundtrip.csv
    ├── audit_checklist.csv
    ├── statepoint.*.h5              # bila transport dijalankan
    ├── quick_run_summary.csv        # bila transport berhasil
    └── pin_power_results.csv        # bila transport berhasil
```

## Pemeriksaan

- material U3Si2 A/B/C, Gd2O3/Er2O3 opsional, moderator IAPWS, SiC,
  helium, dan spacer;
- peta FA 15×15, 17 water pins, dan 32 poison-pin locations;
- loading core 9×9 dengan 12 water assemblies;
- plot pin, FA, core XY spacer/non-spacer, dan core XZ;
- vacuum boundaries dan pembacaan ulang seluruh XML;
- radial/axial kappa-fission dan pin-level fission;
- `k_eff`, uncertainty, radial/axial/pin PPF, Shannon entropy, dan
  `k_generation`;
- checklist PASS/FAIL/NOT RUN yang disimpan sebagai CSV.

## Batas penggunaan

Notebook adalah implementasi inline independen untuk engineering smoke test.
Ia dapat mengalami drift dari model authoritative, sehingga parameter,
loading map, XML, dan hasil nominal harus dibandingkan secara eksplisit.
Full-core vacuum calculation menghasilkan `k_eff`, bukan `k_inf`. Notebook
tidak menggantikan campaign, convergence study, surrogate, UQ/SA,
reliability, atau quality gate publikasi.

## Regenerasi

```bash
conda activate openmc-env
python notebooks/standalone_openmc_audit/build_standalone_noncr_smoke_test.py
```

Builder memvalidasi nbformat, memberikan cell ID stabil, dan menolak output
yang kehilangan salah satu guard aman.
