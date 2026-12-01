"""Unit tests for the project-defined stress classifier and handoff integration."""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from src.models.groundwater.config import ClassifierConfig
from src.models.groundwater.handoff import build_handoff
from src.models.groundwater.stress import (
    HysteresisState,
    StressClassifier,
    classification_metrics,
    predictive_cdf,
    threshold_sensitivity,
)


def training_observations() -> pd.DataFrame:
    rows = []
    dates = pd.date_range("2010-01-05", periods=8, freq="YS")
    for i, date in enumerate(dates):
        rows.append({
            "station_id": "S1", "season": "Jan",
            "depth_to_water_m": float(i + 1), "obs_date": date,
        })
    dates2 = pd.date_range("2010-05-05", periods=8, freq="YS")
    for i, date in enumerate(dates2):
        rows.append({
            "station_id": "S2", "season": "May",
            "depth_to_water_m": float(10 + i), "obs_date": date,
        })
    return pd.DataFrame(rows)


def test_frame() -> pd.DataFrame:
    return pd.DataFrame({
        "station_id": ["S1", "S1", "S2", "S9"],
        "station_name": ["Well 1", "Well 1", "Well 2", "Unknown"],
        "origin_date": pd.to_datetime(["2021-01-05", "2021-05-05", "2021-05-05", "2021-05-05"]),
        "target_date": pd.to_datetime(["2021-05-05", "2021-08-05", "2021-08-05", "2021-08-05"]),
        "season": ["May", "Aug", "Aug", "Aug"],
        "target_season": ["May", "Aug", "Aug", "Aug"],
        "origin_season": ["Jan", "May", "May", "May"],
        "depth_now": [2.0, 8.0, 12.0, 4.0],
        "depth_now_m": [2.0, 8.0, 12.0, 4.0],
        "q10": [1.0, 12.0, 12.0, 1.0],
        "q50": [2.0, 13.0, 13.0, 2.0],
        "q90": [3.0, 14.0, 14.0, 3.0],
        "forecast_horizon_days": [120, 120, 120, 120],
        "target_depth_m": [2.0, 13.0, 13.0, 2.0],
    })


