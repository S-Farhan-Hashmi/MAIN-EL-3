"""Unit tests for data validation, leakage prevention, model and handoff behaviour.

Run from the repository root:

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import unittest

import numpy as np
import pandas as pd

from src.models.groundwater.config import ModelConfig, SplitConfig
from src.models.groundwater.data import (
    DataValidationError,
    add_all_history_features,
    add_rainfall_features,
    build_latest_origin_rows,
    build_transitions,
    split_by_target_date,
    validate_rainfall,
    validate_tidy,
)
from src.models.groundwater.baselines import add_baseline_predictions
from src.models.groundwater.evaluation import (
    paired_bootstrap_difference,
    wilson_interval,
)
from src.models.groundwater.features import FeatureEncoder
from src.models.groundwater.handoff import build_handoff, validate_handoff
from src.models.groundwater.model import (
    ConformalCalibrator,
    QuantileForecaster,
    interval_metrics,
    sort_quantiles,
)


def synthetic_tidy() -> pd.DataFrame:
    return pd.DataFrame({
        "station_id": ["001234", "001234", "009999"],
        "station_name": ["Well A", "Well A", "Well B"],
        "lat": [12.8, 12.8, 12.9],
        "lon": [77.4, 77.4, 77.5],
        "well_type": ["Dug Well", "Dug Well", "Bore Well"],
        "date": ["2020-01-05", "2020-05-05", "2020-08-05"],
        "depth_to_water_m": [10.0, 11.0, 8.0],
        "source": ["test"] * 3,
        "is_imputed": [False, False, False],
    })


def synthetic_panel() -> pd.DataFrame:
    dates = pd.to_datetime([
        "2019-01-05", "2019-05-05", "2019-08-05",
        "2019-11-05", "2020-01-05", "2020-05-05",
    ])
    return pd.DataFrame({
        "station_id": ["S1"] * len(dates),
        "station_name": ["Synthetic Well"] * len(dates),
        "well_type": ["Dug Well"] * len(dates),
        "lat": [12.8] * len(dates),
        "lon": [77.4] * len(dates),
        "year": dates.year,
        "season": ["Jan", "May", "Aug", "Nov", "Jan", "May"],
        "depth_to_water_m": [10.0, 11.0, 12.0, 11.0, 10.0, 9.0],
        "obs_date": dates,
    })


def synthetic_rain(extra_months: int = 0) -> pd.DataFrame:
    periods = pd.period_range("2018-01", "2020-06", freq="M")
    if extra_months:
        periods = periods.append(pd.period_range("2020-07", periods=extra_months, freq="M"))
    rows = []
    for p in periods:
        rows.append({
            "station_id": "S1",
            "station_name": "Synthetic Well",
            "lat": 12.8,
            "lon": 77.4,
            "year": p.year,
            "month": p.month,
            "rainfall_mm": 10.0,
            "source": "synthetic test",
            "is_imputed": False,
            "is_valid": True,
        })
    return pd.DataFrame(rows)


class DataValidationTests(unittest.TestCase):
    def test_duplicate_observation_dates_raise_clear_error(self) -> None:
        df = synthetic_tidy()
        df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        with self.assertRaisesRegex(DataValidationError, "duplicate station/date"):
            validate_tidy(df)

    def test_missing_required_columns_raise_clear_error(self) -> None:
        df = synthetic_tidy().drop(columns=["depth_to_water_m"])
        with self.assertRaisesRegex(DataValidationError, "missing required columns"):
            validate_tidy(df)
        rain = synthetic_rain().drop(columns=["rainfall_mm"])
        with self.assertRaisesRegex(DataValidationError, "missing required columns"):
            validate_rainfall(rain)

    def test_station_ids_remain_strings(self) -> None:
        validated = validate_tidy(synthetic_tidy())
        self.assertEqual(validated["station_id"].tolist()[:2], ["001234", "001234"])
        self.assertTrue(all(isinstance(v, str) for v in validated["station_id"]))
        self.assertNotEqual(validated["station_id"].iloc[0], 1234)

    def test_numerically_coerced_station_id_is_rejected(self) -> None:
        df = synthetic_tidy()
        df["station_id"] = ["123.0", "123.0", "456.0"]
        with self.assertRaisesRegex(DataValidationError, "numerically coerced"):
            validate_tidy(df)

    def test_suspect_jump_is_flagged_not_dropped(self) -> None:
        panel = synthetic_panel()
        panel.loc[3, "depth_to_water_m"] = 25.0  # +13 m jump
        transitions = build_transitions(panel)
        origin = transitions[(transitions["obs_date"] == pd.Timestamp("2019-08-05"))].iloc[0]
        self.assertTrue(bool(origin["suspect_jump_target"]))
        self.assertAlmostEqual(float(origin["target_change_m"]), 13.0)


class LeakageTests(unittest.TestCase):
    def test_future_data_cannot_affect_earlier_origin_features(self) -> None:
        panel = synthetic_panel()
        rain = synthetic_rain()
        before = add_rainfall_features(build_transitions(panel), rain)
        origin_before = before[before["obs_date"] == pd.Timestamp("2019-08-05")].iloc[0]
        features_before = {
            c: origin_before[c] for c in [
                "depth_now_m", "prev_depth_m", "depth_change_1_m",
                "rainfall_prev_1m_mm", "rainfall_prev_3m_mm",
                "rainfall_prev_6m_mm", "rainfall_prev_12m_mm",
            ]
        }

        future_panel = pd.concat([
            panel,
            pd.DataFrame({
                "station_id": ["S1"], "station_name": ["Synthetic Well"],
                "well_type": ["Dug Well"], "lat": [12.8], "lon": [77.4],
                "year": [2020], "season": ["Aug"], "depth_to_water_m": [99.0],
                "obs_date": [pd.Timestamp("2020-08-05")],
            }),
        ], ignore_index=True)
        future_rain = pd.concat([
            rain,
            pd.DataFrame({
                "station_id": ["S1", "S1"], "station_name": ["Synthetic Well", "Synthetic Well"],
                "lat": [12.8, 12.8], "lon": [77.4, 77.4],
                "year": [2020, 2020],
                "month": [7, 8],
                "rainfall_mm": [9999.0, 9999.0],
                "source": ["synthetic test"] * 2,
                "is_imputed": [False] * 2, "is_valid": [True] * 2,
            }),
        ], ignore_index=True)
        after = add_rainfall_features(build_transitions(future_panel), future_rain)
        origin_after = after[after["obs_date"] == pd.Timestamp("2019-08-05")].iloc[0]
        for col, value in features_before.items():
            self.assertTrue(pd.isna(value) and pd.isna(origin_after[col])
                            or float(value) == float(origin_after[col]),
                            msg=f"future data changed {col}")

    def test_rainfall_cutoff_excludes_origin_month(self) -> None:
        panel = synthetic_panel()
        rain = synthetic_rain()
        rain.loc[(rain["year"] == 2019) & (rain["month"] == 7), "rainfall_mm"] = 10.0
        rain.loc[(rain["year"] == 2019) & (rain["month"] == 8), "rainfall_mm"] = 9999.0
        transitions = add_rainfall_features(build_transitions(panel), rain)
        origin = transitions[transitions["obs_date"] == pd.Timestamp("2019-08-05")].iloc[0]
        self.assertAlmostEqual(float(origin["rainfall_prev_1m_mm"]), 10.0)

    def test_temporal_split_and_gap_are_respected(self) -> None:
        df = pd.DataFrame({
            "station_id": ["S1"] * 6,
            "target_date": pd.to_datetime([
                "2017-06-01", "2017-11-01", "2018-02-01",
                "2018-11-01", "2020-11-01", "2021-02-01",
            ]),
        })
        split = split_by_target_date(
            df,
            SplitConfig(train_end="2017-12-31", calib_start="2018-01-01",
                        calib_end="2020-12-31", test_start="2021-01-01",
                        min_gap_days=30),
        )
        self.assertEqual(len(split.train), 2)
        self.assertEqual(len(split.calibration), 3)
        self.assertEqual(len(split.test), 1)
        self.assertLess(split.train["target_date"].max(),
                        split.calibration["target_date"].min())
        self.assertLess(split.calibration["target_date"].max(),
                        split.test["target_date"].min())
        self.assertGreaterEqual(split.summary["gap_train_to_calibration_days"], 30)

    def test_split_rejects_insufficient_gap(self) -> None:
        df = pd.DataFrame({
            "station_id": ["S1"] * 3,
            "target_date": pd.to_datetime(["2017-12-20", "2018-01-02", "2021-01-02"]),
        })
        with self.assertRaisesRegex(DataValidationError, "gap"):
            split_by_target_date(
                df,
                SplitConfig(train_end="2017-12-31", calib_start="2018-01-01",
                            calib_end="2020-12-31", test_start="2021-01-01",
                            min_gap_days=30),
            )


class ModelTests(unittest.TestCase):
    def test_quantiles_are_sorted_and_non_negative(self) -> None:
        rng = np.random.default_rng(42)
        n = 60
        X = pd.DataFrame({
            "depth_now_m": rng.uniform(1, 20, n),
            "prev_depth_m": rng.uniform(1, 20, n),
            "depth_change_1_m": rng.normal(0, 1, n),
            "depth_change_2_m": rng.normal(0, 1, n),
            "days_since_prev_obs": rng.integers(30, 200, n),
            "origin_month": rng.integers(1, 13, n),
            "rainfall_prev_1m_mm": rng.uniform(0, 100, n),
            "rainfall_prev_3m_mm": rng.uniform(0, 300, n),
            "rainfall_prev_6m_mm": rng.uniform(0, 600, n),
            "rainfall_prev_12m_mm": rng.uniform(0, 1200, n),
            "rainfall_12m_coverage_months": np.full(n, 12),
        })
        y = rng.normal(0, 2, n)
        model = QuantileForecaster(ModelConfig(max_iter=30, min_training_rows=20)).fit(X, y)
        pred = model.predict_depth(X, X["depth_now_m"])
        self.assertTrue((pred["q10"] <= pred["q50"]).all())
        self.assertTrue((pred["q50"] <= pred["q90"]).all())
        self.assertTrue((pred[["q10", "q50", "q90"]] >= 0).all().all())

    def test_conformal_calibrator_maintains_order(self) -> None:
        rng = np.random.default_rng(7)
        y = rng.normal(10, 3, 40)
        q10 = y - rng.uniform(0, 3, 40)
        q90 = y + rng.uniform(0, 3, 40)
        cal = ConformalCalibrator(alpha=0.2).fit(q10, q90, y, min_rows=10)
        low, mid, high = cal.apply(q10, y, q90)
        self.assertTrue((low <= mid).all() and (mid <= high).all())
        self.assertEqual(cal.n_calibration_, 40)

    def test_feature_encoder_never_selects_target(self) -> None:
        n = 20
        df = pd.DataFrame({
            "station_id": ["S1"] * n,
            "well_type": ["Dug Well"] * n,
            "origin_season": ["Jan"] * n,
            "nominal_next_season": ["May"] * n,
            "depth_now_m": np.linspace(1, 10, n),
            "prev_depth_m": np.linspace(1, 10, n),
            "depth_change_1_m": np.zeros(n),
            "depth_change_2_m": np.zeros(n),
            "days_since_prev_obs": np.full(n, 90),
            "origin_month": np.full(n, 1),
            "rainfall_prev_1m_mm": np.zeros(n),
            "rainfall_prev_3m_mm": np.zeros(n),
            "rainfall_prev_6m_mm": np.zeros(n),
            "rainfall_prev_12m_mm": np.zeros(n),
            "rainfall_12m_coverage_months": np.full(n, 12),
            "station_hist_mean_depth_m": np.linspace(1, 10, n),
            "next_season_hist_mean_depth_m": np.linspace(1, 10, n),
            "depth_anomaly_vs_next_season_m": np.zeros(n),
            "depth_percentile_next_season": np.full(n, 0.5),
            "depth_trend_last4_m_per_year": np.zeros(n),
            "seasonal_change_hist_m": np.zeros(n),
            "rainfall_prev_3m_anomaly_mm": np.zeros(n),
            "rainfall_prev_12m_anomaly_mm": np.zeros(n),
            "rainfall_prev_3m_z": np.zeros(n),
            "target_change_m": np.arange(n, dtype=float),
        })
        enc = FeatureEncoder().fit(df)
        X = enc.transform(df)
        self.assertNotIn("target_change_m", X.columns)
        self.assertFalse(any("target" in c for c in X.columns))

    def test_handoff_schema_and_no_station_as_watershed(self) -> None:
        pred = pd.DataFrame({
            "station_id": ["001234"],
            "station_name": ["Well A"],
            "origin_date": pd.to_datetime(["2020-01-05"]),
            "target_date": pd.to_datetime(["2020-05-05"]),
            "target_season": ["May"],
            "origin_season": ["Jan"],
            "depth_now_m": [10.0],
            "q10": [9.0],
            "q50": [11.0],
            "q90": [13.0],
            "horizon_days": [121],
            "target_date_basis": ["nominal"],
            "horizon_basis": ["nominal"],
        })
        handoff = build_handoff(pred, "test", nominal_coverage=0.8)
        validate_handoff(handoff)
        self.assertTrue(handoff["watershed_id"].isna().all())
        self.assertEqual(handoff["spatial_unit_id"].iloc[0], "001234")
        self.assertAlmostEqual(float(handoff["horizon_weeks"].iloc[0]), 121 / 7)
        self.assertNotIn("target_depth_m", handoff.columns)
        self.assertEqual(handoff["target_date_basis"].iloc[0], "nominal")
        self.assertEqual(handoff["horizon_basis"].iloc[0], "nominal")
        self.assertEqual(handoff["forecast_status"].iloc[0], "retrospective_evaluation")

    def test_handoff_marks_stale_and_current_origins(self) -> None:
        pred = pd.DataFrame({
            "station_id": ["001234", "005678"],
            "station_name": ["Well A", "Well B"],
            "origin_date": pd.to_datetime(["2019-01-05", "2023-12-20"]),
            "target_date": pd.to_datetime(["2019-05-05", "2024-01-20"]),
            "target_season": ["May", "Jan"],
            "origin_season": ["Jan", "Nov"],
            "depth_now_m": [10.0, 12.0],
            "q10": [9.0, 11.0], "q50": [11.0, 13.0], "q90": [13.0, 15.0],
            "horizon_days": [120, 31],
            "origin_age_days": [1800, 10],
            "stale_origin": [True, False],
            "target_date_basis": ["nominal", "nominal"],
            "horizon_basis": ["nominal", "nominal"],
        })
        handoff = build_handoff(pred, "test", as_of="2023-12-30")
        self.assertEqual(handoff["forecast_status"].iloc[0], "stale_origin")
        self.assertEqual(handoff["forecast_status"].iloc[1], "current")
        self.assertTrue(bool(handoff["stale_origin"].iloc[0]))
        self.assertAlmostEqual(float(handoff["origin_age_days"].iloc[0]), 1800.0)

    def test_handoff_rejects_station_as_watershed(self) -> None:
        pred = pd.DataFrame({
            "station_id": ["001234"], "station_name": ["Well A"],
            "origin_date": pd.to_datetime(["2020-01-05"]),
            "target_date": pd.to_datetime(["2020-05-05"]),
            "target_season": ["May"], "origin_season": ["Jan"],
            "depth_now_m": [10.0], "q10": [9.0], "q50": [11.0],
            "q90": [13.0], "horizon_days": [121],
        })
        handoff = build_handoff(pred, "test")
        handoff["watershed_id"] = handoff["station_id"]
        with self.assertRaisesRegex(Exception, "watershed_id"):
            validate_handoff(handoff)


class BaselineAndUncertaintyTests(unittest.TestCase):
    def test_baselines_are_origin_time_and_include_nominal_drift(self) -> None:
        train = pd.DataFrame({
            "station_id": ["S1"] * 6,
            "origin_season": ["Jan", "May", "Aug", "Nov", "Jan", "May"],
            "target_season": ["May", "Aug", "Nov", "Jan", "May", "Aug"],
            "depth_now_m": [10.0, 11.0, 12.0, 11.0, 10.0, 9.0],
            "target_depth_m": [11.0, 12.0, 11.0, 10.0, 11.0, 10.0],
            "target_change_m": [1.0, 1.0, -1.0, -1.0, 1.0, 1.0],
        })
        pred = train.iloc[[0]].copy().assign(origin_date=pd.Timestamp("2020-01-05"))
        out = add_baseline_predictions(pred, train)
        self.assertIn("drift_nominal_season_depth_m", out.columns)
        self.assertIn("seasonal_naive_depth_m", out.columns)
        self.assertAlmostEqual(
            float(out["persistence_depth_m"].iloc[0]),
            float(pred["depth_now_m"].iloc[0]),
        )
        # January->May drift in training is +1 m.
        jan = train[train["origin_season"] == "Jan"]["target_change_m"].mean()
        self.assertAlmostEqual(
            float(out["drift_nominal_season_depth_m"].iloc[0]),
            float(pred["depth_now_m"].iloc[0]) + float(jan),
        )

    def test_bootstrap_is_seeded_and_paired(self) -> None:
        rng = np.random.default_rng(0)
        actual = rng.normal(10, 2, 40)
        frame = pd.DataFrame({
            "target_depth_m": actual,
            "q50": actual + rng.normal(0, 0.5, 40),
            "persistence_depth_m": actual + rng.normal(1.0, 1.0, 40),
        })
        first = paired_bootstrap_difference(
            frame, baseline_col="persistence_depth_m", n_boot=300, seed=7
        )
        second = paired_bootstrap_difference(
            frame, baseline_col="persistence_depth_m", n_boot=300, seed=7
        )
        self.assertEqual(first, second)
        self.assertLess(first["difference"], 0)
        self.assertEqual(first["resampling_unit"], "row")

    def test_wilson_interval_bounds(self) -> None:
        result = wilson_interval(33, 44)
        self.assertAlmostEqual(result["proportion"], 0.75)
        self.assertLess(result["ci95_low"], 0.75)
        self.assertGreater(result["ci95_high"], 0.75)
        self.assertTrue(0 <= result["ci95_low"] <= result["ci95_high"] <= 1)


class LatestOriginTests(unittest.TestCase):
    def test_latest_origin_uses_nominal_target_and_ignores_future(self) -> None:
        panel = synthetic_panel()
        rain = synthetic_rain()
        latest = build_latest_origin_rows(panel, rain, as_of="2019-11-05")
        self.assertEqual(len(latest), 1)
        row = latest.iloc[0]
        self.assertEqual(row["target_date_basis"], "nominal")
        self.assertEqual(row["horizon_basis"], "nominal")
        self.assertGreater(row["target_date"], row["origin_date"])
        self.assertEqual(pd.Timestamp(row["target_date"]), pd.Timestamp("2020-01-05"))

        future = panel.copy()
        future.loc[future["obs_date"] == pd.Timestamp("2020-05-05"),
                   "depth_to_water_m"] = 99.0
        latest_future = build_latest_origin_rows(future, rain, as_of="2019-11-05")
        for column in ("depth_now_m", "prev_depth_m", "depth_trend_last4_m_per_year"):
            self.assertEqual(float(latest[column].iloc[0]),
                             float(latest_future[column].iloc[0]))

    def test_history_features_ignore_future_observations(self) -> None:
        panel = synthetic_panel()
        rain = synthetic_rain()
        transitions = add_rainfall_features(build_transitions(panel), rain)
        before = add_all_history_features(
            transitions, panel=panel, rain=rain, history_transitions=transitions
        )
        origin = before[before["obs_date"] == pd.Timestamp("2019-08-05")].iloc[0]

        future = pd.concat([
            panel,
            pd.DataFrame({
                "station_id": ["S1"], "station_name": ["Synthetic Well"],
                "well_type": ["Dug Well"], "lat": [12.8], "lon": [77.4],
                "year": [2021], "season": ["Jan"], "depth_to_water_m": [99.0],
                "obs_date": [pd.Timestamp("2021-01-05")],
            }),
        ], ignore_index=True)
        future_transitions = add_rainfall_features(build_transitions(future), rain)
        after = add_all_history_features(
            future_transitions, panel=future, rain=rain,
            history_transitions=future_transitions,
        )
        origin_after = after[after["obs_date"] == pd.Timestamp("2019-08-05")].iloc[0]
        for column in (
            "station_hist_mean_depth_m", "next_season_hist_mean_depth_m",
            "depth_anomaly_vs_next_season_m", "seasonal_change_hist_m",
        ):
            left = float(origin[column])
            right = float(origin_after[column])
            self.assertTrue(
                (np.isnan(left) and np.isnan(right))
                or np.isclose(left, right, equal_nan=True),
                msg=f"future observation changed {column}",
            )


if __name__ == "__main__":
    unittest.main()
