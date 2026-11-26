# Last updated: 2026-10-19 20:20:18 WIB
"""Validasi independen max_ppf: freeze, prepare, evaluate; OpenMC eksplisit."""
from __future__ import annotations
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import warnings
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import followup as f

SOURCES = ['reactor/base_model.py', 'reactor/simulation_config.py', 'surrogate/fit_gp.py']
XMLS = ['materials.xml', 'geometry.xml', 'settings.xml', 'tallies.xml']


def novel_design(d, meta, n, seed):
    from sampling.design import transform_uniform
    if n < 8: raise ValueError('Minimal 8 desain untuk smoke test; default penelitian 64')
    cfg=meta['sampling_config']; names=meta['parameters']
    if names != cfg['parameter_names']: raise ValueError('Urutan parameter tidak cocok')
    x=transform_uniform(np.random.default_rng(seed).random((n,len(names))),cfg)
    scale=np.array([cfg['std'][k] for k in names])
    old=d[names].to_numpy()
    # Jarak dihitung dalam satuan simpangan baku input.
    distance=np.min(np.linalg.norm((x[:,None,:]-old[None,:,:])/scale,axis=2),axis=1)
    if np.any(distance<1e-8) or len(np.unique(x,axis=0))!=n:
        raise ValueError('Desain duplikat/dekat identik; gunakan rencana baru')
    out=pd.DataFrame(x,columns=names)
    out.insert(0,'iteration',np.arange(1,n+1))
    out['nearest_training_distance']=distance
    return out


def variance_parts(model, x):
    mean,std=model.predict(x,return_std=True)
    # sklearn mengembalikan variance observasi termasuk WhiteKernel.
    noise=float(model.model.kernel_.k2.noise_level)*float(np.asarray(model.model._y_train_std).item())**2
    latent=std**2-noise
    if np.min(latent)<-1e-10: raise ValueError('Dekomposisi variance GP tidak konsisten')
    return mean,std,np.sqrt(np.maximum(latent,0)),noise


def freeze(args):
    import joblib
    from surrogate.fit_gp import fit_gp_surrogate
    run,cfg,d,meta=f.load(args.diagnostic_run)
    if cfg['case']!='none': raise ValueError('Tahap E awal khusus none')
    if args.repeats<3 or args.particles<60000: raise ValueError('repeats >=3, particles >=60000')
    if not 0<args.openmc_seed_base<2**63-args.samples*args.repeats:raise ValueError('Seed tidak valid')
    design=novel_design(d,meta,args.samples,args.seed)
    out=f.new_output(args.output)
    f.save(out/'status.json',{'status':'fitting','created_at':f.stamp()})
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        model=fit_gp_surrogate(d[meta['parameters']].to_numpy(),d.y_true.to_numpy(),
            'max_ppf',meta['parameters'],n_restarts_optimizer=meta['gp_restarts'])
    pred,std,latent,noise=variance_parts(model,design[meta['parameters']].to_numpy())
    design['prediction']=pred;design['std_observation']=std;design['std_latent']=latent
    design.to_csv(out/'design_predictions.csv',index=False)
    d.to_csv(out/'training_snapshot.csv',index=False);f.save(out/'metadata.json',meta)
    joblib.dump(model,out/'baseline.joblib')
    f.save(out/'fit.json',dict(kernel=str(model.model.kernel_),noise_variance_raw=noise,
        warnings=[str(w.message) for w in caught],versions={n:importlib.metadata.version(n) for n in ['numpy','pandas','scikit-learn','scipy']}))
    files=['design_predictions.csv','training_snapshot.csv','metadata.json','baseline.joblib','fit.json']
    plan=dict(created_at=f.stamp(),case='none',sampling='IID independent truncated-normal marginals',
        samples=args.samples,repeats=args.repeats,seed=args.seed,openmc_seed_base=args.openmc_seed_base,
        settings=dict(particles=args.particles,batches=160,inactive=40,generations_per_batch=5),
        jobs=args.samples*args.repeats,equivalent_original_runs=args.samples*args.repeats*args.particles/30000,
        r2_screen=.9,bootstrap_seed=20261019,bootstrap_repeats=5000,
        hashes={n:f.digest(out/n) for n in files},source_hashes={n:f.digest(f.PROJECT/n) for n in SOURCES},
        script_sha256=f.digest(Path(__file__)),
        scope='Evaluasi sekali baseline historis; tidak tuning atau promosi otomatis; replikasi tetap tanpa adaptasi residual.')
    f.save(out/'plan.json',plan);(out/'plan.sha256').write_text(f.digest(out/'plan.json')+'\n')
    f.save(out/'status.json',dict(status='frozen',created_at=f.stamp()))
    print(json.dumps(plan,indent=2))


def read_frozen(path):
    root=Path(path).resolve();p=json.loads((root/'plan.json').read_text())
    if f.digest(root/'plan.json')!=(root/'plan.sha256').read_text().strip():raise ValueError('Plan berubah')
    for n,h in p['hashes'].items():
        if f.digest(root/n)!=h:raise ValueError('Artefak frozen berubah: '+n)
    return root,p


