import json
import unittest
from pathlib import Path
import joblib
import pandas as pd

ROOT=Path(__file__).resolve().parent
OUT=ROOT/'regional_v4'

class RegionalModelTests(unittest.TestCase):
    def test_domain_and_comparison(self):
        s=json.loads((OUT/'regional_summary.json').read_text(encoding='utf8'))
        v3=json.loads((ROOT/'current_stress/model_stress_summary.json').read_text(encoding='utf8'))
        self.assertEqual(set(s['zones']),set(v3['zones']))
        self.assertEqual(len(s['zones']),18)
        self.assertGreater(s['regional_label_rows'],10000)
        self.assertGreater(s['station_series'],200)
        self.assertEqual(s['matched_test_rows'],s['original_test_rows'])
        self.assertEqual(s['matched_test_rows'],285)
        self.assertGreater(s['matched_test']['macro_f1'],s['previous_matched_test']['macro_f1'])
        self.assertTrue(s['promoted'])
        hold=pd.read_csv(OUT/'matched_corridor_holdout.csv');assert not hold.duplicated(['sensor','watershed_id','date']).any()
        self.assertEqual(len(hold),285)
        self.assertTrue(hold.date.str[:4].isin(['2024','2025']).all())
        model=joblib.load(OUT/'regional_spatial_model.joblib')
        for key,z in s['zones'].items():
            self.assertEqual(z['official_stress'],'unknown')
            self.assertEqual(z['local_forecast'],v3['zones'][key]['local_forecast'])
            self.assertAlmostEqual(sum(z['spatial_scores'].values()),1)
            p=model['model'].predict(pd.DataFrame([z['regional_features']])[model['features']])[0]
            self.assertEqual(p,z['spatial_class'])
            if z['basis']=='regional_spatial_model':self.assertIsNone(z['local_forecast'])

if __name__=='__main__':unittest.main()
