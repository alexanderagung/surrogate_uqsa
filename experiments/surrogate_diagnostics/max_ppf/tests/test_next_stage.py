# Last updated: 2026-10-18 08:27:43 WIB
"""Tes sintetis; tidak menjalankan OpenMC atau training campaign."""
import sys
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import json
import numpy as np
import pandas as pd

sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import next_stage as m
import followup


class NextTests(unittest.TestCase):
    def test_active_summary(self):
        r=m.active_summary([1,1,2,2])
        self.assertEqual(r['active_last_minus_first'],1.)
        with self.assertRaises(ValueError):m.active_summary([1,2])

    def test_variant_isolation(self):
        a=m.build_gp('baseline',2,2);b=m.build_gp('bounds1000',2,2)
        self.assertEqual(a.kernel.k1.k2.length_scale_bounds,(.01,100.))
        self.assertEqual(b.kernel.k1.k2.length_scale_bounds,(.01,1000.))
        self.assertEqual(m.build_gp('restart10',2,2).n_restarts_optimizer,10)
        self.assertEqual(m.build_gp('optimizer_seed1',2,2).random_state,1)

    def test_benchmark_synthetic(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);work=p/'work';(work/'runs').mkdir(parents=True)
            run=p/'diag';(run/'none/tables').mkdir(parents=True)
            (run/'none/tables/oof_diagnostics.csv').write_text('synthetic')
            d=pd.DataFrame({'iteration':range(1,13),'cv_fold':[1,2]*6,
                'x':np.linspace(0,1,12),'y_true':np.linspace(1,2,12),'gp_pred':np.linspace(1,2,12)})
            args=SimpleNamespace(output=work/'runs/b',diagnostic_runs=[run],variants=['baseline','rbf'])
            with patch.object(followup,'WORK',work),patch.object(m,'load',return_value=(run,{'case':'none'},d,{'parameters':['x'],'gp_restarts':0})):
                m.benchmark(args)
            self.assertEqual(json.loads((args.output/'manifest.json').read_text())['status'],'complete_exploratory')
            self.assertEqual(len(pd.read_csv(args.output/'fold_metrics.csv')),4)
            self.assertEqual(len(pd.read_csv(args.output/'none_baseline_oof.csv')),12)

    def test_convergence_synthetic(self):
        import h5py
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);work=p/'work';(work/'runs').mkdir(parents=True)
            pilot=p/'pilot';job=pilot/'sample_1/seed_1';job.mkdir(parents=True)
            sp=job/'statepoint.20.h5'
            with h5py.File(sp,'w') as h:
                for k,v in dict(entropy=np.ones(40),k_generation=np.linspace(1,1.001,40),
                    n_batches=20,n_inactive=10,generations_per_batch=2,n_particles=30).items():h[k]=v
            (job/'settings.xml').write_text('<settings/>');hashes={'settings.xml':m.digest(job/'settings.xml')}
            m.save(job/'completed.json',dict(statepoint_sha256=m.digest(sp)))
            m.save(pilot/'pilot.json',dict(case='none',jobs=[dict(iteration=1,seed=1,directory='sample_1/seed_1',statepoint=sp.name,input_hashes=hashes)]))
            args=SimpleNamespace(pilots=[pilot],output=work/'runs/a',window=5)
            with patch.object(followup,'WORK',work):m.audit(args)
            summary=pd.read_csv(args.output/'convergence_summary.csv')
            self.assertEqual(summary.inactive_end_generation.iloc[0],20)
            self.assertEqual(summary.review_status.iloc[0],'review_required')


if __name__=='__main__':unittest.main()
