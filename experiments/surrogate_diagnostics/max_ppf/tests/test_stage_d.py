# Last updated: 2026-10-18 16:04:51 WIB
"""Tes pemisahan data, rencana dan evaluasi tahap D."""
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import json
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import stage_d as m


class StageDTests(unittest.TestCase):
    def test_split(self):
        a,b=m.split_ids(range(100),32,32,5)
        self.assertFalse(set(a)&set(b))
        self.assertEqual((a,b),m.split_ids(reversed(range(100)),32,32,5))
        with self.assertRaises(ValueError): m.split_ids(range(16),8,8,5)

    def test_bootstrap(self):
        y=np.arange(30.)
        self.assertGreater(m.paired_bootstrap(y,y+1,y+.1,1,100)[0],0)

    def test_evaluation_training_exclusion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); plan=root/'plan'; plan.mkdir(); out=root/'report'
            d=pd.DataFrame({'iteration':range(1,41),'x':range(1,41),'y_true':np.arange(1,41.)})
            d.to_csv(plan/'frozen_data.csv',index=False)
            m.f.save(plan/'metadata.json',{'parameters':['x']})
            p=dict(development=list(range(1,9)),evaluation=list(range(33,41)),gp_restarts=0,repeats=3,
                   bootstrap_seed=1,bootstrap_repeats=100,practical_rmse_reduction=.05,
                   data_sha256=m.f.digest(plan/'frozen_data.csv'),metadata_sha256=m.f.digest(plan/'metadata.json'))
            m.f.save(plan/'plan.json',p);(plan/'plan.sha256').write_text(m.f.digest(plan/'plan.json'))
            seen=[]
            def fakefit(x,y,*a,**kw):
                seen.append((x.copy(),y.copy()))
                return SimpleNamespace(model=SimpleNamespace(kernel_='fake'),predict=lambda x,return_std:(x[:,0]+.1,np.ones(len(x))))
            def lab(pilot,role,*args):
                ids=p[role];return pd.DataFrame({'mean':np.asarray(ids)+.2,'se':.01},index=ids)
            def new(path):Path(path).mkdir();return Path(path)
            with patch.object(m,'labels',side_effect=lab),patch.object(m.f,'new_output',side_effect=new),patch('surrogate.fit_gp.fit_gp_surrogate',side_effect=fakefit):
                m.evaluate(SimpleNamespace(plan=plan,development_pilot='dev',evaluation_pilot='ev',output=out))
            self.assertEqual(len(seen),2)
            self.assertLess(seen[0][0].max(),33)
            np.testing.assert_array_equal(seen[0][0],seen[1][0])
            np.testing.assert_allclose(seen[1][1][:8],seen[0][1][:8]+.2)
            np.testing.assert_array_equal(seen[1][1][8:],seen[0][1][8:])
            self.assertEqual(len(pd.read_csv(out/'comparison.csv')),4)
            (plan/'plan.json').write_text('{}')
            with self.assertRaises(ValueError):m.read_plan(plan)

    def test_labels_integrity_and_completeness(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); plan=root/'plan';plan.mkdir();(plan/'plan.json').write_text('{}')
            pilot=root/'pilot';pilot.mkdir();jobs=[]
            for i in range(3):
                folder=pilot/str(i);folder.mkdir()
                (folder/'settings.xml').write_text('xml');(folder/'sp.h5').write_text('statepoint')
                hashes={'settings.xml':m.f.digest(folder/'settings.xml')}
                jobs.append(dict(directory=str(i),iteration=1,seed=i+1,input_hashes=hashes,statepoint='sp.h5'))
                m.f.save(folder/'completed.json',dict(input_hashes=hashes,statepoint_sha256=m.f.digest(folder/'sp.h5'),max_ppf=1.+i*.1))
            m.f.save(pilot/'pilot.json',dict(jobs=jobs))
            m.f.save(pilot/'stage_d.json',dict(plan_sha256=m.f.digest(plan/'plan.json'),role='evaluation',pilot_sha256=m.f.digest(pilot/'pilot.json')))
            g=m.labels(pilot,'evaluation',plan,{'evaluation':[1],'repeats':3})
            self.assertAlmostEqual(g.loc[1,'mean'],1.1)
            with self.assertRaises(ValueError):m.labels(pilot,'evaluation',plan,{'evaluation':[1],'repeats':4})
            (pilot/'0/sp.h5').write_text('changed')
            with self.assertRaises(ValueError):m.labels(pilot,'evaluation',plan,{'evaluation':[1],'repeats':3})


if __name__=='__main__':unittest.main()
