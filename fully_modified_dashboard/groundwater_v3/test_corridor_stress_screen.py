import unittest
from build_corridor_stress_screen import build, percentile, rainfall_class


class CorridorScreenTests(unittest.TestCase):
    def test_percentiles_and_rule(self):
        self.assertEqual(percentile(0,[1,2,3,4]),0)
        self.assertEqual(percentile(2,[1,2,3,4]),37.5)
        self.assertEqual(rainfall_class(10,10),'elevated')
        self.assertEqual(rainfall_class(11,0),'watch')
        self.assertEqual(rainfall_class(25,40),'watch')
        self.assertEqual(rainfall_class(26,26),'no_deficit_flag')

    def test_snapshot_coverage_and_evidence(self):
        s=build();z=s['zones']
        self.assertEqual(len(z),18)
        self.assertEqual(s['rainfall_through'],'2026-10-31')
        self.assertEqual(s['counts']['direct_based'],2)
        self.assertEqual(s['counts']['rainfall_based'],16)
        self.assertEqual(s['counts']['elevated'],4)
        self.assertTrue(all(v['reference_years']==30 and v['official_stress']=='unknown' for v in z.values()))
        for v in z.values():
            self.assertLessEqual(v['grid_distance_km'],8)
            if v['basis']=='observed_local_depth':self.assertGreater(v['qualified_sensors'],0)
            else:self.assertEqual(v['class'],v['rainfall_class'])
        self.assertEqual(z['05-ARK-VV-05']['uncertain_sensors'],1)
        self.assertEqual(z['05-ARK-VV-05']['basis'],'rainfall_proxy')


if __name__=='__main__':unittest.main()
