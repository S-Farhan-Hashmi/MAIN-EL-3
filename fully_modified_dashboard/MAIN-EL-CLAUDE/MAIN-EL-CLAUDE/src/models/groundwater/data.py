"""Data loading, validation, seasonal panel construction and feature engineering.

The module reuses the project's existing ``gw_seasonal.csv`` values and recovers
exact observation dates from ``gw_tidy.csv``.  It never creates synthetic
groundwater observations and never fills missing groundwater depths.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np
import pandas as pd

from .config import (
    DEFAULT_RAINFALL_FILE,
    MONTH_TO_SEASON,
    NOMINAL_NEXT_SEASON,
    SEASON_TO_GROUP,
    SEASON_TO_MONTH,
    SUSPECT_JUMP_M,
    VALID_SEASONS,
    SplitConfig,
)

TIDY_REQUIRED = (
    "station_id", "station_name", "lat", "lon", "well_type",
    "date", "depth_to_water_m", "source", "is_imputed",
)
SEASONAL_REQUIRED = (
    "station_id", "station_name", "well_type", "lat", "lon",
    "year", "season", "depth_to_water_m",
)
RAINFALL_REQUIRED = (
    "station_id", "station_name", "lat", "lon", "year", "month",
    "rainfall_mm", "source", "is_imputed", "is_valid",
)


class DataValidationError(ValueError):
    """Raised when an input table violates an explicit project contract."""


def _require_columns(df: pd.DataFrame, required: Iterable[str], name: str) -> None:
    missing = sorted(set(required) - set(df.columns))
    if missing:
        raise DataValidationError(f"{name} is missing required columns: {missing}")


def _read_csv(path: Path, required: Iterable[str], name: str) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"{name} not found: {path}")
    # station_id is read as text so 15-digit identifiers are never numeric.
    df = pd.read_csv(path, dtype={"station_id": "string"}, low_memory=False)
    _require_columns(df, required, name)
    validate_station_ids(df, name)
    return df


def validate_station_ids(df: pd.DataFrame, name: str = "table") -> None:
    """Ensure station identifiers are non-null strings, not numeric measures."""
    if "station_id" not in df.columns:
        raise DataValidationError(f"{name} has no station_id column")
    if df["station_id"].isna().any():
        raise DataValidationError(f"{name} contains missing station_id values")
    bad = [v for v in df["station_id"].tolist() if not isinstance(v, str)]
    if bad:
        raise DataValidationError(
            f"{name} station_id values must remain strings; got non-string "
            f"values such as {bad[:3]!r}"
        )
    # A numeric coercion often leaves a trailing '.0'.  Reject that rather than
    # silently turning an identifier into a float-like string.
    float_like = [
        v for v in df["station_id"].tolist()
        if v.endswith(".0") and v[:-2].isdigit()
    ]
    if float_like:
        raise DataValidationError(
            f"{name} station_id values look numerically coerced: {float_like[:3]!r}"
        )


def _to_bool(series: pd.Series, name: str) -> pd.Series:
    """Parse common CSV boolean spellings without turning unknown text into True."""
    if series.dtype == bool:
        return series
    text = series.astype(str).str.strip().str.lower()
    mapping = {"true": True, "1": True, "yes": True,
               "false": False, "0": False, "no": False}
    bad = ~text.isin(mapping)
    if bad.any():
        raise DataValidationError(
            f"{name} contains unparseable boolean values: "
            f"{sorted(text[bad].unique())[:5]}"
        )
    return text.map(mapping).astype(bool)


def validate_tidy(tidy: pd.DataFrame) -> pd.DataFrame:
    """Validate and normalise ``gw_tidy.csv``.

    Duplicate station/date observations are a hard error because the project has
    not defined an aggregation rule for conflicting same-day readings.
    """
    _require_columns(tidy, TIDY_REQUIRED, "gw_tidy.csv")
    validate_station_ids(tidy, "gw_tidy.csv")
    out = tidy.copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce")
    if out["date"].isna().any():
        raise DataValidationError("gw_tidy.csv contains unparseable dates")
    out["depth_to_water_m"] = pd.to_numeric(out["depth_to_water_m"], errors="coerce")
    if out["depth_to_water_m"].isna().any():
        raise DataValidationError("gw_tidy.csv contains missing/non-numeric depths")
    if (out["depth_to_water_m"] < 0).any():
        raise DataValidationError("gw_tidy.csv contains negative depth_to_water_m")
    out["lat"] = pd.to_numeric(out["lat"], errors="coerce")
    out["lon"] = pd.to_numeric(out["lon"], errors="coerce")
    if out[["lat", "lon"]].isna().any().any():
        raise DataValidationError("gw_tidy.csv contains missing coordinates")
    out["is_imputed"] = _to_bool(out["is_imputed"], "gw_tidy.csv.is_imputed")
    dup = out.duplicated(["station_id", "date"], keep=False)
    if dup.any():
        examples = out.loc[dup, ["station_id", "date"]].head(5).to_dict("records")
        raise DataValidationError(
            "gw_tidy.csv contains duplicate station/date observations; "
            f"examples: {examples}. Resolve the source values explicitly."
        )
    return out.sort_values(["station_id", "date"]).reset_index(drop=True)


def validate_seasonal(seasonal: pd.DataFrame) -> pd.DataFrame:
    """Validate ``gw_seasonal.csv`` while preserving its four season labels."""
    _require_columns(seasonal, SEASONAL_REQUIRED, "gw_seasonal.csv")
    validate_station_ids(seasonal, "gw_seasonal.csv")
    out = seasonal.copy()
    out["year"] = pd.to_numeric(out["year"], errors="raise").astype(int)
    out["season"] = out["season"].astype(str).str.strip()
    bad = sorted(set(out["season"]) - set(VALID_SEASONS))
    if bad:
        raise DataValidationError(f"gw_seasonal.csv has unsupported seasons: {bad}")
    out["depth_to_water_m"] = pd.to_numeric(out["depth_to_water_m"], errors="coerce")
    if out["depth_to_water_m"].isna().any():
        raise DataValidationError("gw_seasonal.csv contains missing/non-numeric depths")
    if (out["depth_to_water_m"] < 0).any():
        raise DataValidationError("gw_seasonal.csv contains negative depth_to_water_m")
    out["lat"] = pd.to_numeric(out["lat"], errors="coerce")
    out["lon"] = pd.to_numeric(out["lon"], errors="coerce")
    if out[["lat", "lon"]].isna().any().any():
        raise DataValidationError("gw_seasonal.csv contains missing coordinates")
    dup = out.duplicated(["station_id", "year", "season"], keep=False)
    if dup.any():
        examples = out.loc[dup, ["station_id", "year", "season"]].head(5).to_dict("records")
        raise DataValidationError(
            "gw_seasonal.csv contains duplicate station/year/season rows; "
            f"examples: {examples}"
        )
    out["season_group"] = out["season"].map(SEASON_TO_GROUP)
    return out.sort_values(["station_id", "year", "season"]).reset_index(drop=True)


def validate_rainfall(rain: pd.DataFrame,
                      name: str = DEFAULT_RAINFALL_FILE) -> pd.DataFrame:
    """Validate monthly CHIRPS rows and mark invalid values as missing.

    Missing months are never imputed.  Feature sums are returned as NaN unless
    every month in the requested window is present and valid.
    """
    _require_columns(rain, RAINFALL_REQUIRED, name)
    validate_station_ids(rain, name)
    out = rain.copy()
    out["year"] = pd.to_numeric(out["year"], errors="raise").astype(int)
    out["month"] = pd.to_numeric(out["month"], errors="raise").astype(int)
    if not out["month"].between(1, 12).all():
        raise DataValidationError("rainfall month values must be in 1..12")
    out["rainfall_mm"] = pd.to_numeric(out["rainfall_mm"], errors="coerce")
    out["is_valid"] = _to_bool(out["is_valid"], "rainfall.is_valid")
    out["is_imputed"] = _to_bool(out["is_imputed"], "rainfall.is_imputed")
    if out.duplicated(["station_id", "year", "month"], keep=False).any():
        examples = out.loc[
            out.duplicated(["station_id", "year", "month"], keep=False),
            ["station_id", "year", "month"],
        ].head(5).to_dict("records")
        raise DataValidationError(
            "rainfall contains duplicate station/month rows; "
            f"examples: {examples}"
        )
    if (out["rainfall_mm"].dropna() < 0).any():
        raise DataValidationError("rainfall contains negative values")
    if (out["is_valid"] & out["rainfall_mm"].isna()).any():
        raise DataValidationError("rainfall rows marked valid contain missing values")
    # Invalid values are treated as missing, never fabricated.
    out.loc[~out["is_valid"], "rainfall_mm"] = np.nan
    return out.sort_values(["station_id", "year", "month"]).reset_index(drop=True)


def rainfall_coverage(rain: pd.DataFrame) -> pd.DataFrame:
    """Return one row per station with expected/observed month counts."""
    rows: list[dict[str, object]] = []
    for sid, group in rain.groupby("station_id", sort=True):
        years = sorted(group["year"].unique().tolist())
        expected = len(years) * 12
        observed = len(group)
        valid = int(group["rainfall_mm"].notna().sum())
        rows.append({
            "station_id": sid,
            "station_name": group["station_name"].iloc[0],
            "first_year": years[0] if years else np.nan,
            "last_year": years[-1] if years else np.nan,
            "expected_months": expected,
            "observed_rows": observed,
            "valid_months": valid,
            "missing_or_invalid_months": expected - valid,
        })
    return pd.DataFrame(rows)


def identical_rainfall_series(rain: pd.DataFrame, tolerance: float = 1e-6) -> list[tuple[str, str, float]]:
    """Find station pairs whose monthly rainfall series are effectively identical.

    The Bang Uni pair is expected to share a CHIRPS raster cell.  This function
    reports the fact instead of pretending the eight series are independent.
    """
    pivot = rain.pivot_table(
        index=["year", "month"], columns="station_id", values="rainfall_mm",
        aggfunc="first",
    )
    pairs: list[tuple[str, str, float]] = []
    cols = list(pivot.columns)
    for i, left in enumerate(cols):
        for right in cols[i + 1:]:
            a = pivot[left]
            b = pivot[right]
            both = a.notna() & b.notna()
            if both.sum() == 0:
                continue
            max_abs = float((a[both] - b[both]).abs().max())
            if max_abs <= tolerance:
                pairs.append((str(left), str(right), max_abs))
    return pairs


def attach_observation_dates(tidy: pd.DataFrame, seasonal: pd.DataFrame) -> pd.DataFrame:
    """Attach exact observation dates to the existing seasonal rows.

    ``gw_seasonal.csv`` aggregates multiple readings in the same nominal season
    (nine 1996 duplicate groups in the current data).  The earliest date is used
    as the seasonal observation date and the number of source readings is kept
    as an audit field.  Values are not altered.
    """
    tidy = tidy.copy()
    tidy["year"] = tidy["date"].dt.year
    tidy["season"] = tidy["date"].dt.month.map(MONTH_TO_SEASON)
    if tidy["season"].isna().any():
        raise DataValidationError("could not map a tidy observation month to a season")
    agg = (
        tidy.groupby(["station_id", "year", "season"], as_index=False)
        .agg(
            obs_date=("date", "min"),
            obs_date_max=("date", "max"),
            n_readings_in_season=("date", "size"),
            depth_from_tidy=("depth_to_water_m", "mean"),
        )
    )
    merged = seasonal.merge(
        agg, on=["station_id", "year", "season"], how="outer",
        validate="one_to_one", indicator=True,
    )
    if (merged["_merge"] != "both").any():
        unresolved = merged.loc[merged["_merge"] != "both",
                                ["station_id", "year", "season", "_merge"]]
        raise DataValidationError(
            "gw_seasonal.csv does not match the tidy seasonal aggregation; "
            f"unmatched rows: {unresolved.head(10).to_dict('records')}"
        )
    diff = (merged["depth_to_water_m"] - merged["depth_from_tidy"]).abs()
    if float(diff.max()) > 1e-9:
        raise DataValidationError(
            "gw_seasonal.csv depths do not equal the tidy seasonal means; "
            f"max absolute difference={float(diff.max()):.6g}"
        )
    merged["season_date_is_aggregated"] = merged["n_readings_in_season"] > 1
    merged = merged.drop(columns=["_merge", "depth_from_tidy"])
    merged["obs_date"] = pd.to_datetime(merged["obs_date"])
    merged["obs_date_max"] = pd.to_datetime(merged["obs_date_max"])
    merged["origin_season"] = merged["season"]
    merged["origin_season_group"] = merged["origin_season"].map(SEASON_TO_GROUP)
    if merged.duplicated(["station_id", "obs_date"]).any():
        raise DataValidationError(
            "seasonal panel contains duplicate station/observation-date rows"
        )
    return merged.sort_values(["station_id", "obs_date"]).reset_index(drop=True)


def build_transitions(panel: pd.DataFrame) -> pd.DataFrame:
    """Create one row per origin→next-observation pair.

    The target is the next *available* seasonal observation, not a fixed number
    of weeks.  Only information known at the origin is included in the feature
    columns; the target columns are retained solely for splitting/evaluation.
    """
    required = {
        "station_id", "station_name", "well_type", "lat", "lon",
        "year", "season", "depth_to_water_m", "obs_date",
    }
    missing = sorted(required - set(panel.columns))
    if missing:
        raise DataValidationError(f"seasonal panel missing columns: {missing}")
    df = panel.sort_values(["station_id", "obs_date"]).copy()
    grouped = df.groupby("station_id", sort=False)
    df["prev_depth_m"] = grouped["depth_to_water_m"].shift(1)
    df["prev2_depth_m"] = grouped["depth_to_water_m"].shift(2)
    df["prev_obs_date"] = grouped["obs_date"].shift(1)
    df["prev2_obs_date"] = grouped["obs_date"].shift(2)
    df["target_depth_m"] = grouped["depth_to_water_m"].shift(-1)
    df["target_date"] = grouped["obs_date"].shift(-1)
    df["target_season"] = grouped["season"].shift(-1)
    df["target_season_group"] = df["target_season"].map(SEASON_TO_GROUP)
    df["target_year"] = df["target_date"].dt.year

    df["depth_now_m"] = df["depth_to_water_m"]
    df["origin_date"] = df["obs_date"]
    df["depth_change_1_m"] = df["depth_now_m"] - df["prev_depth_m"]
    df["depth_change_2_m"] = df["prev_depth_m"] - df["prev2_depth_m"]
    df["days_since_prev_obs"] = (df["obs_date"] - df["prev_obs_date"]).dt.days
    df["horizon_days"] = (df["target_date"] - df["obs_date"]).dt.days
    df["horizon_weeks"] = df["horizon_days"] / 7.0
    df["origin_month"] = df["obs_date"].dt.month
    df["origin_season"] = df["season"]
    df["origin_season_group"] = df["origin_season"].map(SEASON_TO_GROUP)
    df["nominal_next_season"] = df["origin_season"].map(NOMINAL_NEXT_SEASON)
    df["target_change_m"] = df["target_depth_m"] - df["depth_now_m"]

    # Audit flags only.  Rows are retained, especially the >10 m jumps.
    df["suspect_jump_target"] = df["target_change_m"].abs() > SUSPECT_JUMP_M
    df["suspect_jump_origin"] = df["depth_change_1_m"].abs() > SUSPECT_JUMP_M

    df = df[df["target_depth_m"].notna()].copy()
    if (df["horizon_days"] <= 0).any():
        raise DataValidationError("non-positive forecast horizons found after sorting")
    return df.reset_index(drop=True)


def _rainfall_lookup(rain: pd.DataFrame) -> pd.Series:
    r = rain.copy()
    r["period"] = pd.PeriodIndex(
        pd.to_datetime(dict(year=r["year"], month=r["month"], day=1)), freq="M"
    )
    # Duplicate station/month rows were rejected earlier.
    return r.set_index(["station_id", "period"])["rainfall_mm"].sort_index()


def add_rainfall_features(
    transitions: pd.DataFrame,
    rain: pd.DataFrame,
    windows: tuple[int, ...] = (1, 3, 6, 12),
) -> pd.DataFrame:
    """Add historical rainfall sums ending before the origin month.

    The origin month itself is excluded because a monthly CHIRPS total is not
    known at an observation date inside that month.  No target-month or future
    rainfall is used.
    """
    lookup = _rainfall_lookup(rain)
    df = transitions.copy()
    available_periods: set[tuple[str, pd.Period]] = set(lookup.index)

    def complete_sum(sid: str, end: pd.Period, window: int) -> float:
        periods = pd.period_range(end=end, periods=window, freq="M")
        keys = [(sid, p) for p in periods]
        if any(k not in available_periods for k in keys):
            return float("nan")
        values = np.array([lookup.loc[k] for k in keys], dtype=float)
        if not np.isfinite(values).all():
            return float("nan")
        return float(values.sum())

    for window in windows:
        col = f"rainfall_prev_{window}m_mm"
        df[col] = [
            complete_sum(sid, pd.Period(origin, freq="M") - 1, window)
            for sid, origin in zip(df["station_id"], df["obs_date"])
        ]

    # 12-month coverage is a useful missingness indicator for the early part of
    # the record, when CHIRPS history is shorter than 12 months.
    coverage: list[int] = []
    for sid, origin in zip(df["station_id"], df["obs_date"]):
        periods = pd.period_range(
            end=pd.Period(origin, freq="M") - 1, periods=12, freq="M"
        )
        coverage.append(
            sum(1 for p in periods if (sid, p) in available_periods
                and np.isfinite(lookup.loc[(sid, p)]))
        )
    df["rainfall_12m_coverage_months"] = coverage
    df["rainfall_12m_complete"] = df["rainfall_12m_coverage_months"].eq(12)
    return df


def _rainfall_anomaly_frame(rain: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Precompute rolling rainfall sums and expanding prior statistics.

    The result is keyed by station and indexed by monthly Period.  Each row
    stores the rolling sum ending in that month and the mean/std of all earlier
    rolling sums.  ``add_history_features`` uses only rows before the current
    forecast window, so no future rainfall can enter a feature.
    """
    r = rain.copy()
    r["period"] = pd.PeriodIndex(
        pd.to_datetime(dict(year=r["year"], month=r["month"], day=1)), freq="M"
    )
    out: dict[str, pd.DataFrame] = {}
    for sid, group in r.groupby("station_id", sort=False):
        group = group.sort_values("period")
        full_index = pd.period_range(
            start=group["period"].min(), end=group["period"].max(), freq="M"
        )
        series = group.set_index("period")["rainfall_mm"].reindex(full_index)
        frame = pd.DataFrame(index=full_index)
        frame["rain_1m"] = series
        for window in (3, 12):
            frame[f"rain_{window}m"] = series.rolling(window, min_periods=window).sum()
        out[str(sid)] = frame
    return out


