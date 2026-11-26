<!-- Last updated: 2026-09-11 21:32:02 WIB -->
# Metode reliability MC-first dan perbandingan absorber

## 1. Tujuan, domain, dan limit state

Domain adalah variasi fabrikasi sesuai `sampling_config.json` pada teras
non-CR, soluble-boron-free, BOL. Tidak dihitung SDM, depletion, atau kecukupan
operasi sepanjang siklus. Fungsi yang dievaluasi adalah mean GP tetap,
`m_j(x)`, untuk output j. Ketidakpastian input mengikuti marginals truncnorm
independen yang sama dengan model; asumsi independensi perlu didukung oleh
pengetahuan fabrikasi, bukan disimpulkan dari LHS.

Untuk batas atas t, g(x)=t-m_j(x); pelanggaran jika g<0 (`greater`). Untuk
batas bawah g(x)=m_j(x)-t (`less`). Nilai tepat sama dicatat tersendiri.
Default k_eff 1.5 dan max_ppf 2.3 adalah screening yang diminta pengguna,
bukan klaim batas regulasi. Nilai target probabilitas tidak dibuat otomatis.

## 2. Quality gate sebelum inference

Gate R² dan kalibrasi existing tidak diperlonggar. CV/OOF, standardized
residual, coverage, dan diagnostik KS mengikuti `docs/CALIBRATION_METHOD.md` serta
`publication/quality_gates.py`. Engine membaca kembali gate sebelum inference.
Conditional/rejected/diagnostik tidak tersedia menghasilkan `blocked_quality`.
Hal itu tidak menghentikan evaluasi case berikutnya. Keberhasilan gate global
tidak menjamin akurasi lokal di permukaan g=0; konfirmasi lokal masih diperlukan
untuk keputusan engineering dekat ambang atau sangat rare event.

## 3. Monte Carlo awal

Bangkitkan N input iid baru dari distribusi tersimpan; jangan memperlakukan
baris LHS sebagai iid Bernoulli. Hitung prediksi per batch untuk membatasi
memori. Cache memakai hash model, distribusi, N, seed, versi engine, serta
checksum array. Threshold tidak masuk kunci cache karena tidak mengubah prediksi.
Perubahan threshold hanya menghitung ulang event/margin dari prediksi sama.

K = jumlah pelanggaran, p_hat = K/N. Laporkan N, K, p_hat, min/max/rerata
output, jumlah tepat pada threshold, serta kuantil margin 1/5/50/95/99%.

Interval Clopper–Pearson dua sisi confidence 1-alpha:

- batas bawah = BetaInv(alpha/2; K, N-K+1), atau 0 bila K=0;
- batas atas = BetaInv(1-alpha/2; K+1, N-K), atau 1 bila K=N.

Batas **satu sisi** menggunakan alpha atau 1-alpha, bukan alpha/2. Untuk
K=0, batas atas satu sisi 95% = 1 - 0.05^(1/N). Untuk K=N, batas bawah
satu sisi 95% = 0.05^(1/N). Pada N=50.000 dan K=0, batas atas sekitar
5.99e-5. Hasil tersebut bukan bukti probabilitas nol.

