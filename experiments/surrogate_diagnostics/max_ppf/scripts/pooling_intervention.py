# Last updated: 2026-10-21 11:22:04 WIB
"""Satu intervensi estimator: pool tally mentah sebelum menghitung maksimum."""
from __future__ import annotations
import argparse
import itertools
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import numpy as np
import pandas as pd
import followup as f
import stage_e as e
import joint_evaluation as joint


def ratio(values):
    values=np.asarray(values,float)
    if not np.isfinite(values).all() or (values<0).any() or not (values>0).any():
        raise ValueError('Tally tidak valid')
    return float(values.max()/values[values>0].mean())


def combinations(raw, seeds):
    """Bobot sama hanya untuk run dengan histories sama; tidak normalisasi per seed."""
    raw=np.asarray(raw,float)
    if raw.ndim!=2 or len(seeds)!=3 or raw.shape[0]!=3 or len(set(seeds))!=3:
        raise ValueError('Intervensi terbatas tepat tiga seed unik')
    support=raw>0
    if not np.all(support==support[0]):raise ValueError('Support tally berbeda antar-seed')
    singles=np.array([ratio(x) for x in raw]);rows=[]
    for k in [1,2,3]:
        for ids in itertools.combinations(range(3),k):
            pooled=raw[list(ids)].mean(axis=0)
            rows.append(dict(k=k,seeds=';'.join(str(seeds[i]) for i in ids),
                pooled_ppf=ratio(pooled),mean_seed_ppf=float(singles[list(ids)].mean()),
                hotspot_index=int(pooled.argmax())))
    return rows


def raw_vectors(sp,pinmap):
    # Memakai validator ekstraksi produksi sebelum membentuk vektor mentah.
    reference=joint.extract(sp,pinmap)
    g=sp.get_tally(name='fission_in_fuel_cells').get_reshaped_data(value='mean',expand_dims=True)[...,0,0]
    pin=np.concatenate([sp.get_tally(name='fission_pin_'+k).mean.ravel() for k in ['A','B','C']])
    vectors=dict(max_ppf=g.sum(axis=2).ravel(),pin_ppf=pin,axial_ppf=g.sum(axis=(0,1)))
    if any(not np.isclose(ratio(v),reference[q],rtol=0,atol=1e-12) for q,v in vectors.items()):
        raise ValueError('Definisi PPF tidak cocok ekstraksi produksi')
    return vectors


