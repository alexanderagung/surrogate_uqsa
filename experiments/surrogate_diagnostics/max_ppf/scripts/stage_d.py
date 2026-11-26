# Last updated: 2026-10-18 16:04:51 WIB
"""Intervensi presisi label; rencana dibekukan sebelum running dan evaluasi."""
from __future__ import annotations
import argparse
import importlib.metadata
import json
from pathlib import Path
from types import SimpleNamespace
import warnings
import numpy as np
import pandas as pd
import followup as f


def split_ids(ids, development, evaluation, seed):
    """Acak tanpa memakai target/residual; urutan input tidak memengaruhi hasil."""
    ids = np.asarray(sorted(ids), dtype=int)
    if len(set(ids)) != len(ids) or min(development, evaluation) < 8 or development + evaluation >= len(ids):
        raise ValueError('Perlu ID unik, setiap subset >=8 dan sisa data training')
    selected = np.random.default_rng(seed).permutation(ids)
    return selected[:development].tolist(), selected[development:development+evaluation].tolist()


def read_plan(path):
    path = Path(path).resolve()
    if f.digest(path/'plan.json') != (path/'plan.sha256').read_text().strip():
        raise ValueError('Plan berubah setelah dibekukan')
    return path, json.loads((path/'plan.json').read_text())


def plan(args):
    run, cfg, d, meta = f.load(args.diagnostic_run)
    if cfg['case'] != 'none':
        raise ValueError('Tahap D awal khusus none')
    if args.repeats < 3 or args.particle_multiplier < 2:
        raise ValueError('Perlu >=3 replikasi dan multiplier >=2')
    if not 0 < args.openmc_seed_base < 2**63-(args.development+args.evaluation)*args.repeats:
        raise ValueError('Rentang seed OpenMC tidak valid')
    # Pilot lama dikeluarkan berdasarkan manifest, bukan nilai hasil pilot.
    excluded = set()
    for pilot in args.exclude_pilots:
        m = json.loads((Path(pilot)/'pilot.json').read_text())
        if m['case'] != 'none': raise ValueError('Pilot harus none')
        excluded.update(j['iteration'] for j in m['jobs'])
    dev, test = split_ids(set(d.iteration)-excluded, args.development, args.evaluation, args.seed)
    out = f.new_output(args.output)
    d.to_csv(out/'frozen_data.csv', index=False)
    f.save(out/'metadata.json', meta)
    p = dict(created_at=f.stamp(), case='none', diagnostic_run=str(run),
        development=dev, evaluation=test, excluded_pilot_ids=sorted(excluded),
        repeats=args.repeats, particle_multiplier=args.particle_multiplier, seed=args.seed,
        openmc_seed_base=args.openmc_seed_base, gp_restarts=meta['gp_restarts'],
        data_sha256=f.digest(out/'frozen_data.csv'), metadata_sha256=f.digest(out/'metadata.json'),
        jobs=(len(dev)+len(test))*args.repeats,
        equivalent_original_runs=(len(dev)+len(test))*args.repeats*args.particle_multiplier,
        practical_rmse_reduction=0.05, bootstrap_seed=20261018, bootstrap_repeats=5000,
        scope='Eksplorasi D: label evaluasi baru terlindungi; desain historis pernah dianalisis. Bukan tahap E independen.')
    f.save(out/'plan.json', p)
    (out/'plan.sha256').write_text(f.digest(out/'plan.json')+'\n')
    pd.DataFrame([{'iteration':i,'role':role} for role, ids in [('development',dev),('evaluation',test)] for i in ids]).to_csv(out/'selection.csv',index=False)
    print(json.dumps(p, indent=2))


def prepare(args):
    root, p = read_plan(args.plan)
    for name,key in [('frozen_data.csv','data_sha256'),('metadata.json','metadata_sha256')]:
        if f.digest(root/name)!=p[key]: raise ValueError('Snapshot berubah')
    # Verifikasi sumber sebelum utilitas lama menyalin XML.
    run, cfg, d, meta = f.load(args.diagnostic_run)
    frozen = pd.read_csv(root/'frozen_data.csv')
    pd.testing.assert_frame_equal(d, frozen, check_dtype=False, rtol=1e-12, atol=1e-12)
    if meta != json.loads((root/'metadata.json').read_text()): raise ValueError('Metadata berbeda')
    ids = p[args.role]
    offset = 0 if args.role == 'development' else len(p['development'])*p['repeats']
    f.prepare(SimpleNamespace(diagnostic_run=run, campaign_root=args.campaign_root,
        repeats=p['repeats'], particle_multiplier=p['particle_multiplier'], iterations=ids,
        seed=p['openmc_seed_base']+offset, output=args.output))
    out=Path(args.output)
    f.save(out/'stage_d.json',dict(plan_sha256=f.digest(root/'plan.json'),role=args.role,
                                  pilot_sha256=f.digest(out/'pilot.json')))


