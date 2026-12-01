"""Tests for the new separate telemetry challenger and its information timing."""
import json
import unittest
import numpy as np
import pandas as pd
import telemetry_challenger as t
import refine_telemetry_challenger as r


class TelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d=pd.read_csv(t.OUT/'telemetry_daily_model_ready.csv',dtype={'sensor':str},parse_dates=['day'])
        cls.latest=pd.read_csv(t.OUT/'latest_telemetry_challenger.csv',dtype={'sensor':str},parse_dates=['origin_date','target_date'])

    def test_separate_sensor_provenance(self):
        self.assertNotIn('W124510077304001',set(self.d.sensor))
        self.assertEqual(len(self.d[self.d.sensor.eq(t.CORE[0])]),911)
        self.assertEqual(len(self.d[self.d.sensor.eq(t.CORE[1])]),1004)
        self.assertFalse(self.d.duplicated(['sensor','day']).any())
        self.assertTrue(self.d.depth_m.ge(0).all())
        self.assertTrue(self.d[self.d.sensor.isin(t.PROXIES)].anchor_hint.str.startswith('near ').all())

    def test_exact_observed_target_and_origin(self):
        for horizon in t.HORIZONS:
            p=pd.read_csv(t.OUT/f'pairs_{horizon}d.csv',dtype={'sensor':str},parse_dates=['origin_date','target_date','rainfall_latest_month'])
            self.assertTrue(p.target_date.sub(p.origin_date).dt.days.eq(horizon).all())
            self.assertFalse(p.duplicated(['sensor','origin_date','target_date']).any())
            for date,col in [('origin_date','depth_now'),('target_date','actual_depth_m')]:
                m=p.merge(self.d[['sensor','day','depth_m']],left_on=['sensor',date],right_on=['sensor','day'],validate='many_to_one')
                self.assertEqual(len(p),len(m));np.testing.assert_allclose(m[col],m.depth_m,atol=1e-8)
            expected=p.origin_date.dt.to_period('M').dt.start_time-pd.DateOffset(months=2)
            self.assertTrue(p.rainfall_latest_month.eq(expected).all())

    def test_selection_and_test_cutoffs(self):
        for h in t.HORIZONS:
            d=pd.read_csv(t.OUT/f'development_predictions_{h}d.csv',parse_dates=['origin_date','target_date','validation_fold'])
            self.assertTrue(d.target_date.le(t.FIT_END).all());self.assertTrue(d.origin_date.ge(d.validation_fold).all())
            z=pd.read_csv(t.OUT/f'test_predictions_{h}d.csv',parse_dates=['origin_date','target_date','threshold_cutoff'])
            self.assertTrue(z.origin_date.ge(t.TEST_START).all());self.assertTrue(z.threshold_cutoff.le(t.FIT_END).all());self.assertTrue(z.target_date.gt(z.origin_date).all())
            self.assertFalse(set(z.target_date)&set(d.target_date))

    def test_rain_cell_mapping(self):
        r=pd.read_csv(t.OUT/'rainfall_cell_mapping.csv',dtype={'sensor':str});self.assertTrue(r.cell_contains_reference.all());self.assertEqual(set(r.sensor),set(self.d.sensor))

    def test_ordered_intervals_and_freshness(self):
        for h in t.HORIZONS:
            d=pd.read_csv(t.OUT/f'test_predictions_{h}d.csv');k=d.q10.notna()
            self.assertTrue(d.loc[k,'q10'].le(d.loc[k,'q50']).all());self.assertTrue(d.loc[k,'q50'].le(d.loc[k,'q90']).all())
        stale=self.latest[self.latest.forecast_status.eq('stale_origin')]
        self.assertTrue(stale.q50.isna().all());self.assertTrue(stale.p_critical.isna().all());self.assertTrue(stale.stress_label.eq('unknown').all())
        self.assertTrue(self.latest[self.latest.sensor.eq(t.CORE[0])].forecast_status.eq('stale_origin').all())

    def test_thresholds_fit_only_before_test(self):
        observed=self.d[self.d.day.le(t.FIT_END)]
        th=t.threshold_table(self.d,t.FIT_END);th2=t.threshold_table(observed,t.FIT_END)
        pd.testing.assert_frame_equal(th,th2)
        for h in t.HORIZONS:
            z=pd.read_csv(t.OUT/f'test_predictions_{h}d.csv');k=z.critical_threshold.notna()
            np.testing.assert_equal(z.loc[k,'actual_critical'].to_numpy(),z.loc[k,'actual_depth_m'].ge(z.loc[k,'critical_threshold']).astype(float).to_numpy())

    def test_regression_and_persistence_identical_rows(self):
        m=pd.read_csv(t.OUT/'combined_regression_metrics.csv',dtype={'sensor':str})
        for _,g in m.groupby(['sensor','horizon']):
            self.assertEqual(g.n.nunique(),1)
            self.assertEqual(set(g.model),set(t.BASELINES+['selected']))
        self.assertEqual(set(m.sensor),set(t.FOCUS))

    def test_refined_same_rows_and_proxy_fallback(self):
        for h in t.HORIZONS:
            old=pd.read_csv(t.OUT/f'test_predictions_{h}d.csv',dtype={'sensor':str})
            new=pd.read_csv(r.OUT/f'refined_test_predictions_{h}d.csv',dtype={'sensor':str})
            joined=old[['sensor','origin_date','target_date','actual_depth_m']].merge(new,on=['sensor','origin_date','target_date'],validate='one_to_one')
            self.assertEqual(len(joined),len(old));np.testing.assert_allclose(joined.actual_depth_m_x,joined.actual_depth_m_y,atol=1e-8)
            proxy=new[new.sensor.isin(t.PROXIES)]
            self.assertTrue(proxy.refined_regression_model.eq('persistence').all())
            np.testing.assert_allclose(proxy.refined_q50,proxy.depth_now,atol=1e-8)
            self.assertTrue(new.refined_q10.le(new.refined_q50).all());self.assertTrue(new.refined_q50.le(new.refined_q90).all())

    def test_refined_inference_does_not_publish_stale(self):
        d=pd.read_csv(r.OUT/'refined_latest_forecast.csv',dtype={'sensor':str});s=d[d.forecast_status.eq('stale_origin')]
        self.assertEqual(len(s),2);self.assertTrue(s.q50.isna().all());self.assertTrue(s.stress_label.eq('unknown').all())
        fresh=d[d.forecast_status.eq('candidate_fresh_research_only')];self.assertTrue(fresh.q50.notna().all())
        self.assertTrue(fresh.model_version.eq('refined_telemetry_research_candidate').all())


if __name__=='__main__':unittest.main()
