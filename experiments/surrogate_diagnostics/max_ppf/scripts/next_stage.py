# Last updated: 2026-10-18 08:27:43 WIB
"""Audit konvergensi pilot dan benchmark B; hasil eksploratif, bukan gate produksi."""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from followup import PROJECT, digest, load, metrics, new_output, save, stamp


def plotting():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    return plt


def active_summary(values):
    """Selisih paruh active dan korelasi lag-1 bersifat deskriptif, bukan uji IID."""
    values = np.asarray(values, dtype=float)
    if len(values) < 4 or not np.isfinite(values).all():
        raise ValueError('Active batches tidak cukup/nonfinite')
    half = len(values)//2
    lag = float(np.corrcoef(values[:-1], values[1:])[0, 1]) if np.std(values)>0 else None
    return dict(active_first_mean=float(values[:half].mean()),
                active_last_mean=float(values[half:].mean()),
                active_last_minus_first=float(values[half:].mean()-values[:half].mean()),
                active_batch_sd=float(values.std(ddof=1)), lag1=lag)


def audit(args):
    from reactor.convergence import read_convergence, json_safe
    plt=plotting(); out=new_output(args.output)
    rows=[]; failed=[]; provenance=[]; groups={}; total=0; seen=set()
    for path in args.pilots:
        root=Path(path).resolve()
        if root in seen: raise ValueError('Pilot duplikat')
        seen.add(root)
        manifest_path=root/'pilot.json'; m=json.loads(manifest_path.read_text())
        provenance.append(dict(path=str(manifest_path),sha256=digest(manifest_path)))
        for j in m['jobs']:
            total+=1
            identity=dict(case=m['case'],pilot=root.name,iteration=j['iteration'],seed=j['seed'])
            try:
                folder=(root/j['directory']).resolve()
                if root not in folder.parents: raise ValueError('Path keluar pilot')
                sp=folder/j['statepoint']; done=json.loads((folder/'completed.json').read_text())
                if digest(sp)!=done['statepoint_sha256']:raise ValueError('Hash statepoint mismatch')
                if any(digest(folder/n)!=h for n,h in j['input_hashes'].items()):raise ValueError('Hash input mismatch')
                r=read_convergence(sp,m['case'],plateau_batches=args.window)
                frame,batch=r.frame,r.batch_frame
                if len(frame)!=r.summary['n_batches']*r.summary['generations_per_batch']:
                    raise ValueError('Generations tidak lengkap')
                if not np.isfinite(frame[['entropy','k_generation']]).all().all():raise ValueError('Nonfinite')
                if r.summary['plateau_batches_used']<args.window:raise ValueError('Window inactive tidak cukup')
                item={**identity,**r.summary,'review_status':'review_required'}
                for col in ['entropy','k_generation']:
                    stats=active_summary(batch.loc[~batch.is_inactive,col+'_mean'])
                    item.update({col+'_'+k:v for k,v in stats.items()})
                    tail=batch[batch.is_inactive].tail(args.window)
                    item[col+'_inactive_tail_slope']=float(np.polyfit(tail.batch,tail[col+'_mean'],1)[0])
                low=item['entropy_slope_ci_low_per_batch'];high=item['entropy_slope_ci_high_per_batch']
                item['entropy_trend_screen']=bool(low>0 or high<0)
                # Interval slope standar tidak mengoreksi autokorelasi/multiple comparisons.
                rows.append(item)
                prefix=f'{root.name}_{j["iteration"]}_{j["seed"]}'
                frame.to_csv(out/(prefix+'_generations.csv'),index=False)
                batch.to_csv(out/(prefix+'_batches.csv'),index=False)
                groups.setdefault((root.name,j['iteration']),[]).append((j['seed'],r))
            except Exception as exc:
                failed.append({**identity,'error':str(exc)})
    pd.DataFrame(rows).to_csv(out/'convergence_summary.csv',index=False)
    save(out/'failures.json',failed)
    for (pilot,iteration),records in groups.items():
        fig,axes=plt.subplots(2,1,figsize=(11,7),sharex=True)
        for seed,r in records:
            for ax,col in zip(axes,['entropy','k_generation']):
                ax.plot(r.batch_frame.generation_mean,r.batch_frame[col+'_mean'],label=str(seed),lw=.8)
                ax.set_ylabel(col)
        for ax in axes:ax.axvline(records[0][1].summary['inactive_end_generation'],color='black',ls='--')
        axes[0].legend(fontsize=7,ncol=3);axes[0].set_title(f'{pilot}: sample {iteration} (batch averages)')
        axes[1].set_xlabel('Generation');fig.tight_layout();fig.savefig(out/f'{pilot}_{iteration}.png',dpi=180);plt.close(fig)
    save(out/'manifest.json',json_safe(dict(created_at=stamp(),status='complete_requires_review' if not failed else 'incomplete',
        requested=total,readable=len(rows),failed=len(failed),window=args.window,inputs=provenance,
        source_sha256=digest(__file__))))
    (out/'REPORT_ID.md').write_text(f'# Audit konvergensi pilot\n\nTerbaca {len(rows)}/{total}; gagal {len(failed)}.\n\n'
        'Baca convergence_summary.csv dan plot per desain. Garis vertikal memakai batas inactive aktual. '
        'Slope akhir inactive, selisih paruh active, dan lag-1 adalah diagnostik. '
        'entropy_trend_screen memakai CI Theil–Sen standar yang belum mengoreksi autokorelasi '
        'atau multiple comparisons. Bukan kriteria PASS/FAIL. Plateau bukan bukti konvergensi tunggal. '
        'Bandingkan seluruh seed, entropy dan k_generation. Jangan membandingkan k antar-desain berbeda '
        'sebagai bukti bias. Tidak ada perubahan gate atau running OpenMC baru.\n')
    print(f'Audit: {len(rows)}/{total}; lihat {out}')
    if failed: raise SystemExit(2)


