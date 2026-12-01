import unittest

import numpy as np
import pandas as pd

from lake_v2_pipeline import features, make_pairs, read_clean, collect_history, ROOT, CUT


def sample():
    d = pd.DataFrame({"lake_id": ["samplelake"]*4,
                      "date": pd.to_datetime(["2024-01-01","2024-02-01","2024-03-01","2024-05-01"]),
                      "bod_mgl": [5.,10.,30.,12.], "lat": [13.]*4, "lon": [77.]*4,
                      "log_rainfall_mm": [1.,2.,999.,0.], "source": ["original_cleaned"]*4})
    d["log_bod_mgl"] = np.log10(d.bod_mgl)
    return d


class LakeForecastTests(unittest.TestCase):
    def test_target_chemistry_cannot_change_features(self):
        d = sample()
        a = make_pairs(d).iloc[1]
        d.loc[2, "bod_mgl"] = 1000.0
        d.loc[2, "log_bod_mgl"] = 3.0
        d.loc[2, "log_rainfall_mm"] = 1000.0
        b = make_pairs(d).iloc[1]
        self.assertEqual(a.date, b.date)
        self.assertEqual(a.recent_log_mean, b.recent_log_mean)
        self.assertEqual(a.lag_rainfall, b.lag_rainfall)
        self.assertNotEqual(a.target_log, b.target_log)

    def test_only_contiguous_months(self):
        pairs = make_pairs(sample())
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs.date.max(), pd.Timestamp('2024-03-01'))

    def test_future_history_rejected(self):
        with self.assertRaises(AssertionError):
            features(sample(), pd.Timestamp('2024-03-01'))

    def test_rolling_history_excludes_target(self):
        d = sample()
        feat = features(d.iloc[:2],pd.Timestamp('2024-03-01'))
        self.assertAlmostEqual(feat['hist_log_mean'],np.mean(np.log10([5,10])))
        self.assertEqual(feat['lag_rainfall'],2.)
        self.assertEqual(feat['recent_polluted_share'],.5)

    def test_historical_merge_disjoint_and_located(self):
        train = read_clean(ROOT/'inputs/lake_clean_train.csv')
        h, a, _, _ = collect_history(train, ROOT/'external')
        self.assertTrue((h.date < train.date.min()).all())
        self.assertTrue((a.distance_km <= 1).all())
        self.assertFalse(h.duplicated(['lake_id','date']).any())
        self.assertTrue(set(h.lake_id) <= set(train.lake_id))

    def test_saved_temporal_predictions_match_and_do_not_use_future(self):
        root = ROOT/'results'
        if not (root/'selected_regression_predictions.csv').exists():
            self.skipTest('Run pipeline first')
        a = pd.read_csv(root/'selected_regression_predictions.csv',parse_dates=['date','origin_date'])
        b = pd.read_csv(root/'selected_classification_predictions.csv',parse_dates=['date','origin_date'])
        self.assertEqual(len(a),618)
        self.assertTrue((a.origin_date < a.date).all())
        self.assertTrue((a.date >= CUT).all())
        pd.testing.assert_frame_equal(a[['lake_id','date','origin_date','actual_bod_mgl']],
                                      b[['lake_id','date','origin_date','actual_bod_mgl']])
        self.assertTrue(b.prob_polluted.between(0,1).all())


if __name__ == '__main__':
    unittest.main()
