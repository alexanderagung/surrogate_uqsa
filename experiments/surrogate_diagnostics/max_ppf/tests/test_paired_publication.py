# Last updated: 2026-10-21 17:05:00 WIB
"""Uji unit evaluasi berpasangan, tanpa model besar atau OpenMC transport."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
import pandas as pd
from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel

sys.path.insert(0, str(Path(__file__).parents[1]/'scripts'))
import paired_publication as p


class PairedTests(unittest.TestCase):
    def test_mean_fold_is_not_pooled_r2(self):
        d = pd.DataFrame(dict(iteration=range(1,7),sampling_batch=['slice_1']*3+['slice_2']*3,
            y_true=[1.,2.,3.,10.,20.,30.],gp_pred=[2.,3.,4.,9.,19.,29.],cv_fold=[1,1,1,2,2,2])).set_index('iteration')
        train = pd.DataFrame({'k_eff':d.y_true,'max_ppf':d.y_true})
        fold = [p.score(x.y_true,x.gp_pred) for _,x in d.groupby('cv_fold')]
        summary = dict(n_splits=2,r2_mean=np.mean([x['r2'] for x in fold]),r2_std=0.,
                       rmse_mean=1.,predictive_std_definition='test')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for q in p.QOIS:
                d.to_csv(root/f'cv_predictions_{q}.csv')
            (root/'cv_report.json').write_text(json.dumps({f'gp_{q}':summary for q in p.QOIS}))
            h, folds, _ = p.historical_evaluation(root, train, d)
            self.assertEqual(len(folds),4)
            self.assertNotAlmostEqual(h.iloc[0].r2_fold_mean_reported,h.iloc[0].r2_oof_pooled)
            changed = d.copy(); changed.loc[1,'cv_fold']=2
            with self.assertRaisesRegex(ValueError,'Fold OOF'):
                p.historical_evaluation(root,train,changed)

    def replicates(self):
        return pd.DataFrame(dict(iteration=[1]*3+[2]*3,seed=range(6),
            k_eff=[1.,2.,3.,4.,5.,6.],max_ppf=[2.,3.,4.,5.,6.,7.],k_eff_internal_std=[.1]*6))

    def test_reference_se_no_double_count(self):
        grouped = p.aggregate_reference(self.replicates(),[2,1],3)
        self.assertEqual(grouped['k_eff'].index.tolist(),[2,1])
        self.assertAlmostEqual(grouped['k_eff'].loc[1,'reference_se'],1/np.sqrt(3))
        self.assertAlmostEqual(grouped['k_eff'].loc[1,'internal_propagated_se_diagnostic'],.1/np.sqrt(3))
        self.assertEqual(grouped['max_ppf'].loc[1,'reference_mean'],3.)

    def test_missing_and_duplicate_seed_rejected(self):
        d = self.replicates()
        with self.assertRaises(ValueError):p.aggregate_reference(d.iloc[:-1],[1,2],3)
        d.loc[5,'seed']=0
        with self.assertRaises(ValueError):p.aggregate_reference(d,[1,2],3)

    def test_k_eff_std_is_latent(self):
        train = pd.DataFrame({'k_eff_std':[.1,.2]})
        model = SimpleNamespace(model=SimpleNamespace(kernel_=ConstantKernel()*Matern(),
            alpha=np.array([.01,.04]),_y_train_std=1.),predict=lambda x,return_std:(np.ones(2),np.ones(2)*.3))
        _,std,latent,noise = p.latent_prediction(model,np.ones((2,1)),'k_eff',train)
        np.testing.assert_equal(std,latent); self.assertEqual(noise,0.)
        model.model.alpha=np.array([1.,1.])
        with self.assertRaises(ValueError):p.latent_prediction(model,np.ones((2,1)),'k_eff',train)

    def test_max_ppf_white_noise_removed(self):
        model = SimpleNamespace(model=SimpleNamespace(kernel_=ConstantKernel()*Matern()+WhiteKernel(.04),
            _y_train_std=2.),predict=lambda x,return_std:(np.ones(2),np.ones(2)*.5))
        _,std,latent,noise = p.latent_prediction(model,np.ones((2,1)),'max_ppf',None)
        self.assertAlmostEqual(noise,.16)
        np.testing.assert_allclose(latent,.3)
        np.testing.assert_allclose(std,.5)

    def test_bootstrap_reproducible_bias(self):
        y=np.arange(12,dtype=float); pred=y+.25
        indices=np.random.default_rng(5).integers(12,size=(100,12))
        a=p.bootstrap_metrics(y,pred,indices); b=p.bootstrap_metrics(y,pred,indices)
        self.assertEqual(a,b); self.assertEqual(a['bias'],-.25)
        self.assertAlmostEqual(a['bias_ci_low'],-.25)

    def test_calibration_uses_only_latent_and_between_seed_se(self):
        d=pd.DataFrame(dict(reference_mean=[1.,2.,3.],prediction=[1.1,2.2,2.8],std_latent=[.3]*3,
                            reference_se=[.4]*3,internal_propagated_se_diagnostic=[100.]*3))
        result=p.calibration(d)
        np.testing.assert_allclose(d.std_latent_plus_reference,.5)
        self.assertEqual(result['covered_95'],3)

    def test_nonfinite_metrics_rejected(self):
        with self.assertRaises(ValueError):p.score([1,np.nan],[1,2])


if __name__=='__main__':unittest.main()
