<!-- Last updated: 2026-09-11 21:32:02 WIB -->

# Metode Diagnostik Kalibrasi dan Quality Gate Surrogate GP

## 1. Tujuan

Metode ini memastikan bahwa Gaussian Process (GP) tidak hanya mempunyai
predictive mean yang akurat, tetapi juga predictive distribution yang
terkalibrasi. Pemisahan ini diperlukan karena cross-validated R² dan RMSE
hanya menilai prediksi titik. Reliability analysis, interval prediksi, dan UQ
yang memasukkan emulator uncertainty juga memerlukan standard deviation GP
yang dapat dipercaya.

Implementasi berlaku per QoI dan per kasus reaktor (`none`, `gadolinia`, atau
`erbia`). Hasil antar-kasus tidak digabung pada tahap training.

## 2. Prediksi out-of-fold

Data dibagi menjadi K fold. Untuk setiap fold, GP dilatih tanpa data fold
tersebut, kemudian menghasilkan predictive mean dan standard deviation pada
fold yang ditahan:

\[
\hat{\mu}_{i,\mathrm{OOF}},\qquad
\hat{\sigma}_{i,\mathrm{GP,OOF}}.
\]

Dengan demikian setiap residual dihitung pada titik yang tidak pernah dilihat
model yang memprediksinya. Prediksi in-sample tidak boleh digunakan untuk
diagnostik ini.

File `cv_predictions_<QoI>.csv` menyimpan:

- `y_true`;
- `gp_pred`;
- `gp_predictive_std`;
- `observation_std`;
- `total_predictive_std`;
- `standardized_residual`;
- `pit`;
- `nlpd`;
- `crps`;
- `cv_fold`.

## 3. Definisi ketidakpastian total

### 3.1 QoI dengan noise OpenMC per sampel

Untuk `k_eff`, `k_eff_std` adalah simpangan baku Monte Carlo per sampel.
Noise tersebut diberikan kepada GP melalui `alpha`. Standard deviation dari
prediksi GP kemudian diperlakukan sebagai ketidakpastian latent function dan
digabungkan dengan noise observasi pada titik validasi:

\[
\hat{\sigma}_{i,\mathrm{total}}
=
\sqrt{
\hat{\sigma}_{i,\mathrm{GP,latent}}^2+
\hat{\sigma}_{i,\mathrm{MC}}^2
}.
\]

Rumus ini digunakan karena residual membandingkan predictive mean latent
dengan observasi OpenMC yang masih mengandung noise statistik.

### 3.2 QoI dengan WhiteKernel

Untuk QoI tanpa uncertainty column per sampel, GP memakai `WhiteKernel` untuk
mengestimasi noise global. Standard deviation dari `predict(return_std=True)`
digunakan langsung sebagai `total_predictive_std`; noise tidak ditambahkan
sekali lagi. Interpretasinya adalah gabungan ketidakpastian GP, noise
terestimasi, dan kemungkinan model discrepancy.

Perluasan `NOISE_COLUMNS` dianjurkan apabila kelak OpenMC mengekspor
ketidakpastian tally yang sah untuk QoI lain.

## 4. Standardized residual dan PIT

Standardized residual didefinisikan sebagai:

\[
z_i=
\frac{y_i-\hat{\mu}_{i,\mathrm{OOF}}}
{\hat{\sigma}_{i,\mathrm{total}}}.
\]

Untuk predictive distribution Gaussian yang terkalibrasi secara marginal,
\(z_i\) diharapkan mendekati \(N(0,1)\). Probability integral transform (PIT)
adalah:

\[
u_i=\Phi(z_i),
\]

dan diharapkan mendekati Uniform(0,1).

Yang dilaporkan:

- mean, median, dan standard deviation dari \(z\);
- statistik KS \(D\) dan p-value nominal;
- empirical central coverage 68%, 90%, 95%, dan 99%;
- Wilson confidence interval untuk coverage;
- jumlah \(|z|>1.96\), \(|z|>3\), dan maksimum \(|z|\);
- mean negative log predictive density (NLPD);
- mean continuous ranked probability score (CRPS);
- normal Q–Q plot;
- PIT empirical CDF;
- nominal-versus-empirical coverage plot.

Shapiro–Wilk tidak digunakan sebagai gate. Uji tersebut dapat menolak bentuk
normalitas tanpa menunjukkan apakah predictive variance terlalu kecil atau
terlalu besar, dan dapat memberikan keputusan yang bertentangan dengan KS.

## 5. Interpretasi diagnostik

- `z_mean > 0`: GP cenderung underpredict.
- `z_mean < 0`: GP cenderung overpredict.
- `z_std > 1`: predictive uncertainty terlalu sempit atau GP overconfident.
- `z_std < 1`: predictive uncertainty terlalu lebar atau GP underconfident.
- coverage di bawah nominal: interval terlalu sempit.
- coverage di atas nominal: interval terlalu konservatif.
- Q–Q tail menyimpang: residual mempunyai ekor berat/asimetri.
- PIT berbentuk U: underdispersion/overconfidence.
- PIT menggembung di tengah: overdispersion/underconfidence.

KS p-value disebut *nominal* karena model antar-fold memakai training data
yang overlap, sehingga residual OOF tidak sepenuhnya independen. P-value tidak
boleh dibaca sendirian; statistik \(D\), bias, dispersi, coverage, repeated CV,
dan directional slice holdout harus ikut diperiksa.

