# Last updated: 2026-10-22 05:15:00 WIB
"""Freeze/prepare validasi dua QoI lintas poison, tanpa fitting/transport."""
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
import stage_e as e
import paired_publication as p
from joint_evaluation import verify_training

CASES = ('none', 'gadolinia', 'erbia')
MAPPING = dict(radius='fuel_rad', pitch='pin_pitch', enrichment_a='enr_a',
               enrichment_b='enr_b', enrichment_c='enr_c', fuel_density='fuel_dens',
               clad_density='clad_dens', clad_thickness='clad_thickness', gap_thickness='gap_thickness')
SETTINGS = dict(particles=60000, batches=160, inactive=40, generations_per_batch=5)
SEEDS = {'none':(2026102200,202610220000), 'gadolinia':(2026102201,202610221000),
         'erbia':(2026102202,202610222000)}


def validate_campaign(case, meta, train):
    """Tolak campuran campaign dan parameter yang belum dipetakan ke geometri."""
    from sampling.design import normalize_config
    names = meta['parameters']
    expected = set(MAPPING) | ({'poison_concentration'} if case != 'none' else set())
    if names != meta['sampling_config']['parameter_names'] or set(names) != expected:
        raise ValueError('Parameter belum didukung atau urutan metadata berbeda')
    cfg = normalize_config(meta['sampling_config'])
    if meta['poison_type'] != case or cfg['poison_type'] != case or set(train.poison_type) != {case}:
        raise ValueError('Identitas poison pada manifest/config/CSV tidak cocok')
    p.check_finite(train[names+list(p.QOIS)+['k_eff_std']], 'training')
    if not (train.status == 'success').all() or not (train.k_eff_std > 0).all():
        raise ValueError('Training tidak lengkap/sukses atau k_eff_std invalid')
    for q in p.QOIS:
        if meta['sample_count_by_output'][q] != len(train):
            raise ValueError('Jumlah training berbeda antar-QoI; jangan drop baris diam-diam')
    fixed = cfg['fixed_operating_conditions']
    if set(fixed) != {'fuel_temp','mod_temp','water_pressure'}:
        raise ValueError('Kondisi operasi belum didukung')
    for key, value in fixed.items():
        if not np.isfinite(value) or not np.allclose(train[key],value,rtol=0,atol=1e-8):
            raise ValueError('Kondisi operasi CSV/config berbeda: '+key)
    for key in names:
        lo, hi = cfg['limits'][key]
        if not train[key].between(lo-1e-7,hi+1e-7).all():
            raise ValueError('Data training di luar batas sampling: '+key)
    if case == 'none':
        if not (train.poison_concentration == 0).all():raise ValueError('None harus tanpa poison')
    elif not 0 < cfg['limits']['poison_concentration'][0] < cfg['limits']['poison_concentration'][1] < 100:
        raise ValueError('Rentang konsentrasi poison invalid')
    return cfg