def add_history_features(
    rows: pd.DataFrame,
    panel: pd.DataFrame,
    history_transitions: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Add causal station-history and rainfall-anomaly features.

    Every statistic uses only observations whose date is strictly before the
    forecast origin.  The current observation is allowed in the trend feature
    because it is known at the origin.  No target-period value is used.

    Parameters
    ----------
    rows:
        Transition or latest-origin rows.  Requires ``station_id``,
        ``obs_date``, ``depth_now_m`` and ``nominal_next_season``.
    panel:
        Full seasonal observation panel used to compute history.
    history_transitions:
        Completed transitions used for the seasonal-change history.  When
        omitted, ``rows`` is used.  The function filters ``target_date`` to be
        strictly before the origin, so future transitions cannot leak.
    """
    required = {"station_id", "obs_date", "depth_now_m", "nominal_next_season"}
    missing = sorted(required - set(rows.columns))
    if missing:
        raise DataValidationError(f"history feature frame missing columns: {missing}")
    panel_required = {"station_id", "obs_date", "season", "depth_to_water_m"}
    panel_missing = sorted(panel_required - set(panel.columns))
    if panel_missing:
        raise DataValidationError(f"panel missing history columns: {panel_missing}")
    if history_transitions is None:
        history_transitions = rows
    trans_required = {"station_id", "target_date", "target_season", "target_change_m"}
    trans_missing = sorted(trans_required - set(history_transitions.columns))
    if trans_missing:
        raise DataValidationError(
            f"history transitions missing columns: {trans_missing}"
        )

    df = rows.copy()
    panel = panel.copy()
    panel["obs_date"] = pd.to_datetime(panel["obs_date"], errors="coerce")
    transitions = history_transitions.copy()
    transitions["target_date"] = pd.to_datetime(transitions["target_date"], errors="coerce")
    transitions = transitions.dropna(subset=["target_date", "target_change_m"])

    panel_by_station = {
        str(sid): group.sort_values("obs_date")
        for sid, group in panel.groupby("station_id", sort=True)
    }
    trans_by_station = {
        str(sid): group.sort_values("target_date")
        for sid, group in transitions.groupby("station_id", sort=True)
    }

    # The caller passes rainfall-derived columns on ``rows``; the monthly
    # anomaly lookup is attached separately by :func:`add_rainfall_history`.
    station_hist_mean: list[float] = []
    next_season_mean: list[float] = []
    anomaly: list[float] = []
    percentile: list[float] = []
    trend: list[float] = []
    seasonal_change: list[float] = []

    for row in df.itertuples(index=False):
        sid = str(row.station_id)
        origin = pd.Timestamp(row.obs_date)
        current = float(row.depth_now_m)
        next_season = str(row.nominal_next_season)
        hist = panel_by_station.get(sid)
        if hist is None:
            hist = panel.iloc[0:0]
        prior = hist[hist["obs_date"] < origin]
        if len(prior):
            station_hist_mean.append(float(prior["depth_to_water_m"].mean()))
        else:
            station_hist_mean.append(float("nan"))
        same = prior[prior["season"].astype(str) == next_season]
        if len(same):
            next_season_mean.append(float(same["depth_to_water_m"].mean()))
            anomaly.append(current - float(same["depth_to_water_m"].mean()))
            percentile.append(float((same["depth_to_water_m"] <= current).mean()))
        else:
            next_season_mean.append(float("nan"))
            anomaly.append(float("nan"))
            percentile.append(float("nan"))
        # Trend over the current observation plus up to three prior ones.
        recent = pd.concat([
            prior.tail(3)[["obs_date", "depth_to_water_m"]],
            pd.DataFrame({"obs_date": [origin], "depth_to_water_m": [current]}),
        ], ignore_index=True).sort_values("obs_date")
        if len(recent) >= 2:
            x = (recent["obs_date"] - recent["obs_date"].min()).dt.days.to_numpy(dtype=float) / 365.25
            y = recent["depth_to_water_m"].to_numpy(dtype=float)
            slope = np.polyfit(x, y, 1)[0] if np.ptp(x) > 0 else np.nan
            trend.append(float(slope))
        else:
            trend.append(float("nan"))

        station_trans = trans_by_station.get(sid)
        value = float("nan")
        if station_trans is not None:
            past = station_trans[station_trans["target_date"] < origin]
            same_season = past[past["target_season"].astype(str) == next_season]
            if len(same_season):
                value = float(same_season["target_change_m"].mean())
            elif len(past):
                value = float(past["target_change_m"].mean())
        if not np.isfinite(value):
            all_past = transitions[transitions["target_date"] < origin]
            if len(all_past):
                value = float(all_past["target_change_m"].mean())
        seasonal_change.append(value)

    df["station_hist_mean_depth_m"] = station_hist_mean
    df["next_season_hist_mean_depth_m"] = next_season_mean
    df["depth_anomaly_vs_next_season_m"] = anomaly
    df["depth_percentile_next_season"] = percentile
    df["depth_trend_last4_m_per_year"] = trend
    df["seasonal_change_hist_m"] = seasonal_change
    return df


def add_rainfall_history(rows: pd.DataFrame, rain: pd.DataFrame) -> pd.DataFrame:
    """Attach causal 3- and 12-month rainfall anomaly features.

    The current window (ending before the origin month) is compared with the
    distribution of earlier windows for the same station.  The code asserts that
    the current window's end month is strictly later than every month used for
    the prior distribution.
    """
    required = {
        "station_id", "obs_date", "rainfall_prev_3m_mm", "rainfall_prev_12m_mm",
    }
    missing = sorted(required - set(rows.columns))
    if missing:
        raise DataValidationError(f"rainfall history frame missing columns: {missing}")
    frames = _rainfall_anomaly_frame(rain)
    df = rows.copy()
    a3: list[float] = []
    a12: list[float] = []
    z3: list[float] = []
    for row in df.itertuples(index=False):
        sid = str(row.station_id)
        origin = pd.Period(row.obs_date, freq="M")
        current_end = origin - 1
        frame = frames.get(sid)
        if frame is None:
            a3.append(float("nan")); a12.append(float("nan")); z3.append(float("nan"))
            continue
        # Use only windows whose end month is before the current window.
        prior = frame.loc[frame.index < current_end]
        values3 = prior["rain_3m"].dropna()
        values12 = prior["rain_12m"].dropna()
        cur3 = float(row.rainfall_prev_3m_mm) if np.isfinite(row.rainfall_prev_3m_mm) else float("nan")
        cur12 = float(row.rainfall_prev_12m_mm) if np.isfinite(row.rainfall_prev_12m_mm) else float("nan")
        if len(values3) and np.isfinite(cur3):
            mean3 = float(values3.mean())
            std3 = float(values3.std(ddof=0))
            a3.append(cur3 - mean3)
            z3.append((cur3 - mean3) / std3 if std3 > 0 else 0.0)
        else:
            a3.append(float("nan")); z3.append(float("nan"))
        if len(values12) and np.isfinite(cur12):
            a12.append(cur12 - float(values12.mean()))
        else:
            a12.append(float("nan"))
    df["rainfall_prev_3m_anomaly_mm"] = a3
    df["rainfall_prev_12m_anomaly_mm"] = a12
    df["rainfall_prev_3m_z"] = z3
    return df


def add_all_history_features(
    rows: pd.DataFrame,
    panel: pd.DataFrame,
    rain: pd.DataFrame,
    history_transitions: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Convenience wrapper: station history plus rainfall anomalies."""
    out = add_history_features(rows, panel, history_transitions=history_transitions)
    return add_rainfall_history(out, rain)


def qualify_modelling_rows(transitions: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Keep rows with a known current depth, previous depth and 3-month rain.

    Longer windows may be missing; HistGradientBoosting handles NaN natively.
    This is an origin-time availability rule, not a target-based filter.
    """
    required = {"depth_now_m", "prev_depth_m", "rainfall_prev_3m_mm", "target_change_m"}
    missing = sorted(required - set(transitions.columns))
    if missing:
        raise DataValidationError(f"transitions missing columns: {missing}")
    before = len(transitions)
    mask = (
        transitions["depth_now_m"].notna()
        & transitions["prev_depth_m"].notna()
        & transitions["rainfall_prev_3m_mm"].notna()
        & transitions["target_change_m"].notna()
        & np.isfinite(transitions["target_change_m"])
    )
    out = transitions.loc[mask].copy()
    counts = {
        "transitions_total": int(before),
        "excluded_missing_origin_or_rainfall": int(before - len(out)),
        "modelling_rows": int(len(out)),
        "rows_missing_12m_rainfall": int(out["rainfall_prev_12m_mm"].isna().sum()),
        "rows_missing_6m_rainfall": int(out["rainfall_prev_6m_mm"].isna().sum()),
    }
    return out.reset_index(drop=True), counts


def _nominal_target_date(history: pd.DataFrame, origin: pd.Timestamp,
                         next_season: str) -> pd.Timestamp:
    """Nominal next-season date used for operational, target-free inference.

    The day is the station's historical median day-of-month for that season when
    available, otherwise the 15th.  This date is explicitly labelled as nominal;
    it is not an observed target.
    """
    month = int(SEASON_TO_MONTH[next_season])
    year = int(origin.year) + (1 if month <= int(origin.month) else 0)
    same = history[history["season"].astype(str) == next_season]
    day = int(same["obs_date"].dt.day.median()) if len(same) else 15
    days_in_month = pd.Timestamp(year=year, month=month, day=1).days_in_month
    return pd.Timestamp(year=year, month=month, day=min(max(day, 1), days_in_month))


def build_latest_origin_rows(
    panel: pd.DataFrame,
    rain: pd.DataFrame,
    as_of: str | pd.Timestamp,
    history_transitions: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Build one target-free forecast row per station as of ``as_of``.

    The target date is the nominal next-season date, explicitly marked with
    ``target_date_basis="nominal"``.  No observation after ``as_of`` is used.
    """
    as_of_ts = pd.Timestamp(as_of)
    panel = panel.copy()
    panel["obs_date"] = pd.to_datetime(panel["obs_date"], errors="raise")
    visible = panel[panel["obs_date"] <= as_of_ts].copy()
    if visible.empty:
        raise DataValidationError(f"no observations on or before {as_of_ts.date()}")
    rows: list[dict[str, object]] = []
    for sid, group in visible.groupby("station_id", sort=True):
        group = group.sort_values("obs_date")
        latest = group.iloc[-1]
        history = group.iloc[:-1]
        prev = history.iloc[-1] if len(history) >= 1 else None
        prev2 = history.iloc[-2] if len(history) >= 2 else None
        origin = pd.Timestamp(latest["obs_date"])
        next_season = NOMINAL_NEXT_SEASON[str(latest["season"])]
        target_date = _nominal_target_date(history, origin, next_season)
        horizon_days = int((target_date - origin).days)
        rows.append({
            "station_id": str(sid),
            "station_name": latest["station_name"],
            "well_type": latest["well_type"],
            "lat": float(latest["lat"]),
            "lon": float(latest["lon"]),
            "year": int(latest["year"]),
            "season": str(latest["season"]),
            "depth_to_water_m": float(latest["depth_to_water_m"]),
            "obs_date": origin,
            "origin_date": origin,
            "depth_now_m": float(latest["depth_to_water_m"]),
            "prev_depth_m": float(prev["depth_to_water_m"]) if prev is not None else np.nan,
            "prev2_depth_m": float(prev2["depth_to_water_m"]) if prev2 is not None else np.nan,
            "prev_obs_date": pd.Timestamp(prev["obs_date"]) if prev is not None else pd.NaT,
            "prev2_obs_date": pd.Timestamp(prev2["obs_date"]) if prev2 is not None else pd.NaT,
            "depth_change_1_m": (
                float(latest["depth_to_water_m"] - prev["depth_to_water_m"])
                if prev is not None else np.nan
            ),
            "depth_change_2_m": (
                float(prev["depth_to_water_m"] - prev2["depth_to_water_m"])
                if prev is not None and prev2 is not None else np.nan
            ),
            "days_since_prev_obs": (
                int((origin - pd.Timestamp(prev["obs_date"])).days)
                if prev is not None else np.nan
            ),
            "origin_month": int(origin.month),
            "origin_season": str(latest["season"]),
            "origin_season_group": SEASON_TO_GROUP[str(latest["season"])],
            "nominal_next_season": next_season,
            "target_season": next_season,
            "target_season_group": SEASON_TO_GROUP[next_season],
            "target_date": target_date,
            "target_year": int(target_date.year),
            "target_depth_m": np.nan,
            "target_change_m": np.nan,
            "horizon_days": horizon_days,
            "horizon_weeks": horizon_days / 7.0,
            "suspect_jump_target": False,
            "suspect_jump_origin": bool(
                abs(float(latest["depth_to_water_m"] - prev["depth_to_water_m"])) > SUSPECT_JUMP_M
            ) if prev is not None else False,
            "origin_age_days": int((as_of_ts - origin).days),
            "stale_origin": bool((as_of_ts - origin).days > 400),
            "target_date_basis": "nominal",
            "horizon_basis": "nominal",
        })
    latest_rows = pd.DataFrame(rows)
    latest_rows = add_rainfall_features(latest_rows, rain)
    latest_rows = add_all_history_features(
        latest_rows, panel=panel, rain=rain,
        history_transitions=history_transitions,
    )
    mask = (
        latest_rows["depth_now_m"].notna()
        & latest_rows["prev_depth_m"].notna()
        & latest_rows["rainfall_prev_3m_mm"].notna()
    )
    return latest_rows.loc[mask].reset_index(drop=True)


@dataclass(frozen=True)
class SplitFrames:
    train: pd.DataFrame
    calibration: pd.DataFrame
    test: pd.DataFrame
    summary: dict[str, object]


def split_by_target_date(df: pd.DataFrame, cfg: SplitConfig) -> SplitFrames:
    """Split using target dates and enforce the requested inter-period gap."""
    cfg.validate()
    if "target_date" not in df.columns:
        raise DataValidationError("split_by_target_date requires target_date")
    train_end = pd.Timestamp(cfg.train_end)
    calib_start = pd.Timestamp(cfg.calib_start)
    calib_end = pd.Timestamp(cfg.calib_end)
    test_start = pd.Timestamp(cfg.test_start)

    train = df[df["target_date"] <= train_end].copy()
    calib = df[(df["target_date"] >= calib_start) & (df["target_date"] <= calib_end)].copy()
    test = df[df["target_date"] >= test_start].copy()
    if train.empty or calib.empty or test.empty:
        raise DataValidationError(
            "chronological split produced an empty period: "
            f"train={len(train)}, calibration={len(calib)}, test={len(test)}"
        )
    for name, frame in (("train", train), ("calibration", calib), ("test", test)):
        if frame["target_date"].isna().any():
            raise DataValidationError(f"{name} contains missing target dates")

    train_max = train["target_date"].max()
    calib_min = calib["target_date"].min()
    calib_max = calib["target_date"].max()
    test_min = test["target_date"].min()
    gap_train_calib = int((calib_min - train_max).days)
    gap_calib_test = int((test_min - calib_max).days)
    if gap_train_calib < cfg.min_gap_days:
        raise DataValidationError(
            f"train→calibration target gap is {gap_train_calib} days, "
            f"below required {cfg.min_gap_days}"
        )
    if gap_calib_test < cfg.min_gap_days:
        raise DataValidationError(
            f"calibration→test target gap is {gap_calib_test} days, "
            f"below required {cfg.min_gap_days}"
        )
    if not (train_max < calib_min and calib_max < test_min):
        raise DataValidationError("target periods overlap or are not chronological")

    summary = {
        "train_rows": int(len(train)),
        "calibration_rows": int(len(calib)),
        "test_rows": int(len(test)),
        "train_stations": int(train["station_id"].nunique()),
        "calibration_stations": int(calib["station_id"].nunique()),
        "test_stations": int(test["station_id"].nunique()),
        "train_target_min": str(train["target_date"].min().date()),
        "train_target_max": str(train_max.date()),
        "calibration_target_min": str(calib_min.date()),
        "calibration_target_max": str(calib_max.date()),
        "test_target_min": str(test_min.date()),
        "test_target_max": str(test["target_date"].max().date()),
        "gap_train_to_calibration_days": gap_train_calib,
        "gap_calibration_to_test_days": gap_calib_test,
    }
    return SplitFrames(train=train.reset_index(drop=True),
                       calibration=calib.reset_index(drop=True),
                       test=test.reset_index(drop=True),
                       summary=summary)


def load_project_data(
    data_dir: Path,
    rain_filename: str = DEFAULT_RAINFALL_FILE,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load and validate the three project input tables.

    ``rain_filename`` selects the CHIRPS extract.  The default is the extended
    1981-2024 series; the legacy 2010-2024 file remains readable so the earlier
    benchmark can be reproduced with ``rain_filename=LEGACY_RAINFALL_FILE``.
    """
    data_dir = Path(data_dir)
    tidy = validate_tidy(_read_csv(data_dir / "gw_tidy.csv", TIDY_REQUIRED, "gw_tidy.csv"))
    seasonal = validate_seasonal(
        _read_csv(data_dir / "gw_seasonal.csv", SEASONAL_REQUIRED, "gw_seasonal.csv")
    )
    rain = validate_rainfall(
        _read_csv(data_dir / rain_filename, RAINFALL_REQUIRED, rain_filename),
        name=rain_filename,
    )
    return tidy, seasonal, rain


def data_quality_summary(
    tidy: pd.DataFrame,
    seasonal: pd.DataFrame,
    rain: pd.DataFrame,
    panel: pd.DataFrame,
    transitions: pd.DataFrame,
    qualified: pd.DataFrame,
) -> dict[str, object]:
    """Compute descriptive data-quality facts from the actual files."""
    season_counts = seasonal["season"].value_counts().to_dict()
    jump_mask = transitions["suspect_jump_target"]
    jumps = transitions.loc[jump_mask, [
        "station_id", "station_name", "obs_date", "target_date",
        "depth_now_m", "target_depth_m", "target_change_m", "horizon_days",
    ]].copy()
    jumps["obs_date"] = jumps["obs_date"].dt.strftime("%Y-%m-%d")
    jumps["target_date"] = jumps["target_date"].dt.strftime("%Y-%m-%d")
    return {
        "tidy_rows": int(len(tidy)),
        "tidy_stations": int(tidy["station_id"].nunique()),
        "tidy_date_min": str(tidy["date"].min().date()),
        "tidy_date_max": str(tidy["date"].max().date()),
        "tidy_is_imputed_true": int(tidy["is_imputed"].sum()),
        "seasonal_rows": int(len(seasonal)),
        "seasonal_stations": int(seasonal["station_id"].nunique()),
        "season_counts": {str(k): int(v) for k, v in season_counts.items()},
        "seasonal_aggregated_groups": int(panel["season_date_is_aggregated"].sum()),
        "rainfall_rows": int(len(rain)),
        "rainfall_stations": int(rain["station_id"].nunique()),
        "rainfall_years": f"{int(rain['year'].min())}-{int(rain['year'].max())}",
        "rainfall_missing_values": int(rain["rainfall_mm"].isna().sum()),
        "rainfall_invalid_flags": int((~rain["is_valid"]).sum()),
        "rainfall_duplicate_keys": int(rain.duplicated(["station_id", "year", "month"]).sum()),
        "rainfall_identical_pairs": [
            {"station_a": a, "station_b": b, "max_abs_difference": float(d)}
            for a, b, d in identical_rainfall_series(rain)
        ],
        "rainfall_coverage": rainfall_coverage(rain).to_dict("records"),
        "panel_rows": int(len(panel)),
        "transition_rows": int(len(transitions)),
        "qualified_rows": int(len(qualified)),
        "suspect_jump_count": int(len(jumps)),
        "suspect_jumps": jumps.to_dict("records"),
        "stations": sorted(panel["station_name"].unique().tolist()),
        "has_watershed_mapping": False,
    }
