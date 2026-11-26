# Last updated: 2026-10-21 09:14:08 WIB
"""Verifikasi definisi PPF dan deteksi training berbeda."""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import joint_evaluation as j


class JointTests(unittest.TestCase):
    def test_extract_definitions(self):
        grid=np.array([[[1.,3.]],[[2.,2.]]])
        vals={'A':np.array([1.,2.]),'B':np.array([3.]),'C':np.array([4.])}
        def tally(name):
            if name=='fission_in_fuel_cells':return SimpleNamespace(get_reshaped_data=lambda **kw:grid[...,None,None])
            return SimpleNamespace(mean=vals[name[-1]])
        sp=SimpleNamespace(get_tally=lambda name:tally(name))
        pins=pd.DataFrame({'fuel_type':['A','A','B','C'],'instance':[1,0,0,0]})
        r=j.extract(sp,pins)
        self.assertEqual(r['max_ppf'],1.)
        self.assertEqual(r['axial_ppf'],1.25)
        self.assertEqual(r['pin_ppf'],1.6)
        pins.loc[0,'instance']=0
        with self.assertRaises(ValueError):j.extract(sp,pins)

    def test_training_mismatch(self):
        train=pd.DataFrame({'x':[1.,2.],'pin_ppf':[1.5,2.]})
        m=SimpleNamespace(param_names=['x'],output='pin_ppf',scaler=SimpleNamespace(transform=lambda x:x),
            model=SimpleNamespace(X_train_=np.array([[1.],[2.]]),y_train_=np.array([1.5,2.]),_y_train_mean=0.,_y_train_std=1.))
        j.verify_training(m,train,['x'],'pin_ppf')
        train.loc[0,'pin_ppf']=1.8
        with self.assertRaises(ValueError):j.verify_training(m,train,['x'],'pin_ppf')


if __name__=='__main__':unittest.main()
