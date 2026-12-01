import json
import unittest
import numpy as np
import pandas as pd
from prepare_groundwater import ROOT,OUT,local
from monthly_pilot import features,thresholds


class DataAndPilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.q=pd.read_csv(OUT/'quarterly_observations.csv',parse_dates=['date'])
        cls.m=pd.read_csv(OUT/'kgwa_monthly_observations.csv',parse_dates=['date'],dtype={'code':str})
        cls.t=pd.read_csv(OUT/'kgwa_telemetry_monthly_observations.csv',parse_dates=['date'])
        cls.p=pd.read_csv(ROOT/'pilot_results/monthly_forecast_pairs.csv',parse_dates=['date','origin_date'])
        cls.metrics=pd.read_csv(ROOT/'pilot_results/test_metrics_2025_2026.csv')

    def test_original_observations_preserved(self):
        o=pd.read_csv(OUT/'original_groundwater_observations.csv',dtype={'station_id':str},parse_dates=['date'])
        matched=self.q.merge(o,on=['station_id','date'],validate='one_to_one',suffixes=('_new','_old'))
        self.assertEqual(len(matched),440)
        np.testing.assert_allclose(matched.depth_to_water_m_new,matched.depth_to_water_m_old,atol=.005)

    def test_all_source_networks_separate(self):
        ids=[set(d.station_id) for d in [self.q,self.m,self.t]]
        self.assertFalse(ids[0]&ids[1] or ids[1]&ids[2] or ids[0]&ids[2])
        for d in [self.q,self.m,self.t]:
            self.assertFalse(d.duplicated(['station_id','date']).any())
            self.assertTrue(d.depth_to_water_m.ge(0).all())
            self.assertTrue(local(d).all())

    def test_source_audit(self):
        a=json.loads((OUT/'data_audit.json').read_text())
        self.assertEqual(a['quarterly']['overlapping_original_records'],363)
        self.assertEqual(a['quarterly']['additional_official_original_records'],0)
        self.assertEqual(a['state_monthly']['valid'],len(self.m))
        self.assertEqual(a['telemetry']['qualified_months'],len(self.t))

    def test_ambiguous_basin_not_in_state_pool(self):
        self.assertNotIn('011112',set(self.m.code))
        self.assertNotIn('kgwa_telemetry_011112',set(self.t.station_id))

    def test_telemetry_coverage(self):
        self.assertTrue(self.t.n_days.ge(10).all())
        self.assertTrue(self.t.day_span.ge(20).all())
        self.assertTrue(self.t.date.lt('2026-11-01').all())

    def test_causal_monthly_pairs(self):
        self.assertTrue((self.p.date-self.p.origin_date).dt.days.between(28,31).all())
        self.assertTrue(self.p.origin_date.lt(self.p.date).all())
        self.assertFalse(self.p.duplicated(['station_id','date']).any())
        row=self.p[self.p.actual_critical.notna()].iloc[-1]
        h=self.m[self.m.station_id.eq(row.station_id)&self.m.date.le(row.origin_date)]
        f=features(h,row.date)
        self.assertAlmostEqual(f['critical_threshold'],row.critical_threshold)
        self.assertAlmostEqual(f['depth_now'],row.depth_now)

    def test_unknown_when_insufficient_history(self):
        g=self.m[self.m.station_id.eq(self.m.station_id.iloc[0])].sort_values('date').head(5)
        watch,crit,reason=thresholds(g,g.date.max()+pd.offsets.MonthBegin(1))
        self.assertTrue(np.isnan(watch) and np.isnan(crit))
        self.assertEqual(reason,'unknown_insufficient_station_history')

    def test_holdout_not_used_for_selection(self):
        a=json.loads((ROOT/'pilot_results/pilot_audit.json').read_text())
        self.assertEqual(a['test'],int(self.p.date.ge('2025-01-01').sum()))
        preds=pd.read_csv(ROOT/'pilot_results/test_predictions_2025_2026.csv',parse_dates=['date'])
        self.assertTrue(preds.date.ge('2025-01-01').all())
        self.assertEqual(len(preds),252)
        self.assertEqual(preds.stress_label.eq('unknown').sum(),6)


if __name__=='__main__':unittest.main()
