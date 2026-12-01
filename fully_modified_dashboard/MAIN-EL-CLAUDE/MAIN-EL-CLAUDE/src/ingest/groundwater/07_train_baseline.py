from pathlib import Path
import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.dummy import DummyRegressor

ROOT = Path(".")
DATA = ROOT / "data/processed/groundwater"
OUT = DATA

# Keep station IDs as strings to protect 15-digit identifiers.
gw = pd.read_csv(DATA / "gw_seasonal.csv",
                 dtype={"station_id": str})
rain = pd.read_csv(DATA / "chirps_monthly_2010_2024.csv",
                   dtype={"station_id": str})

# The seasonal CSV uses the actual observation month as its season label.
month_map = {"Jan": 1, "May": 5, "Aug": 8, "Nov": 11}
season_map = {
    "Jan": "winter",
    "May": "pre_monsoon",
    "Aug": "southwest_monsoon",
    "Nov": "post_monsoon",
}

gw["month"] = gw["season"].map(month_map)
if gw["month"].isna().any():
    raise ValueError(
        "Unexpected seasonal labels: "
        f"{gw.loc[gw['month'].isna(), 'season'].unique()}"
    )

gw["month"] = gw["month"].astype(int)
gw["season_group"] = gw["season"].map(season_map)
gw["year"] = gw["year"].astype(int)
gw["depth_to_water_m"] = pd.to_numeric(
    gw["depth_to_water_m"], errors="raise"
)

# Validate rainfall keys before constructing features.
rain["year"] = rain["year"].astype(int)
rain["month"] = rain["month"].astype(int)
rain["rainfall_mm"] = pd.to_numeric(
    rain["rainfall_mm"], errors="raise"
)

if rain.duplicated(["station_id", "year", "month"]).any():
    raise ValueError("Duplicate station-year-month rainfall records found.")

if (rain["rainfall_mm"] < 0).any() or rain["rainfall_mm"].isna().any():
    raise ValueError("Invalid rainfall values found.")

rain_lookup = {
    (r.station_id, int(r.year), int(r.month)): float(r.rainfall_mm)
    for r in rain.itertuples()
}

def prior_rain(station, year, month, window):
    """Sum rainfall in the months strictly before the observation month."""
    periods = pd.period_range(
        end=pd.Period(f"{year}-{month:02d}", freq="M") - 1,
        periods=window,
        freq="M",
    )
    values = [
        rain_lookup.get((station, p.year, p.month), np.nan)
        for p in periods
    ]
    # Do not silently fill missing months.
    if any(pd.isna(v) for v in values):
        return np.nan
    return float(sum(values))

gw = gw.sort_values(["station_id", "year", "month"]).reset_index(drop=True)

for window, col in [
    (1, "rainfall_lag_1m_mm"),
    (3, "rainfall_prev_3m_sum_mm"),
    (6, "rainfall_prev_6m_sum_mm"),
    (12, "rainfall_prev_12m_sum_mm"),
]:
    gw[col] = [
        prior_rain(s, int(y), int(m), window)
        for s, y, m in zip(gw.station_id, gw.year, gw.month)
    ]

# Previous measured depth is allowed only from an earlier observation
# at the same station. Never use the current target as a predictor.
gw["previous_depth_m"] = (
    gw.groupby("station_id")["depth_to_water_m"].shift(1)
)
gw["depth_change_m"] = (
    gw["depth_to_water_m"] - gw["previous_depth_m"]
)
gw["suspect_jump"] = gw["depth_change_m"].abs() > 10

# Preserve every observation; flags are for review, not deletion.
gw.to_csv(OUT / "gw_modeling_dataset.csv", index=False)

# Baseline: use only rows with a known preceding-month rainfall feature.
model_df = gw.dropna(
    subset=["rainfall_lag_1m_mm", "depth_to_water_m"]
).copy()

# Chronological holdout. No random shuffling.
train = model_df[model_df["year"] < 2021].copy()
test = model_df[model_df["year"] >= 2021].copy()

if train.empty or test.empty:
    raise ValueError(
        f"Insufficient chronological split: train={len(train)}, "
        f"test={len(test)}. Inspect year coverage."
    )

numeric = [
    "rainfall_lag_1m_mm",
    "rainfall_prev_3m_sum_mm",
    "rainfall_prev_6m_sum_mm",
    "rainfall_prev_12m_sum_mm",
    "previous_depth_m",
]
categorical = ["station_id", "well_type", "season_group"]

preprocess = ColumnTransformer([
    ("num", Pipeline([
        ("imputer", SimpleImputer(strategy="median", keep_empty_features=True)),
        ("scale", StandardScaler()),
    ]), numeric),
    ("cat", Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("encode", OneHotEncoder(handle_unknown="ignore")),
    ]), categorical),
])

X_train, y_train = train[numeric + categorical], train["depth_to_water_m"]
X_test, y_test = test[numeric + categorical], test["depth_to_water_m"]

model = Pipeline([
    ("preprocess", preprocess),
    ("ridge", Ridge(alpha=10.0)),
])
model.fit(X_train, y_train)
pred = model.predict(X_test)

# A simple comparison: predict the training-set median every time.
dummy = DummyRegressor(strategy="median")
dummy.fit(np.zeros((len(train), 1)), y_train)
dummy_pred = dummy.predict(np.zeros((len(test), 1)))

def metrics(actual, predicted):
    return (
        mean_absolute_error(actual, predicted),
        np.sqrt(mean_squared_error(actual, predicted)),
    )

ridge_mae, ridge_rmse = metrics(y_test, pred)
dummy_mae, dummy_rmse = metrics(y_test, dummy_pred)

results = test[[
    "station_id", "station_name", "year", "season",
    "depth_to_water_m"
]].copy()
results["predicted_depth_m"] = pred
results["prediction_error_m"] = (
    results["predicted_depth_m"] - results["depth_to_water_m"]
)
results.to_csv(OUT / "baseline_predictions.csv", index=False)

report = f"""
GROUNDWATER BASELINE MODEL
=========================
Seasonal dataset rows: {len(gw)}
Rows with previous-month rainfall available: {len(model_df)}
Training rows (before 2021): {len(train)}
Test rows (2021 onward): {len(test)}
Test years: {sorted(test['year'].unique().tolist())}
Flagged >10 m jumps (review, not removed): {int(gw['suspect_jump'].sum())}

Ridge regression:
  MAE:  {ridge_mae:.3f} m
  RMSE: {ridge_rmse:.3f} m

Training-median baseline:
  MAE:  {dummy_mae:.3f} m
  RMSE: {dummy_rmse:.3f} m

Interpretation:
These are preliminary chronological holdout results, not proof of
general watershed-wide forecasting accuracy. The test set is small,
rainfall begins in 2010, and the watershed boundary is not yet verified.
"""
(OUT / "baseline_model_report.txt").write_text(report)
print(report)
print("Saved:", OUT / "gw_modeling_dataset.csv")
print("Saved:", OUT / "baseline_predictions.csv")
print("Saved:", OUT / "baseline_model_report.txt")
