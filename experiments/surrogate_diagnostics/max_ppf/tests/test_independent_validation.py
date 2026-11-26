# Last updated: 2026-10-22 05:15:00 WIB
"""Uji validasi lintas poison dengan data sintetis; tidak ada transport."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import independent_validation as iv
import paired_publication as p
import compare_independent_validation as compare
from surrogate.fit_gp import fit_gp_surrogate


def synthetic_campaign(root,case):
    # Data fiktif hanya di direktori sementara untuk menguji kontrak I/O.
    names=list(iv.MAPPING)+['poison_concentration']
    nominal=dict(radius=.3101,pitch=1.23225404,enrichment_a=6.8,enrichment_b=6.65,enrichment_c=6.5,
        fuel_density=11.468,clad_density=2.58,clad_thickness=.057,gap_thickness=.009,poison_concentration=10.)
    std={key:value*.001 for key,value in nominal.items()};std['poison_concentration']=.16666666666666666
    fixed=dict(fuel_temp=900.,mod_temp=571.,water_pressure=15.)
    cfg=dict(poison_type=case,parameter_names=names,nominal=nominal,std=std,
        limits={key:[value-3*std[key],value+3*std[key]] for key,value in nominal.items()},fixed_operating_conditions=fixed)
    rng=np.random.default_rng(2)
    train=pd.DataFrame({key:nominal[key]+rng.uniform(-1,1,20)*std[key] for key in names})
    train['iteration']=np.arange(1,21);train['poison_type']=case;train['status']='success'
    for key,value in fixed.items():train[key]=value
    for key,value in iv.SETTINGS.items():train[key]=value
    train['particles']=30000
    train['k_eff']=1.1+train.radius;train['max_ppf']=1.8+train.pitch*.1
    train['k_eff_std']=.0002
    train['sampling_batch']=['slice_1']*10+['slice_2']*10
    root.mkdir();models=root/'03_surrogate/models';models.mkdir(parents=True)
    cv=root/'03_surrogate/cv';cv.mkdir(parents=True)
    results=root/'01_openmc/results';results.mkdir(parents=True)
    train.to_csv(results/'lhs_sensitivity_results_postprocessed.csv',index=False)
    meta=dict(poison_type=case,parameters=names,sampling_config=cfg,sample_count_by_output={q:20 for q in p.QOIS})
    (models/'training_manifest.json').write_text(json.dumps(meta))
    report={}
    for q in p.QOIS:
        model=fit_gp_surrogate(train[names].to_numpy(),train[q].to_numpy(),q,names,
            noise=train.k_eff_std.to_numpy() if q=='k_eff' else None,n_restarts_optimizer=0)
        joblib.dump(model,models/f'gp_{q}.joblib')
        oof=pd.DataFrame(dict(iteration=train.iteration,sampling_batch=train.sampling_batch,
            y_true=train[q],gp_pred=train[q]+.00001,cv_fold=np.tile([1,2],10)))
        oof.to_csv(cv/f'cv_predictions_{q}.csv',index=False)
        folds=pd.DataFrame([p.score(part.y_true,part.gp_pred) for _,part in oof.groupby('cv_fold')])
        report['gp_'+q]=dict(n_splits=2,r2_mean=folds.r2.mean(),r2_std=folds.r2.std(ddof=0),
            rmse_mean=folds.rmse.mean(),predictive_std_definition='synthetic test only')
    (cv/'cv_report.json').write_text(json.dumps(report))
    return train,meta


class IndependentTests(unittest.TestCase):
    def test_geometry_mapping_preserves_sampled_poison(self):
        row=SimpleNamespace(**{key:1. for key in iv.MAPPING},poison_concentration=9.8)
        row=pd.Series(vars(row))
        meta={'sampling_config':{'fixed_operating_conditions':dict(fuel_temp=900,mod_temp=571,water_pressure=15)}}
        for case in ('gadolinia','erbia'):
            kwargs=iv.geometry_kwargs(case,row,meta)
            self.assertEqual(kwargs['reactor_type'],case)
            self.assertEqual(kwargs['poison_concentration'],9.8)
        self.assertEqual(iv.geometry_kwargs('none',row,meta)['poison_concentration'],0.)

    def test_material_poison_guard(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'materials.xml').write_text('<materials><material><nuclide name="Gd155"/></material></materials>')
            self.assertTrue(iv.verify_material_poison(root,'gadolinia')['Gd'])
            with self.assertRaises(ValueError):iv.verify_material_poison(root,'erbia')

    @unittest.skipUnless(importlib.util.find_spec('openmc'),'OpenMC API diperlukan untuk XML smoke')
    def test_freeze_prepare_two_cases_no_fit_no_transport(self):
        for case in ('gadolinia','erbia'):
            with self.subTest(case=case),tempfile.TemporaryDirectory() as temp:
                root=Path(temp);work=root/'work';(work/'runs').mkdir(parents=True)
                campaign=root/'campaign';train,meta=synthetic_campaign(campaign,case)
                frozen=work/'runs/frozen';pilot=work/'runs/pilot'
                args=SimpleNamespace(case=case,campaign_root=campaign,samples=8,output=frozen)
                # Fit sintetis di fixture selesai; alur freeze tidak boleh fit ulang.
                with patch.object(iv.f,'WORK',work),patch('sklearn.gaussian_process.GaussianProcessRegressor.fit',side_effect=AssertionError('No refit')):
                    iv.freeze(args)
                _,plan=iv.e.read_frozen(frozen)
                self.assertFalse(plan['refitted']);self.assertEqual(plan['jobs'],24)
                for q,filename in [('max_ppf','baseline.joblib'),('k_eff','gp_k_eff.joblib')]:
                    self.assertEqual(iv.f.digest(frozen/filename),iv.f.digest(campaign/f'03_surrogate/models/gp_{q}.joblib'))
                d=pd.read_csv(frozen/'design_predictions.csv')
                self.assertIn('k_eff_prediction',d)
                self.assertTrue(d.poison_concentration.between(9.5,10.5).all())
                xs=root/'cross_sections.xml';xs.write_text('<cross_sections/>')
                with patch.object(iv.f,'WORK',work),patch('openmc.run',side_effect=AssertionError('No transport')):
                    iv.prepare(SimpleNamespace(frozen=frozen,cross_sections=xs,output=pilot,_test_empty_library=True))
                m=json.loads((pilot/'pilot.json').read_text());self.assertEqual(m['case'],case)
                self.assertEqual(len(m['jobs']),24)
                summary=pd.read_csv(pilot/'input_summary.csv')
                np.testing.assert_allclose(summary.poison_concentration,d.poison_concentration)
                for job in m['jobs']:
                    directory=pilot/job['directory']
                    self.assertFalse((directory/job['statepoint']).exists())
                    iv.verify_material_poison(directory,case)
                runargs=SimpleNamespace(frozen=frozen,pilot=pilot,threads=2,dry_run=True,resume=True)
                with patch.object(iv.f,'execute',side_effect=AssertionError('No run')):iv.execute(runargs)
                # Hasil sintetis berformat JSON hanya untuk menguji evaluator v2.
                for job in m['jobs']:
                    row=d.set_index('iteration').loc[job['iteration']]
                    delta=(job['seed']%3-1)*.0001
                    value=float(row.prediction+delta)
                    sp=pilot/job['directory']/job['statepoint']
                    sp.write_text(json.dumps(dict(k=float(row.k_eff_prediction+delta),ppf=value,seed=job['seed'])))
                    iv.f.save(sp.parent/'completed.json',dict(input_hashes=job['input_hashes'],
                        statepoint_sha256=iv.f.digest(sp),max_ppf=value,hotspot=[0,0]))
                audit=work/'runs/audit';audit.mkdir()
                iv.f.save(audit/'manifest.json',dict(failed=0,readable=24,inputs=[{'sha256':iv.f.digest(pilot/'pilot.json')}]))
                class FakeStatePoint:
                    def __init__(self,path,**kwargs):
                        self.payload=json.loads(Path(path).read_text())
                        self.n_particles=60000;self.n_batches=160;self.n_inactive=40
                        self.generations_per_batch=5;self.current_batch=160;self.seed=self.payload['seed']
                        self.keff=SimpleNamespace(n=self.payload['k'],s=.0001)
                    def __enter__(self):return self
                    def __exit__(self,*args):pass
                    def get_tally(self,**kwargs):
                        grid=np.array([self.payload['ppf'],2-self.payload['ppf']]).reshape(2,1,1,1,1)
                        return SimpleNamespace(get_reshaped_data=lambda **kwargs:grid)
                with patch.object(iv.f,'WORK',work),patch('openmc.StatePoint',FakeStatePoint),patch.object(p,'make_figures'):
                    p.run(SimpleNamespace(frozen=frozen,pilot=pilot,convergence=audit,campaign_root=None,
                          output=work/'runs/report',bootstrap_seed=7,bootstrap_repeats=100))
                result=json.loads((work/'runs/report/manifest.json').read_text())
                self.assertEqual(result['case'],case);self.assertTrue(result['both_qoi_frozen'])
                self.assertIn(case,(work/'runs/report/REPORT_EN.md').read_text())
                self.assertIn('Both historical models',(work/'runs/report/PUBLICATION_NOTES_EN.md').read_text())
                (pilot/m['jobs'][0]['directory']/'settings.xml').write_text('tampered')
                with self.assertRaises(ValueError):iv.execute(runargs)
                (frozen/'gp_k_eff.joblib').write_bytes(b'tampered')
                with self.assertRaises(ValueError):iv.e.read_frozen(frozen)

    def test_campaign_mismatch_and_unmapped_parameter(self):
        with tempfile.TemporaryDirectory() as temp:
            train,meta=synthetic_campaign(Path(temp)/'campaign','gadolinia')
            with self.assertRaises(ValueError):iv.validate_campaign('erbia',meta,train)
            meta['parameters'].append('unknown')
            with self.assertRaises(ValueError):iv.validate_campaign('gadolinia',meta,train)

    def test_comparison_protocol_mismatch(self):
        protocol={'designs':64,'seeds':[3],'settings':iv.SETTINGS,'reference':'same'}
        reports={case:{'protocol':dict(protocol)} for case in ('none','gadolinia')}
        compare.check_protocols(reports)
        reports['gadolinia']['protocol']['designs']=8
        with self.assertRaises(ValueError):compare.check_protocols(reports)
        with self.assertRaises(ValueError):compare.check_protocols({'none':reports['none']})

    def test_case_seed_ranges_disjoint(self):
        a=set(range(iv.SEEDS['gadolinia'][1],iv.SEEDS['gadolinia'][1]+192))
        b=set(range(iv.SEEDS['erbia'][1],iv.SEEDS['erbia'][1]+192))
        self.assertFalse(a & b)

    def test_comparison_generates_two_and_three_case_packages(self):
        with tempfile.TemporaryDirectory() as temp:
            work=Path(temp);(work/'runs').mkdir()
            paths={}
            for case in compare.ORDER:
                root=work/case;root.mkdir();(root/'tables').mkdir();(root/'data').mkdir()
                historical=[];accuracy=[];calibration=[]
                for q in p.QOIS:
                    y=np.linspace(1.,2.,64);pred=y+.001
                    frame=pd.DataFrame(dict(iteration=range(1,65),reference_mean=y,prediction=pred,
                        reference_se=[.01]*64,std_latent=[.01]*64,n_seeds=[3]*64,reference_t95_halfwidth=[.043]*64)).set_index('iteration')
                    c=p.calibration(frame);s=p.score(y,pred)
                    frame.to_csv(root/f'data/{q}_stage_e.csv')
                    historical.append(dict(qoi=q,r2_fold_mean_reported=.9,r2_oof_pooled=.91))
                    accuracy.append(dict(qoi=q,n_designs=64,n_seeds=3,**s,r2_ci_low=s['r2']-.00001,r2_ci_high=1.))
                    calibration.append(dict(qoi=q,**c))
                for filename,rows in [('historical_cv',historical),('stage_e_accuracy',accuracy),('stage_e_calibration',calibration)]:
                    pd.DataFrame(rows).to_csv(root/f'tables/{filename}.csv',index=False)
                pd.DataFrame([dict(regime='stage_E_verified_XML_and_statepoint',**iv.SETTINGS)]).to_csv(root/'tables/run_settings.csv',index=False)
                iv.f.save(root/'status.json',dict(status='complete'))
                iv.f.save(root/'manifest.json',dict(case=case,status='complete_additional_evidence',counts=dict(evaluation_designs=64),
                    bootstrap_repeats=5000,bootstrap_seed=20261019,models={q:{'timing':'synthetic_fixture'} for q in p.QOIS},
                    artifacts={str(path.relative_to(root)):iv.f.digest(path) for path in root.rglob('*') if path.is_file()}))
                paths[case]=root
            for count in (2,3):
                out=work/f'runs/paper_{count-1}'
                with patch.object(iv.f,'WORK',work):
                    compare.compare(SimpleNamespace(case=[f'{case}={paths[case]}' for case in compare.ORDER[:count]],output=out))
                self.assertTrue((out/'figures/stage_e_parity_by_campaign.pdf').is_file())
                self.assertEqual(len(pd.read_csv(out/'tables/accuracy.csv')),count*2)
            (paths['erbia']/'tables/stage_e_accuracy.csv').write_text('tamper')
            with self.assertRaises(ValueError):compare.load_report('erbia',paths['erbia'])


if __name__=='__main__':unittest.main()
