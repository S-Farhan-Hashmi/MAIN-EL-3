"""Quantile gradient-boosting forecaster and split-conformal calibration."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .config import ModelConfig


class ModelContractError(ValueError):
    """Raised when a model input or quantile output violates the contract."""


def sort_quantiles(q10: np.ndarray, q50: np.ndarray, q90: np.ndarray,
                   lower_bound: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Clip to a physical lower bound and enforce q10 <= q50 <= q90."""
    arr = np.column_stack([
        np.asarray(q10, dtype=float),
        np.asarray(q50, dtype=float),
        np.asarray(q90, dtype=float),
    ])
    arr = np.maximum(arr, lower_bound)
    arr = np.sort(arr, axis=1)
    return arr[:, 0], arr[:, 1], arr[:, 2]


@dataclass
class QuantileForecaster:
    """Three direct quantile models for the change in depth.

    Each model predicts ``target_change_m``.  Depth forecasts are reconstructed
    later as ``depth_now_m + predicted_change``.
    """

    config: ModelConfig = field(default_factory=ModelConfig)
    models_: dict[float, HistGradientBoostingRegressor] = field(default_factory=dict, init=False)
    n_train_: int = 0

    def _model(self, quantile: float) -> HistGradientBoostingRegressor:
        return HistGradientBoostingRegressor(
            loss="quantile",
            quantile=quantile,
            max_iter=self.config.max_iter,
            learning_rate=self.config.learning_rate,
            max_leaf_nodes=self.config.max_leaf_nodes,
            min_samples_leaf=self.config.min_samples_leaf,
            l2_regularization=self.config.l2_regularization,
            random_state=self.config.random_state,
            early_stopping=self.config.early_stopping,
        )

    def fit(self, X: pd.DataFrame, y_change: pd.Series | np.ndarray) -> "QuantileForecaster":
        y = np.asarray(y_change, dtype=float)
        if len(X) != len(y):
            raise ModelContractError("X and y_change have different lengths")
        if not np.isfinite(y).all():
            raise ModelContractError("target_change_m contains non-finite values")
        if len(X) < self.config.min_training_rows:
            raise ModelContractError(
                f"only {len(X)} training rows; at least "
                f"{self.config.min_training_rows} are required for the quantile model"
            )
        self.models_ = {}
        for q in self.config.quantiles:
            model = self._model(float(q))
            model.fit(X, y)
            self.models_[float(q)] = model
        self.n_train_ = len(X)
        return self

    def predict_change(self, X: pd.DataFrame) -> pd.DataFrame:
        if not self.models_:
            raise ModelContractError("QuantileForecaster must be fitted before predict")
        preds = {
            q: model.predict(X)
            for q, model in self.models_.items()
        }
        ordered = [preds[float(q)] for q in self.config.quantiles]
        arr = np.column_stack(ordered)
        # Sort predictions per row so crossing quantiles cannot occur.  The
        # resulting labels remain tied to the sorted order (low, median, high).
        arr = np.sort(arr, axis=1)
        return pd.DataFrame({
            "change_q10": arr[:, 0],
            "change_q50": arr[:, 1],
            "change_q90": arr[:, 2],
        }, index=X.index)

    def predict_depth(self, X: pd.DataFrame, depth_now: Iterable[float]) -> pd.DataFrame:
        change = self.predict_change(X)
        base = np.asarray(list(depth_now), dtype=float)
        if len(base) != len(change):
            raise ModelContractError("depth_now length does not match X")
        q10, q50, q90 = sort_quantiles(
            base + change["change_q10"].to_numpy(),
            base + change["change_q50"].to_numpy(),
            base + change["change_q90"].to_numpy(),
            lower_bound=0.0,
        )
        return pd.DataFrame({
            "change_q10": change["change_q10"].to_numpy(),
            "change_q50": change["change_q50"].to_numpy(),
            "change_q90": change["change_q90"].to_numpy(),
            "q10": q10,
            "q50": q50,
            "q90": q90,
        }, index=X.index)


