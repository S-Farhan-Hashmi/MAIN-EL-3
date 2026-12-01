import json,unittest
from pathlib import Path
import pandas as pd

ROOT=Path(__file__).resolve().parent;OUT=ROOT/'results';BASE=ROOT.parent

class LakeUpgradeTests(unittest.TestCase):
    def test_audited_data_and_routing(self):
        s=json.loads((OUT/'summary.json').read_text(encoding='utf8'));d=pd.read_csv(OUT/'measured_training_v4.csv');old=pd.read_csv(BASE/'lake_v3/data/v3_model_ready_observations.csv');self.assertEqual(len(d),5557);self.assertEqual(d.lake_id.nunique(),135);self.assertEqual(s['data']['added_rows'],1309)
        self.assertFalse(d.duplicated(['lake_id','date']).any());self.assertTrue(d.bod_mgl.gt(0).all());self.assertEqual(d.date.max(),'2026-07-01')
        x=d.merge(old[['lake_id','date','bod_mgl']],on=['lake_id','date'],validate='one_to_one',suffixes=('_new','_old'));self.assertEqual(len(x),len(old));self.assertTrue(x.bod_mgl_new.eq(x.bod_mgl_old).all())
        forecasts=pd.read_csv(OUT/'recommended_forecasts.csv');prior=pd.read_csv(BASE/'lake_hybrid/results/next_month_forecast_hybrid.csv');self.assertEqual(set(forecasts.lake_id),set(prior.lake_id));self.assertEqual(forecasts.pred_bod_mgl.fillna(-1).tolist(),prior.pred_bod_mgl.fillna(-1).tolist());self.assertEqual(forecasts.prob_polluted.fillna(-1).tolist(),prior.prob_polluted.fillna(-1).tolist())
        self.assertTrue(forecasts.loc[forecasts.lake_id.eq('byramangalatank_cpcb'),'pred_bod_mgl'].isna().all());self.assertEqual(sum(z['july']['previous_bod']['n'] for z in s['temporal']),98)
    def test_spatial_estimate_scope(self):
        s=json.loads((OUT/'summary.json').read_text(encoding='utf8'));m=pd.read_csv(OUT/'corridor_spatial_estimates.csv');self.assertEqual(len(m),21);self.assertEqual(m.watershed_id.nunique(),8);self.assertEqual((~m.observed_training_site).sum(),2);self.assertEqual(len(m[m.asset_id.eq('byramangalatank_cpcb')]),0)
        self.assertTrue(m.date.eq('2026-11-01').all());self.assertTrue(m.status.eq('spatial_research_estimate_not_observed').all());self.assertTrue(m.pred_bod_mgl.gt(0).all());self.assertTrue(s['spatial']['promoted']);self.assertLess(s['spatial']['holdout']['corridor']['candidate']['mae_mgl'],s['spatial']['holdout']['corridor']['previous']['mae_mgl'])

if __name__=='__main__':unittest.main()