Lihat [dokumentasi SciPy untuk interval eksak](https://docs.scipy.org/doc/scipy-1.15.0/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html).
Implementasi menggunakan quantile beta agar kompatibel dengan versi SciPy lama.

`max_interval_width` menilai lebar interval dua sisi: sufficient/insufficient,
bukan kelulusan desain. Jika `target_pf` diberikan, batas atas satu sisi di
bawah target menghasilkan `meets_target_on_surrogate`; batas bawah di atas
target menghasilkan `exceeds_target_on_surrogate`; selebihnya inconclusive.
Tanpa target, tidak diberikan putusan engineering.

Seluruh interval ini hanya galat sampling MC pada **fixed surrogate mean**.
Tidak mencakup posterior GP, noise OpenMC, nuclear-data uncertainty, discrepancy,
atau salah spesifikasi distribusi input. Tidak boleh disebut confidence bound
reliability reaktor penuh. Rencana N tetap; tidak dilakukan optional stopping
berulang berdasarkan interval yang sama. Jika kelak memakai stopping adaptif,
dibutuhkan pendekatan sequential inference tersendiri.

## 4. FORM, SORM, dan subset sebagai pemeriksaan tambahan

Default hanya MC. Metode tambahan diaktifkan eksplisit. FORM memperkirakan
probabilitas melalui design point dan aproksimasi orde satu; SORM menggunakan
koreksi Breitung. Keduanya dapat gagal mencari batas ketika t jauh dari output,
atau karena bentuk response/nonlinearitas. Subset Sampling juga dapat gagal
atau kehabisan budget. Lihat [API SubsetSampling OpenTURNS](https://openturns.github.io/openturns/latest/user_manual/_generated/openturns.SubsetSampling.html).

Setiap metode memiliki try/catch, status, pesan error, dan batas evaluasi GP.
`max_calls` pada wrapper menghitung evaluasi titik, termasuk evaluasi batch;
budget metode terpisah dari N Monte Carlo. `mixed_only` berarti metode
tambahan tidak dicoba jika MC seluruhnya satu sisi. Itu **bukan bukti**
limit-state tidak ada. `always` mengizinkan usaha solver dalam kondisi tersebut.

FORM dan SORM independen: hasil FORM yang berhasil tidak dibuang karena SORM
gagal. MC selesai + metode tambahan gagal → `partial`, MC tetap tersedia.
Gate gagal → blocked; input/model invalid → failed. Exception dicatat, tidak
diubah menjadi pf=0. Tidak ada alasan menaikkan threshold Gd agar solver konvergen.

## 5. Case-major, resume, dan status

Urutan per case: review data/model → gate tiap QoI → MC → metode tambahan →
simpan → QoI berikut → case berikut. Setelah semua case diproses, exit 2
bila ada blocked/failed/partial. Status eksekusi terpisah dari event dan
engineering_decision. `reliability_run_manifest.json` menentukan output aktif;
hasil lama yang tidak sesuai run aktif tidak dipublikasikan sebagai hasil baru.

Fingerprint result mencakup criterion, settings, konfigurasi gate dan artefak
model/CV. Prediksi cache boleh dipakai kembali meskipun threshold berubah.
Resume bukan alasan untuk menerima hasil dari GP/CV berbeda.

## 6. Perbandingan efektivitas

Paper 1: uji metodologi memakai none reference dan none–gadolinia. Paper 2:
bandingkan Gd/Er relatif none pada target engineering yang sama. Nilai mean
campaign bukan dasar menetapkan batas berbeda. None dapat diperlakukan sebagai
baseline diagnostic, bukan kandidat absorber yang harus memenuhi spesifikasi.

Bangkitkan input fabrikasi bersama dengan common quantiles dan distribusi
identik; perbedaan bounds/marginals menghentikan perbandingan matched-input.
Konsentrasi poison default nominal. Opsi sampled_shared_quantile menerapkan
quantile poison sama ke marginal masing-masing absorber (common random numbers).
Campaign-level MC tetap memakai seluruh distribusi poison; hasilnya tidak
identik estimand-nya dengan matched-input concentration nominal.

rho=(k-1)/k; reduksi = rho_none-rho_BP; positif berarti BP menurunkan reaktivitas.
Untuk QoI lain, difference=BP-none. Kelima QoI prioritas tampil dalam draft,
dengan gate masing-masing. Menyetujui dua model secara marginal belum membuktikan
akurasi selisihnya; jangan mengasumsikan galat GP independen untuk interval selisih.
Target minimum reduksi tidak dibuat otomatis. Uji gabungan diaktifkan melalui
`comparison.joint_criteria` (default kosong), memakai output/threshold/direction
dan basis eksplisit. Event adalah union pelanggaran criterion absorber dan,
bila diisi, kegagalan memenuhi `delta_rho_min`. Semua output terkait harus
eligible pada pasangan model. Dependensi antar-QoI dipertahankan melalui input
yang sama, bukan dengan mengalikan probabilitas marginal. Hasil tetap screening
pada fixed means, bukan joint reactor acceptance otomatis.

## 7. Batas klaim publikasi

Plot/tabel menampilkan status blocked/not_executed/failed; tidak mengisi angka
yang tidak ada dengan nol. Lima QoI prioritas tetap menjadi objek perbaikan.
Screening di BOL tidak membuktikan kecukupan burnup, operability, SDM, maupun
keselamatan seluruh siklus. Perlu data fisika tambahan untuk perluasan tersebut.