def labels(pilot, role, plan_root, p):
    root=Path(pilot).resolve()
    link=json.loads((root/'stage_d.json').read_text())
    if link != dict(plan_sha256=f.digest(plan_root/'plan.json'),role=role,pilot_sha256=f.digest(root/'pilot.json')):
        raise ValueError('Pilot tidak cocok dengan rencana/role')
    m=json.loads((root/'pilot.json').read_text()); rows=[]
    for j in m['jobs']:
        folder=(root/j['directory']).resolve()
        if root not in folder.parents: raise ValueError('Path pilot keluar root')
        r=json.loads((folder/'completed.json').read_text())
        if r['input_hashes']!=j['input_hashes'] or any(f.digest(folder/n)!=h for n,h in j['input_hashes'].items()):
            raise ValueError('Hash input berbeda')
        if f.digest(folder/j['statepoint'])!=r['statepoint_sha256']: raise ValueError('Hash statepoint berbeda')
        rows.append(dict(iteration=j['iteration'], seed=j['seed'], value=r['max_ppf']))
    t=pd.DataFrame(rows)
    if set(t.iteration)!=set(p[role]) or t.seed.duplicated().any() or not np.isfinite(t.value).all():
        raise ValueError('ID, seed atau label tidak valid')
    g=t.groupby('iteration').value.agg(['mean','std','count'])
    if not (g['count']==p['repeats']).all(): raise ValueError('Replikasi belum lengkap')
    g['se']=g['std']/np.sqrt(g['count'])
    return g


def paired_bootstrap(y, baseline, candidate, seed, repeats):
    rng=np.random.default_rng(seed); values=[]
    for _ in range(repeats):
        i=rng.integers(len(y),size=len(y))
        values.append(np.sqrt(np.mean((y[i]-baseline[i])**2))-np.sqrt(np.mean((y[i]-candidate[i])**2)))
    return np.quantile(values,[.025,.975]).tolist()


