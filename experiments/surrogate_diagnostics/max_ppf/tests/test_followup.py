# Last updated: 2026-10-17 16:27:55 WIB
"""Tes sintetis tanpa menjalankan OpenMC atau fitting campaign."""
import importlib.util
from pathlib import Path
import unittest
import tempfile
import json
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import pandas as pd

SPEC=importlib.util.spec_from_file_location('followup',Path(__file__).parents[1]/'scripts/followup.py')
m=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(m)


class FollowupTests(unittest.TestCase):
    def test_selection_unique(self):
        d=pd.DataFrame({'x':np.arange(10.),'y_true':np.arange(10.),'gp_pred':np.arange(10.)*.9})
        meta={'parameters':['x'],'sampling_config':{'nominal':{'x':4.},'std':{'x':2.}}}
        chosen=m.select(d,meta)
        self.assertEqual(len(chosen),6)
        self.assertEqual(len(set(i for i,_ in chosen)),6)
        self.assertEqual(chosen[0][0],4)

    def test_output_protection(self):
        with self.assertRaises(ValueError):m.new_output(m.PROJECT/'campaign_results')
        with self.assertRaises(ValueError):m.new_output(m.WORK/'runs')

    def test_metrics(self):
        y=np.array([1.,2.,3.])
        self.assertEqual(m.metrics(y,y)['r2'],1.)
        self.assertEqual(m.metrics(y,y)['rmse'],0.)

    def test_extract(self):
        class Tally:
            def get_reshaped_data(self,**kw):return np.array([1.,2.,3.,4.]).reshape(2,2,1,1,1)
        class SP:
            def get_tally(self,**kw):return Tally()
        value,hot=m.extract(SP())
        self.assertEqual(value,1.6)
        self.assertEqual(hot,[1,1])

    def test_prepare_preserves_source(self):
        self.check_prepare(False)

    def test_prepare_symlink_results_preserves_source(self):
        self.check_prepare(True)

    def test_sample_path_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); results=root/'results';results.mkdir()
            outside=root/'outside';outside.mkdir()
            (results/'escape').symlink_to(outside,target_is_directory=True)
            for name in ['../outside',str(outside),'a/b','a\\b','','.','..','escape']:
                with self.subTest(name=name),self.assertRaises(ValueError):
                    m.sample_source(results,name)
            with self.assertRaises(FileNotFoundError):m.sample_source(results,'missing')

    def check_prepare(self, linked):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);work=root/'work';(work/'runs').mkdir(parents=True)
            campaign=root/'campaign'
            if linked:
                results=root/'old_campaign/results';results.mkdir(parents=True)
                (campaign/'01_openmc').mkdir(parents=True)
                (campaign/'01_openmc/results').symlink_to(results,target_is_directory=True)
            sample=campaign/'01_openmc/results/sample_1';sample.mkdir(parents=True)
            for name in ['materials','geometry','tallies']:
                (sample/(name+'.xml')).write_text('<'+name+'/>')
            (sample/'settings.xml').write_text('<settings><particles>10</particles><batches>3</batches><seed>9</seed></settings>')
            before={p.name:m.digest(p) for p in sample.iterdir()}
            d=pd.DataFrame({'iteration':[1], 'sample_name':['sample_1'],'gp_pred':[1.8],'y_true':[1.81]})
            args=SimpleNamespace(diagnostic_run='unused',output=work/'runs/pilot',campaign_root=campaign,
                repeats=2,particle_multiplier=2,seed=20,iterations=None)
            with patch.object(m,'WORK',work),patch.object(m,'load',return_value=(root,{'case':'none'},d,{})),patch.object(m,'select',return_value=[(0,'nominal')]):
                m.prepare(args)
            self.assertEqual(before,{p.name:m.digest(p) for p in sample.iterdir()})
            jobs=json.loads((args.output/'pilot.json').read_text())['jobs']
            self.assertEqual([j['seed'] for j in jobs],[20,21])
            settings=m.ET.parse(args.output/jobs[0]['directory']/'settings.xml').getroot()
            self.assertEqual(settings.findtext('particles'),'20')
            self.assertEqual(settings.findtext('seed'),'20')


if __name__=='__main__':unittest.main()
