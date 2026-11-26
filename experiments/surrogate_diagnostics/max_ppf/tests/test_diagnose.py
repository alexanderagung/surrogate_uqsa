"""Tes sintetis; bukan bukti ilmiah campaign."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
import pandas as pd

PATH=Path(__file__).resolve().parents[1]/'scripts/diagnose.py'
spec=importlib.util.spec_from_file_location('diagnose',PATH)
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)


class DiagnosticsTests(unittest.TestCase):
    def frames(self):
        x=np.linspace(0,1,30); y=1.8+.1*x
        raw=pd.DataFrame({'iteration':range(30),'x':x,'max_ppf':y,'status':'success'})
        oof=pd.DataFrame({'iteration':range(30),'y_true':y,'gp_pred':y+.002*np.sin(x*10),
                          'cv_fold':np.arange(30)%3,'total_predictive_std':.003})
        return raw,oof

    def test_join_reordered(self):
        raw,oof=self.frames(); d=m.align(raw.iloc[::-1],oof,['x'],1e-6)
        np.testing.assert_allclose(d.x,raw.x)

    def test_duplicate_rejected(self):
        raw,oof=self.frames()
        with self.assertRaises(ValueError): m.align(pd.concat([raw,raw.iloc[:1]]),oof,['x'],1e-6)

    def test_label_mismatch(self):
        raw,oof=self.frames(); oof.loc[0,'y_true']=9
        with self.assertRaises(ValueError): m.align(raw,oof,['x'],1e-6)

    def test_distance_no_self(self):
        raw,oof=self.frames(); d=m.align(raw,oof,['x'],1e-6)
        self.assertTrue((m.fold_distances(d,['x'])>0).all())

    def test_end_to_end_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); raw,oof=self.frames()
            raw.to_csv(p/'raw.csv',index=False); oof.to_csv(p/'oof.csv',index=False)
            (p/'train.json').write_text(json.dumps({'parameters':['x'],'poison_type':'none','outputs':['max_ppf']}))
            (p/'cv.json').write_text(json.dumps({'gp_max_ppf':{}}))
            before={f.name:m.file_info(f)['sha256'] for f in p.iterdir()}
            cfg={'case':'none','campaign_root':str(p),'results_csv':'raw.csv','oof_csv':'oof.csv',
                 'training_manifest':'train.json','cv_report':'cv.json','model':'missing.joblib',
                 'label_atol':1e-6,'top_fraction':.1}
            out=p/'output'; out.mkdir(); m.run(cfg,out)
            self.assertTrue((out/'report/report.html').exists())
            self.assertIn('data:image/png;base64',(out/'report/report.html').read_text())
            self.assertEqual(json.loads((out/'manifest.json').read_text())['status'],'diagnostics_complete_requires_review')
            for name,h in before.items(): self.assertEqual(m.file_info(p/name)['sha256'],h)


if __name__=='__main__': unittest.main()