def evaluate(args):
    from surrogate.fit_gp import fit_gp_surrogate
    root,p=read_plan(args.plan)
    for name,key in [('frozen_data.csv','data_sha256'),('metadata.json','metadata_sha256')]:
        if f.digest(root/name)!=p[key]: raise ValueError('Snapshot berubah')
    d=pd.read_csv(root/'frozen_data.csv').set_index('iteration')
    meta=json.loads((root/'metadata.json').read_text())
    dev=labels(args.development_pilot,'development',root,p)
    test=labels(args.evaluation_pilot,'evaluation',root,p)
    out=f.new_output(args.output)
    train=d.drop(index=p['evaluation']); ev=d.loc[p['evaluation']]
    X=train[meta['parameters']].to_numpy(); xe=ev[meta['parameters']].to_numpy()
    y=train.y_true.copy(); yc=y.copy(); yc.loc[dev.index]=dev['mean']
    preds={}; rows=[]; kernels={}
    for name,target in [('baseline',y),('precise_development',yc)]:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            model=fit_gp_surrogate(X,target.to_numpy(),'max_ppf',meta['parameters'],n_restarts_optimizer=p['gp_restarts'])
            pred,std=model.predict(xe,return_std=True)
        preds[name]=pred
        kernels[name]=dict(kernel=str(model.model.kernel_),warnings=[str(w.message) for w in caught])
        for label,truth in [('original',ev.y_true.to_numpy()),('replicate_mean',test.loc[ev.index,'mean'].to_numpy())]:
            row=dict(model=name,label=label,**f.metrics(truth,pred),bias=float(np.mean(truth-pred)))
            # WhiteKernel mencakup noise label training; coverage hanya deskriptif.
            row['coverage95_raw']=float(np.mean(abs(truth-pred)<=1.96*std))
            top=np.argsort(preds['baseline'])[-max(1,int(np.ceil(.1*len(pred)))):]
            row['top_baseline_decile_rmse']=float(np.sqrt(np.mean((truth[top]-pred[top])**2)))
            rows.append(row)
        ev[name+'_prediction']=pred; ev[name+'_std_raw']=std
    truth=test.loc[ev.index,'mean'].to_numpy()
    ci=paired_bootstrap(truth,preds['baseline'],preds['precise_development'],p['bootstrap_seed'],p['bootstrap_repeats'])
    b=f.metrics(truth,preds['baseline'])['rmse']; c=f.metrics(truth,preds['precise_development'])['rmse']
    relative=(b-c)/b if b>0 else 0.
    ev['replicate_mean']=truth; ev['replicate_se']=test.loc[ev.index,'se']
    ev.to_csv(out/'evaluation_predictions.csv'); dev.to_csv(out/'development_labels.csv')
    pd.DataFrame(rows).to_csv(out/'comparison.csv',index=False); f.save(out/'kernels.json',kernels)
    result=dict(status='complete_exploratory',created_at=f.stamp(),plan_sha256=f.digest(root/'plan.json'),
        training_count=len(train),evaluation_count=len(ev),relative_rmse_reduction=relative,
        paired_bootstrap_rmse_improvement_ci95=ci,
        meets_predeclared_mean_accuracy_screen=bool(relative>=p['practical_rmse_reduction'] and ci[0]>0),
        source_sha256={n:f.digest(Path(__file__).with_name(n)) for n in ['stage_d.py','followup.py']})
    result['fit_gp_sha256']=f.digest(f.PROJECT/'surrogate/fit_gp.py')
    result['versions']={n:importlib.metadata.version(n) for n in ['numpy','pandas','scikit-learn','scipy']}
    f.save(out/'manifest.json',result)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from scipy.stats import t as student_t
    fig,axes=plt.subplots(1,2,figsize=(11,4))
    for ax,name in zip(axes,preds):
        ax.errorbar(truth,preds[name],xerr=student_t.ppf(.975,p['repeats']-1)*ev.replicate_se,fmt='o',alpha=.7)
        lo=min(truth.min(),preds[name].min()); hi=max(truth.max(),preds[name].max())
        ax.plot([lo,hi],[lo,hi],'k--'); ax.set(xlabel='Repeated-seed mean max PPF',ylabel='Predicted max PPF',title=name)
    fig.tight_layout(); fig.savefig(out/'comparison.png',dpi=200); plt.close(fig)
    (out/'REPORT_ID.md').write_text('# Tahap D — presisi label\n\n'+json.dumps(result,indent=2)+
        '\n\ncomparison.csv memisahkan label lama dan rerata replikasi. Peningkatan model dinilai pada label evaluasi sama. '
        'Screen: penurunan RMSE >=5% dan batas bawah bootstrap paired >0; bukan quality gate atau promosi. '
        'Bootstrap desain bersifat eksploratif, tidak memasukkan semua ketidakpastian label/seleksi historis. '
        'Coverage raw mengandung WhiteKernel noise training; bukan kalibrasi latent response. '
        'Error bar gambar memakai interval t 95% rerata dengan asumsi seed independen Gaussian. '
        'Perubahan 32 label dapat terlalu kecil untuk terlihat. Hasil negatif tidak meniadakan peran noise. '
        'Review konvergensi pilot dan error ekor sebelum keputusan. Tahap E dengan desain baru tetap diperlukan.\n')
    print(json.dumps(result,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__); sub=parser.add_subparsers(dest='command',required=True)
    q=sub.add_parser('plan'); q.add_argument('--diagnostic-run',required=True); q.add_argument('--output',required=True)
    q.add_argument('--exclude-pilots',nargs='+',required=True)
    for name,default in [('development',32),('evaluation',32),('repeats',3),('particle-multiplier',2),('seed',20261018),('openmc-seed-base',202610180100)]:
        q.add_argument('--'+name,type=int,default=default)
    q.set_defaults(func=plan)
    q=sub.add_parser('prepare'); q.add_argument('--plan',required=True); q.add_argument('--role',choices=['development','evaluation'],required=True)
    for n in ['diagnostic-run','campaign-root','output']:q.add_argument('--'+n,required=True)
    q.set_defaults(func=prepare)
    q=sub.add_parser('evaluate')
    for n in ['plan','development-pilot','evaluation-pilot','output']:q.add_argument('--'+n,required=True)
    q.set_defaults(func=evaluate)
    args=parser.parse_args();args.func(args)


if __name__=='__main__': main()
