# Last updated: 2026-10-21 11:22:04 WIB
"""Pengujian operasi maksimum/pooling dan seluruh kombinasi seed."""
import sys
from pathlib import Path
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).parents[1]/'scripts'))
import pooling_intervention as p


class PoolTests(unittest.TestCase):
    def test_all_combinations_and_raw_pooling(self):
        x=np.array([[10.,1.],[1.,2.],[1.,2.]])
        rows=p.combinations(x,[3,5,7])
        self.assertEqual([sum(r['k']==k for r in rows) for k in [1,2,3]],[3,3,1])
        self.assertAlmostEqual(rows[-1]['pooled_ppf'],24/17)
        normalized=x/x.mean(axis=1)[:,None]
        self.assertNotAlmostEqual(rows[-1]['pooled_ppf'],p.ratio(normalized.mean(axis=0)))
        self.assertAlmostEqual(rows[-1]['mean_seed_ppf'],np.mean([p.ratio(a) for a in x]))

    def test_stable_hotspot(self):
        x=np.array([[1.,2.,0.],[2.,4.,0.],[3.,6.,0.]])
        rows=p.combinations(x,[1,2,3])
        self.assertTrue(all(abs(r['pooled_ppf']-4/3)<1e-12 for r in rows))
        self.assertTrue(all(r['hotspot_index']==1 for r in rows))

    def test_invalid_support_and_seed(self):
        with self.assertRaises(ValueError):p.combinations([[1,0],[1,1],[1,1]],[1,2,3])
        with self.assertRaises(ValueError):p.combinations([[1,2]]*3,[1,1,2])
        with self.assertRaises(ValueError):p.ratio([1,np.nan])


if __name__=='__main__':unittest.main()
