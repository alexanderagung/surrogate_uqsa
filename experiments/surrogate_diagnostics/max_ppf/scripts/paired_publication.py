# Last updated: 2026-10-22 05:15:00 WIB
"""Evaluasi berpasangan k_eff/max_ppf untuk publikasi; tanpa fit atau transport."""
from __future__ import annotations

import argparse
import html
import importlib.metadata
import json
from pathlib import Path
import warnings
import xml.etree.ElementTree as ET

import numpy as np
import pandas as pd
from scipy.stats import kstest, norm, t

import followup as f
import stage_e as e
from joint_evaluation import verify_training

QOIS = ('k_eff', 'max_ppf')
LABELS = {'k_eff': r'$k_{\mathrm{eff}}$', 'max_ppf': 'Assembly radial PPF'}
SETTINGS = ('particles', 'batches', 'inactive', 'generations_per_batch')


def indexed_csv(path):
    data = pd.read_csv(path).set_index('iteration')
    if data.empty or data.index.has_duplicates or data.index.hasnans:
        raise ValueError(f'Iteration kosong/duplikat: {path}')
    return data


def check_finite(values, name):
    if not np.isfinite(np.asarray(values, dtype=float)).all():
        raise ValueError(f'Nilai nonfinite: {name}')


def score(y, prediction):
    y, prediction = np.asarray(y, float), np.asarray(prediction, float)
    check_finite([y, prediction], 'label/prediksi')
    result = f.metrics(y, prediction)
    result['bias'] = float(np.mean(y - prediction))
    return result


def bootstrap_metrics(y, prediction, indices):
    # Unit resampling adalah desain, bukan seed; indeks sama dipakai kedua QoI.
    result = score(y, prediction)
    if result['r2'] is None:
        raise ValueError('Variasi acuan nol')
    samples = [score(y[i], prediction[i]) for i in indices]
    for key in ('r2', 'rmse', 'mae', 'bias'):
        valid = [x[key] for x in samples if x[key] is not None]
        if len(valid) < .95 * len(indices):
            raise ValueError('Terlalu banyak bootstrap degenerat')
        result[key + '_ci_low'], result[key + '_ci_high'] = map(
            float, np.quantile(valid, [.025, .975]))
    return result


def historical_evaluation(cv_dir, train, snapshot):
    report = json.loads((cv_dir / 'cv_report.json').read_text())
    summaries, folds, frames = [], [], {}
    for q in QOIS:
        d = indexed_csv(cv_dir / f'cv_predictions_{q}.csv')
        if set(d.index) != set(train.index):
            raise ValueError(f'Cakupan OOF berbeda: {q}')
        d = d.loc[train.index]
        check_finite(d[['y_true', 'gp_pred', 'cv_fold']], q)
        if not np.allclose(d.y_true, train[q], rtol=1e-7, atol=1e-7):
            raise ValueError(f'Target OOF berbeda dari training: {q}')
        if not np.array_equal(d.cv_fold, snapshot.cv_fold):
            raise ValueError(f'Fold OOF berbeda dari snapshot E: {q}')
        if not np.allclose(d.cv_fold, d.cv_fold.astype(int)) or d.cv_fold.nunique() < 2:
            raise ValueError('Identitas fold invalid')
        if not np.array_equal(d.sampling_batch, snapshot.sampling_batch):
            raise ValueError('Identitas slice berbeda')
        if q == 'max_ppf' and not np.allclose(d.gp_pred, snapshot.gp_pred, atol=1e-10, rtol=1e-8):
            raise ValueError('OOF max_ppf bukan snapshot historis E')
        rows = []
        for fold, part in d.groupby('cv_fold'):
            rows.append(dict(qoi=q, fold=int(fold), n_test=len(part),
                             n_train=len(d)-len(part), **score(part.y_true, part.gp_pred)))
        fold_data = pd.DataFrame(rows)
        recorded = report[f'gp_{q}']
        if recorded['n_splits'] != len(rows):
            raise ValueError('Jumlah fold tidak cocok dengan cv_report')
        # OOF historis disimpan dengan presisi CSV terbatas, bukan float penuh.
        for key in ('r2', 'rmse'):
            if not np.isclose(fold_data[key].mean(), recorded[key+'_mean'], rtol=2e-4, atol=2e-6):
                raise ValueError(f'Metrik OOF tidak cocok cv_report: {q}/{key}')
        pooled = score(d.y_true, d.gp_pred)
        summaries.append(dict(qoi=q, n_designs=len(d), n_folds=len(rows),
            r2_fold_mean_reported=recorded['r2_mean'], r2_fold_sd_reported=recorded['r2_std'],
            rmse_fold_mean_reported=recorded['rmse_mean'],
            r2_fold_mean_recomputed=float(fold_data.r2.mean()),
            **{key+'_oof_pooled': value for key, value in pooled.items()},
            reference='historical_single_run', model='fold_specific_GP',
            predictive_std_definition=recorded['predictive_std_definition']))
        folds.extend(rows)
        frames[q] = d
    return pd.DataFrame(summaries), pd.DataFrame(folds), frames


