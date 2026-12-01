import json
import unittest
import numpy as np
import pandas as pd
from audit_final_sources import OUT,DATA,RAW


class FinalSourceTests(unittest.TestCase):
    def test_duplicate_nwdp_snapshots(self):
        m=json.loads((OUT/'source_manifest.json').read_text())
        for s in m['user_resources'][:2]:
            self.assertTrue(s['already_used_snapshot']);self.assertEqual(s['sha256'],s['existing_sha256'])

    def test_exact_box_atlas_and_derived_compilation(self):
        a=pd.read_csv(RAW/'living_atlas_coordinate_box_raw.csv')
        self.assertEqual(len(a),245);self.assertTrue(a.lat.between(12.74,12.95).all());self.assertTrue(a['long'].between(77.30,77.55).all());self.assertTrue(a.objectid.is_unique)
        d=pd.read_csv(OUT/'acrekey_exact_box_overlap.csv');self.assertEqual(len(d),4);self.assertTrue(d.matches_atlas.all())

    def test_cross_well_mismatch_and_quality_labels(self):
        a=pd.read_csv(OUT/'atlas_round_overlap_audit.csv',dtype={'station_id':str,'nearby_other_exact_value_ids':str})
        self.assertEqual(a.status.eq('same_round_exact_or_rounded').sum(),225)
        bad=a[a.status.eq('possible_cross_station_misassignment')]
        self.assertEqual(len(bad),2);self.assertTrue(bad.atlas_name.eq('Bang Uni Ars Us').all());self.assertTrue(bad.nearby_other_exact_value_ids.eq('124510077304001').all())
        n=pd.read_csv(OUT/'atlas_new_round_candidates.csv',dtype={'station_id':str});approved=n[n.disposition.eq('source_qualified_provisional_seasonal_reference')]
        self.assertEqual(len(approved),16);self.assertFalse(approved.atlas_name.eq('Bang Uni Ars Us').any())

    def test_2025_only_corroborated_suggaunahalli(self):
        n=pd.read_csv(OUT/'atlas_new_round_candidates.csv',parse_dates=['round_date'],dtype={'station_id':str});z=n[n.round_date.dt.year.eq(2025)]
        self.assertEqual(len(z),2);self.assertTrue(z.station_id.eq('124800077192001').all());np.testing.assert_allclose(z.atlas_depth_m,[8.24,8.35])

    def test_original_hybrid_not_retrained(self):
        old=pd.read_csv(DATA/'original_v2_regression_test.csv');self.assertEqual(len(old),47)
        original=pd.read_csv(DATA/'original_groundwater_observations.csv');self.assertEqual(len(original),440)
        a=pd.read_csv(OUT/'new_round_frozen_evaluation.csv',parse_dates=['origin_date','target_date'],dtype={'station_id':str});self.assertEqual(len(a),5)
        self.assertTrue(a.origin_date.lt(a.target_date).all());self.assertTrue(a.target_date_basis.eq('published_season_round_not_exact_acquisition_day').all())
        self.assertFalse(a.station_id.eq('124510077305001').any())

    def test_original_v2_reproduction_and_extra_stress(self):
        r=json.loads((OUT/'v2_reconstruction_check.json').read_text());self.assertTrue(r['verified']);self.assertLess(r['max_abs_difference'],1e-6)
        s=pd.read_csv(OUT/'new_round_stress_metrics.csv').iloc[0];self.assertEqual(s.n,5);self.assertEqual(s.actual_critical,4)
        self.assertEqual(s.tp,3);self.assertEqual(s.fp,0);self.assertEqual(s.fn,1)


if __name__=='__main__':unittest.main()
