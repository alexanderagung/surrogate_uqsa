# Last updated: 2026-10-17 07:01:55 WIB
"""A0a/A1/A2 read-only; tidak melatih model atau menjalankan OpenMC."""
from __future__ import annotations

import argparse
import base64
import hashlib
import html
import importlib.metadata
import json
import platform
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

WORK = Path(__file__).resolve().parents[1]
PROJECT = WORK.parents[2]
sys.path.insert(0, str(PROJECT))


def stamp():
    return datetime.now(ZoneInfo('Asia/Jakarta')).isoformat()


def file_info(path):
    """Hash streaming, tanpa mengubah data sumber."""
    path = Path(path)
    if not path.is_file():
        return {'path': str(path), 'available': False}
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return {'path': str(path), 'available': True, 'sha256': h.hexdigest(),
            'bytes': path.stat().st_size}


def write_json(path, value):
    # Nonfinite dikonversi ke null agar laporan JSON tetap standar.
    def clean(x):
        if isinstance(x, dict):
            return {str(k): clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        if isinstance(x, np.generic):
            return clean(x.item())
        if isinstance(x, float) and not np.isfinite(x):
            return None
        return x
    path.write_text(json.dumps(clean(value), indent=2, ensure_ascii=False) + '\n')


def metrics(y, pred):
    e = np.asarray(y) - np.asarray(pred)
    ss = np.sum((y - np.mean(y)) ** 2)
    return {'n': len(e), 'r2': 1 - np.sum(e**2)/ss if ss > 0 else np.nan,
            'rmse': np.sqrt(np.mean(e**2)), 'mae': np.mean(abs(e)),
            'bias_y_minus_pred': np.mean(e), 'p95_abs_error': np.quantile(abs(e), .95),
            'max_underprediction': np.maximum(e, 0).max(),
            'p95_positive_part': np.quantile(np.maximum(e, 0), .95)}


def align(raw, oof, params, atol):
    """Join eksplisit berdasarkan iteration; tidak pernah fallback urutan baris."""
    for label, frame in [('dataset', raw), ('OOF', oof)]:
        if 'iteration' not in frame or frame.iteration.isna().any() or frame.iteration.duplicated().any():
            raise ValueError(f'{label}: iteration hilang, null, atau duplikat')
    required = ['y_true', 'gp_pred', 'cv_fold']
    if not set(required) <= set(oof):
        raise ValueError(f'OOF memerlukan {required}; tidak boleh merekonstruksi fold secara tebakan')
    cols = list(dict.fromkeys(['iteration', 'max_ppf', *params] +
                             [c for c in ['sampling_batch', 'sample_name', 'status', 'design_id'] if c in raw]))
    d = oof.merge(raw[cols], on='iteration', how='left', validate='one_to_one',
                  suffixes=('', '_source'), indicator=True)
    if not (d['_merge'] == 'both').all():
        raise ValueError('Sebagian iteration OOF tidak ditemukan dalam dataset')
    for col in ['sampling_batch', 'design_id']:
        if col in oof and col in raw:
            if not (d[col].fillna('').astype(str) == d[col+'_source'].fillna('').astype(str)).all():
                raise ValueError(f'Metadata {col} OOF dan sumber berbeda')
    for col in ['y_true', 'gp_pred', 'max_ppf', *params]:
        if not np.isfinite(pd.to_numeric(d[col], errors='coerce')).all():
            raise ValueError(f'Nilai nonfinite: {col}')
    if d.cv_fold.isna().any() or d.cv_fold.nunique() < 2:
        raise ValueError('Identitas CV fold tidak memadai')
    if 'status' in d and not d.status.eq('success').all():
        raise ValueError('OOF mencakup sampel yang tidak success')
    if not np.allclose(d.y_true, d.max_ppf, atol=atol, rtol=0):
        raise ValueError('Label OOF berbeda dari max_ppf sumber di luar toleransi')
    return d.drop(columns='_merge')


def fold_distances(d, params):
    """Skala hanya dari training fold; tetangga tidak mencakup titik uji sendiri."""
    distances = np.full(len(d), np.nan)
    for fold in d.cv_fold.unique():
        test = d.cv_fold.eq(fold).to_numpy()
        xtrain=d.loc[~test,params].to_numpy(dtype=float)
        scale=xtrain.std(axis=0); scale[scale==0]=1.0
        center=xtrain.mean(axis=0)
        train=(xtrain-center)/scale
        query=(d.loc[test,params].to_numpy(dtype=float)-center)/scale
        target=np.flatnonzero(test)
        # Blok kecil menghindari alokasi matriks seluruh pasangan sekaligus.
        for start in range(0,len(query),64):
            block=query[start:start+64]
            squared=((block[:,None,:]-train[None,:,:])**2).sum(axis=2)
            distances[target[start:start+64]]=np.sqrt(squared.min(axis=1))
    return distances


def spatial(d, root, cfg, tables, warnings, sources):
    """Ekstraksi opsional; simetri wajib disediakan dan disahkan pengguna."""
    if not cfg.get('extract_statepoints'):
        warnings.append('A2 belum dijalankan: extract_statepoints=false.')
        return
    import openmc
    rows, failures = [], []
    group_map = None
    if cfg.get('symmetry_map') and cfg.get('symmetry_verified'):
        p = PROJECT / cfg['symmetry_map']
        sources.append(file_info(p))
        group_map = pd.read_csv(p, dtype={'group': str})
        if group_map.duplicated(['i', 'j']).any() or group_map['group'].isna().any():
            raise ValueError('Peta simetri duplikat atau group kosong')
    else:
        warnings.append('Kelompok simetri belum dievaluasi: peta terverifikasi tidak tersedia.')
    for _, row in d.iterrows():
        try:
            name = str(row.get('sample_name', ''))
            if not name or Path(name).name != name:
                raise ValueError('sample_name tidak valid/tidak tersedia')
            path = root / '01_openmc/results' / name / cfg['statepoint_filename']
            sources.append(file_info(path))
            with openmc.StatePoint(path) as sp:
                tally = sp.get_tally(name='fission_in_fuel_cells')
                grid = np.asarray(tally.get_reshaped_data(value='mean', expand_dims=True))
                if grid.ndim != 5 or grid.shape[-2:] != (1, 1):
                    raise ValueError('Bentuk tally bukan mesh 3D satu score/nuclide')
                radial = grid[..., 0, 0].sum(axis=2)
                if not np.isfinite(radial).all() or (radial < 0).any():
                    raise ValueError('Tally radial negatif/nonfinite')
                indices = np.argwhere(radial > 0)
                powers = radial[radial > 0]
                if len(powers) < 2:
                    raise ValueError('Assembly positif kurang dari dua')
                order = np.argsort(powers)[::-1]
                item = {'iteration': row.iteration, 'hot_i': indices[order[0], 0],
                        'hot_j': indices[order[0], 1], 'positive_assemblies': len(powers),
                        'reconstructed_max_ppf': powers.max()/powers.mean(),
                        'gap_assembly': (powers[order[0]]-powers[order[1]])/powers[order[0]],
                        'absolute_oof_error': abs(row.y_true-row.gp_pred)}
                item['label_difference'] = item['reconstructed_max_ppf']-row.y_true
                item['label_matches'] = abs(item['label_difference']) <= cfg['label_atol']
                if group_map is not None:
                    a = pd.DataFrame(indices, columns=['i', 'j']); a['power'] = powers
                    a = a.merge(group_map, on=['i', 'j'], how='left', validate='one_to_one')
                    if a['group'].isna().any():
                        raise ValueError('Peta simetri tidak mencakup seluruh assembly positif')
                    g = a.groupby('group').power.mean().sort_values(ascending=False)
                    item['hot_group'] = g.index[0]
                    item['gap_group'] = (g.iloc[0]-g.iloc[1])/g.iloc[0] if len(g)>1 else np.nan
                rows.append(item)
        except Exception as exc:
            failures.append({'iteration': row.iteration, 'error': str(exc)})
    pd.DataFrame(rows).to_csv(tables/'spatial_diagnostics.csv', index=False)
    pd.DataFrame(failures, columns=['iteration', 'error']).to_csv(tables/'spatial_missing_or_failed.csv', index=False)
    warnings.append(f'A2: {len(rows)}/{len(d)} sampel tersedia; {len(failures)} gagal/missing. '
                    'Identitas hotspot bukan bukti noise atau perubahan fisika; target asli tidak diubah.')


def run(cfg, out):
    root = (PROJECT / cfg['campaign_root']).resolve()
    paths = {k: root/cfg[k] for k in ['results_csv', 'oof_csv', 'cv_report', 'training_manifest', 'model']}
    sources = [file_info(p) for p in paths.values()]
    sources += [file_info(Path(__file__)), file_info(root/'01_openmc/results/sampling_config.json')]
    for rel in ['surrogate/fit_gp.py', 'surrogate/train_surrogates.py', 'reactor/power_distribution.py']:
        sources.append(file_info(PROJECT/rel))
    warnings = []
    tables = out/cfg['case']/'tables'; tables.mkdir(parents=True)
    figs = out/cfg['case']/'figures'; figs.mkdir()
    report = out/'report'; report.mkdir()
    manifest = json.loads(paths['training_manifest'].read_text())
    baseline = out/cfg['case']/'baseline'; baseline.mkdir()
    write_json(baseline/'training_metadata_snapshot.json', manifest)
    if manifest.get('poison_type') != cfg['case'] or 'max_ppf' not in manifest.get('outputs', []):
        raise ValueError('Identitas campaign/QoI tidak sesuai training manifest')
    params = manifest['parameters']
    if not params or len(params)!=len(set(params)):
        raise ValueError('Daftar parameter kosong/duplikat')
    raw, oof = pd.read_csv(paths['results_csv']), pd.read_csv(paths['oof_csv'])
    d = align(raw, oof, params, cfg['label_atol'])
    if 'total_predictive_std' not in d:
        warnings.append('Coverage belum dievaluasi: total_predictive_std tidak tersedia pada OOF.')
    d['residual'] = d.y_true-d.gp_pred
    d['nearest_train_distance'] = fold_distances(d, params)
    d.to_csv(tables/'oof_diagnostics.csv', index=False)
    threshold = d.y_true.quantile(1-cfg['top_fraction'])
    groups = [('pooled', d), ('top_target', d[d.y_true >= threshold])]
    groups += [(f'fold_{k}', g) for k,g in d.groupby('cv_fold')]
    if 'sampling_batch' in d:
        groups += [(f'batch_{k}', g) for k,g in d.groupby('sampling_batch')]
    records = []
    for name,g in groups:
        m = {'subset': name, **metrics(g.y_true.to_numpy(), g.gp_pred.to_numpy())}
        if 'total_predictive_std' in g:
            sigma = pd.to_numeric(g.total_predictive_std, errors='coerce').to_numpy()
            valid = np.isfinite(sigma) & (sigma > 0)
            m['coverage_n'] = int(valid.sum())
            m['coverage_95'] = float(np.mean(abs(g.residual.to_numpy()[valid]) <= 1.95996398454*sigma[valid])) if valid.any() else np.nan
        records.append(m)
    metric_table = pd.DataFrame(records); metric_table.to_csv(tables/'metrics.csv', index=False)
    old = json.loads(paths['cv_report'].read_text()).get('gp_max_ppf', {})
    if not old:
        warnings.append('Metrik baseline gp_max_ppf tidak tersedia dalam cv_report; rekonsiliasi belum lengkap.')
    fold = metric_table[metric_table['subset'].str.startswith('fold_')]
    reconciled = []
    for key, value in [('r2_mean', fold.r2.mean()), ('rmse_mean', fold.rmse.mean()),
                       ('r2_std', fold.r2.std(ddof=0)), ('rmse_std', fold.rmse.std(ddof=0))]:
        prior = old.get(key)
        reconciled.append({'metric': key, 'stored': prior, 'recomputed': value,
                           'difference': value-prior if prior is not None else np.nan})
    pd.DataFrame(reconciled).to_csv(tables/'baseline_reconciliation.csv', index=False)
    if len(d) != len(raw):
        warnings.append(f'Cakupan OOF {len(d)}/{len(raw)} baris sumber; periksa pengecualian per QoI.')
    # Joblib hanya dibaca atas pilihan eksplisit untuk sumber tepercaya.
    if cfg.get('inspect_trusted_model'):
        import joblib
        model = joblib.load(paths['model'])
        if model.output != 'max_ppf' or list(model.param_names) != params:
            raise ValueError('Identitas model berbeda dari manifest')
        write_json(tables/'final_model.json', {'kernel': str(model.model.kernel_),
                   'parameters': {k:str(v) for k,v in model.model.kernel_.get_params().items()},
                   'scope': 'Model final saja, bukan model tiap fold'})
    else:
        warnings.append('Hyperparameter model final belum diperiksa: inspect_trusted_model=false.')
    warnings += ['R² training dan hyperparameter tiap fold belum tersedia; A0b tidak dijalankan.',
                 'Hash source saat diagnosis bukan bukti source historis saat training; seed historis tidak ditebak.',
                 'Noise MC max_ppf belum diukur. WhiteKernel bukan pengukuran noise langsung.',
                 'Audit input XML terhadap CSV belum dilakukan; tidak menyatakan integritas fisika lulus.',
                 'Subset top-target dipilih dari label noisy; underprediction bukan bukti tunggal oversmoothing.',
                 'Jarak memakai skala training fold, bukan ARD; tidak membuktikan kekurangan sampling.']
    spatial(d, root, cfg, tables, warnings, sources)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    for name,x,y,xlabel,ylabel in [
        ('parity',d.y_true,d.gp_pred,'OpenMC max_ppf','OOF GP prediction'),
        ('residual_target',d.y_true,d.residual,'OpenMC max_ppf','Residual: observed - predicted'),
        ('residual_prediction',d.gp_pred,d.residual,'OOF GP prediction','Residual: observed - predicted'),
        ('error_distance',d.nearest_train_distance,abs(d.residual),'Nearest training-fold distance','Absolute OOF error'),
        *[(f'residual_input_{i}', d[p],d.residual,p,'Residual: observed - predicted') for i,p in enumerate(params)]]:
        fig,ax=plt.subplots(figsize=(6,4)); ax.scatter(x,y,s=8,alpha=.5)
        if name=='parity':
            lo,hi=min(x.min(),y.min()),max(x.max(),y.max()); ax.plot([lo,hi],[lo,hi],'k--')
        elif name.startswith('residual'): ax.axhline(0,color='black',lw=.7)
        ax.set(xlabel=xlabel,ylabel=ylabel); fig.tight_layout()
        fig.savefig(figs/f'{name}.png',dpi=160); plt.close(fig)
    hypotheses = pd.DataFrame([{'hypothesis': h, 'status': 'inconclusive',
        'evidence': ev, 'decision': 'Perlu review peneliti; tidak ada klaim kausal otomatis'} for h,ev in [
        ('H1 model/oversmoothing','Residual dan metrik OOF; benchmark belum dilakukan'),
        ('H2 sampling','Jarak training fold dan error; desain baru belum diuji'),
        ('H3 hotspot','Lihat spatial_diagnostics jika tersedia; simetri perlu verifikasi'),
        ('H4 MC noise','Tidak ada repeated-seed OpenMC'),
        ('H5 fitur/integritas','Metadata join diperiksa; XML belum diaudit')]])
    hypotheses.to_csv(report/'hypothesis_evidence.csv',index=False)
    if (tables/'spatial_diagnostics.csv').exists():
        try:
            spdata=pd.read_csv(tables/'spatial_diagnostics.csv')
            if len(spdata):
                spdata.groupby(['hot_i','hot_j']).size().rename('count').to_csv(tables/'hotspot_frequency.csv')
                for gap in ['gap_assembly','gap_group']:
                    if gap in spdata:
                        fig,ax=plt.subplots(figsize=(6,4))
                        ax.scatter(spdata[gap],spdata.absolute_oof_error,s=10)
                        ax.set(xlabel=gap,ylabel='Absolute OOF error');fig.tight_layout()
                        fig.savefig(figs/f'error_{gap}.png',dpi=160);plt.close(fig)
        except pd.errors.EmptyDataError:
            pass
    versions={}
    for package in ['numpy','pandas','scikit-learn','matplotlib','openmc']:
        try: versions[package]=importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError: versions[package]=None
    write_json(out/'manifest.json', {'status':'diagnostics_complete_requires_review', 'created_at':stamp(),
        'case':cfg['case'],'qoi':'max_ppf','sources':sources,'python':platform.python_version(),
        'versions':versions,'n_oof':len(d),'n_source':len(raw),'warnings':warnings,
        'target_definition':'max assembly axially integrated fission / mean over positive assemblies',
        'scope':'A0a/A1; A2 optional. No retraining, no OpenMC run, no production gate changes.'})
    intro = '# Laporan diagnosis max_ppf — '+cfg['case']+'\n\n'+\
        'Status: diagnostik selesai, memerlukan review; bukan model Accepted.\n\n'+\
        '## Baseline dan metrik\n\n'+metric_table.to_csv(index=False)+\
        '\n## Temuan dan pemeriksaan yang belum tersedia\n\n'+''.join('- '+w+'\n' for w in warnings)+\
        '\n## Keputusan berikutnya\n\nReview rekonsiliasi baseline dan residual. Jangan memilih B/C hanya dari satu plot. '
    intro += 'A0b atau pilot noise memerlukan keputusan terpisah. Semua hipotesis tetap inconclusive sampai review.\n'
    (report/'REPORT_ID.md').write_text(intro,encoding='utf-8')
    sections = '<h1>Diagnosis max_ppf — '+html.escape(cfg['case'])+'</h1><p>Bukti diagnostik, bukan keputusan Accepted.</p>'
    sections += '<h2>Metrik</h2>'+metric_table.to_html(index=False)
    sections += '<h2>Rekonsiliasi baseline</h2>'+pd.DataFrame(reconciled).to_html(index=False)
    sections += '<h2>Keterbatasan</h2><ul>'+''.join('<li>'+html.escape(w)+'</li>' for w in warnings)+'</ul>'
    sections += '<h2>Hipotesis</h2>'+hypotheses.to_html(index=False)
    for p in sorted(figs.glob('*.png')):
        sections += '<h2>'+html.escape(p.stem)+'</h2><img alt="'+html.escape(p.stem)+'" src="data:image/png;base64,'+base64.b64encode(p.read_bytes()).decode()+'">'
    (report/'report.html').write_text('<!doctype html><html lang="id"><meta charset="utf-8"><title>Diagnosis max_ppf</title><style>body{font-family:sans-serif;margin:2em}table{border-collapse:collapse}td,th{padding:.4em;border:1px solid #ccc}img{max-width:100%}</style>'+sections+'</html>')
    pd.DataFrame([file_info(p) for p in sorted(out.rglob('*')) if p.is_file()]).to_csv(report/'artifact_index.csv',index=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,default=WORK/'config/none.example.json')
    parser.add_argument('--experiment-id',required=True)
    parser.add_argument('--check-inputs',action='store_true')
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',args.experiment_id):
        parser.error('experiment-id hanya huruf, angka, underscore, dash')
    cfg=json.loads(args.config.read_text())
    if cfg['case'] not in ['none','gadolinia','erbia'] or not 0<cfg['top_fraction']<1 or cfg['label_atol']<0:
        parser.error('Konfigurasi case/top_fraction/label_atol tidak valid')
    root=PROJECT/cfg['campaign_root']
    required=[root/cfg[k] for k in ['results_csv','oof_csv','cv_report','training_manifest']]
    if cfg.get('inspect_trusted_model'): required.append(root/cfg['model'])
    missing=[str(p) for p in required if not p.is_file()]
    if missing: parser.error('Input belum tersedia:\n'+'\n'.join(missing))
    if args.check_inputs:
        print('Input wajib tersedia; belum memvalidasi isi atau menulis output.'); return
    out=WORK/'runs'/args.experiment_id
    if (WORK/'runs').is_symlink() or out.exists() or out.is_symlink():
        parser.error('Output sudah ada atau runs berupa symlink; gunakan ID baru')
    out.mkdir(parents=True)
    write_json(out/'config_snapshot.json',cfg)
    (out/'logs').mkdir()
    try: run(cfg,out)
    except Exception as exc:
        import traceback
        (out/'logs/error.log').write_text(traceback.format_exc())
        write_json(out/'manifest.json',{'status':'failed','error':str(exc),'created_at':stamp()})
        raise
    records=[]
    for p in sorted((WORK/'runs').glob('*/manifest.json')):
        value=json.loads(p.read_text())
        records.append({'experiment_id':p.parent.name,'status':value.get('status'),
                        'report':str(p.parent/'report/report.html')})
    pd.DataFrame(records).to_csv(WORK/'RESULTS_INDEX.csv',index=False)
    print(f'Laporan: {out / "report/report.html"}')


if __name__=='__main__': main()
