"""Candidate forecasters and training-only candidate selection.

Candidates differ in two defensible ways:

* estimator: direct HistGradientBoosting quantiles or linear quantile regression;
* target: the raw seasonal change or a residual around a training-only drift
  offset (nominal-season or station drift).

Selection uses expanding-window validation inside the training period only.
The held-out test period is never touched, so the reported test score remains an
honest out-of-sample estimate of the *selected* pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Iterable

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import QuantileRegressor
from sklearn.pipeline import Pipeline

from .baselines import drift_tables
from .config import ModelConfig
from .features import FeatureEncoder


class CandidateError(ValueError):
    """Raised when candidate selection cannot proceed."""


@dataclass(frozen=True)
class CandidateSpec:
    name: str
    kind: str  # "hgb" or "linear"
    offset: str  # "none", "nominal_season" or "station"


CANDIDATES: tuple[CandidateSpec, ...] = (
    CandidateSpec("hgb_direct", "hgb", "none"),
    CandidateSpec("hgb_nominal_season_residual", "hgb", "nominal_season"),
    CandidateSpec("hgb_station_residual", "hgb", "station"),
    CandidateSpec("linear_quantile_direct", "linear", "none"),
    CandidateSpec("linear_quantile_nominal_season_residual", "linear", "nominal_season"),
)


def offset_changes(frame: pd.DataFrame, tables: dict[str, object],
                   offset: str) -> np.ndarray:
    """Return the drift offset (a change in metres) for each row."""
    if offset == "none":
        return np.zeros(len(frame), dtype=float)
    global_mean = float(tables["global_change_m"])
    season = tables["season"]
    season_change = frame["origin_season"].map(season["_mean_change"]).fillna(global_mean)
    if offset == "nominal_season":
        return season_change.to_numpy(dtype=float)
    if offset == "station":
        station = tables["station"]
        season_values = season_change.to_numpy(dtype=float)
        values: list[float] = []
        for position, row in enumerate(frame.itertuples(index=False)):
            key = (str(row.station_id), str(row.origin_season))
            if key in station.index:
                values.append(float(station.loc[key, "_mean_change"]))
            else:
                values.append(float(season_values[position]))
        return np.asarray(values, dtype=float)
    raise CandidateError(f"unsupported offset: {offset!r}")


def _estimator(kind: str, quantile: float, config: ModelConfig):
    if kind == "hgb":
        return HistGradientBoostingRegressor(
            loss="quantile", quantile=quantile,
            max_iter=config.max_iter, learning_rate=config.learning_rate,
            max_leaf_nodes=config.max_leaf_nodes,
            min_samples_leaf=config.min_samples_leaf,
            l2_regularization=config.l2_regularization,
            random_state=config.random_state, early_stopping=config.early_stopping,
        )
    if kind == "linear":
        return Pipeline([
            ("impute", SimpleImputer(strategy="median")),
            ("quantile", QuantileRegressor(
                quantile=quantile, alpha=0.0001, solver="highs",
                fit_intercept=True,
            )),
        ])
    raise CandidateError(f"unsupported candidate kind: {kind!r}")


@dataclass
class CandidateForecaster:
    """Quantile forecaster for either a direct or residual target."""

    spec: CandidateSpec
    config: ModelConfig = field(default_factory=ModelConfig)
    models_: dict[float, object] = field(default_factory=dict, init=False)
    offset_kind_: str = "none"
    n_train_: int = 0

    def fit(self, X: pd.DataFrame, y_change: Iterable[float],
            offset_train: np.ndarray | None = None) -> "CandidateForecaster":
        y = np.asarray(list(y_change), dtype=float)
        offset = (np.zeros(len(y), dtype=float) if offset_train is None
                  else np.asarray(offset_train, dtype=float))
        if len(X) != len(y) or len(y) != len(offset):
            raise CandidateError("X, y_change and offset have different lengths")
        residual = y - offset
        if not np.isfinite(residual).all():
            raise CandidateError("candidate target contains non-finite values")
        if len(X) < self.config.min_training_rows:
            raise CandidateError(
                f"only {len(X)} training rows; at least "
                f"{self.config.min_training_rows} are required"
            )
        self.models_ = {}
        for q in self.config.quantiles:
            estimator = _estimator(self.spec.kind, float(q), self.config)
            estimator.fit(X, residual)
            self.models_[float(q)] = estimator
        self.offset_kind_ = self.spec.offset
        self.n_train_ = len(X)
        return self

    def predict_change(self, X: pd.DataFrame,
                       offset: np.ndarray | None = None) -> pd.DataFrame:
        if not self.models_:
            raise CandidateError("CandidateForecaster must be fitted before predict")
        base = (np.zeros(len(X), dtype=float) if offset is None
                else np.asarray(offset, dtype=float))
        columns = []
        for q in self.config.quantiles:
            columns.append(self.models_[float(q)].predict(X) + base)
        arr = np.sort(np.column_stack(columns), axis=1)
        if arr.shape[1] == 1:
            arr = np.repeat(arr, 3, axis=1)
        elif arr.shape[1] != 3:
            raise CandidateError(
                f"expected 1 or 3 quantiles, got {arr.shape[1]}"
            )
        return pd.DataFrame({
            "change_q10": arr[:, 0],
            "change_q50": arr[:, 1],
            "change_q90": arr[:, 2],
        }, index=X.index)

    def predict_depth(self, X: pd.DataFrame, depth_now: Iterable[float],
                      offset: np.ndarray | None = None) -> pd.DataFrame:
        change = self.predict_change(X, offset=offset)
        base = np.asarray(list(depth_now), dtype=float)
        q10 = np.maximum(base + change["change_q10"].to_numpy(), 0.0)
        q50 = np.maximum(base + change["change_q50"].to_numpy(), 0.0)
        q90 = np.maximum(base + change["change_q90"].to_numpy(), 0.0)
        arr = np.sort(np.column_stack([q10, q50, q90]), axis=1)
        return pd.DataFrame({
            "change_q10": change["change_q10"].to_numpy(),
            "change_q50": change["change_q50"].to_numpy(),
            "change_q90": change["change_q90"].to_numpy(),
            "q10": arr[:, 0],
            "q50": arr[:, 1],
            "q90": arr[:, 2],
        }, index=X.index)


def _median_config(config: ModelConfig) -> ModelConfig:
    return replace(config, quantiles=(0.50,))


def expanding_folds(train: pd.DataFrame, n_folds: int | None = None,
                    min_fold_train: int = 60) -> list[tuple[int, pd.DataFrame, pd.DataFrame]]:
    """Expanding-window folds restricted to the training period.

    By default every year with enough preceding training data is used, which is
    more stable than arbitrarily choosing the last three years.
    """
    frame = train.copy()
    frame["_target_year"] = pd.to_datetime(frame["target_date"]).dt.year
    years = sorted(int(y) for y in frame["_target_year"].dropna().unique())
    if n_folds is not None:
        years = years[-n_folds:]
    folds: list[tuple[int, pd.DataFrame, pd.DataFrame]] = []
    for year in years:
        fit = frame[frame["_target_year"] < year]
        valid = frame[frame["_target_year"] == year]
        if len(fit) >= min_fold_train and len(valid) >= 2:
            folds.append((year, fit, valid))
    return folds


def _score_candidate(spec: CandidateSpec, fit: pd.DataFrame,
                     valid: pd.DataFrame, config: ModelConfig) -> tuple[float, float]:
    encoder = FeatureEncoder().fit(fit)
    X_fit = encoder.transform(fit)
    X_valid = encoder.transform(valid)
    tables = drift_tables(fit)
    offset_fit = offset_changes(fit, tables, spec.offset)
    offset_valid = offset_changes(valid, tables, spec.offset)
    model = CandidateForecaster(spec, _median_config(config)).fit(
        X_fit, fit["target_change_m"], offset_train=offset_fit
    )
    pred = model.predict_change(X_valid, offset=offset_valid)["change_q50"]
    depth = np.maximum(valid["depth_now_m"].to_numpy() + pred.to_numpy(), 0.0)
    actual = valid["target_depth_m"].to_numpy(dtype=float)
    return (
        float(np.mean(np.abs(actual - depth))),
        float(np.sqrt(np.mean((actual - depth) ** 2))),
    )


def station_holdout_cv(
    train: pd.DataFrame,
    config: ModelConfig,
    candidates: Iterable[CandidateSpec] = CANDIDATES,
    min_fit_rows: int = 60,
) -> pd.DataFrame:
    """Leave-one-station-out CV inside the training period.

    This catches candidates that fit the training stations but extrapolate
    badly to a station the model has not seen.  It is still training-only.
    """
    rows: list[dict[str, object]] = []
    stations = sorted(train["station_id"].astype(str).unique())
    for spec in candidates:
        station_mae: list[float] = []
        station_rmse: list[float] = []
        for sid in stations:
            fit = train[train["station_id"].astype(str) != sid]
            valid = train[train["station_id"].astype(str) == sid]
            if len(fit) < min_fit_rows or len(valid) < 2:
                continue
            mae_value, rmse_value = _score_candidate(spec, fit, valid, config)
            station_mae.append(mae_value)
            station_rmse.append(rmse_value)
        rows.append({
            "candidate": spec.name,
            "loso_n_stations": len(station_mae),
            "loso_mae_m": float(np.mean(station_mae)) if station_mae else float("nan"),
            "loso_rmse_m": float(np.sqrt(np.mean(np.square(station_rmse))))
            if station_rmse else float("nan"),
            "loso_worst_station_mae_m": float(np.max(station_mae))
            if station_mae else float("nan"),
        })
    return pd.DataFrame(rows)


def cross_validate_candidates(
    train: pd.DataFrame,
    config: ModelConfig,
    candidates: Iterable[CandidateSpec] = CANDIDATES,
    n_folds: int | None = None,
    min_fold_train: int = 60,
) -> pd.DataFrame:
    """Score candidates with temporal and station-holdout CV (training only).

    The selection score is the average of temporal expanding-window MAE and
    leave-one-station-out MAE.  Both are computed inside the training period;
    the held-out test period is never used.
    """
    folds = expanding_folds(train, n_folds=n_folds, min_fold_train=min_fold_train)
    if not folds:
        raise CandidateError("no training-only validation folds available")
    rows: list[dict[str, object]] = []
    for spec in candidates:
        fold_mae: list[float] = []
        fold_rmse: list[float] = []
        fold_persistence: list[float] = []
        fold_drift: list[float] = []
        n_validation = 0
        for year, fit, valid in folds:
            mae_value, rmse_value = _score_candidate(spec, fit, valid, config)
            actual = valid["target_depth_m"].to_numpy(dtype=float)
            tables = drift_tables(fit)
            offset_valid = offset_changes(valid, tables, spec.offset)
            fold_mae.append(mae_value)
            fold_rmse.append(rmse_value)
            fold_persistence.append(float(np.mean(
                np.abs(actual - valid["depth_now_m"].to_numpy(dtype=float))
            )))
            drift_depth = valid["depth_now_m"].to_numpy() + offset_valid
            fold_drift.append(float(np.mean(np.abs(actual - drift_depth))))
            n_validation += len(valid)
        rows.append({
            "candidate": spec.name,
            "kind": spec.kind,
            "offset": spec.offset,
            "n_folds": len(folds),
            "n_validation": int(n_validation),
            "cv_mae_m": float(np.mean(fold_mae)),
            "cv_rmse_m": float(np.sqrt(np.mean(np.square(fold_rmse)))),
            "cv_persistence_mae_m": float(np.mean(fold_persistence)),
            "cv_drift_mae_m": float(np.mean(fold_drift)),
        })
    result = pd.DataFrame(rows)
    loso = station_holdout_cv(train, config, candidates)
    result = result.merge(loso, on="candidate", how="left", validate="one_to_one")
    result["robust_mae_m"] = 0.5 * (result["cv_mae_m"] + result["loso_mae_m"])
    result["robust_rank"] = result["robust_mae_m"].rank(method="min").astype(int)
    return result.sort_values(["robust_mae_m", "candidate"]).reset_index(drop=True)


# A priori tie-break: prefer direct-target models, then HGB over linear.  This
# only matters when robust scores are effectively tied.
_COMPLEXITY: dict[str, int] = {
    "hgb_direct": 0,
    "hgb_nominal_season_residual": 1,
    "hgb_station_residual": 2,
    "linear_quantile_direct": 3,
    "linear_quantile_nominal_season_residual": 4,
}


def select_candidate(scores: pd.DataFrame) -> CandidateSpec:
    """Return the candidate with the best combined temporal/station CV score."""
    if scores.empty:
        raise CandidateError("candidate score table is empty")
    table = scores.copy()
    table["_complexity"] = table["candidate"].map(_COMPLEXITY).fillna(99)
    table = table.sort_values(["robust_mae_m", "_complexity", "candidate"])
    name = str(table.iloc[0]["candidate"])
    for spec in CANDIDATES:
        if spec.name == name:
            return spec
    raise CandidateError(f"selected candidate {name!r} is not a known spec")
