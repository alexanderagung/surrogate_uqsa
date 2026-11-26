<!-- Last updated: 2026-08-31 09:16:00 WIB -->

# Source snapshot 20260831

Folder ini merupakan snapshot source-only dari working tree lokal
`20260726-surrogate_flexBP_hybridLHS_pub` pada 31 Agustus 2026. Base Git commit
working tree sumber adalah `f275bdfd25a7200652adcac12852c866c054e88d`, tetapi
snapshot juga memasukkan perubahan working-tree sesudah commit tersebut,
termasuk calibration diagnostics, publication workflow, OpenMC convergence,
dan campaign exchange.

Snapshot tidak menyalin `.git`, campaign results, model joblib, plot hasil,
statepoint, notebook artifacts, cache, atau output publikasi lama. Tambahan
khusus snapshot ini adalah full-statepoint centralization workflow,
SHA-256 transfer manifest, basic/deep statepoint audit, dan regression tests.

Provenance OpenMC dan provenance analisis harus tetap dipisahkan:

- statepoint produksi: source bertimestamp 2026-07-27 03:26:43 WIB;
- analisis/calibration/publication: snapshot 20260831 ini.
