"""Seasonal groundwater forecasting and stress-classifier prototype."""

from .config import ClassifierConfig, ModelConfig, SplitConfig
from .data import (
    DataValidationError,
    add_rainfall_features,
    attach_observation_dates,
    build_transitions,
    load_project_data,
    qualify_modelling_rows,
    split_by_target_date,
)
from .model import ConformalCalibrator, QuantileForecaster
from .stress import StressClassifier

__all__ = [
    "ClassifierConfig",
    "ModelConfig",
    "SplitConfig",
    "DataValidationError",
    "add_rainfall_features",
    "attach_observation_dates",
    "build_transitions",
    "load_project_data",
    "qualify_modelling_rows",
    "split_by_target_date",
    "ConformalCalibrator",
    "QuantileForecaster",
    "StressClassifier",
]
