import json
import unittest
import pandas as pd
from bbox_audit import OUT,in_box
from source_dates import parse_nwdp_dates


class BoundingBoxTests(unittest.TestCase):
    def test_mixed_dates(self):
        x=parse_nwdp_dates(pd.Series(['2025-09-01 00:00:00','01-09-2025 00:00','2024-08-05 06:00:00','05-08-2024 06:00']))
        self.assertEqual(x.iloc[0],pd.Timestamp('2025-09-01'))
        self.assertEqual(x.iloc[0],x.iloc[1]);self.assertEqual(x.iloc[2],x.iloc[3]);self.assertEqual(x.iloc[2],pd.Timestamp('2024-08-05 06:00'))

    def test_exact_box_all_networks(self):
        for n in ['cgwb_quarterly','cgwb_six_hourly','kgwa_manual_monthly','kgwa_six_hourly']:
            d=pd.read_csv(OUT/f'{n}_coordinate_box.csv');self.assertTrue(in_box(d).all())

    def test_strong_same_id_and_sign_evidence(self):
        a=json.loads((OUT/'audit.json').read_text());x=a['direct_original_id_matches'][0]
        self.assertEqual(x['original_id'],'124510077304001');self.assertEqual(x['valid_rows'],948);self.assertEqual(x['distance_km'],0.)
        s=a['cross_network_overlap'][0];self.assertEqual(s['overlap_days'],49);self.assertLess(s['mean_abs_difference_m'],.03)

    def test_no_fabricated_depth_or_merge(self):
        d=pd.read_csv(OUT/'cgwb_telemetry_candidate_depths.csv');self.assertEqual(len(d),5860);self.assertTrue(d.reported_value_m.lt(0).all());self.assertTrue(d.candidate_depth_m.eq(-d.reported_value_m).all());self.assertTrue(d.use.str.contains('not_merged').all())

    def test_no_false_exact_continuations(self):
        d=pd.read_csv(OUT/'kengeri_hejjala_nearby_newer_candidates.csv');self.assertTrue(d.distance_km.gt(.5).all())


if __name__=='__main__':unittest.main()