def latent_prediction(model, x, qoi, train):
    from sklearn.gaussian_process.kernels import Sum, Product, WhiteKernel
    mean, std = model.predict(x, return_std=True)
    kernel = model.model.kernel_
    if qoi == 'max_ppf':
        if not isinstance(kernel, Sum) or not isinstance(kernel.k2, WhiteKernel):
            raise ValueError('Kernel max_ppf bukan signal + WhiteKernel yang diharapkan')
        return e.variance_parts(model, x)
    # Alpha heteroskedastik memengaruhi posterior, tetapi bukan noise test baru.
    if not isinstance(kernel, Product) or any(isinstance(v, WhiteKernel) for v in kernel.get_params().values()):
        raise ValueError('Kernel k_eff tidak sesuai model historis tanpa WhiteKernel')
    expected = (np.clip(train.k_eff_std.to_numpy(), 1e-12, None) / model.model._y_train_std)**2
    if np.shape(model.model.alpha) != expected.shape or not np.allclose(model.model.alpha, expected, rtol=2e-6, atol=1e-12):
        raise ValueError('Alpha k_eff tidak sesuai noise training historis')
    return mean, std, std, 0.0


def aggregate_reference(rep, design_ids, repeats):
    if rep.duplicated(['iteration', 'seed']).any() or rep.seed.duplicated().any():
        raise ValueError('Seed duplikat')
    if set(rep.iteration) != set(design_ids):
        raise ValueError('Desain replikasi hilang/berlebih')
    check_finite(rep[list(QOIS)+['k_eff_internal_std']], 'replikasi')
    if (rep.k_eff_internal_std <= 0).any():
        raise ValueError('SE internal k_eff invalid')
    grouped = {}
    for q in QOIS:
        g = rep.groupby('iteration')[q].agg(['mean', 'std', 'count']).loc[design_ids]
        if not (g['count'] == repeats).all() or repeats < 3:
            raise ValueError('Replikasi tidak lengkap')
        g = g.rename(columns={'mean': 'reference_mean', 'std': 'seed_sd', 'count': 'n_seeds'})
        g['reference_se'] = g.seed_sd / np.sqrt(g.n_seeds)
        g['reference_t95_halfwidth'] = t.ppf(.975, repeats-1)*g.reference_se
        grouped[q] = g
    # Diagnostik alternatif, bukan komponen tambahan pada SE antar-seed.
    internal = rep.groupby('iteration').k_eff_internal_std.apply(
        lambda s: np.sqrt(np.sum(s.to_numpy()**2))/len(s)).loc[design_ids]
    grouped['k_eff']['internal_propagated_se_diagnostic'] = internal
    return grouped


def calibration(frame):
    combined = np.sqrt(frame.std_latent.to_numpy()**2 + frame.reference_se.to_numpy()**2)
    check_finite(combined, 'combined std')
    if (combined <= 0).any():
        raise ValueError('Variance prediktif tidak positif')
    residual = frame.reference_mean.to_numpy()-frame.prediction.to_numpy()
    z = residual/combined
    test = kstest(z, 'norm')
    details = dict(z_mean=float(z.mean()), z_std=float(z.std(ddof=1)),
                   ks_statistic=float(test.statistic), ks_p_nominal=float(test.pvalue),
                   rms_reference_se=float(np.sqrt(np.mean(frame.reference_se**2))))
    for p in (68, 90, 95, 99):
        count = int(np.sum(np.abs(z) <= norm.ppf((1+p/100)/2)))
        details[f'coverage_{p}'] = count/len(z)
        details[f'covered_{p}'] = count
    frame['residual_reference_minus_prediction'] = residual
    frame['std_latent_plus_reference'] = combined
    frame['standardized_residual'] = z
    return details


