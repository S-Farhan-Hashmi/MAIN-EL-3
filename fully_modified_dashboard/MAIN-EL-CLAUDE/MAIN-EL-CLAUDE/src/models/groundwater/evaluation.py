"""Baselines, pooled/per-group metrics, uncertainty and training-only CV."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .baselines import BASELINE_COLUMNS, add_baseline_predictions
from .config import ModelConfig
from .features import FeatureEncoder
from .model import interval_metrics, pinball_loss


class EvaluationError(ValueError):
    """Raised when evaluation inputs are incomplete or inconsistent."""


def mae(actual: Iterable[float], predicted: Iterable[float]) -> float:
    a = np.asarray(list(actual), dtype=float)
    p = np.asarray(list(predicted), dtype=float)
    mask = np.isfinite(a) & np.isfinite(p)
    if mask.sum() == 0:
        return float("nan")
    return float(np.mean(np.abs(a[mask] - p[mask])))


def rmse(actual: Iterable[float], predicted: Iterable[float]) -> float:
    a = np.asarray(list(actual), dtype=float)
    p = np.asarray(list(predicted), dtype=float)
    mask = np.isfinite(a) & np.isfinite(p)
    if mask.sum() == 0:
        return float("nan")
    return float(np.sqrt(np.mean((a[mask] - p[mask]) ** 2)))


def skill_vs_persistence(model_rmse: float, persistence_rmse: float) -> float:
    if not np.isfinite(model_rmse) or not np.isfinite(persistence_rmse):
        return float("nan")
    if persistence_rmse == 0:
        return float("nan")
    return float(1.0 - model_rmse / persistence_rmse)


def nash_sutcliffe(actual: Iterable[float], predicted: Iterable[float]) -> float:
    """Per-station NSE; undefined for fewer than two values or zero variance."""
    a = np.asarray(list(actual), dtype=float)
    p = np.asarray(list(predicted), dtype=float)
    mask = np.isfinite(a) & np.isfinite(p)
    a, p = a[mask], p[mask]
    if len(a) < 2:
        return float("nan")
    denominator = float(np.sum((a - a.mean()) ** 2))
    if denominator == 0.0:
        return float("nan")
    return float(1.0 - np.sum((a - p) ** 2) / denominator)


def add_baselines(predictions: pd.DataFrame, train: pd.DataFrame,
                  panel: pd.DataFrame | None = None,
                  min_climatology_obs: int = 2,
                  min_station_obs: int = 8) -> pd.DataFrame:
    """Add persistence, drift, seasonal-naive and climatology predictions.

    Delegates to :mod:`baselines` so the drift definitions live in one place.
    """
    return add_baseline_predictions(
        predictions, train, panel=panel,
        min_climatology_obs=min_climatology_obs,
        min_station_obs=min_station_obs,
    )


def wilson_interval(successes: int, n: int, z: float = 1.959963984540054) -> dict[str, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        return {"n": 0, "proportion": float("nan"),
                "ci95_low": float("nan"), "ci95_high": float("nan")}
    p = successes / n
    denominator = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return {
        "n": int(n),
        "successes": int(successes),
        "proportion": float(p),
        "ci95_low": float(max(0.0, centre - half)),
        "ci95_high": float(min(1.0, centre + half)),
    }


def paired_bootstrap_difference(
    frame: pd.DataFrame,
    baseline_col: str,
    model_col: str = "q50",
    metric: str = "mae",
    n_boot: int = 2000,
    seed: int = 42,
    cluster_col: str | None = None,
) -> dict[str, object]:
    """Bootstrap CI for (model - baseline) error, paired by row.

    Positive values mean the model is worse.  With ``cluster_col`` the resampling
    unit is the cluster (for example ``station_id``) so repeated observations at
    one station are not treated as independent.
    """
    required = {"target_depth_m", model_col, baseline_col}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise EvaluationError(f"bootstrap frame missing columns: {missing}")
    data = frame.dropna(subset=["target_depth_m", model_col, baseline_col])
    if data.empty:
        return {"difference": float("nan"), "ci95_low": float("nan"),
                "ci95_high": float("nan"), "n_rows": 0, "n_boot": 0}
    actual = data["target_depth_m"].to_numpy(dtype=float)
    model = data[model_col].to_numpy(dtype=float)
    baseline = data[baseline_col].to_numpy(dtype=float)

    def loss(a: np.ndarray, p: np.ndarray) -> float:
        if metric == "mae":
            return float(np.mean(np.abs(a - p)))
        if metric == "rmse":
            return float(np.sqrt(np.mean((a - p) ** 2)))
        raise EvaluationError(f"unsupported bootstrap metric: {metric!r}")

    point = loss(actual, model) - loss(actual, baseline)
    rng = np.random.default_rng(seed)
    draws: list[float] = []
    if cluster_col is None:
        n = len(data)
        for _ in range(n_boot):
            idx = rng.integers(0, n, size=n)
            draws.append(loss(actual[idx], model[idx]) - loss(actual[idx], baseline[idx]))
        n_units = n
        resampling_unit = "row"
    else:
        if cluster_col not in data.columns:
            raise EvaluationError(f"cluster column {cluster_col!r} not found")
        units = [np.asarray(idx) for idx in data.groupby(cluster_col, sort=True).indices.values()]
        for _ in range(n_boot):
            chosen = rng.integers(0, len(units), size=len(units))
            idx = np.concatenate([units[i] for i in chosen])
            draws.append(loss(actual[idx], model[idx]) - loss(actual[idx], baseline[idx]))
        n_units = len(units)
        resampling_unit = str(cluster_col)
    draws_arr = np.asarray(draws)
    return {
        "metric": metric,
        "difference": float(point),
        "ci95_low": float(np.quantile(draws_arr, 0.025)),
        "ci95_high": float(np.quantile(draws_arr, 0.975)),
        "prob_model_better": float(np.mean(draws_arr < 0)),
        "n_rows": int(len(data)),
        "n_boot": int(n_boot),
        "resampling_unit": resampling_unit,
        "n_units": int(n_units),
    }


def baseline_comparison(predictions: pd.DataFrame,
                        baselines: Iterable[str] = BASELINE_COLUMNS) -> pd.DataFrame:
    """MAE/RMSE for every simple baseline plus the median model forecast."""
    actual = predictions["target_depth_m"]
    rows: list[dict[str, object]] = []
    candidates = [("model_q50", "q50")] + [(b, b) for b in baselines
                                           if b in predictions.columns]
    for label, column in candidates:
        valid = predictions.dropna(subset=[column])
        if valid.empty:
            continue
        rows.append({
            "forecast": label,
            "n": int(len(valid)),
            "mae_m": mae(valid["target_depth_m"], valid[column]),
            "rmse_m": rmse(valid["target_depth_m"], valid[column]),
        })
    result = pd.DataFrame(rows)
    if not result.empty:
        result["mae_rank"] = result["mae_m"].rank(method="min")
        result = result.sort_values("mae_m").reset_index(drop=True)
    return result


def best_baseline(predictions: pd.DataFrame,
                  baselines: Iterable[str] = BASELINE_COLUMNS) -> dict[str, object]:
    """Identify the best simple baseline on the rows supplied."""
    comparison = baseline_comparison(predictions, baselines)
    simple = comparison[comparison["forecast"] != "model_q50"]
    if simple.empty:
        return {"name": None, "mae_m": float("nan"), "rmse_m": float("nan")}
    best = simple.iloc[0]
    return {
        "name": str(best["forecast"]),
        "mae_m": float(best["mae_m"]),
        "rmse_m": float(best["rmse_m"]),
    }


def _basic_metrics(frame: pd.DataFrame, model_col: str = "q50",
                   naive_scale_m: float | None = None) -> dict[str, float]:
    actual = frame["target_depth_m"]
    model = frame[model_col]
    persistence = frame["persistence_depth_m"]
    model_rmse = rmse(actual, model)
    persistence_rmse = rmse(actual, persistence)
    model_mae = mae(actual, model)
    persistence_mae = mae(actual, persistence)
    result = {
        "n": int(len(frame)),
        "mae_m": model_mae,
        "rmse_m": model_rmse,
        "persistence_mae_m": persistence_mae,
        "persistence_rmse_m": persistence_rmse,
        "skill_vs_persistence": skill_vs_persistence(model_rmse, persistence_rmse),
        "mae_skill_vs_persistence": (
            float(1.0 - model_mae / persistence_mae) if persistence_mae else float("nan")
        ),
        "mean_signed_error_m": float(np.nanmean(np.asarray(model, dtype=float)
                                                - np.asarray(actual, dtype=float))),
        "median_abs_error_m": float(np.nanmedian(np.abs(
            np.asarray(actual, dtype=float) - np.asarray(model, dtype=float)
        ))),
    }
    if naive_scale_m is not None and np.isfinite(naive_scale_m) and naive_scale_m > 0:
        # MASE with the training-period one-step naive absolute change as scale.
        result["mase"] = float(model_mae / naive_scale_m)
    else:
        result["mase"] = float("nan")
    return result


def _coverage_block(frame: pd.DataFrame) -> dict[str, float]:
    interval = interval_metrics(frame["target_depth_m"], frame["q10"], frame["q90"])
    success = int(np.sum(
        (frame["q10"] <= frame["target_depth_m"])
        & (frame["target_depth_m"] <= frame["q90"])
    ))
    block = wilson_interval(success, int(len(frame)))
    return {
        "coverage": interval["coverage"],
        "mean_width_m": interval["mean_width_m"],
        "coverage_wilson_ci95_low": block["ci95_low"],
        "coverage_wilson_ci95_high": block["ci95_high"],
        "coverage_successes": block.get("successes", 0),
    }


def overall_metrics(predictions: pd.DataFrame,
                    naive_scale_m: float | None = None) -> dict[str, object]:
    """Metrics for the median forecast and all requested baselines."""
    required = {
        "target_depth_m", "q10", "q50", "q90", "persistence_depth_m",
        "climatology_depth_m", "target_change_m",
    }
    missing = sorted(required - set(predictions.columns))
    if missing:
        raise EvaluationError(f"prediction frame missing columns: {missing}")
    basic = _basic_metrics(predictions, "q50", naive_scale_m=naive_scale_m)
    interval = _coverage_block(predictions)
    clim = predictions.dropna(subset=["climatology_depth_m"])
    clim_metrics = {
        "n": int(len(clim)),
        "mae_m": mae(clim["target_depth_m"], clim["climatology_depth_m"]),
        "rmse_m": rmse(clim["target_depth_m"], clim["climatology_depth_m"]),
    }
    summary = best_baseline(predictions)
    best_col = {
        "persistence_depth_m": "persistence_depth_m",
        "drift_global_depth_m": "drift_global_depth_m",
        "drift_nominal_season_depth_m": "drift_nominal_season_depth_m",
        "drift_station_depth_m": "drift_station_depth_m",
        "seasonal_naive_depth_m": "seasonal_naive_depth_m",
        "climatology_depth_m": "climatology_depth_m",
    }.get(str(summary.get("name")), None)
    result = {
        **basic,
        "stations": int(predictions["station_id"].nunique()),
        "interval_coverage": interval["coverage"],
        "interval_mean_width_m": interval["mean_width_m"],
        "coverage_wilson_ci95_low": interval["coverage_wilson_ci95_low"],
        "coverage_wilson_ci95_high": interval["coverage_wilson_ci95_high"],
        "coverage_successes": interval["coverage_successes"],
        "pinball_q10": pinball_loss(predictions["target_depth_m"], predictions["q10"], 0.10),
        "pinball_q50": pinball_loss(predictions["target_depth_m"], predictions["q50"], 0.50),
        "pinball_q90": pinball_loss(predictions["target_depth_m"], predictions["q90"], 0.90),
        "climatology": clim_metrics,
        "climatology_rows_available": int(len(clim)),
        "best_simple_baseline": summary,
        "model_minus_best_baseline_mae_m": (
            float(basic["mae_m"] - summary["mae_m"])
            if np.isfinite(summary.get("mae_m", float("nan"))) else float("nan")
        ),
    }
    if best_col is not None and best_col in predictions.columns:
        baseline_actual = predictions["target_depth_m"]
        baseline_pred = predictions[best_col]
        result["best_baseline_mae_m"] = mae(baseline_actual, baseline_pred)
        result["best_baseline_rmse_m"] = rmse(baseline_actual, baseline_pred)
        result["skill_vs_best_baseline"] = skill_vs_persistence(
            basic["rmse_m"], result["best_baseline_rmse_m"]
        )
        result["best_baseline_column"] = best_col
    return result


def per_group_metrics(predictions: pd.DataFrame, by: str,
                      include_nse: bool = False,
                      naive_scale_m: float | None = None) -> pd.DataFrame:
    """Metrics by a grouping column.  NSE is only computed when requested."""
    if by not in predictions.columns:
        raise EvaluationError(f"grouping column {by!r} not found")
    rows: list[dict[str, object]] = []
    for key, group in predictions.groupby(by, dropna=False, sort=True):
        metrics = _basic_metrics(group, "q50", naive_scale_m=naive_scale_m)
        metrics[by] = key
        metrics["stations"] = int(group["station_id"].nunique())
        interval = _coverage_block(group)
        metrics["interval_coverage"] = interval["coverage"]
        metrics["interval_mean_width_m"] = interval["mean_width_m"]
        metrics["coverage_wilson_ci95_low"] = interval["coverage_wilson_ci95_low"]
        metrics["coverage_wilson_ci95_high"] = interval["coverage_wilson_ci95_high"]
        if include_nse:
            metrics["nse"] = nash_sutcliffe(group["target_depth_m"], group["q50"])
            metrics["nse_persistence"] = nash_sutcliffe(
                group["target_depth_m"], group["persistence_depth_m"]
            )
        rows.append(metrics)
    return pd.DataFrame(rows)


def error_analysis(predictions: pd.DataFrame, top_n: int = 15) -> pd.DataFrame:
    """Chronological error table sorted by absolute median-forecast error."""
    out = predictions.copy()
    out["signed_error_m"] = out["q50"] - out["target_depth_m"]
    out["absolute_error_m"] = out["signed_error_m"].abs()
    out["persistence_absolute_error_m"] = (
        out["persistence_depth_m"] - out["target_depth_m"]
    ).abs()
    cols = [
        "station_id", "station_name", "origin_date", "target_date",
        "target_season", "horizon_days", "depth_now_m", "target_depth_m",
        "q10", "q50", "q90", "signed_error_m", "absolute_error_m",
        "persistence_absolute_error_m", "suspect_jump_target",
    ]
    cols = [c for c in cols if c in out.columns]
    return out.sort_values(
        ["absolute_error_m", "target_date"], ascending=[False, True]
    ).head(top_n)[cols].reset_index(drop=True)


def subset_metrics(predictions: pd.DataFrame, masks: Mapping[str, pd.Series],
                   naive_scale_m: float | None = None) -> dict[str, dict[str, object]]:
    """Metrics on explicitly labelled subsets, never silently dropping rows."""
    out: dict[str, dict[str, object]] = {}
    for name, mask in masks.items():
        frame = predictions.loc[mask].copy()
        if frame.empty:
            out[name] = {"n": 0}
            continue
        out[name] = overall_metrics(frame, naive_scale_m=naive_scale_m)
    return out


def rolling_origin_cv(train: pd.DataFrame, config: ModelConfig,
                      validation_years: Iterable[int] | None = None
                      ) -> pd.DataFrame:
    """Training-only expanding-window CV for the median quantile model.

    This is deliberately restricted to the training period.  When
    ``validation_years`` is omitted, the last three years present in the training
    targets are used.  It is a diagnostic, never a tuning loop against the
    held-out test period.
    """
    rows: list[dict[str, object]] = []
    train = train.copy()
    train["target_year"] = train["target_date"].dt.year
    if validation_years is None:
        years = sorted(int(y) for y in train["target_year"].dropna().unique())
        validation_years = tuple(years[-3:])
    for year in validation_years:
        fit = train[train["target_year"] < year].copy()
        valid = train[train["target_year"] == year].copy()
        if len(fit) < config.min_training_rows or len(valid) < 2:
            continue
        encoder = FeatureEncoder().fit(fit)
        X_fit = encoder.transform(fit)
        X_valid = encoder.transform(valid)
        model = HistGradientBoostingRegressor(
            loss="quantile", quantile=0.50,
            max_iter=config.max_iter, learning_rate=config.learning_rate,
            max_leaf_nodes=config.max_leaf_nodes,
            min_samples_leaf=config.min_samples_leaf,
            l2_regularization=config.l2_regularization,
            random_state=config.random_state, early_stopping=config.early_stopping,
        )
        model.fit(X_fit, fit["target_change_m"])
        pred = valid["depth_now_m"].to_numpy() + model.predict(X_valid)
        pred = np.maximum(pred, 0.0)
        season_change = fit.groupby("origin_season")["target_change_m"].mean()
        drift = valid["depth_now_m"].to_numpy() + valid["origin_season"].map(
            season_change
        ).fillna(float(fit["target_change_m"].mean())).to_numpy()
        model_rmse = rmse(valid["target_depth_m"], pred)
        persistence_rmse = rmse(valid["target_depth_m"], valid["depth_now_m"])
        drift_rmse = rmse(valid["target_depth_m"], drift)
        rows.append({
            "validation_year": int(year),
            "n_train": int(len(fit)),
            "n_validation": int(len(valid)),
            "mae_m": mae(valid["target_depth_m"], pred),
            "rmse_m": model_rmse,
            "persistence_mae_m": mae(valid["target_depth_m"], valid["depth_now_m"]),
            "persistence_rmse_m": persistence_rmse,
            "drift_mae_m": mae(valid["target_depth_m"], drift),
            "drift_rmse_m": drift_rmse,
            "skill_vs_persistence": skill_vs_persistence(model_rmse, persistence_rmse),
            "skill_vs_drift": skill_vs_persistence(model_rmse, drift_rmse),
        })
    return pd.DataFrame(rows)