def freeze(args):
    import joblib
    case = args.case
    if args.samples not in (8,64):raise ValueError('Gunakan 64 desain publikasi atau 8 desain smoke test')
    campaign = Path(args.campaign_root).resolve(strict=True)
    metadata_path = campaign/'03_surrogate/models/training_manifest.json'
    meta = json.loads(metadata_path.read_text())
    train_path = campaign/'01_openmc/results/lhs_sensitivity_results_postprocessed.csv'
    train = p.indexed_csv(train_path)
    cfg = validate_campaign(case,meta,train)
    # Snapshot OOF mempertahankan identitas fold, slice dan urutan training.
    cv = campaign/'03_surrogate/cv'
    snap = p.indexed_csv(cv/'cv_predictions_max_ppf.csv')
    if set(snap.index) != set(train.index):raise ValueError('Cakupan OOF tidak sama dengan training')
    snap = snap.loc[train.index].copy()
    for name in meta['parameters']+['max_ppf']:
        snap[name] = train[name]
    p.historical_evaluation(cv,train,snap)
    design_seed, seed_base = SEEDS[case]
    design = e.novel_design(train.reset_index(),meta,args.samples,design_seed).set_index('iteration')
    models, info = {}, {}
    for q in p.QOIS:
        path = campaign/f'03_surrogate/models/gp_{q}.joblib'
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always'); model = joblib.load(path)
        if any(w.category.__name__ == 'InconsistentVersionWarning' for w in caught):
            raise ValueError('Versi sklearn berbeda; gunakan environment training')
        verify_training(model,train,meta['parameters'],q)
        pred, std, latent, noise = p.latent_prediction(model,design[meta['parameters']].to_numpy(),q,train)
        p.check_finite([pred,std,latent],q+' prediction')
        prefix = '' if q == 'max_ppf' else 'k_eff_'
        for suffix, value in [('prediction',pred),('std_observation',std),('std_latent',latent)]:
            design[prefix+suffix] = value
        models[q] = path
        info[q] = dict(original_path=str(path),sha256=f.digest(path),kernel=str(model.model.kernel_),
                       noise_variance_removed=noise,warnings=[str(w.message) for w in caught],
                       timing='both_models_and_predictions_frozen_before_transport',refitted=False)
    out = f.new_output(args.output)
    f.save(out/'status.json',dict(status='freezing',created_at=f.stamp()))
    design.to_csv(out/'design_predictions.csv')
    snap.to_csv(out/'training_snapshot.csv')
    f.save(out/'metadata.json',meta)
    f.save(out/'model_provenance.json',info)
    campaign_hashes = {}
    sources = [train_path,metadata_path,cv/'cv_report.json',*[cv/f'cv_predictions_{q}.csv' for q in p.QOIS],*models.values()]
    for path in sources:
        relative = path.relative_to(campaign)
        target = out/'campaign_snapshot'/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(path,target)
        campaign_hashes[str(relative)] = f.digest(target)
    # Model disalin byte-identik, tidak di-load/dump ulang atau di-fit.
    shutil.copy2(models['max_ppf'],out/'baseline.joblib')
    shutil.copy2(models['k_eff'],out/'gp_k_eff.joblib')
    tracked = [path for path in out.rglob('*') if path.is_file() and path.name!='status.json']
    source_names = e.SOURCES+[
        str(Path(__file__).relative_to(f.PROJECT)),
        str(Path(p.__file__).relative_to(f.PROJECT)),
        str(Path(f.__file__).relative_to(f.PROJECT)),
        'sampling/design.py', 'experiments/surrogate_diagnostics/max_ppf/scripts/stage_e.py',
        'experiments/surrogate_diagnostics/max_ppf/scripts/joint_evaluation.py']
    plan = dict(schema_version=2,kind='paired_historical_models',case=case,created_at=f.stamp(),
        samples=args.samples,repeats=3,jobs=args.samples*3,seed=design_seed,openmc_seed_base=seed_base,
        sampling='IID independent truncated-normal marginals',settings=SETTINGS,
        campaign_root_at_freeze=str(campaign),campaign_hashes=campaign_hashes,
        bootstrap_seed=20261019,bootstrap_repeats=5000,
        hashes={str(path.relative_to(out)):f.digest(path) for path in tracked},
        source_hashes={name:f.digest(f.PROJECT/name) for name in source_names},
        versions={name:importlib.metadata.version(name) for name in ['numpy','pandas','scikit-learn','scipy']},
        production_gate_changed=False,refitted=False,
        protocol='fixed_budget_64x3' if args.samples==64 else 'smoke_only_not_publication')
    f.save(out/'plan.json',plan)
    (out/'plan.sha256').write_text(f.digest(out/'plan.json')+'\n')
    f.save(out/'status.json',dict(status='frozen',created_at=f.stamp()))
    print(f'FROZEN {case}: {len(train)} training, {args.samples} desain baru, {plan["jobs"]} job; tanpa fitting/transport.',flush=True)
    if case != 'none':
        print('Poison wt% nominal/range:',cfg['nominal']['poison_concentration'],cfg['limits']['poison_concentration'])
    print('Output:',out)


def geometry_kwargs(case, row, meta):
    values = {arg:float(row[key]) for key,arg in MAPPING.items()}
    values.update(meta['sampling_config']['fixed_operating_conditions'])
    values.update(reactor_type=case,poison_concentration=0. if case=='none' else float(row.poison_concentration),
                  axial_mesh_bins=41,hot_channel_axial_bins=11)
    return values


def verify_material_poison(directory, case):
    nuclides = {node.get('name') for node in ET.parse(directory/'materials.xml').getroot().iter('nuclide')}
    found = {symbol:any(n.startswith(symbol) for n in nuclides) for symbol in ('Gd','Er')}
    expected = {'Gd':case=='gadolinia','Er':case=='erbia'}
    if found != expected:raise ValueError(f'Isotop poison XML tidak sesuai {case}: {found}')
    return found


