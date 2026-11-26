<!-- Last updated: 2026-11-15 10:00:00 WIB -->
# Parameter kinetika dan koefisien reaktivitas: FTC, MTC, koefisien void, β<sub>eff</sub>, Λ

Folder ini menghitung FTC, MTC, koefisien void, β<sub>eff</sub>, dan Λ dari model OpenMC
`reactor/base_model.py::generate_core_xmls`. Model ini sama dengan model LHS 20260911.
Geometri, material, dan nilai nominalnya tidak diubah. Ada dua file yang diganti:

- `settings.xml`: jumlah partikel dan batch lebih kecil, sumber kotak seragam pada
  region fisil (bukan sumber titik), dan IFP aktif.
- `tallies.xml`: hanya berisi tally yang dibutuhkan, tanpa tally pin, mesh, atau spektrum.

## Isi folder

| File | Fungsi |
|---|---|
| `kinetics_config.json` | Suhu dan fraksi void perturbasi, profil Monte Carlo, IFP, path cross section |
| `kinetics_common.py` | Daftar case, nama folder, dan setelan yang dipakai bersama |
| `build_cases.py` | Membuat XML untuk setiap case di `runs/<reaktor>_<profil>/<case>/` |
| `run_cases.py` | Menjalankan OpenMC per case. Case yang sudah selesai dilewati |
| `analyze_kinetics.py` | Membaca statepoint, lalu menulis CSV, JSON, dan plot ke `results/` |
| `kinetics_analysis.ipynb` | Menampilkan hasil `analyze_kinetics.py` |
| `kinetics_config_Tm582.json` | Campaign khusus MTC dan void di sekitar T<sub>m</sub> = 582 K |
| `analyze_mtc_void.py` | Pembaca hasil campaign MTC/void (ringkasan khusus, CSV, JSON) |

## Case

| Case | T<sub>f</sub> (K) | T<sub>m</sub> (K) | Catatan |
|---|---|---|---|
| `nominal` | 900 | 571 | Tally IFP, laju (ν, νd, 1/v), dan 6 grup prekursor |
| `ftc_Tf600K`, `ftc_Tf1200K` | 600 / 1200 | 571 | Hanya suhu bahan bakar yang berubah |
| `mtc_Tm551K`, `mtc_Tm591K` | 900 | 551 / 591 | Suhu dan densitas air berubah (IAPWS97, 15 MPa) |
| `void_5pct`, `void_10pct` | 900 | 571 | Densitas air pendingin teras turun 5 / 10 % pada suhu tetap |
| `prompt` | 900 | 571 | `create_delayed_neutrons=False` untuk β<sub>eff</sub> = 1 − k<sub>p</sub>/k |

Suhu 600, 900, dan 1200 K tersedia langsung di ENDF/B-VIII.1, jadi FTC tidak bergantung
pada interpolasi suhu. S(α,β) H₂O tersedia per 5 K.

## Profil Monte Carlo

Setelan produksi LHS adalah 30.000 × 5 generasi × 160 batch (40 inactive), yaitu
18 juta history aktif. Profil di sini memakai 1 generasi per batch.

| Profil | Partikel | Batch / inactive | History aktif | Kegunaan |
|---|---|---|---|---|
| `smoke` | 2.000 | 40 / 20 | 40 ribu | Uji pipeline saja, sumber belum konvergen |
| `quick` | 10.000 | 160 / 80 | 0,8 juta | Estimasi kasar |
| `standard` (default) | 20.000 | 200 / 100 | 2 juta | Hasil yang dilaporkan |
| `fine` | 40.000 | 250 / 100 | 6 juta | Bila ketidakpastian MTC atau β<sub>eff</sub> masih besar |

Pada profil `standard`, perkiraan 1σ adalah sebagai berikut. Angka ini diekstrapolasi
dari uji smoke dengan asumsi σ ∝ 1/√N.

- FTC: sekitar ±0,08 pcm/K
- MTC: sekitar ±1,2 pcm/K
- Koefisien void (titik 5 / 10 %): sekitar ±4,5 pcm/%void
- β<sub>eff</sub> IFP: sekitar ±15 pcm
- Λ: sekitar ±0,03 µs

β<sub>eff</sub> dari metode 1 − k<sub>p</sub>/k jauh lebih kasar (sekitar ±60 pcm), jadi
hanya dipakai sebagai pembanding. Untuk mengecilkan ketidakpastian MTC, perlebar
`mtc_mod_temps` (misalnya 541/601 K) atau tambahkan titik. Fit linear berbobot memakai semua titik.

## Cara menjalankan (server, environment OpenMC aktif, dari root project 20260911)

