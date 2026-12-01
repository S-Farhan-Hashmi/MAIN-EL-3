"""Origin-time feature encoding for the quantile forecaster.

The encoder is fitted on training rows only.  It one-hot encodes categorical
origin-time features and leaves numeric NaNs in place because
HistGradientBoostingRegressor handles missing values natively.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

import numpy as np
import pandas as pd

from .config import (
    CATEGORICAL_FEATURES,
    FORBIDDEN_FEATURE_TOKENS,
    NUMERIC_FEATURES,
    TARGET_COLUMN,
)


class FeatureContractError(ValueError):
    """Raised when a feature frame violates the origin-time contract."""


def assert_no_forbidden_features(columns: Iterable[str]) -> None:
    """Reject target/actual/future columns from the model input matrix."""
    bad = [
        c for c in columns
        if any(token in c.lower() for token in FORBIDDEN_FEATURE_TOKENS)
    ]
    if bad:
        raise FeatureContractError(f"forbidden target/future features requested: {bad}")


@dataclass
class FeatureEncoder:
    """Fit-on-train one-hot encoder with explicit handling of unseen levels."""

    numeric_features: tuple[str, ...] = NUMERIC_FEATURES
    categorical_features: tuple[str, ...] = CATEGORICAL_FEATURES
    numeric_: tuple[str, ...] = field(default=(), init=False)
    levels_: dict[str, list[str]] = field(default_factory=dict, init=False)
    feature_names_: list[str] = field(default_factory=list, init=False)

    def _check_columns(self, df: pd.DataFrame) -> None:
        required = set(self.numeric_features) | set(self.categorical_features)
        missing = sorted(required - set(df.columns))
        if missing:
            raise FeatureContractError(f"feature frame missing columns: {missing}")
        assert_no_forbidden_features(self.numeric_features)
        assert_no_forbidden_features(self.categorical_features)
        if TARGET_COLUMN in df.columns:
            # Target column may be present in the surrounding table, but the
            # encoder must never select it.  This is checked explicitly.
            pass

    def fit(self, train: pd.DataFrame) -> "FeatureEncoder":
        self._check_columns(train)
        # A numeric feature with no training values cannot be learned; drop it
        # using training data only.
        self.numeric_ = tuple(
            c for c in self.numeric_features
            if pd.to_numeric(train[c], errors="coerce").notna().any()
        )
        self.levels_ = {
            c: sorted(train[c].dropna().astype(str).unique().tolist())
            for c in self.categorical_features
        }
        dummy = self._transform_no_fit(train)
        self.feature_names_ = list(dummy.columns)
        return self

    def _transform_no_fit(self, df: pd.DataFrame) -> pd.DataFrame:
        out: dict[str, pd.Series] = {}
        for c in self.numeric_:
            out[c] = pd.to_numeric(df[c], errors="coerce").astype(float)
        for c in self.categorical_features:
            values = df[c].astype("string")
            levels = self.levels_[c]
            for level in levels:
                out[f"{c}={level}"] = (values == level).fillna(False).astype(float)
            # Explicit unseen flag instead of silently mapping to a real level.
            out[f"{c}=__UNKNOWN__"] = (
                (~values.isin(levels)) | values.isna()
            ).astype(float)
        return pd.DataFrame(out, index=df.index)

    def transform(self, df: pd.DataFrame) -> pd.DataFrame:
        if not self.levels_:
            raise FeatureContractError("FeatureEncoder must be fitted before transform")
        self._check_columns(df)
        out = self._transform_no_fit(df)
        # Reindex defensively so calibration/test always have identical columns.
        return out.reindex(columns=self.feature_names_)

    def fit_transform(self, train: pd.DataFrame) -> pd.DataFrame:
        return self.fit(train).transform(train)


def feature_manifest(encoder: FeatureEncoder) -> dict[str, object]:
    """Small serialisable description of the fitted encoder."""
    return {
        "numeric_features": list(encoder.numeric_),
        "categorical_features": list(encoder.categorical_features),
        "levels": {k: list(v) for k, v in encoder.levels_.items()},
        "encoded_feature_count": len(encoder.feature_names_),
        "encoded_feature_names": list(encoder.feature_names_),
    }


def assert_origin_time_features(df: pd.DataFrame) -> None:
    """Sanity check that selected feature columns are origin-time or static.

    This is a guard against accidental use of target columns.  It intentionally
    does not attempt to infer information flow from arbitrary column names.
    """
    selected = set(NUMERIC_FEATURES) | set(CATEGORICAL_FEATURES)
    assert_no_forbidden_features(selected)
    for col in ("target_depth_m", "target_change_m", "target_date", "target_season"):
        if col in selected:
            raise FeatureContractError(f"target column {col!r} selected as a feature")
