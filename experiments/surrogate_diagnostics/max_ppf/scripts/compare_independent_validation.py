# Last updated: 2026-10-22 05:15:00 WIB
"""Bandingkan bukti validasi dua/tiga campaign, bukan selisih fisika berpasangan."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

import followup as f
import paired_publication as p

ORDER = ('none','gadolinia','erbia')
COLORS = ('#0072B2','#D55E00','#009E73')


def load_report(case, path):
    root = Path(path).resolve(strict=True)
    manifest = json.loads((root/'manifest.json').read_text())
    if manifest.get('case') != case or manifest.get('status') != 'complete_additional_evidence':
        raise ValueError('Identitas/status laporan tidak sesuai: '+case)
    if json.loads((root/'status.json').read_text())['status']!='complete':
        raise ValueError('Laporan belum selesai')
    required = ['tables/historical_cv.csv','tables/stage_e_accuracy.csv','tables/stage_e_calibration.csv',
                'tables/run_settings.csv',*[f'data/{q}_stage_e.csv' for q in p.QOIS]]
    for name in required:
        if name not in manifest['artifacts']:raise ValueError('Manifest tidak memuat '+name)
    for name,digest in manifest['artifacts'].items():
        target=(root/name).resolve()
        if root not in target.parents:raise ValueError('Path artefak keluar laporan')
        if f.digest(target)!=digest:raise ValueError('Artefak report berubah: '+name)
    tables = {key:pd.read_csv(root/f'tables/{name}.csv') for key,name in
              [('historical','historical_cv'),('accuracy','stage_e_accuracy'),('calibration','stage_e_calibration')]}
    for name,d in tables.items():
        if len(d)!=2 or set(d.qoi)!=set(p.QOIS):raise ValueError('QoI report tidak lengkap/duplikat: '+name)
        d.insert(0,'case',case)
    settings = pd.read_csv(root/'tables/run_settings.csv')
    settings = settings.loc[settings.regime=='stage_E_verified_XML_and_statepoint',list(p.SETTINGS)]
    if len(settings)!=1:raise ValueError('Setting E tidak tunggal')
    inputs = {}
    for q in p.QOIS:
        d = p.indexed_csv(root/f'data/{q}_stage_e.csv')
        if len(d)!=manifest['counts']['evaluation_designs']:raise ValueError('Jumlah desain tidak sesuai manifest')
        p.check_finite(d[['reference_mean','prediction','reference_se','std_latent']],q)
        recorded=tables['accuracy'].set_index('qoi').loc[q]
        for key,value in p.score(d.reference_mean,d.prediction).items():
            if not np.isclose(value,recorded[key],rtol=1e-8,atol=1e-12):raise ValueError('Metrik report tidak konsisten')
        if not (d.n_seeds==recorded.n_seeds).all():raise ValueError('Jumlah seed tidak konsisten')
        inputs[q]=d
    protocol=dict(settings={k:int(settings.iloc[0][k]) for k in p.SETTINGS},
                  designs=manifest['counts']['evaluation_designs'],
                  seeds=tables['accuracy'].n_seeds.unique().tolist(),
                  bootstrap_repeats=manifest['bootstrap_repeats'],bootstrap_seed=manifest['bootstrap_seed'],
                  reference=manifest.get('reference_definition','arithmetic_mean_of_per_seed_QoI'))
    return dict(root=root,manifest=manifest,tables=tables,inputs=inputs,protocol=protocol)


def check_protocols(reports):
    if set(reports) not in ({'none','gadolinia'},{'none','gadolinia','erbia'}):
        raise ValueError('Paper 1: none+gadolinia; Paper 2: none+gadolinia+erbia')
    reference=reports['none']['protocol']
    for case,report in reports.items():
        if report['protocol']!=reference:raise ValueError('Protokol evaluasi tidak sebanding: '+case)
    if reference['designs']!=64 or reference['seeds']!=[3]:
        raise ValueError('Perbandingan publikasi memerlukan 64 desain x 3 seed per campaign')


def compare(args):
    roots={}
    for item in args.case:
        case,separator,path=item.partition('=')
        if not separator or case not in ORDER or case in roots:raise ValueError('--case harus unik case=report_dir')
        roots[case]=path
    reports={case:load_report(case,roots[case]) for case in ORDER if case in roots}
    check_protocols(reports)
    out=f.new_output(args.output);(out/'tables').mkdir()
    f.save(out/'status.json',dict(status='running',created_at=f.stamp()))
    combined={name:pd.concat([r['tables'][name] for r in reports.values()],ignore_index=True)
              for name in ('historical','accuracy','calibration')}
    for name,d in combined.items():d.to_csv(out/f'tables/{name}.csv',index=False)
    chronology=pd.DataFrame([dict(case=case,qoi=q,timing=report['manifest']['models'][q]['timing'])
                             for case,report in reports.items() for q in p.QOIS])
    chronology.to_csv(out/'tables/model_chronology.csv',index=False)
    from publication.style import apply_publication_style,save_publication_figure,plt
    apply_publication_style()
    # Skala tidak dinormalisasi lintas campaign; beda rerata bukan metrik kualitas model.
    fig,axes=plt.subplots(2,len(reports),figsize=(7.16,5.6),squeeze=False)
    for col,(case,report) in enumerate(reports.items()):
        for row,q in enumerate(p.QOIS):
            ax=axes[row,col];d=report['inputs'][q]
            ax.errorbar(d.reference_mean,d.prediction,xerr=d.reference_t95_halfwidth,
                        fmt='o',ms=2.6,color=COLORS[col],ecolor='0.8',elinewidth=.6)
            lo=min(d.reference_mean.min(),d.prediction.min());hi=max(d.reference_mean.max(),d.prediction.max())
            ax.plot([lo,hi],[lo,hi],'--',color='0.3',lw=.8)
            r2=report['tables']['accuracy'].set_index('qoi').loc[q,'r2']
            ax.set(title=f'{case}\n{p.LABELS[q]}',xlabel='Three-seed reference mean',ylabel='GP prediction')
            ax.text(.04,.95,f'$R^2$ = {r2:.5f}',transform=ax.transAxes,va='top',fontsize=8)
            ax.ticklabel_format(useOffset=False)
    save_publication_figure(fig,out/'figures/stage_e_parity_by_campaign')
    fig,axes=plt.subplots(1,2,figsize=(7.16,3.2))
    for ax,q in zip(axes,p.QOIS):
        for position,(case,report) in enumerate(reports.items()):
            row=report['tables']['accuracy'].set_index('qoi').loc[q]
            ax.plot([row.r2_ci_low,row.r2_ci_high],[position,position],color=COLORS[position])
            ax.plot(row.r2,position,'o',color=COLORS[position])
        ax.set(yticks=range(len(reports)),yticklabels=list(reports),xlabel='Stage-E R² (95% design bootstrap CI)',title=p.LABELS[q])
        ax.ticklabel_format(axis='x',useOffset=False)
    save_publication_figure(fig,out/'figures/stage_e_accuracy_intervals')
    fig,axes=plt.subplots(1,2,figsize=(7.16,3.1))
    for ax,q in zip(axes,p.QOIS):
        nominal=np.array([.68,.9,.95,.99])
        for i,(case,report) in enumerate(reports.items()):
            row=report['tables']['calibration'].set_index('qoi').loc[q]
            ax.plot(nominal,[row[f'coverage_{int(n*100)}'] for n in nominal],'o-',label=case,color=COLORS[i])
        ax.plot([0,1],[0,1],'--',color='.4');ax.set(xlabel='Nominal coverage',ylabel='Observed coverage',title=p.LABELS[q],xlim=(.5,1.01),ylim=(0,1.01));ax.legend()
    save_publication_figure(fig,out/'figures/stage_e_coverage')
    paper='Paper 1' if len(reports)==2 else 'Paper 2'
    text=f'''# {paper}: additional validation comparison

Last updated: {f.stamp()} (Asia/Jakarta)

Cases: {', '.join(reports)}. This package compares surrogate validation evidence,
not physical absorber effectiveness or paired response differences. Each case has
64 new designs and three seeds per design. Case designs are not matched pairs.

## Tables and figures

- tables/historical.csv: retain original mean-fold and pooled OOF scores.
- tables/accuracy.csv: independent-design accuracy and conditional bootstrap CIs.
- tables/calibration.csv: raw latent-plus-reference coverage and nominal diagnostics.
- tables/model_chronology.csv: prospective versus retrospective prediction timing.
- figures/stage_e_parity_by_campaign: two QoIs, one campaign per column. Error bars
  are approximate t95 intervals for three-seed reference means, not GP intervals.
- figures/stage_e_accuracy_intervals: R² and design-bootstrap intervals per case.
- figures/stage_e_coverage: nominal versus observed coverage; SE from three seeds
  remains uncertain. No model has been promoted to a production quality gate.

## Interpretation boundaries

Do not replace historical CV with Stage-E scores or interpret their difference as
a controlled noise-only effect. The none max_ppf baseline was refitted/frozen before
E, and its k_eff prediction was retrospective. New poison evaluations load historical
models and freeze both QoI predictions before transport. Report this asymmetry.
Case comparisons of R² also depend on case-specific response variance; accompany them
with RMSE, MAE and bias. Good mean prediction alone does not validate SA or reliability.
Do not infer statistical significance of case differences from overlap of marginal
confidence intervals. No paired difference estimates are produced.

## Manuscript

Upload this report, all four tables and individual REPORT_EN.md / PUBLICATION_NOTES_EN.md
as additional evidence alongside the existing paper_context. Retain original CV and
calibration limitations. These files do not silently replace earlier paper_context.
PNG 600 dpi and vector PDF are provided. No new OpenMC transport or model fit is run here.
'''
    (out/'REPORT_EN.md').write_text(text)
    (out/'REPORT_ID.md').write_text(f'# {paper}: perbandingan validasi tambahan\n\nLast updated: {f.stamp()} WIB\n\n'
        'Baca REPORT_EN.md untuk caption dan batas interpretasi. Tabel historical mempertahankan CV lama; '
        'accuracy dan calibration memuat evaluasi tambahan. Desain antar-campaign bukan pasangan identik. '
        'Jangan menyimpulkan efektivitas absorber dari R² atau mengganti nilai CV dengan nilai tahap E. '
        'Kronologi none berbeda: k_eff retrospektif, sedangkan prediksi poison dibekukan sebelum transport. '
        'Unggah kedua laporan per campaign, empat tabel perbandingan dan REPORT_EN sebagai bukti tambahan '
        'ke proyek naskah; pertahankan bukti historis. Tidak ada promosi gate atau perubahan paper_context.\n')
    page='<html><meta charset="utf-8"><title>'+paper+' validation</title><style>body{font:16px sans-serif;max-width:1100px;margin:30px auto}img{max-width:100%}td,th{padding:6px}</style><h1>'+paper+'</h1><p>Additional validation evidence; not paired physical response differences.</p><a href="REPORT_EN.md">Methods and limitations</a>'
    for name,d in combined.items():page+='<h2>'+name+'</h2>'+d.to_html(index=False)
    for name in ['stage_e_parity_by_campaign','stage_e_accuracy_intervals','stage_e_coverage']:
        page+=f'<p><a href="figures/{name}.pdf">PDF</a></p><img src="figures/{name}.png">'
    (out/'report.html').write_text(page+'</html>')
    manifest=dict(status='complete_validation_comparison',created_at=f.stamp(),paper=paper,
        protocol=reports['none']['protocol'],source_sha256=f.digest(Path(__file__)),production_gate_changed=False,
        input_reports={case:dict(path=str(r['root']),manifest_sha256=f.digest(r['root']/'manifest.json')) for case,r in reports.items()})
    manifest['artifacts']={str(path.relative_to(out)):f.digest(path) for path in out.rglob('*') if path.is_file() and path.name!='status.json'}
    f.save(out/'manifest.json',manifest);f.save(out/'status.json',dict(status='complete',created_at=f.stamp()))
    print(f'{paper} comparison: {out}')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case',action='append',required=True,help='Ulangi: none=report_dir, gadolinia=report_dir, opsional erbia=report_dir')
    parser.add_argument('--output',required=True)
    compare(parser.parse_args())


if __name__=='__main__':main()
