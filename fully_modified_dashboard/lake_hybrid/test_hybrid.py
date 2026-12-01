import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from predict_hybrid import load_inputs,predict,add_observations,spatial_estimates,CORRIDOR,BYRA,old,new
from evaluate_hybrid import july_rows,development_rows


class HybridTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b2,cls.b3,cls.h2,cls.h3=load_inputs()
        cls.as_of=pd.Timestamp('2026-11-27')
        cls.pred=predict(cls.b2,cls.b3,cls.h2,cls.h3,cls.as_of)

    def test_routes_and_dashboard_schema(self):
        p=self.pred
        self.assertEqual(len(p),102)
        self.assertTrue(p.lake_id.is_unique)
        self.assertEqual(set(p[p.bod_model_version.eq('v2')].lake_id),CORRIDOR)
        self.assertTrue(p.classification_model_version.eq('v3').all())
        self.assertTrue({'lake_id','latest_month','forecast_month','pred_bod_mgl','prob_polluted','pred_polluted','forecast_status'}.issubset(p))

    def test_v2_exact_prediction_and_v3_classifier(self):
        p=self.pred.set_index('lake_id')
        original=new.latest_predictions(self.h3,self.b3,self.as_of).set_index('lake_id')
        pd.testing.assert_series_equal(p.prob_polluted,original.prob_polluted)
        pd.testing.assert_series_equal(p.pred_polluted,original.pred_polluted)
        for lake in CORRIDOR:
            g=self.h2[self.h2.lake_id.eq(lake)].sort_values('date')
            target=g.date.max()+pd.offsets.MonthBegin(1)
            f=pd.DataFrame([old.features(g,target)])
            m=self.b2
            expected=round(float(10**np.clip(old.reg_predict(m['ml_challenger_name'],m['ml_challenger'],f)[0],-3,3.5)),3)
            self.assertAlmostEqual(p.loc[lake,'pred_bod_mgl'],expected)

    def test_stale_and_expired(self):
        p=self.pred.set_index('lake_id')
        self.assertEqual(p.loc[BYRA,'forecast_status'],'stale_origin_model_trained_after_target')
        self.assertTrue(p.loc[BYRA,['pred_bod_mgl','prob_polluted','pred_polluted']].isna().all())
        self.assertEqual(p.forecast_status.eq('historical_or_expired').sum(),101)

    def test_as_of_cutoff(self):
        with self.assertRaises(ValueError): predict(self.b2,self.b3,self.h2,self.h3,'2026-06-01')

    def test_new_measurement_current_target(self):
        # Synthetic fixture only, never written into the measured dataset.
        lake='kengeritank'; ref=self.h3[self.h3.lake_id.eq(lake)].iloc[-1]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'fixture.csv'
            pd.DataFrame([dict(lake_id=lake,date='2026-10-01',lat=ref.lat,lon=ref.lon,bod_mgl=12.)]).to_csv(path,index=False)
            h2,h3=add_observations(path,self.h2,self.h3,self.as_of)
            p=predict(self.b2,self.b3,h2[h2.lake_id.eq(lake)],h3[h3.lake_id.eq(lake)],self.as_of).iloc[0]
            self.assertEqual(p.forecast_month,'2026-11')
            self.assertEqual(p.forecast_status,'current_target_month_verify_input_freshness')
            self.assertEqual(p.bod_model_version,'v2')
            with self.assertRaises(ValueError): add_observations(path,h2,h3,self.as_of)

    def test_origin_alignment_fallback(self):
        lake='kengeritank'
        h2=self.h2[self.h2.lake_id.eq(lake)&self.h2.date.lt('2026-07-01')]
        h3=self.h3[self.h3.lake_id.eq(lake)]
        p=predict(self.b2,self.b3,h2,h3,self.as_of).iloc[0]
        self.assertEqual(p.bod_model_version,'v3')
        self.assertEqual(p.routing_reason,'v3_fallback_v2_origin_unavailable')

    def test_spatial_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'locations.csv'
            d=pd.DataFrame([dict(lake_id='unseen_test_fixture',date='2026-11-01',lat=12.91,lon=77.49)])
            d.to_csv(path,index=False)
            p=spatial_estimates(path,self.as_of).iloc[0]
            self.assertGreater(p.pred_bod_mgl,0)
            self.assertEqual(p.forecast_status,'spatial_estimate_not_independently_validated')
            d['lake_id']=BYRA; d.to_csv(path,index=False)
            with self.assertRaises(ValueError): spatial_estimates(path,self.as_of)

    def test_common_rows(self):
        for d,n,c in [(july_rows(),98,11),(development_rows(),645,68)]:
            self.assertEqual(len(d),n)
            self.assertEqual(d.is_corridor.sum(),c)
            self.assertFalse(d.duplicated(['lake_id','date']).any())


if __name__=='__main__': unittest.main()