@dataclass
class ConformalCalibrator:
    """Split-conformal calibration of the lower and upper interval bounds.

    The model is fitted on the training period and calibrated on a separate,
    chronologically later period.  Each tail is calibrated at ``alpha / 2`` so
    the nominal central interval is ``1 - alpha``.
    """

    alpha: float = 0.20
    adjustment_low_: float = 0.0
    adjustment_high_: float = 0.0
    n_calibration_: int = 0
    tail_level_: float = 0.0

    def fit(
        self,
        q10_cal: Iterable[float],
        q90_cal: Iterable[float],
        y_cal: Iterable[float],
        alpha: float | None = None,
        min_rows: int = 10,
    ) -> "ConformalCalibrator":
        if alpha is not None:
            self.alpha = float(alpha)
        if not 0.0 < self.alpha < 1.0:
            raise ModelContractError("alpha must be in (0, 1)")
        q10 = np.asarray(list(q10_cal), dtype=float)
        q90 = np.asarray(list(q90_cal), dtype=float)
        y = np.asarray(list(y_cal), dtype=float)
        if not (len(q10) == len(q90) == len(y)):
            raise ModelContractError("calibration arrays have different lengths")
        if not (np.isfinite(q10).all() and np.isfinite(q90).all() and np.isfinite(y).all()):
            raise ModelContractError("calibration inputs contain non-finite values")
        if len(y) < min_rows:
            raise ModelContractError(
                f"only {len(y)} calibration rows; at least {min_rows} are required"
            )
        tail_alpha = self.alpha / 2.0
        n = len(y)
        # Finite-sample conformal quantile level.
        self.tail_level_ = min(1.0, float(np.ceil((n + 1) * (1.0 - tail_alpha)) / n))
        low_scores = q10 - y          # positive when actual is below q10
        high_scores = y - q90         # positive when actual is above q90
        self.adjustment_low_ = float(
            np.quantile(low_scores, self.tail_level_, method="higher")
        )
        self.adjustment_high_ = float(
            np.quantile(high_scores, self.tail_level_, method="higher")
        )
        self.n_calibration_ = n
        return self

    def apply(self, q10: Iterable[float], q50: Iterable[float],
              q90: Iterable[float]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if self.n_calibration_ == 0:
            raise ModelContractError("ConformalCalibrator must be fitted before apply")
        low = np.asarray(list(q10), dtype=float) - self.adjustment_low_
        mid = np.asarray(list(q50), dtype=float)
        high = np.asarray(list(q90), dtype=float) + self.adjustment_high_
        return sort_quantiles(low, mid, high, lower_bound=0.0)

    @property
    def nominal_coverage(self) -> float:
        return 1.0 - self.alpha

    def as_dict(self) -> dict[str, object]:
        return {
            "alpha": float(self.alpha),
            "nominal_coverage": float(self.nominal_coverage),
            "tail_alpha": float(self.alpha / 2.0),
            "tail_conformal_level": float(self.tail_level_),
            "adjustment_low_m": float(self.adjustment_low_),
            "adjustment_high_m": float(self.adjustment_high_),
            "n_calibration": int(self.n_calibration_),
        }


def interval_metrics(y: Iterable[float], q10: Iterable[float],
                     q90: Iterable[float]) -> dict[str, float]:
    y = np.asarray(list(y), dtype=float)
    low = np.asarray(list(q10), dtype=float)
    high = np.asarray(list(q90), dtype=float)
    inside = (low <= y) & (y <= high)
    return {
        "coverage": float(np.mean(inside)) if len(y) else float("nan"),
        "mean_width_m": float(np.mean(high - low)) if len(y) else float("nan"),
        "n": int(len(y)),
    }


def pinball_loss(y: Iterable[float], q: Iterable[float], alpha: float) -> float:
    y = np.asarray(list(y), dtype=float)
    q = np.asarray(list(q), dtype=float)
    if len(y) == 0:
        return float("nan")
    residual = y - q
    return float(np.mean(np.maximum(alpha * residual, (alpha - 1.0) * residual)))
