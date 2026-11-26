# Last updated: 2026-10-17 16:27:55 WIB
"""Eksperimen A0b dan pilot seed; tidak menulis ke campaign produksi."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import shutil
import sys
import time
import warnings
import xml.etree.ElementTree as ET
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


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, default=str, allow_nan=False) + '\n')


def load(run):
    run = Path(run).resolve()
    cfg = json.loads((run / 'config_snapshot.json').read_text())
    case = cfg['case']
    folder = run / case
    d = pd.read_csv(folder / 'tables/oof_diagnostics.csv')
    meta = json.loads((folder / 'baseline/training_metadata_snapshot.json').read_text())
    cols = meta['parameters']
    if d.iteration.duplicated().any() or len(d) == 0:
        raise ValueError('Iteration kosong/duplikat')
    if not np.isfinite(d[cols + ['y_true', 'gp_pred', 'cv_fold']].to_numpy(float)).all():
        raise ValueError('Data nonfinite')
    if not np.allclose(d.cv_fold, d.cv_fold.astype(int)) or d.cv_fold.nunique() < 2:
        raise ValueError('Fold tidak valid')
    return run, cfg, d, meta


def new_output(path):
    path = Path(path).resolve()
    # Pembatasan output mencegah overwrite symlink hasil produksi.
    base = (WORK / 'runs').resolve()
    if base not in path.parents or path.exists():
        raise ValueError('Output harus folder BARU di max_ppf/runs, bukan symlink/folder existing')
    path.mkdir(parents=True)
    return path


def metrics(y, pred):
    e = y - pred
    var = np.sum((y - y.mean()) ** 2)
    return dict(r2=float(1 - np.sum(e**2) / var) if var else None,
                rmse=float(np.sqrt(np.mean(e**2))), mae=float(np.mean(abs(e))))


def a0b(args):
    from surrogate.fit_gp import fit_gp_surrogate
    from surrogate.fit_pce import fit_pce_surrogate, predict_pce
    run, cfg, d, meta = load(args.diagnostic_run)
    out = new_output(args.output)
    restart = args.gp_restarts if args.gp_restarts is not None else meta['gp_restarts']
    manifest = dict(created_at=stamp(), status='running', case=cfg['case'],
                    scope='Fold OOF historis; source/dependency saat ini. Bukan klaim reproduksi historis persis.',
                    diagnostic_run=str(run), input_sha256=digest(run / cfg['case'] / 'tables/oof_diagnostics.csv'),
                    gp_restarts=restart, pce_order=meta['pce_order'],
                    versions={n:importlib.metadata.version(n) for n in ['numpy','pandas','scikit-learn','chaospy']},
                    source_sha256={n: digest(PROJECT / 'surrogate' / n) for n in ['fit_gp.py', 'fit_pce.py']})
    save(out / 'manifest.json', manifest)
    rows, details, predictions = [], [], []
    X, y = d[meta['parameters']].to_numpy(), d.y_true.to_numpy()
    try:
        for fold in sorted(d.cv_fold.unique()):
            test = d.cv_fold.to_numpy() == fold
            train = ~test
            for model in ['gp', 'pce']:
                start = time.monotonic()
                with warnings.catch_warnings(record=True) as caught:
                    warnings.simplefilter('always')
                    if model == 'gp':
                        fit = fit_gp_surrogate(X[train], y[train], 'max_ppf', meta['parameters'],
                                               n_restarts_optimizer=restart)
                        pt = fit.predict(X[train]); pv, std = fit.predict(X[test], return_std=True)
                        kernel = fit.model.kernel_
                        near = np.isclose(kernel.theta, kernel.bounds[:, 0], atol=.01) | np.isclose(kernel.theta, kernel.bounds[:, 1], atol=.01)
                        details.append(dict(fold=int(fold), kernel=str(kernel),
                            parameters={k: str(v) for k, v in kernel.get_params().items()},
                            theta=kernel.theta.tolist(), near_bound=near.tolist(),
                            noise_std_raw=float(np.sqrt(kernel.k2.noise_level)*y[train].std())))
                    else:
                        fit, _ = fit_pce_surrogate(X[train], y[train], meta['parameters'],
                            order=meta['pce_order'], sampling_config=meta['sampling_config'])
                        pt, pv = predict_pce(fit, X[train]), predict_pce(fit, X[test])
                        std = np.full(sum(test), np.nan)
                row = dict(case=cfg['case'], fold=int(fold), model=model,
                           seconds=time.monotonic()-start, warnings='; '.join(str(w.message) for w in caught))
                row.update({'train_'+k:v for k,v in metrics(y[train], pt).items()})
                row.update({'validation_'+k:v for k,v in metrics(y[test], pv).items()})
                old = d.loc[test, model+'_pred'].to_numpy()
                row['baseline_prediction_rmse_difference'] = float(np.sqrt(np.mean((pv-old)**2)))
                rows.append(row)
                predictions.extend(dict(iteration=int(i), fold=int(fold), model=model, y_true=float(t), prediction=float(p), std=float(s))
                    for i,t,p,s in zip(d.loc[test,'iteration'], y[test], pv, std))
                pd.DataFrame(rows).to_csv(out/'fold_metrics.csv', index=False)
                pd.DataFrame(predictions).to_csv(out/'oof_predictions.csv', index=False)
                save(out/'fold_kernels.json', details)
                print(f'[COMPLETE] {cfg["case"]} fold={fold} {model}', flush=True)
        manifest['status'] = 'complete'
    except Exception as exc:
        manifest.update(status='failed', error=str(exc))
        raise
    finally:
        save(out/'manifest.json', manifest)
    report_a0b(out, pd.DataFrame(rows))


def report_a0b(out, rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for model, t in rows.groupby('model'):
        for ax, metric in zip(axes, ['r2', 'rmse']):
            for split, style in [('train', '--'), ('validation', '-')]:
                ax.plot(t.fold, t[split+'_'+metric], style, marker='o', label=model+' '+split)
            ax.set(xlabel='Fold', ylabel=metric.upper()); ax.legend()
    fig.tight_layout(); fig.savefig(out/'training_validation.png', dpi=180); plt.close(fig)
    (out/'REPORT_ID.md').write_text('# Audit A0b\n\n'+rows.to_csv(index=False)+'\n'
        'Fold diambil langsung dari OOF. Perbedaan dengan baseline tidak otomatis merupakan perbaikan. '
        'Training error bukan estimasi generalisasi. WhiteKernel bukan noise OpenMC terukur. '
        'Benchmark lanjutan memerlukan evaluasi independen; gate produksi tidak berubah.\n')


def select(d, meta):
    names = meta['parameters']
    nominal = np.array([meta['sampling_config']['nominal'][n] for n in names])
    scale = np.array([meta['sampling_config']['std'][n] for n in names])
    x = (d[names].to_numpy()-nominal)/scale
    chosen = []
    def add(scores, reason, minimum=False):
        for i in np.argsort(scores) if minimum else np.argsort(-scores):
            if i not in [c[0] for c in chosen]:
                chosen.append((int(i), reason)); return
    add(np.linalg.norm(x, axis=1), 'nominal_nearest', True)
    add(d.gp_pred.to_numpy(), 'high_prediction')
    add(abs(d.y_true-d.gp_pred).to_numpy(), 'large_residual_diagnostic_only')
    while len(chosen) < min(6, len(d)):
        distance = np.min([np.linalg.norm(x-x[i], axis=1) for i,_ in chosen], axis=0)
        add(distance, 'input_space_coverage')
    return chosen


def sample_source(results_root, name):
    """Izinkan symlink root results, bukan traversal atau symlink sampel keluar."""
    if not isinstance(name, str) or not name or name in {'.', '..'} or '/' in name or '\\' in name:
        raise ValueError(f'sample_name harus satu nama direktori: {name!r}')
    results_root = Path(results_root).resolve(strict=True)
    source = (results_root / name).resolve(strict=True)
    if results_root not in source.parents:
        raise ValueError(f'Sample berada di luar results root: {source}')
    if not source.is_dir():
        raise ValueError(f'Sample bukan direktori: {source}')
    return source


def prepare(args):
    run, cfg, d, meta = load(args.diagnostic_run)
    if args.repeats < 2 or args.particle_multiplier < 1:
        raise ValueError('repeats >=2 dan multiplier >=1 diperlukan')
    root = Path(args.campaign_root).resolve()
    results_root = (root / '01_openmc/results').resolve(strict=True)
    if not results_root.is_dir():
        raise ValueError(f'Results bukan direktori: {results_root}')
    jobs = []
    selections = select(d, meta)
    if args.iterations:
        wanted = set(args.iterations)
        if not wanted.issubset(set(d.iteration)):
            raise ValueError('Iteration tidak tersedia')
        selections = [(i, 'explicit_followup') for i in range(len(d)) if d.iloc[i].iteration in wanted]
    # Validasi semua lokasi sebelum membuat output agar kegagalan path tidak
    # meninggalkan folder pilot kosong. Sumber tetap hanya dibaca.
    sources = {idx: sample_source(results_root, d.iloc[idx].sample_name)
               for idx, _ in selections}
    out = new_output(args.output)
    for pos, (idx, reason) in enumerate(selections):
        row = d.iloc[idx]
        source = sources[idx]
        for rep in range(args.repeats):
            seed = args.seed + pos*args.repeats + rep
            if not 0 < seed < 2**63:
                raise ValueError('Seed di luar rentang')
            dest = out/f'sample_{int(row.iteration):04d}'/f'seed_{seed}'
            dest.mkdir(parents=True)
            hashes = {}
            for name in ['materials.xml', 'geometry.xml', 'settings.xml', 'tallies.xml']:
                src = source/name
                tree = ET.parse(src)
                # Input eksternal memerlukan penyalinan eksplisit, jangan diam-diam merujuk file lama.
                if name != 'materials.xml' and (tree.findall('.//*[@file]') or tree.findall('.//*[@filename]') or tree.findall('.//file') or tree.findall('.//filename')):
                    raise ValueError(f'Input eksternal perlu review manual: {src}')
                hashes[name] = digest(src)
                shutil.copy2(src, dest/name)
            path = dest/'settings.xml'; tree = ET.parse(path); settings = tree.getroot()
            for key, value in [('seed',seed), ('particles',int(settings.findtext('particles'))*args.particle_multiplier)]:
                node = settings.find(key)
                if node is None: node = ET.SubElement(settings,key)
                node.text = str(value)
            output_path = settings.find('output/path')
            if output_path is not None: output_path.text = '.'
            tree.write(path, encoding='utf-8', xml_declaration=True)
            jobs.append(dict(iteration=int(row.iteration), reason=reason, seed=seed,
                directory=str(dest.relative_to(out)), prediction=float(row.gp_pred),
                original_label=float(row.y_true), source=str(source), source_hashes=hashes,
                input_hashes={n:digest(dest/n) for n in hashes},
                statepoint=f'statepoint.{settings.findtext("batches")}.h5'))
    save(out/'pilot.json', dict(created_at=stamp(),case=cfg['case'], jobs=jobs,
        particle_multiplier=args.particle_multiplier, repeats=args.repeats,
        diagnostic_run=str(run), warning='Pilot terarah, bukan estimasi noise seluruh campaign.'))
    print(f'Prepared {len(jobs)} jobs; belum menjalankan OpenMC: {out}')


def execute(args):
    import openmc
    root = Path(args.pilot).resolve(); manifest = json.loads((root/'pilot.json').read_text())
    for job in manifest['jobs']:
        folder = root/job['directory']
        if root not in folder.resolve().parents: raise ValueError('Path pilot tidak aman')
        if any(digest(folder/n)!=h for n,h in job['input_hashes'].items()):
            raise ValueError('Input pilot berubah; gunakan persiapan baru')
        done = folder/'completed.json'
        if args.resume and done.exists() and (folder/job['statepoint']).exists():
            previous=json.loads(done.read_text())
            if previous.get('input_hashes')!=job['input_hashes'] or previous.get('statepoint_sha256')!=digest(folder/job['statepoint']):
                raise ValueError(f'Completed marker tidak cocok: {folder}')
            print('[SKIP]',folder); continue
        if any(folder.glob('statepoint.*.h5')):
            raise ValueError(f'Output lama tanpa resume valid; review dahulu: {folder}')
        print('[RUN]',folder,flush=True)
        with (folder/'openmc.log').open('w') as log:
            # CLI dipakai agar stdout dan stderr disimpan penuh tanpa buffering notebook.
            import subprocess
            cmd = [args.executable, '-s', str(args.threads)]
            subprocess.run(cmd,cwd=folder,stdout=log,stderr=subprocess.STDOUT,check=True)
        with openmc.StatePoint(folder/job['statepoint']) as sp:
            value, hot = extract(sp)
        save(done,dict(completed_at=stamp(),max_ppf=value,hotspot=hot,
                      input_hashes=job['input_hashes'], statepoint_sha256=digest(folder/job['statepoint'])))


def extract(sp):
    tally = sp.get_tally(name='fission_in_fuel_cells')
    grid = np.asarray(tally.get_reshaped_data(value='mean',expand_dims=True))
    if grid.ndim!=5 or grid.shape[-2:]!=(1,1): raise ValueError('Bentuk tally tidak sesuai')
    radial = grid[...,0,0].sum(axis=2)
    if not np.isfinite(radial).all() or (radial<0).any() or (radial>0).sum()<2:
        raise ValueError('Tally invalid')
    return float(radial.max()/radial[radial>0].mean()), list(map(int,np.unravel_index(radial.argmax(),radial.shape)))


def analyze(args):
    from scipy.stats import chi2
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    out = new_output(args.output); allrows=[]; missing=[]
    for supplied in args.pilots:
        root=Path(supplied).resolve(); m=json.loads((root/'pilot.json').read_text())
        diag=Path(m['diagnostic_run'])/m['case']/'tables'
        baseline=pd.read_csv(diag/'metrics.csv')
        baseline_rmse=float(baseline.loc[baseline['subset']=='pooled','rmse'].iloc[0])
        model=json.loads((diag/'final_model.json').read_text())
        original=pd.read_csv(diag/'oof_diagnostics.csv')
        learned_noise=float(np.sqrt(float(model['parameters']['k2__noise_level']))*original.y_true.std(ddof=0))
        for job in m['jobs']:
            done=root/job['directory']/'completed.json'
            if not done.exists(): missing.append(str(done)); continue
            r=json.loads(done.read_text())
            folder=done.parent
            if r.get('input_hashes')!=job['input_hashes'] or any(digest(folder/n)!=h for n,h in job['input_hashes'].items()):
                raise ValueError(f'Input/result pilot tidak cocok: {folder}')
            if digest(folder/job['statepoint'])!=r['statepoint_sha256']:
                raise ValueError(f'Statepoint berubah: {folder}')
            allrows.append(dict(case=m['case'],pilot=str(root),iteration=job['iteration'],
                reason=job['reason'],seed=job['seed'],multiplier=m['particle_multiplier'],
                baseline_rmse=baseline_rmse, learned_noise_std=learned_noise,
                prediction=job['prediction'],max_ppf=r['max_ppf'],hotspot=str(r['hotspot'])))
    pd.DataFrame(allrows).to_csv(out/'replicates.csv',index=False)
    save(out/'missing.json',missing)
    rows=[]
    for keys,t in pd.DataFrame(allrows).groupby(['case','pilot','iteration']) if allrows else []:
        n=len(t); sd=float(t.max_ppf.std(ddof=1)) if n>1 else None
        rows.append(dict(case=keys[0],pilot=keys[1],iteration=int(keys[2]),n=n,
            multiplier=int(t.multiplier.iloc[0]),mean=float(t.max_ppf.mean()),sd=sd,
            baseline_rmse=float(t.baseline_rmse.iloc[0]), learned_noise_std=float(t.learned_noise_std.iloc[0]),
            sd_over_baseline_rmse=sd/float(t.baseline_rmse.iloc[0]) if sd is not None else None,
            sd_low=sd*np.sqrt((n-1)/chi2.ppf(.975,n-1)) if sd is not None else None,
            sd_high=sd*np.sqrt((n-1)/chi2.ppf(.025,n-1)) if sd is not None else None,
            bias_mean_minus_gp=float(t.max_ppf.mean()-t.prediction.iloc[0]),
            hotspot_count=int(t.hotspot.nunique())))
    summary=pd.DataFrame(rows);summary.to_csv(out/'noise_summary.csv',index=False)
    if rows:
        fig,ax=plt.subplots(figsize=(12,5))
        for i,r in enumerate(rows):
            if r['sd'] is not None:
                ax.errorbar(i,r['sd'],yerr=[[r['sd']-r['sd_low']],[r['sd_high']-r['sd']]],fmt='o')
        ax.set_xticks(range(len(rows)),[f'{r["case"]}\n{r["iteration"]}\nx{r["multiplier"]}' for r in rows],rotation=60)
        ax.set_ylabel('Repeated-seed standard deviation (95% interval)')
        fig.tight_layout();fig.savefig(out/'noise_comparison.png',dpi=180);plt.close(fig)
    (out/'REPORT_ID.md').write_text('# Pilot repeated-seed max_ppf\n\n'+summary.to_csv(index=False)+
        f'\nMissing jobs: {len(missing)}. Jangan menyatakan selesai jika ada missing.\n'
        'Interval simpangan baku menggunakan asumsi replikasi independen Gaussian. Lima seed memberi interval lebar. '
        'Pilot terarah bukan estimasi noise global. Periksa openmc.log, entropy, k_generation dan konsistensi rerata '
        'sebelum menarik kesimpulan. Tidak mengubah quality gate atau model produksi.\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('a0b');p.add_argument('--diagnostic-run',required=True);p.add_argument('--output',required=True)
    p.add_argument('--gp-restarts',type=int);p.set_defaults(func=a0b)
    p=sub.add_parser('prepare');p.add_argument('--diagnostic-run',required=True);p.add_argument('--campaign-root',required=True)
    p.add_argument('--output',required=True);p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--seed',type=int,default=2026101701);p.add_argument('--particle-multiplier',type=int,default=1);p.set_defaults(func=prepare)
    p.add_argument('--iterations',nargs='+',type=int,help='Subset iteration untuk tahap statistik lebih tinggi')
    p=sub.add_parser('run');p.add_argument('--pilot',required=True);p.add_argument('--resume',action='store_true')
    p.add_argument('--threads',type=int,default=1);p.add_argument('--executable',default='openmc');p.set_defaults(func=execute)
    p=sub.add_parser('analyze');p.add_argument('--pilots',nargs='+',required=True);p.add_argument('--output',required=True);p.set_defaults(func=analyze)
    args=parser.parse_args();args.func(args)


if __name__=='__main__':
    main()
