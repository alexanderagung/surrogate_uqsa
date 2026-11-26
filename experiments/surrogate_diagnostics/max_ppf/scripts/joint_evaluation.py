# Last updated: 2026-10-21 09:14:08 WIB
"""Evaluasi bersama tiga PPF dari statepoint E, tanpa fitting/transport baru."""
from __future__ import annotations
import argparse
import importlib.metadata
import json
from pathlib import Path
import warnings
import numpy as np
import pandas as pd
import followup as f
import stage_e as e

QOIS=['max_ppf','pin_ppf','axial_ppf']


def extract(sp, pinmap):
    from reactor.power_distribution import compute_assembly_ppf,compute_axial_ppf,compute_pin_ppf,merge_pin_fission
    grid=np.asarray(sp.get_tally(name='fission_in_fuel_cells').get_reshaped_data(value='mean',expand_dims=True))
    if grid.ndim!=5 or grid.shape[-2:]!=(1,1):raise ValueError('Bentuk mesh tidak sesuai')
    grid=grid[...,0,0]
    if not np.isfinite(grid).all() or (grid<0).any() or grid.sum()<=0:raise ValueError('Mesh invalid')
    types=set(pinmap.fuel_type.astype(str))
    if types!={'A','B','C'}:raise ValueError('Evaluasi awal none memerlukan tipe pin A/B/C')
    values={k:sp.get_tally(name='fission_pin_'+k).mean.ravel() for k in sorted(types)}
    for k,v in values.items():
        ids=pinmap.loc[pinmap.fuel_type==k,'instance'].to_numpy()
        if not np.array_equal(np.sort(ids),np.arange(len(v))):raise ValueError('Instance pin duplikat/hilang')
        if not np.isfinite(v).all() or (v<0).any():raise ValueError('Tally pin invalid')
    pins=merge_pin_fission(pinmap,values)
    return dict(max_ppf=compute_assembly_ppf(grid),axial_ppf=compute_axial_ppf(grid),pin_ppf=compute_pin_ppf(pins))


def verify_training(model, train, names, qoi):
    if list(model.param_names)!=names or model.output!=qoi:raise ValueError('Model QoI/parameter berbeda')
    # Toleransi untuk roundtrip CSV; tidak menerima model yang dilatih pada desain E.
    expected=model.scaler.transform(train[names].to_numpy())
    if model.model.X_train_.shape!=expected.shape or not np.allclose(model.model.X_train_,expected,rtol=1e-6,atol=1e-6):
        raise ValueError('Input/order training model tidak cocok dengan snapshot historis')
    yy=model.model.y_train_*model.model._y_train_std+model.model._y_train_mean
    if not np.allclose(yy,train[qoi],rtol=1e-6,atol=1e-7):raise ValueError('Target training model tidak cocok')


def summarize(y,pred,latent,se,seed=20261021):
    from scipy.stats import kstest
    stats=f.metrics(y,pred)
    if stats['r2'] is None:raise ValueError('Variasi label nol')
    rng=np.random.default_rng(seed);boot=[]
    for _ in range(5000):
        i=rng.integers(len(y),size=len(y));boot.append(f.metrics(y[i],pred[i]))
    for key in ['r2','rmse','mae']:
        stats[key+'_ci_low'],stats[key+'_ci_high']=np.quantile([b[key] for b in boot if b[key] is not None],[.025,.975])
    total=np.sqrt(latent**2+se**2)
    if (total<=0).any() or not np.isfinite(total).all():raise ValueError('Variance tidak valid')
    z=(y-pred)/total;ks=kstest(z,'norm')
    stats.update(bias=float(np.mean(y-pred)),rms_label_se=float(np.sqrt(np.mean(se**2))),
        coverage95=float(np.mean(abs(z)<=1.96)),z_mean=float(z.mean()),z_std=float(z.std(ddof=1)),
        ks_p_nominal=float(ks.pvalue),mean_accuracy_screen=bool(stats['r2']>=.9),
        lower_ci_accuracy_screen=bool(stats['r2_ci_low']>=.9))
    return stats,z


