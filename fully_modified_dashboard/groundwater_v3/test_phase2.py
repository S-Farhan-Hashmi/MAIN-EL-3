import json
import unittest
import numpy as np
import pandas as pd
from seasonal_v3 import ROOT,DATA,OUT,FEATURES,STRESS_FEATURES
from apply_stress_extension import apply


class Phase2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rain=pd.read_csv(DATA/'chirps_v3_monthly.csv',parse_dates=['date'],dtype={'station_id':str})
        cls.p=pd.read_csv(OUT/'seasonal_pairs.csv',parse_dates=['origin_date','issue_date','target_date','rainfall_latest_month'],dtype={'station_id':str})
        cls.test=pd.read_csv(ROOT/'refined_seasonal_results/same_row_predictions.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
        cls.stress=pd.read_csv(ROOT/'stress_fallback_results/predictions.csv',dtype={'station_id':str})
        cls.thresholds=pd.read_csv(ROOT/'stress_fallback_results/thresholds_frozen_pre2021_extended.csv',dtype={'station_id':str})

    def test_complete_verified_rain_archive(self):
        self.assertEqual(len(self.rain),24200)
        self.assertEqual(self.rain.date.nunique(),550)
        self.assertEqual(self.rain.station_id.nunique(),44)
        self.assertTrue(self.rain.groupby('station_id').size().eq(550).all())
        self.assertFalse(self.rain.duplicated(['station_id','date']).any())
        self.assertTrue(self.rain.rainfall_mm.ge(0).all())
        self.assertTrue(self.rain.source_url.str.startswith('https://data.chc.ucsb.edu/').all())

    def test_no_future_rain_and_feature_contract(self):
        cutoff=self.p.issue_date.dt.to_period('M').dt.start_time-pd.DateOffset(months=2)
        self.assertTrue(self.p.rainfall_latest_month.eq(cutoff).all())
        self.assertTrue(self.p.issue_date.lt(self.p.target_date).all())
        self.assertTrue(self.p.rain12.notna().all())
        self.assertFalse(any('target_' in c or 'actual_' in c or c=='horizon_days' for c in FEATURES+STRESS_FEATURES))

    def test_exact_same_legacy_targets(self):
        old=pd.read_csv(DATA/'original_v2_regression_test.csv',dtype={'station_id':str},parse_dates=['origin_date','target_date'])
        merged=old.merge(self.test,on=['station_id','origin_date','target_date'],validate='one_to_one')
        self.assertEqual(len(merged),47)
        self.assertEqual(merged.horizon_days_x.le(365).sum(),44)
        np.testing.assert_allclose(merged.target_depth_m_x,merged.target_depth_m_y,atol=.005)
        self.assertTrue(self.test.v3_q10.le(self.test.v3_q50).all())
        self.assertTrue(self.test.v3_q50.le(self.test.v3_q90).all())
        self.assertTrue(self.test.v3_q10.ge(0).all())

    def test_stress_reference_labels_preserved(self):
        k=self.stress.actual_label.ne('unknown')
        self.assertEqual(k.sum(),21)
        self.assertTrue(self.stress.loc[k,'actual_label'].eq(self.stress.loc[k,'reference_v3']).all())
        self.assertTrue(self.stress.loc[k,'forecast_label_raw'].eq(self.stress.loc[k,'forecast_v3']).all())
        self.assertEqual(self.stress.reference_v3.ne('unknown').sum(),46)
        self.assertTrue(self.thresholds.threshold_cutoff.le('2020-12-31').all())
        self.assertFalse(self.thresholds.duplicated(['station_id','season']).any())

    def test_extension_suppresses_expired_forecast(self):
        r=self.stress.iloc[[0]][['station_id','season','origin_date','target_date','q10','q50','q90','forecast_label_raw','p_critical','p_watch']]
        result=apply(r,self.thresholds,'2026-11-27')
        self.assertEqual(result.stress_label_v3.iloc[0],'unknown')
        self.assertTrue(result.p_critical_v3.isna().all())
        self.assertEqual(result.stress_extension_status.iloc[0],'stale_or_invalid_forecast')

    def test_stress_fallback_requires_available_threshold(self):
        th=self.thresholds[self.thresholds.threshold_cutoff.eq('2020-12-31')&self.thresholds.critical_v3.notna()].iloc[0]
        f=pd.DataFrame([dict(station_id=th.station_id,season=th.season,origin_date='2020-07-01',target_date='2020-10-01',q10=1.,q50=5.,q90=10.)])
        result=apply(f,self.thresholds,'2020-08-01')
        self.assertEqual(result.stress_extension_status.iloc[0],'threshold_unavailable_at_origin')

    def test_ridge_identical_rows(self):
        r=pd.read_csv(ROOT/'refined_seasonal_results/ridge_same_row_predictions.csv',dtype={'station_id':str})
        self.assertEqual(len(r),47)
        self.assertFalse(r.duplicated(['station_id','origin_date','target_date']).any())

    def test_monthly_same_targets_and_rain(self):
        d=pd.read_csv(ROOT/'monthly_rain_results/monthly_pairs_with_rain.csv',parse_dates=['date','origin_date','rainfall_latest_month'])
        self.assertTrue(d.rain12.notna().all())
        self.assertTrue(d.rainfall_latest_month.eq(d.origin_date.dt.to_period('M').dt.start_time-pd.DateOffset(months=2)).all())
        q=pd.read_csv(ROOT/'monthly_rain_results/same_row_predictions.csv');self.assertEqual(len(q),252)
        np.testing.assert_allclose(q.selected_depth_m,q.q50,atol=1e-8)


if __name__=='__main__':unittest.main()
