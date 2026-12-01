"""Explicit forecaster → stress-classifier handoff schema.

The project has no verified station-to-micro-watershed mapping.  Therefore this
module never writes ``station_id`` into ``watershed_id``.  The prototype is
station-level: ``watershed_id`` is null, ``spatial_unit_type`` is ``station`` and
``spatial_unit_id`` carries the station identifier for audit only.
"""

from __future__ import annotations

from typing import Final

import numpy as np
import pandas as pd

HANDOFF_REQUIRED: Final[tuple[str, ...]] = (
    "watershed_id",
    "spatial_unit_type",
    "spatial_unit_id",
    "station_id",
    "station_name",
    "origin_date",
    "target_date",
    "season",
    "origin_season",
    "depth_now",
    "q10",
    "q50",
    "q90",
    "horizon_weeks",
    "forecast_horizon_days",
    "forecast_horizon_weeks",
    "recharge_class",
)

HANDOFF_OPTIONAL_AUDIT: Final[tuple[str, ...]] = (
    "interval_nominal",
    "interval_calibrated",
    "model_version",
    "forecast_issue_note",
    "target_date_basis",
    "horizon_basis",
    "origin_age_days",
    "stale_origin",
    "forecast_status",
)


class HandoffError(ValueError):
    """Raised when the forecaster output cannot form a valid handoff."""


def build_handoff(predictions: pd.DataFrame, model_version: str,
                  nominal_coverage: float = 0.80,
                  calibrated: bool = True,
                  as_of: str | pd.Timestamp | None = None) -> pd.DataFrame:
    """Transform forecaster output into the documented station-level handoff.

    Required source columns are origin-time forecasts plus audit fields.  Actual
    groundwater observations are deliberately excluded from this output.
    """
    required = {
        "station_id", "station_name", "origin_date", "target_date",
        "target_season", "origin_season", "depth_now_m", "q10", "q50", "q90",
        "horizon_days",
    }
    missing = sorted(required - set(predictions.columns))
    if missing:
        raise HandoffError(f"forecaster output missing columns: {missing}")

    df = predictions.copy()
    df["origin_date"] = pd.to_datetime(df["origin_date"], errors="raise")
    df["target_date"] = pd.to_datetime(df["target_date"], errors="raise")
    if (df["target_date"] <= df["origin_date"]).any():
        raise HandoffError("target_date must be strictly after origin_date")
    if (df["horizon_days"] <= 0).any():
        raise HandoffError("forecast horizon must be positive")
    if df[["q10", "q50", "q90"]].isna().any().any():
        raise HandoffError("forecast quantiles contain missing values")
    if ((df["q10"] > df["q50"]) | (df["q50"] > df["q90"])).any():
        raise HandoffError("quantiles are not ordered q10 <= q50 <= q90")
    if (df[["q10", "q50", "q90"]] < 0).any().any():
        raise HandoffError("depth quantiles must be non-negative")

    as_of_ts = pd.Timestamp(as_of) if as_of is not None else None
    origin_age = (
        df["origin_age_days"].astype(float)
        if "origin_age_days" in df.columns else pd.Series(np.nan, index=df.index)
    )
    stale = (
        df["stale_origin"].astype(bool)
        if "stale_origin" in df.columns else pd.Series(False, index=df.index)
    )
    if as_of_ts is None:
        status = pd.Series("retrospective_evaluation", index=df.index)
    else:
        status = pd.Series("current", index=df.index)
        status = status.mask(df["target_date"] <= as_of_ts, "target_date_in_past")
        status = status.mask(stale, "stale_origin")

    out = pd.DataFrame({
        # No verified watershed mapping exists.  Null is intentional.
        "watershed_id": pd.NA,
        "spatial_unit_type": "station",
        "spatial_unit_id": df["station_id"].astype(str),
        "station_id": df["station_id"].astype(str),
        "station_name": df["station_name"].astype(str),
        "origin_date": df["origin_date"].dt.strftime("%Y-%m-%d"),
        "target_date": df["target_date"].dt.strftime("%Y-%m-%d"),
        "season": df["target_season"].astype(str),
        "origin_season": df["origin_season"].astype(str),
        "depth_now": df["depth_now_m"].astype(float),
        "q10": df["q10"].astype(float),
        "q50": df["q50"].astype(float),
        "q90": df["q90"].astype(float),
        "horizon_weeks": df["horizon_days"].astype(float) / 7.0,
        "forecast_horizon_days": df["horizon_days"].astype(int),
        "forecast_horizon_weeks": df["horizon_days"].astype(float) / 7.0,
        "recharge_class": pd.NA,
        "interval_nominal": float(nominal_coverage),
        "interval_calibrated": bool(calibrated),
        "model_version": str(model_version),
        "forecast_issue_note": (
            "station-level prototype; watershed_id intentionally null because "
            "no verified station-to-micro-watershed mapping exists"
        ),
        "target_date_basis": (
            df["target_date_basis"].astype(str)
            if "target_date_basis" in df.columns else "observed"
        ),
        "horizon_basis": (
            df["horizon_basis"].astype(str)
            if "horizon_basis" in df.columns else "observed"
        ),
        "origin_age_days": origin_age,
        "stale_origin": stale,
        "forecast_status": status,
    })
    validate_handoff(out)
    return out