```bash
conda activate openmc-env
python3 kinetics_parameters/build_cases.py --profile standard
mkdir -p kinetics_parameters/runs
nohup python3 -u kinetics_parameters/run_cases.py --profile standard --threads 32 \
  > kinetics_parameters/runs/run_standard.log 2>&1 < /dev/null &
# setelah selesai:
python3 kinetics_parameters/analyze_kinetics.py --profile standard
```

- Untuk gadolinia atau erbia, tambahkan `--reactor-type gadolinia` pada ketiga perintah.
  Hasilnya ditulis ke `runs/gadolinia_standard/`.
- Path cross section default adalah `$OPENMC_CROSS_SECTIONS` (server). Di mesin lain,
  tambahkan `--cross-sections <path>` pada `build_cases.py`.
- Satu case dapat diulang dengan `--only nominal --force` (build) lalu `--only nominal` (run).

Output analisis ditulis ke `runs/<reaktor>_<profil>/results/`:

- `kinetics_summary.json`
- `case_table.csv`
- `delayed_groups.csv`
- `reactivity_coefficients.png` (FTC, MTC, void)
- `convergence_k_entropy.png`

## Campaign khusus: MTC dan koefisien void di sekitar 582 K

Config: `kinetics_config_Tm582.json` (`campaign_tag: "Tm582"`). Hasilnya ditulis ke
`runs/none_Tm582_<profil>/`, terpisah dari campaign 571 K. Kondisinya: T<sub>f</sub> = 900 K,
P = 15 MPa, BOL, tanpa boron, tanpa batang kendali, tanpa Xe. Case FTC dan prompt tidak dijalankan.

| Case | T<sub>m</sub> (K) | Void (%) | Densitas air pendingin teras (g/cc) |
|---|---|---|---|
| `mtc_Tm562K` | 562 | 0 | 0,7475 |
| `mtc_Tm572K` | 572 | 0 | 0,7279 |
| `nominal` (+ IFP) | 582 | 0 | 0,7063 |
| `mtc_Tm592K` | 592 | 0 | 0,6818 |
| `mtc_Tm602K` | 602 | 0 | 0,6533 |
| `void_5pct` | 582 | 5 | 0,6710 |
| `void_10pct` | 582 | 10 | 0,6356 |

Mengapa lima titik MTC: T<sub>sat</sub> pada 15 MPa adalah 615 K, sehingga densitas air di
rentang ini nonlinier. dρ<sub>w</sub>/dT sekitar −0,0020 g/cc/K di 567 K dan −0,0029 g/cc/K
di 597 K. Akibatnya beda pusat ±20 K bukan kemiringan tepat di 582 K. Nilai yang
direkomendasikan adalah kemiringan lokal dari fit kuadratik berbobot,
ρ = c₀ + c₁(T − 582) + c₂(T − 582)², sehingga MTC(582 K) = c₁. Beda pusat ±10 K dan ±20 K
serta fit linear tetap dilaporkan sebagai pembanding. Bila χ²/dof fit kuadratik ≫ 1,
periksa titik yang menyimpang atau entropi.

```bash
python3 kinetics_parameters/build_cases.py --config kinetics_parameters/kinetics_config_Tm582.json --profile standard
nohup python3 -u kinetics_parameters/run_cases.py --config kinetics_parameters/kinetics_config_Tm582.json \
  --profile standard --threads 32 > kinetics_parameters/runs/run_Tm582.log 2>&1 < /dev/null &
python3 kinetics_parameters/analyze_mtc_void.py --profile standard
```

`analyze_mtc_void.py` memakai `kinetics_config_Tm582.json` secara default. Output tambahannya
di `results/`:

- `mtc_void_summary.json`: MTC (kuadratik, beda pusat, linear, kelengkungan), koefisien void
  (pcm/%void dan pcm/(g/cc)), Δρ setiap titik, dan estimasi komponen densitas MTC;
- `mtc_void_points.csv`: k, ρ, Δρ, dan densitas air setiap case.

Estimasi komponen densitas MTC dihitung sebagai koefisien void × (−d ln ρ<sub>w</sub>/dT).
Angka ini hanya indikatif dan tidak sama dengan MTC karena tiga hal:
- void hanya mengenai pendingin teras;
- void tidak mengubah suhu S(α,β);
- MTC mengubah seluruh air, termasuk reflektor.

Untuk suhu lain, salin config ini lalu ubah `campaign_tag`, `nominal.mod_temp`, dan
`mtc_mod_temps`. Pada 15 MPa, jaga T<sub>m</sub> di bawah sekitar 610 K (fase cair).

Perkiraan 1σ pada profil `standard`, diekstrapolasi dari smoke:
- MTC kuadratik @582 K: sekitar ±1 pcm/K;
- koefisien void: sekitar ±4 pcm/%void.