def prepare(args):
    root,p=read_frozen(args.frozen)
    for n,h in p['source_hashes'].items():
        if f.digest(f.PROJECT/n)!=h:raise ValueError('Source berubah sejak freeze: '+n)
    xs=Path(args.cross_sections).expanduser().resolve(strict=True)
    from reactor.base_model import generate_core_xmls
    import openmc
    meta=json.loads((root/'metadata.json').read_text());fixed=meta['sampling_config']['fixed_operating_conditions']
    design=pd.read_csv(root/'design_predictions.csv');out=f.new_output(args.output);jobs=[]
    mapping=dict(radius='fuel_rad',pitch='pin_pitch',enrichment_a='enr_a',enrichment_b='enr_b',
                 enrichment_c='enr_c',fuel_density='fuel_dens',clad_density='clad_dens',
                 clad_thickness='clad_thickness',gap_thickness='gap_thickness')
    for pos,row in design.iterrows():
        source=out/f'input_{int(row.iteration):04d}';source.mkdir()
        cwd=Path.cwd()
        try:
            os.chdir(source);openmc.reset_auto_ids()
            generate_core_xmls(**{v:float(row[k]) for k,v in mapping.items()},**fixed,
                reactor_type='none',poison_concentration=0.,axial_mesh_bins=41,
                hot_channel_axial_bins=11,cross_sections=str(xs))
        finally:os.chdir(cwd)
        for rep in range(p['repeats']):
            seed=p['openmc_seed_base']+pos*p['repeats']+rep
            dest=out/f'sample_{int(row.iteration):04d}'/f'seed_{seed}';dest.mkdir(parents=True)
            for n in XMLS:shutil.copy2(source/n,dest/n)
            tree=ET.parse(dest/'settings.xml');settings=tree.getroot()
            for k,v in dict(p['settings'],seed=seed).items():
                node=settings.find(k)
                if node is None:node=ET.SubElement(settings,k)
                node.text=str(v)
            node=settings.find('output/path')
            if node is not None:node.text='.'
            tree.write(dest/'settings.xml',encoding='utf-8',xml_declaration=True)
            jobs.append(dict(iteration=int(row.iteration),seed=int(seed),directory=str(dest.relative_to(out)),
                input_hashes={n:f.digest(dest/n) for n in XMLS},statepoint='statepoint.160.h5',
                reason='independent_evaluation',prediction=float(row.prediction)))
    f.save(out/'pilot.json',dict(created_at=f.stamp(),case='none',jobs=jobs,repeats=p['repeats'],
        frozen_plan_sha256=f.digest(root/'plan.json'),cross_sections=str(xs),cross_sections_xml_sha256=f.digest(xs),
        versions={n:importlib.metadata.version(n) for n in ['openmc','iapws','numpy']},
        warning='Hash XML cross sections bukan hash seluruh pustaka nuklir. Pastikan library sama dengan campaign.'))
    f.save(out/'stage_e.json',dict(plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(out/'pilot.json')))
    print(f'Prepared {len(jobs)} jobs; OpenMC belum dijalankan.')


def collect(root,p,pilot):
    pilot=Path(pilot).resolve();link=json.loads((pilot/'stage_e.json').read_text())
    if link!=dict(plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(pilot/'pilot.json')):raise ValueError('Pilot tidak cocok')
    m=json.loads((pilot/'pilot.json').read_text());rows=[]
    for j in m['jobs']:
        folder=(pilot/j['directory']).resolve()
        if pilot not in folder.parents:raise ValueError('Path keluar pilot')
        r=json.loads((folder/'completed.json').read_text())
        if r['input_hashes']!=j['input_hashes'] or any(f.digest(folder/n)!=h for n,h in j['input_hashes'].items()):raise ValueError('Input hash berbeda')
        if f.digest(folder/j['statepoint'])!=r['statepoint_sha256']:raise ValueError('Statepoint hash berbeda')
        rows.append(dict(iteration=j['iteration'],seed=j['seed'],max_ppf=r['max_ppf'],hotspot=str(r['hotspot'])))
    t=pd.DataFrame(rows)
    if t.seed.duplicated().any() or not np.isfinite(t.max_ppf).all():raise ValueError('Seed/label invalid')
    g=t.groupby('iteration').max_ppf.agg(['mean','std','count'])
    if set(g.index)!=set(range(1,p['samples']+1)) or not (g['count']==p['repeats']).all():raise ValueError('Replikasi belum lengkap')
    g['se']=g['std']/np.sqrt(g['count'])
    return t,g