def run(args):
    import joblib
    import openmc
    root,plan=e.read_frozen(args.frozen);pilot=Path(args.pilot).resolve()
    # Pengecekan lengkap manifest, XML, statepoint dan seluruh seed memakai audit E.
    _,_=e.collect(root,plan,pilot)
    audit=Path(args.convergence);a=json.loads((audit/'manifest.json').read_text())
    if a['failed'] or a['readable']!=plan['jobs'] or {x['sha256'] for x in a['inputs']}!={f.digest(pilot/'pilot.json')}:
        raise ValueError('Audit konvergensi tidak cocok/lengkap')
    meta=json.loads((root/'metadata.json').read_text());names=meta['parameters']
    old=pd.read_csv(root/'training_snapshot.csv').set_index('iteration')
    train=pd.read_csv(args.training_csv).set_index('iteration')
    if train.index.duplicated().any() or set(train.index)!=set(old.index):raise ValueError('Training CSV berbeda iteration')
    train=train.loc[old.index]
    if not np.allclose(train[names],old[names],rtol=1e-8,atol=1e-8) or not np.allclose(train.max_ppf,old.y_true,atol=1e-7,rtol=1e-7):
        raise ValueError('Training CSV bukan baseline E')
    design=pd.read_csv(root/'design_predictions.csv').set_index('iteration')
    predictions={};provenance={};models=Path(args.models_dir)
    predictions['max_ppf']=(design.prediction.to_numpy(),design.std_latent.to_numpy())
    provenance['max_ppf']={'timing':'frozen_before_OpenMC','plan_sha256':f.digest(root/'plan.json')}
    for q in ['pin_ppf','axial_ppf']:
        path=models/f'gp_{q}.joblib'
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always');model=joblib.load(path)
        messages=[str(w.message) for w in caught]
        verify_training(model,train,names,q)
        pred,_,latent,_=e.variance_parts(model,design[names].to_numpy())
        predictions[q]=(pred,latent)
        provenance[q]=dict(path=str(path),sha256=f.digest(path),warnings=messages,
            timing='historical_model_training_verified_predictions_computed_after_E',
            kernel=str(model.model.kernel_))
    out=f.new_output(args.output)
    # Bekukan prediksi sebelum ekstraksi label baru; waktu retrospektif dicatat jujur.
    for q,(pred,latent) in predictions.items():
        pd.DataFrame(dict(iteration=design.index,prediction=pred,std_latent=latent)).to_csv(out/f'{q}_predictions.csv',index=False)
    f.save(out/'model_provenance.json',provenance)
    m=json.loads((pilot/'pilot.json').read_text());rows=[];maphash={}
    for n,j in enumerate(m['jobs']):
        path=pilot/f'input_{j["iteration"]:04d}'/'pin_geometry_map.csv'
        pinmap=pd.read_csv(path);maphash[str(path.relative_to(pilot))]=f.digest(path)
        with openmc.StatePoint(pilot/j['directory']/j['statepoint'],autolink=False) as sp:
            values=extract(sp,pinmap)
        completed=json.loads((pilot/j['directory']/'completed.json').read_text())
        if not np.isclose(values['max_ppf'],completed['max_ppf'],rtol=0,atol=1e-10):raise ValueError('Ekstraksi max_ppf tidak cocok')
        rows.append(dict(iteration=j['iteration'],seed=j['seed'],**values))
        if (n+1)%24==0:print(f'Extracted {n+1}/{len(m["jobs"])}',flush=True)
    rep=pd.DataFrame(rows);rep.to_csv(out/'replicates.csv',index=False)
    summaries=[];evals={}
    for q in QOIS:
        g=rep.groupby('iteration')[q].agg(['mean','std','count']).loc[design.index]
        g['se']=g['std']/np.sqrt(g['count']);pred,latent=predictions[q]
        stats,z=summarize(g['mean'].to_numpy(),pred,latent,g.se.to_numpy())
        summaries.append(dict(qoi=q,**stats));g['prediction']=pred;g['std_latent']=latent;g['z']=z
        g.to_csv(out/f'{q}_evaluation.csv');evals[q]=g
    pd.DataFrame(summaries).to_csv(out/'summary.csv',index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from scipy.stats import norm,t
    fig,axes=plt.subplots(3,2,figsize=(11,12))
    for ax,q in zip(axes,QOIS):
        g=evals[q];lo=min(g['mean'].min(),g.prediction.min());hi=max(g['mean'].max(),g.prediction.max())
        ax[0].errorbar(g['mean'],g.prediction,xerr=t.ppf(.975,plan['repeats']-1)*g.se,fmt='o',alpha=.65)
        ax[0].plot([lo,hi],[lo,hi],'k--');ax[0].set(title=q,xlabel='Repeated-seed mean',ylabel='GP prediction')
        z=np.sort(g.z);normal=norm.ppf((np.arange(len(z))+.5)/len(z))
        ax[1].plot(normal,z,'o');ax[1].plot(normal,normal,'k--');ax[1].set(xlabel='Normal quantile',ylabel='Standardized residual')
    fig.tight_layout();fig.savefig(out/'joint_validation.png',dpi=180);plt.close(fig)
    result=dict(status='complete_retrospective_joint_evaluation',created_at=f.stamp(),
        plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(pilot/'pilot.json'),
        training_csv_sha256=f.digest(Path(args.training_csv)),map_hashes=maphash,
        source_sha256={n:f.digest(f.PROJECT/n) for n in ['reactor/power_distribution.py']},
        script_sha256=f.digest(Path(__file__)),versions={n:importlib.metadata.version(n) for n in ['openmc','numpy','scikit-learn']},
        jobs=len(rep),designs=len(design),production_gate_changed=False)
    f.save(out/'manifest.json',result)
    text=['# Evaluasi bersama PPF — reuse tahap E','',f'Dibuat: {f.stamp()}','',
        '192 statepoint dipakai ulang; tanpa OpenMC baru atau retraining.','',
        '| QoI | R² | CI95% R² | RMSE | Coverage95 |','|---|---:|---|---:|---:|']
    for s in summaries:text.append(f"| {s['qoi']} | {s['r2']:.5f} | {s['r2_ci_low']:.5f}–{s['r2_ci_high']:.5f} | {s['rmse']:.6f} | {s['coverage95']:.3f} |")
    text.extend(['','Screen akurasi 0,90 bukan promosi gate. Kalibrasi raw memakai variance latent + SE label².',
        'Tiga seed memberi estimasi SE tidak presisi; KS nominal tidak cukup untuk membuktikan kalibrasi.',
        'Max_ppf memakai prediksi frozen sebelum E. Pin/axial memakai model historis dengan training diverifikasi;',
        'prediksi dihitung sesudah E: analisis retrospektif, bukan klaim preregistrasi kedua QoI tersebut.',
        'Periksa model_provenance.json untuk warning versi sklearn; hasil lintas versi perlu direproduksi di environment training.',
        'Jika akurasi memadai, hentikan tuning. Kalibrasi belum memadai membatasi reliability, bukan membatalkan akurasi rerata.',
        'Untuk QoI dengan akurasi rendah, pilih paling banyak satu intervensi berdasarkan noise/tally; jangan ulang A–E otomatis.',
        'Tidak mengganti definisi max, axial atau pin PPF; average maxima antar-seed bukan maximum pooled tally.',
        'Bootstrap desain tidak mencakup seluruh ketidakpastian training/label. Audit readable bukan bukti konvergensi semua tally.'])
    (out/'REPORT_ID.md').write_text('\n'.join(text)+'\n')
    print(pd.DataFrame(summaries).to_string(index=False),flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['frozen','pilot','convergence','models-dir','training-csv','output']:p.add_argument('--'+k,required=True)
    p.add_argument('--trust-models',action='store_true',help='Joblib hanya dari model milik sendiri/tepercaya')
    args=p.parse_args()
    if not args.trust_models:p.error('Gunakan --trust-models untuk model historis milik sendiri')
    run(args)


if __name__=='__main__':main()