def make_figures(out, historical, evaluations):
    from publication.style import apply_publication_style, save_publication_figure, plt
    apply_publication_style()
    fig, axes = plt.subplots(2, 2, figsize=(7.16, 6.5))
    for col, q in enumerate(QOIS):
        for row, source in enumerate(('Historical OOF', 'Stage E')):
            ax = axes[row, col]
            if row == 0:
                d = historical[q]; x = d.y_true; y = d.gp_pred
                ax.scatter(x, y, s=7, alpha=.35, color='#0072B2', rasterized=True)
            else:
                d = evaluations[q]; x = d.reference_mean; y = d.prediction
                ax.errorbar(x, y, xerr=d.reference_t95_halfwidth, fmt='o', ms=3,
                            color='#0072B2', ecolor='#b7cdd9', elinewidth=.65)
            lo, hi = min(x.min(), y.min()), max(x.max(), y.max())
            ax.plot([lo, hi], [lo, hi], '--', color='0.3', lw=.8)
            r2 = score(x, y)['r2']
            ax.set(title=f'({"abcd"[row*2+col]}) {LABELS[q]} — {source}',
                   xlabel='OpenMC reference' if row == 0 else 'Three-seed mean reference',
                   ylabel='GP prediction')
            ax.text(.04, .94, f'$R^2$ = {r2:.5f}\n$n$ = {len(d)}',
                    transform=ax.transAxes, va='top', fontsize=8)
            ax.ticklabel_format(useOffset=False)
    save_publication_figure(fig, out/'figures/main/parity_historical_and_stage_e')
    fig, axes = plt.subplots(1, 2, figsize=(7.16, 3.0))
    for ax, q in zip(axes, QOIS):
        d = evaluations[q]
        ax.errorbar(d.reference_mean, d.residual_reference_minus_prediction,
                    yerr=d.reference_t95_halfwidth, fmt='o', ms=3, color='#0072B2',
                    ecolor='#b7cdd9', elinewidth=.7)
        ax.axhline(0, ls='--', color='0.3', lw=.8)
        ax.set(title=LABELS[q], xlabel='Three-seed mean reference', ylabel='Reference − prediction')
        ax.ticklabel_format(useOffset=False)
    save_publication_figure(fig, out/'figures/main/stage_e_residuals')
    fig, axes = plt.subplots(2, 2, figsize=(7.16, 6.0))
    for col, q in enumerate(QOIS):
        z = np.sort(evaluations[q].standardized_residual.to_numpy())
        theoretical = norm.ppf((np.arange(len(z))+.5)/len(z))
        ax = axes[0, col]
        ax.scatter(theoretical, z, s=10, color='#0072B2')
        bounds = [min(theoretical.min(), z.min()), max(theoretical.max(), z.max())]
        ax.plot(bounds, bounds, '--', color='0.3')
        ax.set(title=LABELS[q], xlabel='Standard normal quantile', ylabel='Standardized residual')
        ax = axes[1, col]
        nominal = np.array([.68, .9, .95, .99])
        actual = [np.mean(abs(z) <= norm.ppf((1+p)/2)) for p in nominal]
        ax.plot(nominal, actual, 'o-', color='#0072B2')
        ax.plot([.5, 1], [.5, 1], '--', color='0.3')
        ax.set(xlabel='Nominal interval coverage', ylabel='Observed coverage', xlim=(.5, 1.01), ylim=(.5, 1.01))
    save_publication_figure(fig, out/'figures/supplement/calibration_stage_e')