def run(args):
    import openmc
    root,p=e.read_frozen(args.frozen);pilot=Path(args.pilot).resolve();previous=Path(args.joint_report).resolve()
    if p['repeats']!=3:raise ValueError('Rencana ini khusus tiga replikasi')
    e.collect(root,p,pilot)
    prior=json.loads((previous/'manifest.json').read_text())
    if prior['plan_sha256']!=f.digest(root/'plan.json') or prior['pilot_sha256']!=f.digest(pilot/'pilot.json'):
        raise ValueError('Laporan bersama bukan eksperimen E yang sama')
    prediction={};old_labels={};input_hashes={}
    for q in joint.QOIS:
        path=previous/f'{q}_predictions.csv';t=pd.read_csv(path).set_index('iteration')
        if t.index.duplicated().any() or set(t.index)!=set(range(1,p['samples']+1)):raise ValueError('ID prediksi tidak cocok')
        prediction[q]=t.prediction
        path2=previous/f'{q}_evaluation.csv';old_labels[q]=pd.read_csv(path2).set_index('iteration')['mean']
        input_hashes[path.name]=f.digest(path);input_hashes[path2.name]=f.digest(path2)
    frozen=pd.read_csv(root/'design_predictions.csv').set_index('iteration')
    if not np.allclose(prediction['max_ppf'].loc[frozen.index],frozen.prediction,rtol=0,atol=1e-12):raise ValueError('Prediksi frozen berbeda')
    out=f.new_output(args.output)
    f.save(out/'status.json',dict(status='extracting',created_at=f.stamp()))
    jobs=json.loads((pilot/'pilot.json').read_text())['jobs'];groups={}
    for j in jobs:groups.setdefault(j['iteration'],[]).append(j)
    rows=[];hotspots=[]
    for iteration,group in sorted(groups.items()):
        vectors={q:[] for q in joint.QOIS};seeds=[];physical=set()
        map_path=pilot/f'input_{iteration:04d}'/'pin_geometry_map.csv'
        if f.digest(map_path)!=prior['map_hashes'][str(map_path.relative_to(pilot))]:raise ValueError('Pin map berubah')
        pinmap=pd.read_csv(map_path)
        for j in sorted(group,key=lambda j:j['seed']):
            folder=pilot/j['directory'];settings=ET.parse(folder/'settings.xml').getroot()
            if any(int(settings.findtext(k))!=v for k,v in p['settings'].items()):raise ValueError('Histories/settings tidak seragam')
            physical.add(tuple(j['input_hashes'][n] for n in ['materials.xml','geometry.xml','tallies.xml']))
            with openmc.StatePoint(folder/j['statepoint'],autolink=False) as sp:
                v=raw_vectors(sp,pinmap)
            for q in joint.QOIS:vectors[q].append(v[q])
            seeds.append(j['seed'])
        if len(physical)!=1:raise ValueError('Input fisik/tally berbeda antar-seed')
        for q,raw in vectors.items():
            combos=combinations(raw,seeds)
            mean_max=np.mean([r['pooled_ppf'] for r in combos if r['k']==1])
            if not np.isclose(mean_max,old_labels[q].loc[iteration],rtol=0,atol=1e-10):raise ValueError('Label lama tidak tereproduksi')
            rows.extend(dict(iteration=iteration,qoi=q,**r) for r in combos)
            singles=[r['hotspot_index'] for r in combos if r['k']==1]
            hotspots.append(dict(iteration=iteration,qoi=q,unique_single_seed_hotspots=len(set(singles)),
                pooled_hotspot=combos[-1]['hotspot_index'],mean_max=mean_max,
                full_pool_ppf=combos[-1]['pooled_ppf'],mean_max_minus_full_pool=mean_max-combos[-1]['pooled_ppf']))
        if iteration%8==0:print(f'Processed {iteration}/{p["samples"]} designs',flush=True)
    c=pd.DataFrame(rows);h=pd.DataFrame(hotspots)
    c.to_csv(out/'all_combinations.csv',index=False);h.to_csv(out/'hotspot_and_shift.csv',index=False)
    summaries=[];comparison=[];labels=[]
    for (q,k),t in c.groupby(['qoi','k']):
        g=t.groupby('iteration').pooled_ppf.agg(['mean','min','max'])
        pred=prediction[q].loc[g.index].to_numpy();y=g['mean'].to_numpy()
        for i,r in g.iterrows():labels.append(dict(qoi=q,k=int(k),iteration=int(i),label=r['mean'],
            combination_min=r['min'],combination_max=r['max'],prediction=float(prediction[q].loc[i])))
        comparison.append(dict(qoi=q,k=int(k),label_method='mean_of_all_k_seed_pooled_estimators',
            **f.metrics(y,pred),bias_y_minus_prediction=float(np.mean(y-pred))))
        base=old_labels[q].loc[g.index]
        summaries.append(dict(qoi=q,k=int(k),designs=len(g),combinations_per_design=len(t)//len(g),
            label_mean=float(y.mean()),label_sd=float(y.std(ddof=1)),
            mean_change_vs_old=float(np.mean(y-base)),
            median_combination_range=float((g['max']-g['min']).median()),
            smaller_than_old_count=int(np.sum(y<base.to_numpy()-1e-12))))
    summary=pd.DataFrame(summaries);compare=pd.DataFrame(comparison);lab=pd.DataFrame(labels)
    summary.to_csv(out/'estimator_summary.csv',index=False);compare.to_csv(out/'gp_comparison_diagnostic.csv',index=False)
    lab.to_csv(out/'labels_by_design.csv',index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(3,2,figsize=(11,12))
    for ax,q in zip(axes,joint.QOIS):
        for _,t in lab[lab.qoi==q].groupby('iteration'):ax[0].plot(t.k,t.label,color='steelblue',alpha=.2)
        t=summary[summary.qoi==q];ax[0].plot(t.k,t.label_mean,'ko-',label='Mean across designs')
        ax[0].set(title=q,xlabel='Seeds pooled before maximum',ylabel='PPF',xticks=[1,2,3]);ax[0].legend()
        t=h[h.qoi==q];ax[1].scatter(t.mean_max,t.full_pool_ppf)
        lo=min(t.mean_max.min(),t.full_pool_ppf.min());hi=max(t.mean_max.max(),t.full_pool_ppf.max())
        ax[1].plot([lo,hi],[lo,hi],'k--');ax[1].set(xlabel='Mean of three seed PPF values',ylabel='PPF from three pooled raw tallies')
    fig.tight_layout();fig.savefig(out/'pooling_intervention.png',dpi=180);plt.close(fig)
    result=dict(status='complete_estimator_diagnostic',created_at=f.stamp(),designs=len(groups),
        jobs=len(jobs),combinations=len(c),plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(pilot/'pilot.json'),
        input_report_hashes=input_hashes,joint_manifest_sha256=f.digest(previous/'manifest.json'),
        source_sha256=f.digest(Path(__file__)),production_modified=False,
        weighting='equal raw tally means; equal active histories checked',
        limitation='Combinations overlap; no independent CI, convergence or unbiasedness claim.')
    f.save(out/'manifest.json',result);f.save(out/'status.json',{'status':'complete_estimator_diagnostic'})
    text=['# Intervensi terbatas: penggabungan tally sebelum maksimum','',f'Dibuat: {f.stamp()}','',
        'Tidak ada OpenMC baru, fitting atau perubahan label produksi. Semua kombinasi 1/2/3 seed dipakai.',
        'Tally mentah per source neutron digabung dengan bobot sama karena histories sama; bukan rerata distribusi yang sudah dinormalisasi.',
        '', '| QoI | Rerata label lama | Rerata pooled 3 seed | Selisih pooled−lama |', '|---|---:|---:|---:|']
    for q in joint.QOIS:
        t=h[h.qoi==q];text.append(f"| {q} | {t.mean_max.mean():.6f} | {t.full_pool_ppf.mean():.6f} | {(t.full_pool_ppf-t.mean_max).mean():+.6f} |")
    text.extend(['','## Cara membaca',
        '- estimator_summary.csv: perubahan label dan rentang kombinasi. K=1 adalah rerata tiga PPF asli; K=2 rerata tiga estimator pasangan; K=3 satu estimator pooled.',
        '- all_combinations.csv dan labels_by_design.csv mempertahankan seluruh kombinasi, tanpa pemilihan seed terbaik.',
        '- Rentang K=3 nol karena hanya satu kombinasi; BUKAN ketidakpastian nol. Kombinasi saling bergantung; tidak diberi CI atau uji signifikansi seolah-olah independen.',
        '- hotspot_and_shift.csv: hotspot pin berupa indeks concatenation A/B/C, axial indeks bin, assembly indeks flatten mesh; tidak mengklaim lokasi baru tanpa pemetaan.',
        '- gp_comparison_diagnostic.csv hanya membandingkan GP lama dengan estimator berbeda. R² turun tidak otomatis berarti estimator lebih buruk; label acuan telah berubah.',
        '- Tidak menghitung coverage lama terhadap label pooled: covariance tally dan variance estimator pooled belum diestimasi.',
        '- Maksimum masih dapat bias setelah tiga seed. Perubahan 1→2→3 adalah diagnostik awal, bukan bukti konvergensi.',
        '', '## Titik berhenti',
        'Satu intervensi selesai. Jangan memilih estimator berdasarkan R² GP tertinggi. Jika perubahan pin berarti, dokumentasikan ketergantungan label lama pada statistik MC;',
        'refit dengan label pooled memerlukan kumpulan training sesuai dan keputusan terpisah. Hasil asli E tetap utuh.'])
    (out/'REPORT_ID.md').write_text('\n'.join(text)+'\n')
    print(summary.to_string(index=False));print(compare.to_string(index=False))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['frozen','pilot','joint-report','output']:p.add_argument('--'+n,required=True)
    args=p.parse_args();run(args)


if __name__=='__main__':main()
