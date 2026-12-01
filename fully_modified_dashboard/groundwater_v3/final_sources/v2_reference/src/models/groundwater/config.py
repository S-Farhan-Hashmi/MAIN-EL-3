"""Configuration and constants for the seasonal groundwater forecast prototype.

All paths are resolved relative to the repository root.  The module deliberately
keeps the seasonal labels used by the existing project tables instead of
inventing a new resolution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[3]

DEFAULT_DATA_DIR = REPO_ROOT / "data" / "processed" / "groundwater"
DEFAULT_OUT_DIR = REPO_ROOT / "reports" / "groundwater_quantile_forecast"
DEFAULT_RAINFALL_FILE = "chirps_monthly_1981_2024.csv"
LEGACY_RAINFALL_FILE = "chirps_monthly_2010_2024.csv"
PRIMARY_MAX_HORIZON_DAYS = 365
MODEL_VERSION = "seasonal_groundwater_v2"

# The existing seasonal table uses these four observation labels.  They are
# nominal CGWB months, not a complete weekly or daily record.
SEASON_TO_MONTH: Mapping[str, int] = {"Jan": 1, "May": 5, "Aug": 8, "Nov": 11}
VALID_SEASONS: tuple[str, ...] = ("Jan", "May", "Aug", "Nov")

SEASON_TO_GROUP: Mapping[str, str] = {
    "Jan": "winter",
    "May": "pre_monsoon",
    "Aug": "southwest_monsoon",
    "Nov": "post_monsoon",
}

# Month -> nominal season label, matching 03_seasonal_table.py.
MONTH_TO_SEASON: Mapping[int, str] = {
    1: "Jan", 2: "Jan", 3: "May", 4: "May", 5: "May",
    6: "Aug", 7: "Aug", 8: "Aug", 9: "Nov", 10: "Nov", 11: "Nov", 12: "Jan",
}

# Deterministic nominal successor.  This is known at the forecast origin and is
# used as a feature.  It is NOT the actual target date/season, which is unknown
# when a forecast is issued and can be skipped because of missing observations.
NOMINAL_NEXT_SEASON: Mapping[str, str] = {
    "Jan": "May", "May": "Aug", "Aug": "Nov", "Nov": "Jan",
}

SUSPECT_JUMP_M = 10.0


@dataclass(frozen=True)
class SplitConfig:
    """Chronological split boundaries applied to *target* dates.

    A target belongs to exactly one period.  The gap check additionally requires
    at least ``min_gap_days`` between the latest target in one period and the
    earliest target in the next.  This prevents a training target from sitting
    immediately next to a calibration/test target.
    """

    train_end: str = "2012-12-31"
    calib_start: str = "2013-01-01"
    calib_end: str = "2020-12-31"
    test_start: str = "2021-01-01"
    min_gap_days: int = 30

    def validate(self) -> None:
        from pandas import Timestamp

        train_end = Timestamp(self.train_end)
        calib_start = Timestamp(self.calib_start)
        calib_end = Timestamp(self.calib_end)
        test_start = Timestamp(self.test_start)
        if not train_end < calib_start:
            raise ValueError("train_end must be before calib_start")
        if not calib_start <= calib_end:
            raise ValueError("calib_start must be on or before calib_end")
        if not calib_end < test_start:
            raise ValueError("calib_end must be before test_start")
        if self.min_gap_days < 0:
            raise ValueError("min_gap_days must be non-negative")


@dataclass(frozen=True)
class ModelConfig:
    """A-priori quantile HGB configuration.

    The same configuration was compared with a small set of regularisation
    settings using training-only expanding-window CV; the held-out test period
    was not used to fit the model or calibrator.
    """

    quantiles: tuple[float, ...] = (0.10, 0.50, 0.90)
    max_iter: int = 200
    learning_rate: float = 0.05
    max_leaf_nodes: int = 8
    min_samples_leaf: int = 10
    l2_regularization: float = 1.0
    random_state: int = 42
    early_stopping: bool = False
    min_training_rows: int = 30
    min_calibration_rows: int = 10
    nominal_coverage: float = 0.80


@dataclass(frozen=True)
class ClassifierConfig:
    """Project-defined groundwater stress index settings.

    These are project rules, not official CGWB stress categories.
    """

    watch_percentile: float = 75.0
    critical_percentile: float = 90.0
    min_train_observations: int = 8
    critical_probability: float = 0.50
    watch_probability: float = 0.50
    watch_if_critical_probability: float = 0.20
    promote_steps: int = 1
    demote_steps: int = 2
    # Reset hysteresis when consecutive classifications are separated by more
    # than this many days.  Seasonal gaps are normally 90-120 days.
    hysteresis_max_gap_days: int | None = 400
    # Disabled unless a locally defensible value is configured.
    max_change_m_per_30d: float | None = None
    absolute_critical_depth_m: float | None = None
    # Disabled until a defensible recharge classification exists.
    recharge_escalation: Mapping[str, str] | None = field(default=None)

    def validate(self) -> None:
        if not 0 < self.watch_percentile < self.critical_percentile < 100:
            raise ValueError("threshold percentiles must satisfy 0 < watch < critical < 100")
        if self.min_train_observations < 2:
            raise ValueError("min_train_observations must be at least 2")
        if self.promote_steps < 1 or self.demote_steps < 1:
            raise ValueError("hysteresis steps must be positive")
        if self.hysteresis_max_gap_days is not None and self.hysteresis_max_gap_days <= 0:
            raise ValueError("hysteresis_max_gap_days must be positive when configured")
        if self.max_change_m_per_30d is not None and self.max_change_m_per_30d <= 0:
            raise ValueError("max_change_m_per_30d must be positive when configured")
        if self.absolute_critical_depth_m is not None and self.absolute_critical_depth_m <= 0:
            raise ValueError("absolute_critical_depth_m must be positive when configured")


# These are origins-only features.  Any target/actual/future column is excluded
# by FeatureEncoder and by an automated test.
NUMERIC_FEATURES: tuple[str, ...] = (
    "depth_now_m",
    "prev_depth_m",
    "depth_change_1_m",
    "depth_change_2_m",
    "days_since_prev_obs",
    "origin_month",
    "rainfall_prev_1m_mm",
    "rainfall_prev_3m_mm",
    "rainfall_prev_6m_mm",
    "rainfall_prev_12m_mm",
    "rainfall_12m_coverage_months",
    # Causal station-history features (computed from observations strictly
    # before the forecast origin).
    "station_hist_mean_depth_m",
    "next_season_hist_mean_depth_m",
    "depth_anomaly_vs_next_season_m",
    "depth_percentile_next_season",
    "depth_trend_last4_m_per_year",
    "seasonal_change_hist_m",
    # Causal rainfall anomaly features (windows end before the origin month).
    "rainfall_prev_3m_anomaly_mm",
    "rainfall_prev_12m_anomaly_mm",
    "rainfall_prev_3m_z",
)

CATEGORICAL_FEATURES: tuple[str, ...] = (
    "station_id",
    "well_type",
    "origin_season",
    "nominal_next_season",
)

TARGET_COLUMN = "target_change_m"

# Terms that must never appear as model inputs.  The check is intentionally
# conservative: it is better to fail than to leak a target.
FORBIDDEN_FEATURE_TOKENS: tuple[str, ...] = (
    "target_",
    "actual",
    "future",
    "prediction_error",
    "observed_change",
)