## Definisi

- ρ = (k − 1)/k, dengan σ<sub>ρ</sub> = σ<sub>k</sub>/k². k adalah combined estimator OpenMC.
- FTC dan MTC dihitung dengan dua cara:
  - beda pusat (ρ(T<sub>max</sub>) − ρ(T<sub>min</sub>))/ΔT;
  - fit linear berbobot 1/σ².
- Koefisien void = dρ/dα dalam pcm/%void. α adalah penurunan densitas air pendingin
  dalam persen, pada suhu dan S(α,β) tetap (571 K). Nominal = 0 %. Δρ setiap titik juga
  dilaporkan (`drho_vs_x0_pcm`).
  - `void_region: "core"` (default): hanya air di dalam fuel assembly yang di-void, yaitu
    celah pin, water pin/guide thimble, dan celah antar-assembly di sel spacer. Builder
    memisahkannya sebagai material `coolant_voided`. Air reflektor dan water assembly
    tetap nominal. Builder berhenti dengan error bila jumlah sel pendingin ≠ 11.
  - `void_region: "all"`: seluruh air ikut di-void, termasuk reflektor.
- FTC juga dihitung dari fit ρ = a + b√T, sehingga FTC(T₀) = b/(2√T₀).
- β<sub>eff</sub> dan Λ dihitung dengan IFP (OpenMC ≥ 0.15.1), dengan
  `ifp_n_generation = 10`:
  - β<sub>eff</sub> = ifp-beta-numerator / ifp-denominator;
  - Λ = ifp-time-numerator / (ifp-denominator · k).
  Hasil hitungan manual diperiksa terhadap `StatePoint.get_kinetics_parameters()`.
- Besaran pembanding yang tidak diberi bobot adjoint:
  - β = νd/ν;
  - Λ<sub>1/v</sub> = ∫φ/v / ∫νΣ<sub>f</sub>φ;
  - λ<sub>i</sub> = decay-rate<sub>i</sub>/νd<sub>i</sub>.
- Data 6 grup prekursor ada di `results/delayed_groups.csv`:
  - `beta_eff_i_ifp`: β<sub>eff,i</sub> langsung dari IFP per grup (`ifp_beta_per_group: true`,
    aktif secara default). Jumlah keenam grup identik dengan β<sub>eff</sub> total IFP.
    Ketidakpastiannya per grup jauh lebih besar daripada total.
  - `beta_eff_i_scaled` = β<sub>i</sub> · β<sub>eff</sub>/β: pendekatan halus yang
    mempertahankan bentuk spektrum grup tak berbobot.
  - `beta_i_unweighted` dan `lambda_i_per_s`. λ<sub>i</sub> praktis hanya bergantung pada
    data nuklir dan campuran isotop fisil, sehingga ketidakpastiannya sangat kecil.
  - Konstanta peluruhan satu grup: λ = Σβ<sub>i</sub>/Σ(β<sub>i</sub>/λ<sub>i</sub>),
    disimpan sebagai `lambda_1group_per_s` di `kinetics_summary.json`.

## Batas interpretasi

- Kondisi BOL, tanpa boron terlarut dan tanpa batang kendali, sesuai model dasar.
  Karena k<sub>eff</sub> ≈ 1,48, nilai ini adalah koefisien untuk teras superkritis
  tanpa kompensasi, bukan kondisi kritis operasi.
- MTC tanpa boron biasanya lebih negatif daripada MTC teras berboron.
- Void dimodelkan sebagai penurunan densitas homogen, bukan gelembung lokal atau
  distribusi void aksial. Koefisien yang dihasilkan adalah koefisien void rata-rata teras
  untuk fraksi kecil (≤ 10 %).
- MTC juga mencakup efek densitas, tetapi pada seluruh air termasuk reflektor dan
  ditambah efek spektrum S(α,β). Karena itu, MTC dan koefisien void tidak bisa dikonversi
  langsung satu ke yang lain.
- Suhu klad dan gap tetap 600 K. Pada case MTC, spacer ikut suhu moderator. Suhu U3Si2
  dibuat seragam. Densitas bahan bakar tidak diekspansikan termal, jadi FTC di sini
  murni efek Doppler.
- Ketidakpastian rasio tally dihitung dengan anggapan pembilang dan penyebut independen.
  Run antar-case juga dianggap independen. Kedua anggapan ini membuat σ cenderung konservatif.
- Periksa `entropy_checks`. Jika statusnya `check`, sumber mungkin belum stasioner.
  Naikkan `inactive` atau pakai profil `fine`, lalu jalankan ulang.
