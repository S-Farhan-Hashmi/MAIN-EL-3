"""Simple, defensible baselines for the seasonal groundwater forecast.

All baselines are fitted on the training period only.  The nominal-season drift
baseline is the primary comparator because a seasonal forecast should at least
beat "add the average seasonal change" before it is considered useful.  A model
that only beats persistence has not shown seasonal skill.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class BaselineError(ValueError):
    """Raised when baseline inputs violate the documented contract."""


BASELINE_COLUMNS: tuple[str, ...] = (
    "persistence_depth_m",
    "drift_global_depth_m",
    "drift_nominal_season_depth_m",
    "drift_station_depth_m",
    "seasonal_naive_depth_m",
    "climatology_depth_m",
)


def _mean_change_table(train: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    group = (
        train.groupby(keys, dropna=False, sort=False)["target_change_m"]
        .agg(["mean", "size"])
        .reset_index()
        .rename(columns={"mean": "_mean_change", "size": "_n_change"})
    )
    return group


def drift_tables(train: pd.DataFrame) -> dict[str, object]:
    """Fit global, nominal-season and station drift means on training rows."""
    required = {"station_id", "origin_season", "target_change_m"}
    missing = sorted(required - set(train.columns))
    if missing:
        raise BaselineError(f"training frame missing drift columns: {missing}")
    if train.empty:
        raise BaselineError("cannot fit drift baselines on an empty training frame")
    global_mean = float(train["target_change_m"].mean())
    season = _mean_change_table(train, ["origin_season"])
    station = _mean_change_table(train, ["station_id", "origin_season"])
    return {
        "global_change_m": global_mean,
        "season": season.set_index("origin_season"),
        "station": station.set_index(["station_id", "origin_season"]),
        "naive_scale_m": float(train["target_change_m"].abs().mean()),
    }


def add_drift_columns(frame: pd.DataFrame, tables: dict[str, object]) -> pd.DataFrame:
    """Attach drift-based depth predictions using training-only means."""
    out = frame.copy()
    season = tables["season"]
    station = tables["station"]
    global_mean = float(tables["global_change_m"])

    season_change = out["origin_season"].map(season["_mean_change"])
    season_change = season_change.fillna(global_mean)

    station_change: list[float] = []
    season_values = season_change.to_numpy(dtype=float)
    for position, row in enumerate(out.itertuples(index=False)):
        key = (str(row.station_id), str(row.origin_season))
        value = float("nan")
        if key in station.index:
            value = float(station.loc[key, "_mean_change"])
        if not np.isfinite(value):
            value = float(season_values[position])
        station_change.append(value)

    out["drift_global_depth_m"] = out["depth_now_m"] + global_mean
    out["drift_nominal_season_depth_m"] = out["depth_now_m"] + season_change.to_numpy()
    out["drift_station_depth_m"] = out["depth_now_m"] + np.asarray(station_change)
    return out


def _seasonal_naive(frame: pd.DataFrame, panel: pd.DataFrame | None) -> tuple[list[float], list[str]]:
    """Most recent observed depth at the target season before the origin."""
    if panel is None or panel.empty:
        return ([float("nan")] * len(frame), ["unavailable"] * len(frame))
    required = {"station_id", "season", "obs_date", "depth_to_water_m"}
    missing = sorted(required - set(panel.columns))
    if missing:
        raise BaselineError(f"panel missing seasonal-naive columns: {missing}")
    hist = panel.copy()
    hist["obs_date"] = pd.to_datetime(hist["obs_date"], errors="coerce")
    hist = hist.dropna(subset=["obs_date"])
    by_station = {
        str(sid): group.sort_values("obs_date")
        for sid, group in hist.groupby("station_id", sort=True)
    }
    values: list[float] = []
    sources: list[str] = []
    for row in frame.itertuples(index=False):
        group = by_station.get(str(row.station_id))
        value = float("nan")
        source = "no_same_season_history"
        if group is not None:
            same = group[
                (group["season"].astype(str) == str(row.target_season))
                & (group["obs_date"] < pd.Timestamp(row.origin_date))
            ]
            if len(same):
                value = float(same.iloc[-1]["depth_to_water_m"])
                source = "last_same_season_observation"
        values.append(value)
        sources.append(source)
    return values, sources


def add_baseline_predictions(
    predictions: pd.DataFrame,
    train: pd.DataFrame,
    panel: pd.DataFrame | None = None,
    min_climatology_obs: int = 2,
    min_station_obs: int = 8,
) -> pd.DataFrame:
    """Add persistence, drift, seasonal-naive and climatology baselines.

    Every column is a depth forecast in metres below ground.  The best simple
    baseline is selected *per row* from the baselines that are defined, and its
    identity is recorded so the comparison is auditable.
    """
    required = {"station_id", "target_season", "target_depth_m", "depth_now_m"}
    missing = sorted(required - set(train.columns))
    if missing:
        raise BaselineError(f"training frame missing columns for baselines: {missing}")
    out = predictions.copy()
    out["persistence_depth_m"] = out["depth_now_m"]

    tables = drift_tables(train)
    out = add_drift_columns(out, tables)

    values, sources = _seasonal_naive(out, panel)
    out["seasonal_naive_depth_m"] = values
    out["seasonal_naive_source"] = sources
    # Fall back to persistence rather than dropping the row.
    missing_naive = out["seasonal_naive_depth_m"].isna()
    out.loc[missing_naive, "seasonal_naive_depth_m"] = out.loc[missing_naive, "depth_now_m"]
    out.loc[missing_naive, "seasonal_naive_source"] = "persistence_fallback"

    group = (
        train.groupby(["station_id", "target_season"], as_index=False)
        .agg(
            climatology_strict=("target_depth_m", "mean"),
            climatology_n_train=("target_depth_m", "size"),
        )
    )
    group.loc[group["climatology_n_train"] < min_climatology_obs,
              "climatology_strict"] = np.nan
    out = out.merge(group, on=["station_id", "target_season"], how="left",
                    validate="many_to_one")
    out["station_mean_train"] = out["station_id"].map(
        train.groupby("station_id")["target_depth_m"].mean()
    )
    out["station_n_train"] = out["station_id"].map(
        train.groupby("station_id")["target_depth_m"].size()
    )
    global_mean = float(train["target_depth_m"].mean())

    def fallback(row: pd.Series) -> tuple[float, str]:
        if pd.notna(row["climatology_strict"]):
            return float(row["climatology_strict"]), "station_season_train_mean"
        if pd.notna(row["station_mean_train"]) and row["station_n_train"] >= min_station_obs:
            return float(row["station_mean_train"]), "station_train_mean_fallback"
        return global_mean, "global_train_mean_fallback"

    values = [fallback(row) for _, row in out.iterrows()]
    out["climatology_depth_m"] = [v[0] for v in values]
    out["climatology_source"] = [v[1] for v in values]

    candidate_cols = [c for c in BASELINE_COLUMNS if c in out.columns]

    out.attrs["naive_scale_m"] = float(tables["naive_scale_m"])
    out.attrs["drift_tables"] = tables
    return out


def choose_best_baseline(frame: pd.DataFrame,
                         baselines: tuple[str, ...] = BASELINE_COLUMNS
                         ) -> tuple[str | None, float]:
    """Choose one baseline column by MAE for this evaluation frame.

    A single baseline is used for every row.  This is an evaluation summary, not
    a per-row oracle: the same column must be used for all rows and for the
    bootstrap comparison.
    """
    actual = frame["target_depth_m"].to_numpy(dtype=float)
    best_name: str | None = None
    best_mae = float("inf")
    for column in baselines:
        if column not in frame.columns:
            continue
        predicted = frame[column].to_numpy(dtype=float)
        mask = np.isfinite(actual) & np.isfinite(predicted)
        if mask.sum() == 0:
            continue
        value = float(np.mean(np.abs(actual[mask] - predicted[mask])))
        if value < best_mae:
            best_name = column
            best_mae = value
    return best_name, best_mae


def baseline_names() -> tuple[str, ...]:
    """Names of the simple baselines, in reporting order."""
    return BASELINE_COLUMNS
