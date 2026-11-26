# Last updated: 2026-10-19 20:20:18 WIB
"""Tes sintetis tahap E tanpa menjalankan transport OpenMC."""
import sys
import json
import importlib.util
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import stage_e as e


class StageETests(unittest.TestCase):
    def fixture(self):
        d=pd.DataFrame({'iteration':range(30),'x':np.linspace(-2,2,30)})
        d['y_true']=1.8+.02*d.x
        meta={'parameters':['x'],'gp_restarts':0,'sampling_config':{'parameter_names':['x'],
              'nominal':{'x':0.},'std':{'x':1.},'limits':{'x':[-3,3]}}}
        return d,meta

    def test_design(self):
        d,m=self.fixture();a=e.novel_design(d,m,16,1);b=e.novel_design(d,m,16,1)
        pd.testing.assert_frame_equal(a,b)
        self.assertTrue((a.nearest_training_distance>1e-8).all())
        self.assertTrue(a.x.between(-3,3).all())
        self.assertFalse(a.equals(e.novel_design(d,m,16,2)))

    def test_variance_units(self):
        model=SimpleNamespace(model=SimpleNamespace(kernel_=SimpleNamespace(k2=SimpleNamespace(noise_level=.25)),_y_train_std=2.),
            predict=lambda x,return_std:(np.zeros(2),np.sqrt([1.1,1.4])))
        _,_,latent,noise=e.variance_parts(model,np.zeros((2,1)))
        self.assertEqual(noise,1.)
        np.testing.assert_allclose(latent**2,[.1,.4])

    @unittest.skipUnless(importlib.util.find_spec('openmc'), 'Memerlukan environment OpenMC untuk XML smoke test')
    def test_prepare_real_xml_without_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);work=root/'work';(work/'runs').mkdir(parents=True)
            frozen=root/'frozen';frozen.mkdir();(frozen/'plan.json').write_text('{}')
            xs=root/'cross_sections.xml';xs.write_text('<cross_sections/>')
            meta={'sampling_config':{'fixed_operating_conditions':dict(fuel_temp=900.,mod_temp=571.,water_pressure=15.)}}
            e.f.save(frozen/'metadata.json',meta)
            pd.DataFrame([dict(iteration=1,prediction=1.86,pitch=1.23225404,radius=.3101,
                enrichment_a=6.8,enrichment_b=6.65,enrichment_c=6.5,fuel_density=11.468,
                clad_density=2.58,clad_thickness=.057,gap_thickness=.009)]).to_csv(frozen/'design_predictions.csv',index=False)
            p=dict(source_hashes={},repeats=3,openmc_seed_base=1000,
                settings=dict(particles=60000,batches=160,inactive=40,generations_per_batch=5))
            out=work/'runs/pilot'
            with patch.object(e,'read_frozen',return_value=(frozen,p)),patch.object(e.f,'WORK',work):
                e.prepare(SimpleNamespace(frozen=frozen,cross_sections=xs,output=out))
            m=json.loads((out/'pilot.json').read_text());self.assertEqual(len(m['jobs']),3)
            for j in m['jobs']:
                folder=out/j['directory'];settings=ET.parse(folder/'settings.xml').getroot()
                self.assertEqual(settings.findtext('particles'),'60000')
                self.assertEqual(settings.findtext('seed'),str(j['seed']))
                self.assertFalse((folder/'completed.json').exists())
                self.assertTrue(all(e.f.digest(folder/n)==h for n,h in j['input_hashes'].items()))

    def test_freeze_and_evaluate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);work=root/'work';(work/'runs').mkdir(parents=True)
            d,meta=self.fixture();frozen=work/'runs/frozen'
            args=SimpleNamespace(diagnostic_run=root,samples=8,repeats=3,particles=60000,seed=8,
                openmc_seed_base=1000,output=frozen)
            with patch.object(e.f,'WORK',work),patch.object(e.f,'load',return_value=(root,{'case':'none'},d,meta)):
                e.freeze(args)
            _,p=e.read_frozen(frozen);design=pd.read_csv(frozen/'design_predictions.csv')
            pilot=work/'runs/pilot';pilot.mkdir();jobs=[]
            for _,row in design.iterrows():
                for rep in range(3):
                    folder=pilot/f'{int(row.iteration)}_{rep}';folder.mkdir()
                    (folder/'settings.xml').write_text('<settings/>');(folder/'sp.h5').write_text('test')
                    hashes={'settings.xml':e.f.digest(folder/'settings.xml')}
                    e.f.save(folder/'completed.json',dict(input_hashes=hashes,statepoint_sha256=e.f.digest(folder/'sp.h5'),
                        max_ppf=float(row.prediction+(rep-1)*.001),hotspot=[4,4]))
                    jobs.append(dict(iteration=int(row.iteration),seed=100+int(row.iteration)*3+rep,
                        directory=folder.name,input_hashes=hashes,statepoint='sp.h5'))
            e.f.save(pilot/'pilot.json',dict(jobs=jobs))
            e.f.save(pilot/'stage_e.json',dict(plan_sha256=e.f.digest(frozen/'plan.json'),pilot_sha256=e.f.digest(pilot/'pilot.json')))
            audit=root/'audit';audit.mkdir()
            e.f.save(audit/'manifest.json',dict(readable=24,failed=0,inputs=[{'sha256':e.f.digest(pilot/'pilot.json')}]))
            with patch.object(e.f,'WORK',work):
                e.evaluate(SimpleNamespace(frozen=frozen,pilot=pilot,convergence=audit,output=work/'runs/report'))
            result=json.loads((work/'runs/report/manifest.json').read_text())
            self.assertAlmostEqual(result['r2'],1.)
            self.assertFalse(result['production_gate_changed'])
            (pilot/jobs[0]['directory']/'sp.h5').write_text('changed')
            with self.assertRaises(ValueError):e.collect(frozen,p,pilot)
            (frozen/'design_predictions.csv').write_text('changed')
            with self.assertRaises(ValueError):e.read_frozen(frozen)


if __name__=='__main__':unittest.main()