def prepare(args):
    import openmc
    from reactor.base_model import generate_core_xmls
    root, plan = e.read_frozen(args.frozen)
    if plan.get('kind') != 'paired_historical_models':raise ValueError('Gunakan freeze independen v2 untuk prepare ini')
    for name, expected in plan['source_hashes'].items():
        if f.digest(f.PROJECT/name)!=expected:raise ValueError('Source berubah sejak freeze: '+name)
    xs = Path(args.cross_sections).expanduser().resolve(strict=True)
    # XML kosong hanya boleh pada unit test; CLI memerlukan registry library nyata.
    libraries = ET.parse(xs).getroot().findall('library')
    if not libraries and not getattr(args,'_test_empty_library',False):
        raise ValueError('cross_sections.xml tidak berisi library')
    meta = json.loads((root/'metadata.json').read_text())
    design = p.indexed_csv(root/'design_predictions.csv')
    out = f.new_output(args.output)
    f.save(out/'status.json',dict(status='preparing',created_at=f.stamp()))
    jobs, summaries = [], []
    for position,(iteration,row) in enumerate(design.iterrows()):
        source = out/f'input_{int(iteration):04d}';source.mkdir()
        kwargs = geometry_kwargs(plan['case'],row,meta)
        cwd = Path.cwd()
        try:
            os.chdir(source);openmc.reset_auto_ids()
            generate_core_xmls(**kwargs,cross_sections=str(xs))
        finally:os.chdir(cwd)
        found = verify_material_poison(source,plan['case'])
        summaries.append(dict(iteration=int(iteration),poison_type=plan['case'],
                              poison_concentration=kwargs['poison_concentration'],**found))
        for replicate in range(plan['repeats']):
            seed = plan['openmc_seed_base']+position*plan['repeats']+replicate
            target = out/f'sample_{int(iteration):04d}'/f'seed_{seed}'
            target.mkdir(parents=True)
            for name in e.XMLS:shutil.copy2(source/name,target/name)
            tree=ET.parse(target/'settings.xml');settings=tree.getroot()
            for key,value in dict(plan['settings'],seed=seed).items():
                node=settings.find(key)
                if node is None:node=ET.SubElement(settings,key)
                node.text=str(value)
            node=settings.find('output/path')
            if node is not None:node.text='.'
            tree.write(target/'settings.xml',encoding='utf-8',xml_declaration=True)
            jobs.append(dict(iteration=int(iteration),seed=int(seed),directory=str(target.relative_to(out)),
                statepoint='statepoint.160.h5',input_hashes={name:f.digest(target/name) for name in e.XMLS},
                reason='independent_paired_evaluation',prediction=float(row.prediction)))
        if (position+1)%8==0:print(f'Prepared {position+1}/{len(design)} designs',flush=True)
    pd.DataFrame(summaries).to_csv(out/'input_summary.csv',index=False)
    f.save(out/'pilot.json',dict(case=plan['case'],created_at=f.stamp(),jobs=jobs,repeats=plan['repeats'],
        frozen_plan_sha256=f.digest(root/'plan.json'),cross_sections=str(xs),cross_sections_xml_sha256=f.digest(xs),
        input_summary_sha256=f.digest(out/'input_summary.csv'),
        versions={name:importlib.metadata.version(name) for name in ['openmc','iapws','numpy']},
        warning='Hash registry XML bukan seluruh HDF5 library; user wajib memastikan konsistensi library historis.'))
    f.save(out/'stage_e.json',dict(plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(out/'pilot.json')))
    f.save(out/'status.json',dict(status='prepared_no_transport',created_at=f.stamp()))
    print(f'PREPARED {plan["case"]}: {len(jobs)} jobs, tanpa OpenMC transport. Review input_summary.csv dan XML sebelum run.')


def execute(args):
    root,plan=e.read_frozen(args.frozen)
    pilot=Path(args.pilot).resolve()
    link=json.loads((pilot/'stage_e.json').read_text())
    if link!=dict(plan_sha256=f.digest(root/'plan.json'),pilot_sha256=f.digest(pilot/'pilot.json')):
        raise ValueError('Pilot berubah/bukan bundle frozen ini')
    manifest=json.loads((pilot/'pilot.json').read_text())
    if manifest['case']!=plan['case'] or len(manifest['jobs'])!=plan['jobs']:
        raise ValueError('Case/jumlah job tidak cocok')
    xs=Path(manifest['cross_sections'])
    if f.digest(xs)!=manifest['cross_sections_xml_sha256']:raise ValueError('Registry cross sections berubah/hilang')
    if args.threads<1:raise ValueError('threads harus positif')
    for job in manifest['jobs']:
        folder=(pilot/job['directory']).resolve()
        if pilot not in folder.parents:raise ValueError('Path job keluar pilot')
        for name,h in job['input_hashes'].items():
            if f.digest(folder/name)!=h:raise ValueError('Input job berubah: '+str(folder/name))
    print(f'Preflight {plan["case"]}: {plan["jobs"]} jobs; threads per job={args.threads}',flush=True)
    if args.dry_run:
        print('DRY RUN: tidak menjalankan transport; pemeriksaan completed marker/resume tetap dilakukan runner saat run nyata.')
        return
    f.execute(args)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    q=sub.add_parser('freeze')
    q.add_argument('--case',choices=CASES,required=True)
    q.add_argument('--campaign-root',required=True)
    q.add_argument('--samples',type=int,choices=(8,64),default=64)
    q.add_argument('--output',required=True)
    q.add_argument('--trust-models',action='store_true')
    q.set_defaults(func=freeze)
    q=sub.add_parser('prepare')
    for key in ('frozen','cross-sections','output'):q.add_argument('--'+key,required=True)
    q.set_defaults(func=prepare)
    q=sub.add_parser('run')
    for key in ('frozen','pilot'):q.add_argument('--'+key,required=True)
    q.add_argument('--threads',type=int,default=8)
    q.add_argument('--executable',default='openmc')
    q.add_argument('--resume',action='store_true')
    q.add_argument('--dry-run',action='store_true')
    q.set_defaults(func=execute)
    args=parser.parse_args()
    if args.command=='freeze' and not args.trust_models:parser.error('Gunakan --trust-models hanya untuk model milik sendiri')
    args.func(args)


if __name__=='__main__':main()