def write_reports(out, historical, evaluation, diagnostics, metadata):
    # Teks publikasi berbahasa Inggris; interpretasi kerja tersedia ID/EN.
    case = metadata['case']
    both_frozen = metadata.get('both_qoi_frozen',False)
    chronology_id = ('Kedua model historis dan prediksinya dibekukan sebelum transport, tanpa fitting ulang. '
        if both_frozen else 'Model max_ppf di-fit sebelum tahap E dan dibekukan; bukan klaim file joblib identik dengan model produksi historis. '
        'Model k_eff historis diverifikasi terhadap training, tetapi prediksi tahap E dihitung retrospektif. ')
    chronology_en = ('Both historical models and their predictions were frozen before transport, without refitting. '
        if both_frozen else 'The max_ppf baseline was fitted and frozen before Stage E; byte identity with the historical production model is not claimed. '
        'The historical k_eff model was checked against its training data, but its Stage-E predictions were computed retrospectively. ')
    n_h = metadata['counts']['historical_designs']; n_e = metadata['counts']['evaluation_designs']
    repeats = int(evaluation.n_seeds.iloc[0]); settings = metadata['evaluation_settings']
    h = historical.set_index('qoi'); v = evaluation.set_index('qoi'); c = diagnostics.set_index('qoi')
    table1 = ['| QoI | CV mean-fold R² | Pooled OOF R² | Pooled OOF RMSE | Pooled OOF MAE |',
              '|---|---:|---:|---:|---:|']
    table2 = ['| QoI | Stage-E R² [95% bootstrap CI] | RMSE | MAE | Bias (reference − prediction) | Coverage 95% |',
              '|---|---|---:|---:|---:|---:|']
    for q in QOIS:
        a,b,d = h.loc[q],v.loc[q],c.loc[q]
        table1.append(f'| {q} | {a.r2_fold_mean_reported:.6f} | {a.r2_oof_pooled:.6f} | {a.rmse_oof_pooled:.7f} | {a.mae_oof_pooled:.7f} |')
        table2.append(f'| {q} | {b.r2:.6f} [{b.r2_ci_low:.6f}, {b.r2_ci_high:.6f}] | {b.rmse:.7f} | {b.mae:.7f} | {b.bias:+.7f} | {d.coverage_95:.4f} |')
    sections = {
      'ID': (f'Evaluasi berpasangan k_eff dan max_ppf — {case}',
        'CV historis dan tahap E menjawab pertanyaan berbeda. Angka tahap E tidak mengganti CV atau menaikkan gate produksi.',
        'Tabel 1 — CV historis', 'Tabel 2 — Evaluasi tahap E',
        'Tahap E memakai desain baru, model full-data, dan acuan tiga seed berstatistik lebih tinggi. '
        'Perubahan R² bukan bukti peningkatan model maupun estimasi kausal pengaruh noise saja. '
        + chronology_id +
        'Tidak ada fitting atau OpenMC baru dalam evaluasi berpasangan ini.',
        'Acuan max_ppf adalah rata-rata maksimum per seed, bukan maksimum tally gabungan. '
        'Tiga seed tidak memberi acuan bebas noise atau SE presisi tinggi. Bootstrap dilakukan pada desain '
        'dan bersyarat pada model serta label yang tersedia; tidak mencakup ketidakpastian training dan semua noise label. '
        'Coverage memakai variance latent GP + SE antar-seed². WhiteKernel max_ppf dikeluarkan. '
        'SE internal k_eff dilaporkan terpisah, tidak dijumlahkan lagi. KS bersifat nominal, bukan keputusan gate. '
        'Audit statepoint terbaca tidak membuktikan konvergensi semua tally. Temuan campaign ini tidak berlaku otomatis '
        'untuk campaign lain, SA, reliability, atau keselamatan termal.',
        'Gunakan tabel 1 dan gambar parity baris atas untuk bukti CV asli. Gunakan tabel 2 dan baris bawah '
        'untuk validasi tambahan, dengan kronologi model dinyatakan. Sertakan residual dan supplementary kalibrasi. '
        'Jangan menulis "R² ditingkatkan dari 0,78 menjadi 0,97". Jangan melatih ulang atau memilih model '
        'menggunakan hasil E sambil tetap menyebutnya test yang tidak tersentuh.'),
      'EN': (f'Paired evaluation of k_eff and max_ppf — {case}',
        'Historical CV and Stage E answer different questions. Stage-E scores do not replace CV or promote production gates.',
        'Table 1 — Historical cross-validation', 'Table 2 — Stage-E evaluation',
        'Stage E uses new designs, full-data models and higher-statistics three-seed references. '
        'Differences in R² do not establish model improvement or isolate the causal contribution of Monte Carlo noise. '
        + chronology_en +
        'This paired evaluation performs neither fitting nor new OpenMC transport.',
        'The max_ppf reference is the mean of per-seed maxima, not the maximum of pooled tallies. '
        'Three seeds provide neither noise-free truth nor a precise estimate of reference SE. Design-level bootstrap '
        'intervals are conditional on the fixed models and observed references and do not include training uncertainty '
        'or all reference noise. Coverage uses latent GP variance plus between-seed reference SE squared. '
        'The max_ppf WhiteKernel is removed. Internal k_eff SE is reported separately and is not added again. '
        'The KS test is nominal, not a production gate. Readability audits do not establish tally convergence. '
        'Single-campaign findings do not automatically validate other campaigns, SA, reliability or thermal safety.',
        'Retain Table 1 and the upper parity panels as historical CV evidence. Present Table 2 and lower panels '
        'as additional evaluation with explicit model chronology. Include residual and calibration diagnostics. '
        'Do not state that model R² was improved from 0.78 to 0.97. If Stage E is subsequently used for '
        'tuning or model selection, it cannot still be claimed as an untouched test set.')}
    for lang, (title, intro, heading1, heading2, scope, limitations, usage) in sections.items():
        text = '\n\n'.join([f'# {title}', f'Last updated: {metadata["created_at"]} (Asia/Jakarta)', intro,
            f'## {heading1}\n\n'+'\n'.join(table1), f'## {heading2}\n\n'+'\n'.join(table2),
            '## Protocol\n\n'+scope, '## Limitations\n\n'+limitations, '## Publication\n\n'+usage,
            '## Files\n\n- `tables/`: historical CV, Stage-E accuracy, calibration and seed diagnostics.\n'
            '- `data/`: OOF rows, seed observations and per-design predictions/references.\n'
            '- `figures/main/`: parity and residuals (PNG 600 dpi + vector PDF).\n'
            '- `figures/supplement/`: Q–Q and coverage.\n'
            '- `PUBLICATION_NOTES_EN.md`: methods, captions and claim boundaries.\n'
            '- `manifest.json`: source/model/input hashes and software versions.'])
        (out/f'REPORT_{lang}.md').write_text(text+'\n')
    notes = f'''# Publication methods and captions

Last updated: {metadata['created_at']} (Asia/Jakarta)

## Methods text

Two evaluation regimes were reported separately for the {case} campaign.
Historical {int(historical.n_folds.iloc[0])}-fold cross-validation used the original {n_h} simulation records.
Mean-fold R² was retained from the original CV report; pooled OOF metrics were
recomputed from saved predictions. CSV rounding can produce small numerical differences.
Stage E evaluated {n_e} new IID input designs drawn from the specified independent
truncated-normal marginals, with {repeats} independent seeds per design. Each seed used
{settings['particles']} particles, {settings['batches']} batches, {settings['inactive']} inactive batches
and {settings['generations_per_batch']} generations per batch.
The reference was the arithmetic mean of the per-seed QoI estimates.
For max_ppf, each estimate was the maximum assembly-integrated fission rate divided
by the average over positive-fission assemblies. No pooling of raw tallies was used.
{chronology_en}
Percentile 95% bootstrap intervals used {metadata['bootstrap_repeats']} design-level
resamples with the same indices for both QoIs (seed {metadata['bootstrap_seed']}).
Residuals were defined as reference minus prediction. Calibration diagnostics used
latent GP variance plus the squared between-seed standard error of the reference mean.
The alternative internal OpenMC k_eff SE propagated across seeds was diagnostic only.
No calibration multiplier was fitted or applied; these are raw model diagnostics.

## Figure 1. Historical and additional evaluation

Predicted versus OpenMC responses for k_eff and assembly radial peaking factor in
the {case} campaign. Upper panels show historical out-of-fold predictions
(n = {n_h}); lower panels show Stage-E evaluation (n = {n_e}). Upper-panel R² is the
pooled OOF score, distinct from the mean-fold R² in Table 1. Horizontal error bars
in the lower panels are approximate Student-t 95% intervals for three-seed reference
means (two degrees of freedom). The dashed line denotes equality. Evaluation regimes
differ in training-set size, evaluation designs and reference precision; panels
must not be interpreted as a controlled before–after model improvement.

## Figure 2. Stage-E residuals

Reference-minus-prediction residuals against the three-seed reference mean for both
QoIs. Vertical error bars show approximate t intervals due to reference uncertainty
only, not GP prediction intervals. Each point is one design. The residual and the
horizontal coordinate share the same reference estimate, so apparent trends are descriptive.

## Supplementary Figure S1. Raw predictive calibration

Normal Q–Q plots of residuals standardized by sqrt(latent GP variance + reference
SE squared), with nominal versus observed Gaussian interval coverage. Reference SE
is estimated from only three seeds. Nominal KS results and observed coverage are
diagnostics, not proof of calibration or a replacement for the production quality gate.

## Claim boundaries

Report the historical and additional scores together. Do not attribute their difference
solely to Monte Carlo noise, describe {n_e*repeats} seed runs as {n_e*repeats} independent input designs,
claim noise-free truth, or generalize a single campaign to all poison campaigns.
Good mean prediction does not by itself validate sensitivity indices or reliability.
This package is single-campaign evidence. Paper 1 compares none and gadolinia;
Paper 2 compares all three campaigns. It does not modify paper_context.
'''
    (out/'PUBLICATION_NOTES_EN.md').write_text(notes)
    page = '<!doctype html><html lang="en"><meta charset="utf-8"><title>Paired evaluation</title><style>body{font:16px sans-serif;max-width:1050px;margin:30px auto;line-height:1.5}table{border-collapse:collapse}td,th{padding:8px;border-bottom:1px solid #ddd}img{max-width:100%}</style><h1>'+html.escape(case)+': paired evaluation</h1>'
    page += '<p>Historical CV and Stage E are separate evaluation regimes. No model retraining or gate promotion.</p>'
    for name in ['REPORT_ID.md', 'REPORT_EN.md', 'PUBLICATION_NOTES_EN.md', 'manifest.json']:
        page += f'<p><a href="{name}">{html.escape(name)}</a></p>'
    page += '<h2>Historical CV</h2>'+historical[['qoi','r2_fold_mean_reported','r2_oof_pooled','rmse_oof_pooled']].to_html(index=False)
    page += '<h2>Stage E</h2>'+evaluation[['qoi','r2','r2_ci_low','r2_ci_high','rmse','bias']].to_html(index=False)
    page += '<h2>Calibration (raw)</h2>'+diagnostics[['qoi','coverage_95','z_mean','z_std']].to_html(index=False)
    for name in ['main/parity_historical_and_stage_e','main/stage_e_residuals','supplement/calibration_stage_e']:
        page += f'<p><a href="figures/{name}.pdf">Vector PDF</a></p><img src="figures/{name}.png" alt="{name}">'
    (out/'report.html').write_text(page+'</html>')