## 6. Gate default

Semua batas berada di `config/publication.example.json` dan harus
diarsipkan bersama hasil:

| Kriteria | Default |
|---|---:|
| Minimum sampel kalibrasi | 30 |
| KS alpha | 0,05 |
| Maksimum KS \(D\) | 0,10 |
| Maksimum \(|\bar z|\) | 0,15 |
| Rentang \(s_z\) | 0,80–1,25 |
| Coverage yang digate | 95% |
| Rentang empirical coverage | 90–98% |

Batas ini adalah workflow gate yang transparan, bukan kriteria regulasi
universal. Perubahan harus mempunyai alasan ilmiah, diberi versi, dan tidak
ditentukan setelah melihat hasil hanya untuk meloloskan QoI tertentu.

## 7. Kombinasi dengan accuracy gate

Status akhir ditetapkan sebagai berikut:

| Accuracy gate | Calibration gate | Status publikasi | Global reliability |
|---|---|---|---|
| accepted | passed | accepted | eligible |
| accepted | failed/not available | conditional | tidak eligible |
| conditional | apa pun | conditional | tidak eligible |
| rejected | apa pun | rejected | tidak eligible |

Flag `global_reliability_eligible` berarti GP lolos pemeriksaan OOF global.
Flag tersebut belum membuktikan akurasi lokal di sekitar limit-state.

## 8. Preflight UQ probabilistik dan reliability

Mode UQ `mean_only` hanya mempropagasikan distribusi input melalui predictive
mean. Mode ini tidak memakai predictive standard deviation sebagai besaran
probabilistik dan karena itu tidak diblokir oleh calibration gate, walaupun
accuracy gate tetap perlu dipertimbangkan dalam interpretasi QoI.

Mode `with_gp_uncertainty` secara langsung memakai predictive standard
deviation. `surrogate.run_uq_propagation` karena itu membaca `cv_report.json`
dan menghentikan Mode B jika salah satu QoI yang dipilih belum mempunyai:

1. R² berstatus accepted; dan
2. calibration gate berstatus passed.

Preflight per-QoI dan setiap override eksploratif disimpan dalam
`uq_manifest.json`. Override
`--allow-uncalibrated-gp-uncertainty` tidak menjadikan hasil eligible untuk
publikasi atau penggunaan keselamatan.

`reliability.engine` membaca `cv_report.json` dan konfigurasi gate melalui
`python3 -m workflow reliability`.
Eksekusi dihentikan jika QoI belum mempunyai:

1. R² berstatus accepted; dan
2. calibration gate berstatus passed.

Override `--allow-unvalidated-surrogate` tersedia hanya untuk eksperimen.
Penggunaan override dan alasannya disimpan dalam JSON reliability.

Reliability final masih memerlukan pemeriksaan threshold-specific:

- apakah threshold berada dalam wilayah yang didukung data;
- error dan bias titik OOF terdekat dengan limit-state;
- kestabilan FORM/SORM versus Subset Sampling;
- konfirmasi OpenMC langsung di sekitar design point bila konsekuensinya
  penting bagi keselamatan.

Kalibrasi global yang baik tidak menjamin kalibrasi ekor atau permukaan
limit-state.

## 9. Output dan audit

Training menghasilkan:

```text
<CV>/cv_report.json
<CV>/calibration_<QoI>.json
<CV>/cv_predictions_<QoI>.csv
```

Generator publikasi menghasilkan:

```text
tables/table_surrogate_cv.*
tables/qoi_publication_gate.csv
figures/supplementary/fig_calibration_<QoI>.png
figures/supplementary/fig_calibration_<QoI>.pdf
```

Tabel menyimpan angka authoritative. Gambar digunakan untuk komunikasi dan
harus dapat diregenerasi dari CSV/JSON.

## 10. Tindak lanjut jika kalibrasi gagal

Jangan langsung memperlebar batas gate. Lakukan secara berurutan:

1. periksa missing value, unit, dan uncertainty OpenMC;
2. periksa tally relative error dan histories;
3. periksa hyperparameter yang menyentuh bounds;
4. periksa repeated CV dan directional slice holdout;
5. periksa transformasi QoI;
6. evaluasi kernel alternatif atau heteroscedastic noise model;
7. tambah sampel pada wilayah dengan residual/predictive uncertainty tinggi;
8. pertimbangkan variance recalibration, conformal prediction, atau
   heavy-tailed likelihood pada calibration set terpisah;
9. ulangi kalibrasi pada data yang tidak dipakai untuk memilih metode.

Recalibration dan evaluasi pada data yang sama akan menghasilkan penilaian
yang optimistis dan tidak boleh dipakai sebagai bukti validasi final.

## 11. Rujukan metodologis

- Molczan, Malecha, dan Zacharczuk (2026), *Gaussian Process Surrogate Model
  with Uncertainty Quantification for PWR Pin-Cell Criticality Prediction*:
  empirical interval coverage dan pembandingan uncertainty GP dengan noise
  Monte Carlo.
- Pion dan Vazquez (2025), *A Bayesian framework for calibrating Gaussian
  process predictive distributions*: PIT dan KS-PIT.
- Ginsbourger dan Schärer (2025), *Fast Calculation of Gaussian Process
  Multiple-Fold Cross-Validation Residuals and their Covariances*: covariance
  residual multiple-fold CV.
