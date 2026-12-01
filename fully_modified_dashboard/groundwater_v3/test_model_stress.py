import json
import unittest
from pathlib import Path
from datetime import date

ROOT=Path(__file__).resolve().parent/'current_stress'

class ModelStressTest(unittest.TestCase):
    def test_dated_prediction_and_coverage(self):
        d=json.loads((ROOT/'model_stress_summary.json').read_text(encoding='utf8'))
        self.assertEqual(len(d['zones']),18)
        self.assertEqual(d['counts']['local_based']+d['counts']['spatial_based'],18)
        self.assertTrue(all(z['official_stress']=='unknown' for z in d['zones'].values()))
        for z in d['zones'].values():
            self.assertIn(z['class'],('normal','watch','elevated'))
            self.assertAlmostEqual(sum(z['spatial_scores'].values()),1)
            if z['basis']=='spatial_classifier':
                self.assertIsNone(z['local_forecast'])
                self.assertEqual(z['class'],z['spatial_class'])
            else:
                f=z['local_forecast'];a,b=date.fromisoformat(f['origin_date']),date.fromisoformat(f['target_date']);self.assertEqual((b-a).days,30)
                self.assertLessEqual((date.fromisoformat(d['as_of'])-b).days,7)
                self.assertLessEqual(b,date.fromisoformat(d['as_of']))
                self.assertLessEqual(f['q10_m'],f['q50_m']);self.assertLessEqual(f['q50_m'],f['q90_m'])
                self.assertGreaterEqual(f['challenger_depth_m'],0)
                self.assertIn(f['challenger_class'],('normal','watch','elevated'))
        self.assertGreater(d['spatial_holdout']['n'],0)
        self.assertGreater(d['spatial_holdout_watersheds'],1)

if __name__=='__main__':unittest.main()