def validate_handoff(df: pd.DataFrame) -> None:
    """Validate the handoff schema and the no-station-as-watershed rule."""
    missing = sorted(set(HANDOFF_REQUIRED) - set(df.columns))
    if missing:
        raise HandoffError(f"handoff missing required columns: {missing}")
    if df.empty:
        raise HandoffError("handoff is empty")
    if df["watershed_id"].notna().any():
        raise HandoffError(
            "watershed_id must be null until a verified station-to-watershed "
            "mapping exists"
        )
    if not df["spatial_unit_type"].eq("station").all():
        raise HandoffError("prototype handoff must use spatial_unit_type='station'")
    if not (df["spatial_unit_id"].astype(str) == df["station_id"].astype(str)).all():
        raise HandoffError("spatial_unit_id must equal station_id in the prototype")
    if df["station_id"].isna().any():
        raise HandoffError("station_id contains missing values")
    if df.duplicated(["spatial_unit_id", "target_date"]).any():
        duplicates = df.loc[df.duplicated(["spatial_unit_id", "target_date"], keep=False),
                           ["spatial_unit_id", "target_date"]].head(5)
        raise HandoffError(f"duplicate station/target_date handoff rows: {duplicates.to_dict('records')}")
    seasons = set(df["season"].astype(str))
    if not seasons.issubset({"Jan", "May", "Aug", "Nov"}):
        raise HandoffError(f"unsupported handoff seasons: {sorted(seasons)}")
    if ((df["q10"] > df["q50"]) | (df["q50"] > df["q90"])).any():
        raise HandoffError("handoff quantiles are not ordered")
    if (df["horizon_weeks"] <= 0).any():
        raise HandoffError("handoff horizon_weeks must be positive")
    if "forecast_status" in df.columns:
        allowed = {"current", "stale_origin", "target_date_in_past",
                   "retrospective_evaluation"}
        bad = sorted(set(df["forecast_status"].astype(str)) - allowed)
        if bad:
            raise HandoffError(f"unsupported forecast_status values: {bad}")
    # A final explicit check: no station identifier was copied into watershed_id.
    eq = df["watershed_id"].astype("string").fillna("") == df["station_id"].astype(str)
    if eq.any():
        raise HandoffError("station_id was copied into watershed_id")


def handoff_schema() -> pd.DataFrame:
    """Machine-readable description of the handoff columns."""
    descriptions = {
        "watershed_id": "null in prototype; requires verified spatial mapping",
        "spatial_unit_type": "always 'station' in the current prototype",
        "spatial_unit_id": "station identifier used for audit/threshold lookup",
        "station_id": "project monitoring station identifier (string)",
        "station_name": "monitoring station display name",
        "origin_date": "date of the latest observed groundwater depth (forecast origin)",
        "target_date": "date of the next available observed seasonal groundwater reading",
        "season": "target seasonal category (Jan/May/Aug/Nov)",
        "origin_season": "season category at the forecast origin",
        "depth_now": "observed depth to water at the origin, metres below ground",
        "q10": "calibrated lower depth forecast, metres below ground",
        "q50": "median depth forecast, metres below ground",
        "q90": "calibrated upper depth forecast, metres below ground",
        "horizon_weeks": "elapsed weeks to target date; not a fixed weekly horizon model",
        "forecast_horizon_days": "actual elapsed days from origin to target",
        "forecast_horizon_weeks": "actual elapsed days / 7; audit only",
        "recharge_class": "optional; null because no defensible recharge classification exists",
        "interval_nominal": "nominal interval coverage (0.80)",
        "interval_calibrated": "whether split-conformal calibration was applied",
        "model_version": "prototype model identifier",
        "forecast_issue_note": "scope and null-watershed explanation",
        "target_date_basis": "'observed' for evaluation rows; 'nominal' for target-free latest inference",
        "horizon_basis": "'observed' when the target date is known; 'nominal' for operational inference",
        "origin_age_days": "days between the latest observation and the issue/as-of date",
        "stale_origin": "true when the latest observation is older than the staleness limit",
        "forecast_status": "current, stale_origin, target_date_in_past or retrospective_evaluation",
    }
    return pd.DataFrame({
        "column": list(HANDOFF_REQUIRED) + list(HANDOFF_OPTIONAL_AUDIT),
        "description": [descriptions[c] for c in list(HANDOFF_REQUIRED) + list(HANDOFF_OPTIONAL_AUDIT)],
    })