class ClassifierTests(unittest.TestCase):
    def test_thresholds_use_only_training_period(self) -> None:
        obs = training_observations()
        # Add a huge future observation.  It must not change the thresholds.
        future = pd.DataFrame({
            "station_id": ["S1"], "season": ["Jan"],
            "depth_to_water_m": [999.0],
            "obs_date": [pd.Timestamp("2025-01-05")],
        })
        clf1 = StressClassifier(ClassifierConfig(min_train_observations=4)).fit(
            obs, training_end="2020-12-31"
        )
        clf2 = StressClassifier(ClassifierConfig(min_train_observations=4)).fit(
            pd.concat([obs, future], ignore_index=True), training_end="2020-12-31"
        )
        self.assertEqual(clf1.thresholds_, clf2.thresholds_)
        self.assertEqual(clf1.training_end_, pd.Timestamp("2020-12-31"))

    def test_unknown_station_and_season_return_unknown(self) -> None:
        clf = StressClassifier(ClassifierConfig(min_train_observations=4)).fit(
            training_observations(), training_end="2020-12-31"
        )
        unknown_station = clf.classify("S9", "Jan", 1, 2, 3, 2)
        unknown_season = clf.classify("S1", "Nov", 1, 2, 3, 2)
        self.assertEqual(unknown_station.label, "unknown")
        self.assertEqual(unknown_season.label, "unknown")

    def test_probability_classification(self) -> None:
        clf = StressClassifier(ClassifierConfig(min_train_observations=4)).fit(
            training_observations(), training_end="2020-12-31"
        )
        low = clf.classify("S1", "Jan", 0.5, 1.0, 1.5, 1.0)
        high = clf.classify("S1", "Jan", 20.0, 25.0, 30.0, 1.0)
        self.assertEqual(low.label, "safe")
        self.assertEqual(high.label, "critical")
        self.assertGreater(high.p_critical, 0.5)

    def test_predictive_cdf_is_monotonic(self) -> None:
        values = [predictive_cdf(x, 5.0, 10.0, 15.0)
                  for x in np.linspace(0, 20, 50)]
        self.assertTrue(all(b >= a for a, b in zip(values, values[1:])))
        self.assertAlmostEqual(predictive_cdf(10.0, 5.0, 10.0, 15.0), 0.5, places=6)

    def test_hysteresis_delays_demotion(self) -> None:
        state = HysteresisState()
        self.assertEqual(state.update("critical", promote_steps=1, demote_steps=2), "critical")
        self.assertEqual(state.update("safe", promote_steps=1, demote_steps=2), "critical")
        self.assertEqual(state.update("safe", promote_steps=1, demote_steps=2), "safe")

    def test_unknown_label_resets_hysteresis(self) -> None:
        state = HysteresisState()
        state.update("critical")
        self.assertEqual(state.update("unknown"), "unknown")

    def test_classify_frame_and_metrics(self) -> None:
        clf = StressClassifier(ClassifierConfig(min_train_observations=4)).fit(
            training_observations(), training_end="2020-12-31"
        )
        frame = test_frame()
        frame["horizon_days"] = frame["forecast_horizon_days"]
        handoff = build_handoff(frame, "test")
        classified = clf.classify_frame(handoff, use_hysteresis=False,
                                        season_col="season")
        self.assertIn("forecast_label", classified.columns)
        self.assertIn("p_critical", classified.columns)
        # S9 has no threshold -> unknown.
        self.assertEqual(
            classified.loc[classified["station_id"] == "S9", "forecast_label"].iloc[0],
            "unknown",
        )
        eval_frame = frame.copy()
        labels = classified[["station_id", "target_date", "forecast_label",
                             "forecast_label_raw"]].copy()
        labels["target_date"] = pd.to_datetime(labels["target_date"])
        eval_frame = eval_frame.merge(labels, on=["station_id", "target_date"],
                                      how="left", validate="one_to_one")
        eval_frame["actual_label"] = ["watch", "critical", "critical", "safe"]
        eval_frame["persistence_label"] = ["watch", "critical", "critical", "safe"]
        metrics = classification_metrics(eval_frame)
        self.assertEqual(metrics["n_known_actual"], 4)
        self.assertIn("precision", metrics["forecast_raw"])

    def test_threshold_sensitivity_changes_thresholds(self) -> None:
        clf1 = StressClassifier(ClassifierConfig(watch_percentile=70,
                                                critical_percentile=85,
                                                min_train_observations=4)).fit(
            training_observations(), training_end="2020-12-31"
        )
        clf2 = StressClassifier(ClassifierConfig(watch_percentile=80,
                                                critical_percentile=95,
                                                min_train_observations=4)).fit(
            training_observations(), training_end="2020-12-31"
        )
        t1 = clf1.thresholds_[("S1", "Jan")]
        t2 = clf2.thresholds_[("S1", "Jan")]
        self.assertGreaterEqual(t2.critical_m, t1.critical_m)
        self.assertGreaterEqual(t2.watch_m, t1.watch_m)

    def test_gap_aware_hysteresis_resets_after_long_gap(self) -> None:
        frame = pd.DataFrame({
            "station_id": ["S1", "S1", "S1"],
            "station_name": ["Well 1"] * 3,
            "origin_date": pd.to_datetime(["2021-01-05", "2022-06-01", "2022-09-01"]),
            "season": ["Jan", "Jan", "Jan"],
            "depth_now": [2.0, 2.0, 2.0],
            "q10": [20.0, 0.5, 0.5],
            "q50": [25.0, 1.0, 1.0],
            "q90": [30.0, 1.5, 1.5],
            "forecast_horizon_days": [120, 120, 92],
        })
        base = StressClassifier(ClassifierConfig(
            min_train_observations=4, hysteresis_max_gap_days=None,
        )).fit(training_observations(), training_end="2020-12-31")
        gap_aware = StressClassifier(ClassifierConfig(
            min_train_observations=4, hysteresis_max_gap_days=400,
        )).fit(training_observations(), training_end="2020-12-31")
        no_reset = base.classify_frame(frame, use_hysteresis=True)
        reset = gap_aware.classify_frame(frame, use_hysteresis=True)
        self.assertEqual(no_reset["forecast_label"].iloc[0], "critical")
        # Without a reset the first safe forecast is still pending (critical),
        # whereas the 512-day gap resets the state and demotes immediately.
        self.assertEqual(no_reset["forecast_label"].iloc[1], "critical")
        self.assertEqual(reset["forecast_label"].iloc[1], "safe")

    def test_sensitivity_table_runs(self) -> None:
        frame = test_frame()
        table = threshold_sensitivity(
            training_observations(), frame,
            pairs=((70, 85), (75, 90)), min_train_observations=4,
            training_end="2020-12-31",
        )
        self.assertEqual(len(table), 2)
        self.assertTrue((table["n_threshold_groups"] > 0).all())


if __name__ == "__main__":
    unittest.main()