VARIANTS = {
    'baseline': ('matern',2.5,100.,None,0),
    'bounds1000': ('matern',2.5,1000.,None,0),
    'matern15': ('matern',1.5,100.,None,0),
    'rbf': ('rbf',None,100.,None,0),
    'restart10': ('matern',2.5,100.,10,0),
    'optimizer_seed1': ('matern',2.5,100.,None,1),
}


def build_gp(name,n_features,baseline_restarts):
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import ConstantKernel,Matern,RBF,WhiteKernel
    kind,nu,upper,restarts,seed=VARIANTS[name]
    spatial=(RBF([1.]*n_features,(.01,upper)) if kind=='rbf' else
             Matern([1.]*n_features,(.01,upper),nu=nu))
    return GaussianProcessRegressor(kernel=ConstantKernel(1.,(.001,1000.))*spatial+
        WhiteKernel(1e-4,(1e-12,1.)),normalize_y=True,random_state=seed,
        n_restarts_optimizer=baseline_restarts if restarts is None else restarts)


def benchmark(args):
    from sklearn.preprocessing import StandardScaler
    from scipy.stats import kstest
    out=new_output(args.output); rows=[]; kernels=[]; pooled=[]; sources=[]
    plt=plotting()
    manifest=dict(created_at=stamp(),status='running',variants=args.variants,
        definitions=VARIANTS,source_sha256=digest(__file__),
        versions={n:importlib.metadata.version(n) for n in ['numpy','pandas','scikit-learn','scipy']})
    save(out/'manifest.json',manifest)
    cases=set()
    try:
        for supplied in args.diagnostic_runs:
            run,cfg,d,meta=load(supplied);case=cfg['case']
            if case in cases:raise ValueError('Case duplikat')
            cases.add(case)
            sources.append(dict(case=case,path=str(run),sha256=digest(run/case/'tables/oof_diagnostics.csv')))
            X=d[meta['parameters']].to_numpy();y=d.y_true.to_numpy()
            for name in args.variants:
                pred=np.full(len(y),np.nan);std=np.full(len(y),np.nan)
                for fold in sorted(d.cv_fold.unique()):
                    mask=d.cv_fold.to_numpy()==fold
                    scaler=StandardScaler().fit(X[~mask])
                    model=build_gp(name,X.shape[1],meta['gp_restarts'])
                    started=time.monotonic()
                    with warnings.catch_warnings(record=True) as ws:
                        warnings.simplefilter('always');model.fit(scaler.transform(X[~mask]),y[~mask])
                    trainpred=model.predict(scaler.transform(X[~mask]))
                    pred[mask],std[mask]=model.predict(scaler.transform(X[mask]),return_std=True)
                    row=dict(case=case,variant=name,fold=int(fold),seconds=time.monotonic()-started,
                        warnings='; '.join(str(w.message) for w in ws))
                    row.update({'train_'+k:v for k,v in metrics(y[~mask],trainpred).items()})
                    row.update({'validation_'+k:v for k,v in metrics(y[mask],pred[mask]).items()})
                    row['baseline_prediction_rmse_difference']=float(np.sqrt(np.mean((pred[mask]-d.gp_pred.to_numpy()[mask])**2)))
                    rows.append(row);pd.DataFrame(rows).to_csv(out/'fold_metrics.csv',index=False)
                    kernels.append(dict(case=case,variant=name,fold=int(fold),kernel=str(model.kernel_),
                        parameters={k:str(v) for k,v in model.kernel_.get_params().items()}))
                    save(out/'kernels.json',kernels)
                    print(f'[COMPLETE] {case} {name} fold={fold}',flush=True)
                z=(y-pred)/std
                if not np.isfinite(z).all() or (std<=0).any():raise ValueError('Predictive std invalid')
                ks=kstest(z,'norm')
                summary=dict(case=case,variant=name,**metrics(y,pred),
                    coverage95=float(np.mean(abs(z)<=1.95996398454)),z_mean=float(z.mean()),z_std=float(z.std(ddof=1)),
                    ks_statistic=float(ks.statistic),ks_p_nominal=float(ks.pvalue),
                    nlpd=float(np.mean(.5*np.log(2*np.pi*std**2)+.5*z**2)))
                for key,selector in [('top_observed',y),('top_predicted',pred)]:
                    take=selector>=np.quantile(selector,.9)
                    summary[key+'_bias']=float((y-pred)[take].mean())
                    summary[key+'_rmse']=float(np.sqrt(np.mean((y-pred)[take]**2)))
                    summary[key+'_coverage95']=float(np.mean(abs(z[take])<=1.95996398454))
                pooled.append(summary);pd.DataFrame(pooled).to_csv(out/'comparison.csv',index=False)
                pd.DataFrame(dict(iteration=d.iteration,fold=d.cv_fold,y_true=y,prediction=pred,std=std,z=z)).to_csv(out/f'{case}_{name}_oof.csv',index=False)
        result=pd.DataFrame(pooled)
        for case,t in result.groupby('case'):
            fig,axes=plt.subplots(1,3,figsize=(14,4))
            for ax,col in zip(axes,['r2','rmse','coverage95']):
                ax.bar(t.variant,t[col]);ax.set_ylabel(col);ax.tick_params(axis='x',rotation=70)
            fig.suptitle(case);fig.tight_layout();fig.savefig(out/f'{case}_comparison.png',dpi=180);plt.close(fig)
        (out/'REPORT_ID.md').write_text('# Benchmark B eksploratif\n\n'+result.to_csv(index=False)+
            '\nFold tetap, scaling training-only; WhiteKernel dipertahankan. '
            'KS p-value nominal pada residual OOF bukan uji IID atau quality gate produksi. '
            'Coverage/NLPD adalah diagnostik raw predictive uncertainty, bukan penerapan calibration gate lengkap. '
            'Top-observed dapat bias seleksi label noisy. Jangan memilih hanya berdasarkan R². '
            'Evaluasi ini dipakai untuk memilih kandidat, bukan validasi independen final; tahap E diperlukan. '
            'PCE baseline tersedia di hasil A0b; tidak dilatih ulang di benchmark GP ini.\n')
        manifest['status']='complete_exploratory'
    except Exception as exc:
        manifest.update(status='failed',error=str(exc));raise
    finally:
        manifest['inputs']=sources;save(out/'manifest.json',manifest)


def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('convergence');a.add_argument('--pilots',nargs='+',required=True)
    a.add_argument('--output',required=True);a.add_argument('--window',type=int,default=10);a.set_defaults(func=audit)
    b=s.add_parser('benchmark');b.add_argument('--diagnostic-runs',nargs='+',required=True)
    b.add_argument('--output',required=True);b.add_argument('--variants',nargs='+',choices=list(VARIANTS),default=list(VARIANTS));b.set_defaults(func=benchmark)
    args=p.parse_args()
    if getattr(args,'window',10)<3:p.error('window minimal 3 batches')
    if hasattr(args,'variants') and len(set(args.variants))!=len(args.variants):p.error('Variant duplikat')
    args.func(args)


if __name__=='__main__':main()