def evaluate(args):
    from scipy.stats import kstest,norm
    root,p=read_frozen(args.frozen)
    t,g=collect(root,p,args.pilot)
    audit=Path(args.convergence);a=json.loads((audit/'manifest.json').read_text())
    if a.get('readable')!=p['jobs'] or a.get('failed')!=0:raise ValueError('Audit konvergensi belum lengkap')
    if {x['sha256'] for x in a['inputs']}!={f.digest(Path(args.pilot)/'pilot.json')}:raise ValueError('Audit bukan pilot ini')
    d=pd.read_csv(root/'design_predictions.csv').set_index('iteration').join(g)
    y=d['mean'].to_numpy();pred=d.prediction.to_numpy();res=y-pred
    # Ketidakpastian rerata label ditambahkan ke variance latent, bukan WhiteKernel.
    total=np.sqrt(d.std_latent.to_numpy()**2+d.se.to_numpy()**2)
    if not np.isfinite(total).all() or np.any(total<=0):raise ValueError('Variance invalid')
    z=res/total;ks=kstest(z,'norm');rng=np.random.default_rng(p['bootstrap_seed']);boots=[]
    for _ in range(p['bootstrap_repeats']):
        i=rng.integers(len(y),size=len(y));boots.append(f.metrics(y[i],pred[i]))
    ci={k:np.quantile([b[k] for b in boots if b[k] is not None],[.025,.975]).tolist() for k in ['r2','rmse','mae']}
    metrics=f.metrics(y,pred);top=np.argsort(pred)[-max(1,int(np.ceil(.1*len(pred)))):]
    result=dict(status='complete_independent_diagnostic',created_at=f.stamp(),**metrics,
        metric_ci95_bootstrap=ci,bias=float(res.mean()),rms_label_se=float(np.sqrt(np.mean(d.se**2))),
        top_predicted_decile_rmse=float(np.sqrt(np.mean(res[top]**2))),
        r2_point_screen=bool(metrics['r2']>=p['r2_screen']),
        r2_lower_ci_screen=bool(ci['r2'][0]>=p['r2_screen']),
        z_mean=float(z.mean()),z_std=float(z.std(ddof=1)),coverage95_latent_plus_label=float(np.mean(abs(z)<=1.96)),
        ks_statistic=float(ks.statistic),ks_p_value_nominal=float(ks.pvalue),
        plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(Path(args.pilot)/'pilot.json'),
        script_sha256=f.digest(Path(__file__)),production_gate_changed=False)
    out=f.new_output(args.output);f.save(out/'manifest.json',result)
    d['std_latent_plus_label']=total;d['z']=z;d.to_csv(out/'evaluation.csv');t.to_csv(out/'replicates.csv',index=False)
    pd.DataFrame([result]).to_csv(out/'metrics.csv',index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from scipy.stats import t as student_t
    fig,axes=plt.subplots(1,3,figsize=(15,4))
    axes[0].errorbar(y,pred,xerr=student_t.ppf(.975,p['repeats']-1)*d.se,fmt='o',alpha=.6)
    bounds=[min(y.min(),pred.min()),max(y.max(),pred.max())];axes[0].plot(bounds,bounds,'k--')
    axes[0].set(xlabel='Repeated-seed mean max PPF',ylabel='Frozen GP prediction')
    q=norm.ppf((np.arange(len(z))+.5)/len(z));axes[1].plot(q,np.sort(z),'o');axes[1].plot(q,q,'k--')
    axes[1].set(xlabel='Standard normal quantile',ylabel='Standardized residual')
    axes[2].hist(norm.cdf(z),bins=np.linspace(0,1,9));axes[2].set(xlabel='Gaussian PIT (approximate)',ylabel='Count')
    fig.tight_layout();fig.savefig(out/'independent_validation.png',dpi=200);plt.close(fig)
    (out/'REPORT_ID.md').write_text('# Validasi independen tahap E\n\n'+json.dumps(result,indent=2)+
        '\n\nModel dan prediksi dibekukan sebelum OpenMC. Error bar: interval t rerata label. '
        'R² screen 0.90 dan CI dilaporkan terpisah; bukan promosi/gate produksi. '
        'Bootstrap IID desain tidak mencakup seluruh ketidakpastian label/model training. '
        'z memakai sqrt(variance latent GP + SE label²); WhiteKernel noise observasi dikeluarkan. '
        'SE hanya tiga seed tidak presisi; KS/PIT Gaussian bersifat nominal, bukan gate kalibrasi final. '
        'Audit terbaca bukan PASS fisika; review plot dan library nuklir. '
        'Jika hasil dipakai tuning, kumpulan ini menjadi development dan diperlukan test baru.\n')
    print(json.dumps(result,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    q=sub.add_parser('freeze');q.add_argument('--diagnostic-run',required=True);q.add_argument('--output',required=True)
    for k,v in [('samples',64),('repeats',3),('particles',60000),('seed',2026101901),('openmc-seed-base',202610190100)]:q.add_argument('--'+k,type=int,default=v)
    q.set_defaults(func=freeze)
    q=sub.add_parser('prepare')
    for k in ['frozen','cross-sections','output']:q.add_argument('--'+k,required=True)
    q.set_defaults(func=prepare)
    q=sub.add_parser('evaluate')
    for k in ['frozen','pilot','convergence','output']:q.add_argument('--'+k,required=True)
    q.set_defaults(func=evaluate)
    args=parser.parse_args();args.func(args)


if __name__=='__main__':main()