def run(args):
    import joblib
    import openmc
    root, plan = e.read_frozen(args.frozen)
    both_frozen = plan.get('kind') == 'paired_historical_models'
    if plan['case'] not in ('none','gadolinia','erbia') or (plan['case']!='none' and not both_frozen):
        raise ValueError('Poison campaign memerlukan bundle freeze dua QoI v2')
    pilot = Path(args.pilot).resolve()
    if not args.campaign_root and not both_frozen:raise ValueError('--campaign-root wajib untuk none legacy')
    campaign = Path(args.campaign_root).resolve() if args.campaign_root else root/'campaign_snapshot'
    if both_frozen:
        for name, expected in plan['campaign_hashes'].items():
            if f.digest(campaign/name)!=expected:raise ValueError('Artefak campaign berubah sejak freeze: '+name)
    pilot_manifest = json.loads((pilot/'pilot.json').read_text())
    if pilot_manifest['case'] != plan['case'] or len(pilot_manifest['jobs']) != plan['jobs']:
        raise ValueError('Campaign/jumlah job pilot tidak cocok')
    audit_path = Path(args.convergence).resolve()/'manifest.json'
    audit = json.loads(audit_path.read_text())
    if audit['failed'] or audit['readable'] != plan['jobs'] or {x['sha256'] for x in audit['inputs']} != {f.digest(pilot/'pilot.json')}:
        raise ValueError('Audit bukan pilot E yang lengkap')
    print('Memeriksa hash frozen, seluruh XML dan statepoint E ...', flush=True)
    completed, _ = e.collect(root, plan, pilot)
    snapshot = indexed_csv(root/'training_snapshot.csv')
    train_path = campaign/'01_openmc/results/lhs_sensitivity_results_postprocessed.csv'
    train = indexed_csv(train_path)
    if set(train.index) != set(snapshot.index):
        raise ValueError('Cakupan training berbeda dari snapshot E')
    train = train.loc[snapshot.index]
    meta = json.loads((root/'metadata.json').read_text()); names = meta['parameters']
    check_finite(train[names+list(QOIS)+['k_eff_std']], 'training')
    if not (train.status == 'success').all() or not (train.k_eff_std > 0).all():
        raise ValueError('Training mengandung kegagalan/noise invalid')
    if not np.allclose(train[names], snapshot[names], atol=1e-8, rtol=1e-8) or not np.allclose(train.max_ppf, snapshot.y_true, atol=1e-7, rtol=1e-7):
        raise ValueError('Training bukan baseline E')
    design = indexed_csv(root/'design_predictions.csv')
    scale = np.array([meta['sampling_config']['std'][name] for name in names])
    distance = np.linalg.norm((design[names].to_numpy()[:,None,:]-train[names].to_numpy()[None,:,:])/scale, axis=2).min(axis=1)
    if np.min(distance) < 1e-8 or design[names].duplicated().any():
        raise ValueError('Desain E duplikat training/desain lain')
    cv = campaign/'03_surrogate/cv'
    historical, folds, oof = historical_evaluation(cv, train, snapshot)
    paths = {'k_eff':root/'gp_k_eff.joblib' if both_frozen else campaign/'03_surrogate/models/gp_k_eff.joblib', 'max_ppf':root/'baseline.joblib'}
    predictions, provenance = {}, {}
    for q, path in paths.items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always'); model = joblib.load(path)
        messages = [str(w.message) for w in caught]
        if any(w.category.__name__ == 'InconsistentVersionWarning' for w in caught):
            raise ValueError('Versi sklearn model berbeda; gunakan environment training')
        verify_training(model, train, names, q)
        pred, obs, latent, noise = latent_prediction(model, design[names].to_numpy(), q, train)
        check_finite([pred, obs, latent], 'prediksi '+q)
        if q == 'max_ppf' or both_frozen:
            prefix = '' if q == 'max_ppf' else 'k_eff_'
            for arr, suffix in [(pred,'prediction'),(obs,'std_observation'),(latent,'std_latent')]:
                key = prefix+suffix
                if not np.allclose(arr, design[key], atol=1e-9, rtol=1e-7):
                    raise ValueError('Prediksi frozen tidak tereproduksi: '+q)
            pred, obs, latent = (design[prefix+key].to_numpy() for key in ['prediction','std_observation','std_latent'])
        predictions[q] = (pred, obs, latent)
        provenance[q] = dict(path=str(path),sha256=f.digest(path),kernel=str(model.model.kernel_),warnings=messages,
            noise_variance_removed=noise,training_rows=len(train),
            timing='frozen_before_E' if q=='max_ppf' or both_frozen else 'historical_model_retrospective_E_prediction')
    out = f.new_output(args.output)
    for name in ('tables', 'data'):
        (out/name).mkdir()
    f.save(out/'status.json',dict(status='running',created_at=f.stamp()))
    rows, files = [], {}
    jobs = json.loads((pilot/'pilot.json').read_text())['jobs']
    physics_by_design = {}
    for n, job in enumerate(jobs):
        folder = (pilot/job['directory']).resolve()
        physics = {key:job['input_hashes'][key] for key in ('materials.xml','geometry.xml','tallies.xml')}
        if physics_by_design.setdefault(job['iteration'], physics) != physics:
            raise ValueError('Fisika antar-seed berbeda')
        xml = ET.parse(folder/'settings.xml').getroot()
        if any(int(xml.findtext(key)) != plan['settings'][key] for key in SETTINGS) or int(xml.findtext('seed')) != job['seed']:
            raise ValueError('Setting/seed XML tidak sesuai plan')
        path = folder/job['statepoint']
        with openmc.StatePoint(path, autolink=False) as sp:
            actual = dict(particles=int(sp.n_particles), batches=int(sp.n_batches),
                          inactive=int(sp.n_inactive), generations_per_batch=int(sp.generations_per_batch))
            if actual != plan['settings'] or int(sp.seed) != job['seed'] or int(sp.current_batch) != plan['settings']['batches']:
                raise ValueError('Metadata statepoint tidak sesuai plan')
            from reactor.power_distribution import compute_assembly_ppf
            grid = np.asarray(sp.get_tally(name='fission_in_fuel_cells').get_reshaped_data(value='mean', expand_dims=True))
            if grid.ndim != 5 or grid.shape[-2:] != (1,1):
                raise ValueError('Bentuk tally fission tidak sesuai')
            check_finite(grid, 'fission tally')
            if (grid < 0).any() or grid.sum() <= 0:
                raise ValueError('Tally fission invalid')
            max_ppf = compute_assembly_ppf(grid[...,0,0])
            keff = sp.keff
        previous = completed.loc[(completed.iteration==job['iteration']) & (completed.seed==job['seed']), 'max_ppf'].item()
        if not np.isclose(previous, max_ppf, atol=1e-10, rtol=0):
            raise ValueError('Label max_ppf berbeda dari E')
        rows.append(dict(iteration=job['iteration'],seed=job['seed'],k_eff=float(keff.n),
                         k_eff_internal_std=float(keff.s),max_ppf=max_ppf))
        marker = folder/'completed.json'
        files[str(path)] = json.loads(marker.read_text())['statepoint_sha256']
        files[str(marker)] = f.digest(marker)
        if (n+1)%24 == 0:
            print(f'Extracted {n+1}/{len(jobs)} statepoints', flush=True)
    rep = pd.DataFrame(rows)
    references = aggregate_reference(rep, design.index, plan['repeats'])
    rng = np.random.default_rng(args.bootstrap_seed)
    indices = rng.integers(len(design), size=(args.bootstrap_repeats,len(design)))
    summaries, diagnostics = [], []
    for q in QOIS:
        d = references[q]
        d['prediction'], d['std_model_returned'], d['std_latent'] = predictions[q]
        stats = bootstrap_metrics(d.reference_mean.to_numpy(), d.prediction.to_numpy(), indices)
        cal = calibration(d)
        summaries.append(dict(qoi=q,n_designs=len(d),n_seeds=plan['repeats'],**stats))
        diagnostics.append(dict(qoi=q,n_designs=len(d),**cal))
        design[names].join(d).to_csv(out/f'data/{q}_stage_e.csv')
        oof[q].to_csv(out/f'data/{q}_historical_oof.csv')
    evaluation, diag = pd.DataFrame(summaries), pd.DataFrame(diagnostics)
    historical.to_csv(out/'tables/historical_cv.csv', index=False)
    folds.to_csv(out/'tables/historical_cv_folds.csv', index=False)
    evaluation.to_csv(out/'tables/stage_e_accuracy.csv', index=False)
    diag.to_csv(out/'tables/stage_e_calibration.csv', index=False)
    rep.to_csv(out/'data/seed_observations.csv', index=False)
    settings = train[list(SETTINGS)].drop_duplicates().copy()
    settings.insert(0, 'regime', 'historical_CSV_metadata')
    pd.concat([settings,pd.DataFrame([dict(regime='stage_E_verified_XML_and_statepoint',**plan['settings'])])]).to_csv(out/'tables/run_settings.csv', index=False)
    reference_k = references['k_eff']
    reference_k[['reference_se','internal_propagated_se_diagnostic']].to_csv(out/'tables/k_eff_reference_se_diagnostic.csv')
    print('Membuat tabel, gambar dan laporan ...', flush=True)
    make_figures(out, oof, references)
    for path in [root/'plan.json',root/'metadata.json',root/'training_snapshot.csv',root/'design_predictions.csv',
                 pilot/'pilot.json',pilot/'stage_e.json',audit_path,train_path,cv/'cv_report.json',
                 campaign/'03_surrogate/models/training_manifest.json',*[cv/f'cv_predictions_{q}.csv' for q in QOIS]]:
        files[str(path)] = f.digest(path)
    metadata = dict(status='complete_additional_evidence',created_at=f.stamp(),case=plan['case'],
        both_qoi_frozen=both_frozen,evaluation_settings=plan['settings'],
        reference_definition='arithmetic_mean_of_per_seed_QoI',
        bootstrap_seed=args.bootstrap_seed,bootstrap_repeats=args.bootstrap_repeats,
        bootstrap_unit='design; shared resample indices across QoI',
        models=provenance,inputs_sha256=files,
        source_sha256={str(path.relative_to(f.PROJECT)):f.digest(path) for path in
            [Path(__file__),Path(f.__file__),Path(e.__file__),Path(__file__).with_name('joint_evaluation.py'),
             f.PROJECT/'surrogate/fit_gp.py',f.PROJECT/'reactor/power_distribution.py',f.PROJECT/'publication/style.py']},
        versions={k:importlib.metadata.version(k) for k in ['numpy','pandas','scipy','scikit-learn','openmc','matplotlib']},
        production_gate_changed=False,new_transport=False,retraining=False,
        minimum_scaled_distance_to_training=float(distance.min()),
        counts=dict(historical_designs=len(train),evaluation_designs=len(design),seed_runs=len(rep)))
    write_reports(out,historical,evaluation,diag,metadata)
    metadata['artifacts'] = {str(p.relative_to(out)):f.digest(p) for p in out.rglob('*') if p.is_file() and p.name!='status.json'}
    f.save(out/'manifest.json',metadata)
    f.save(out/'status.json',dict(status='complete',created_at=f.stamp()))
    print(evaluation.to_string(index=False), flush=True)
    print(diag.to_string(index=False), flush=True)
    print(f'Output: {out}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('frozen','pilot','convergence','output'):
        parser.add_argument('--'+name, required=True)
    parser.add_argument('--campaign-root',help='Wajib untuk none legacy; v2 default memakai campaign_snapshot frozen')
    parser.add_argument('--bootstrap-repeats', type=int, default=5000)
    parser.add_argument('--bootstrap-seed', type=int, default=20261019)
    parser.add_argument('--trust-models', action='store_true')
    args = parser.parse_args()
    if not args.trust_models:
        parser.error('--trust-models wajib; hanya joblib milik sendiri/tepercaya')
    if args.bootstrap_repeats < 100:
        parser.error('Minimal 100 bootstrap; default penelitian 5000')
    run(args)


if __name__ == '__main__':
    main()
