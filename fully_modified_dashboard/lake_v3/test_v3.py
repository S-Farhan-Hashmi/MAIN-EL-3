import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from train_v3 import ROOT,HOLDOUT,FEATURES,make_pairs,history_features,BYRA


def sample():
    d=pd.DataFrame({'lake_id':['kengeritank']*4,'date':pd.to_datetime(['2025-01-01','2025-02-01','2025-03-01','2025-05-01']),
                    'bod_mgl':[5.,10.,20.,30.],'lat':[12.9]*4,'lon':[77.48]*4,'do_mgl':[3.,4.,5.,6.],
                    'source':['KSPCB_measured_pdf']*4})
    d['log_bod_mgl']=np.log10(d.bod_mgl);return d


class ModelTests(unittest.TestCase):
    def test_strictly_monthly(self):
        d=make_pairs(sample());self.assertEqual(len(d),2)
        self.assertTrue((d.origin_date<d.date).all())
    def test_future_target_values_do_not_change_features(self):
        d=sample();a=make_pairs(d).iloc[1]
        d.loc[2,'bod_mgl']=800.;d.loc[2,'log_bod_mgl']=np.log10(800.);d.loc[2,'do_mgl']=999.
        b=make_pairs(d).iloc[1]
        np.testing.assert_allclose(a[FEATURES].astype(float),b[FEATURES].astype(float),equal_nan=True)
        self.assertNotEqual(a.actual_bod_mgl,b.actual_bod_mgl)
    def test_future_history_rejected(self):
        with self.assertRaises(AssertionError):history_features(sample(),pd.Timestamp('2025-03-01'))
    def test_data_is_measured_and_not_duplicate(self):
        d=pd.read_csv(ROOT/'data/v3_model_ready_observations.csv',parse_dates=['date'])
        self.assertFalse(d.duplicated(['lake_id','date']).any());self.assertTrue(d.bod_mgl.gt(0).all())
        self.assertEqual(d[d.lake_id.eq(BYRA)].shape[0],44)
        self.assertEqual(d.date.max(),HOLDOUT)
        self.assertTrue(d.source.isin(['KSPCB_measured_pdf','CPCB_measured_historical','CPCB_measured_byramangala_station']).all())
        self.assertEqual(d[d.source.eq('KSPCB_measured_pdf')].date.nunique(),31)
    def test_saved_validation_precedes_july(self):
        d=pd.read_csv(ROOT/'results/rolling_validation_predictions.csv',parse_dates=['date','origin_date'])
        self.assertTrue((d.date<HOLDOUT).all());self.assertTrue((d.origin_date<d.date).all())
        f=pd.read_csv(ROOT/'results/validation_folds.csv');self.assertTrue((f.validation_rows>0).all())
    def test_holdout_has_raw_labels(self):
        d=pd.read_csv(ROOT/'results/july_2026_holdout_predictions.csv',parse_dates=['date','origin_date'])
        src=pd.read_csv(ROOT/'data/measured_kspcb_matched.csv',parse_dates=['date'])
        self.assertTrue(d.date.eq(HOLDOUT).all());self.assertTrue((d.origin_date<d.date).all())
        joined=d.merge(src[['lake_id','date','bod_mgl']],on=['lake_id','date'],how='left',validate='many_to_one')
        np.testing.assert_allclose(joined.actual_bod_mgl,joined.bod_mgl)
    def test_expired_forecasts(self):
        f=pd.read_csv(ROOT/'results/next_month_forecast_v3.csv');self.assertEqual(f.lake_id.nunique(),len(f))
        self.assertTrue(f.forecast_status.isin(['historical_or_expired','stale_origin_model_trained_after_target']).all());self.assertTrue(f.prob_polluted.dropna().between(0,1).all())
        b=f[f.lake_id.eq(BYRA)].iloc[0]
        self.assertEqual(b.latest_month,'2021-12')
        self.assertEqual(b.forecast_status,'stale_origin_model_trained_after_target')
        self.assertTrue(pd.isna(b.pred_bod_mgl))


if __name__=='__main__':unittest.main()
