from pathlib import Path
import numpy as np
import pandas as pd

from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error

DATA = Path("data/processed/groundwater")
OUT = Path("reports/groundwater_forward_forecast")
OUT.mkdir(parents=True, exist_ok=True)

# Load source tables. Station IDs must remain strings.
gw = pd.read_csv(DATA / "gw_seasonal.csv",
                 dtype={"station_id": str})
rain = pd.read_csv(DATA / "chirps_monthly_2010_2024.csv",
                   dtype={"station_id": str})

month_map = {"Jan": 1, "May": 5, "Aug": 8, "Nov": 11}
season_map = {
    "Jan": "winter",
    "May": "pre_monsoon",
    "Aug": "southwest_monsoon",
    "Nov": "post_monsoon",
}

gw["month"] = gw["season"].map(month_map)
if gw["month"].isna().any():
    raise ValueError("Unexpected season labels in gw_seasonal.csv")

gw["month"] = gw["month"].astype(int)
gw["season_group"] = gw["season"].map(season_map)
gw["year"] = gw["year"].astype(int)
gw["depth_to_water_m"] = pd.to_numeric(
    gw["depth_to_water_m"], errors="raise"
)

# Construct chronological observation dates.
gw["obs_date"] = pd.to_datetime({
    "year": gw["year"],
    "month": gw["month"],
    "day": 1
})

# Validate rainfall table.
rain["year"] = rain["year"].astype(int)
rain["month"] = rain["month"].astype(int)
rain["rainfall_mm"] = pd.to_numeric(
    rain["rainfall_mm"], errors="raise"
)

if rain.duplicated(["station_id", "year", "month"]).any():
    raise ValueError("Duplicate rainfall station-month records")

if rain["rainfall_mm"].isna().any() or (rain["rainfall_mm"] < 0).any():
    raise ValueError("Missing or negative rainfall values")

rain_lookup = {
    (r.station_id, int(r.year), int(r.month)): float(r.rainfall_mm)
    for r in rain.itertuples()
}

def rainfall_before(station, cutoff_date, window):
    """
    Sum complete calendar months strictly before cutoff_date's month.
    Missing months are not imputed.
    """
    cutoff_period = pd.Period(cutoff_date, freq="M")
    periods = pd.period_range(
        end=cutoff_period - 1, periods=window, freq="M"
    )
    vals = [
        rain_lookup.get((station, p.year, p.month), np.nan)
        for p in periods
    ]
    if any(pd.isna(v) for v in vals):
        return np.nan
    return float(sum(vals))

# Sort observations and construct predictors from earlier observations.
gw = gw.sort_values(
    ["station_id", "obs_date"]
).reset_index(drop=True)

grouped = gw.groupby("station_id", sort=False)

# At prediction time, the previous measured depth is known.
gw["previous_depth_m"] = grouped["depth_to_water_m"].shift(1)
gw["depth_before_previous_m"] = grouped["depth_to_water_m"].shift(2)

# This change is based only on earlier measurements.
gw["previous_depth_change_m"] = (
    gw["previous_depth_m"] - gw["depth_before_previous_m"]
)

gw["previous_obs_date"] = grouped["obs_date"].shift(1)

# Rainfall cutoff: one month before the previous groundwater observation.
# This is deliberately conservative: it avoids using rainfall from
# months after the previous measurement when forecasting the next one.
for window, col in [
    (1, "rainfall_lag_1m_mm"),
    (3, "rainfall_prev_3m_sum_mm"),
    (6, "rainfall_prev_6m_sum_mm"),
    (12, "rainfall_prev_12m_sum_mm"),
]:
    vals = []
    for row in gw.itertuples():
        if pd.isna(row.previous_obs_date):
            vals.append(np.nan)
        else:
            vals.append(
                rainfall_before(
                    row.station_id, row.previous_obs_date, window
                )
            )
    gw[col] = vals

# Flag large jumps for review; do not delete observations.
gw["observed_change_m"] = (
    gw["depth_to_water_m"] - gw["previous_depth_m"]
)
gw["suspect_jump"] = gw["observed_change_m"].abs() > 10

# Save the full feature table, including rows that cannot yet be modelled.
gw.to_csv(OUT / "forward_forecast_features.csv", index=False)

numeric = [
    "previous_depth_m",
    "previous_depth_change_m",
    "rainfall_lag_1m_mm",
    "rainfall_prev_3m_sum_mm",
    "rainfall_prev_6m_sum_mm",
    "rainfall_prev_12m_sum_mm",
]
categorical = ["station_id", "well_type", "season_group"]

# Require the previous depth and the shortest rainfall window.
# Longer rainfall windows may be imputed using TRAINING data only.
usable = gw.dropna(
    subset=["previous_depth_m", "rainfall_lag_1m_mm"]
).copy()

# Chronological holdout: do not shuffle.
train = usable[usable["year"] < 2021].copy()
test = usable[usable["year"] >= 2021].copy()

if train.empty or test.empty:
    raise ValueError(
        f"Not enough rows for chronological evaluation: "
        f"train={len(train)}, test={len(test)}"
    )

preprocessor = ColumnTransformer([
    ("numeric", Pipeline([
        ("imputer", SimpleImputer(
            strategy="median", keep_empty_features=True
        )),
        ("scaler", StandardScaler()),
    ]), numeric),
    ("categorical", Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("encoder", OneHotEncoder(handle_unknown="ignore")),
    ]), categorical),
])

model = Pipeline([
    ("preprocess", preprocessor),
    ("ridge", Ridge(alpha=10.0)),
])

X_train = train[numeric + categorical]
y_train = train["depth_to_water_m"]
X_test = test[numeric + categorical]
y_test = test["depth_to_water_m"]

model.fit(X_train, y_train)
pred = model.predict(X_test)

# Persistence baseline: predict the last measured depth.
persistence_pred = test["previous_depth_m"].to_numpy()

def score(actual, predicted):
    return (
        mean_absolute_error(actual, predicted),
        np.sqrt(mean_squared_error(actual, predicted)),
    )

mae, rmse = score(y_test, pred)
p_mae, p_rmse = score(y_test, persistence_pred)

results = test[[
    "station_id", "station_name", "year", "season",
    "previous_depth_m", "depth_to_water_m"
]].copy()
results["predicted_depth_m"] = pred
results["persistence_prediction_m"] = persistence_pred
results["prediction_error_m"] = pred - y_test.to_numpy()
results.to_csv(OUT / "forward_predictions.csv", index=False)

report = f"""
FORWARD-LOOKING SEASONAL GROUNDWATER FORECAST
================================================
Target: next observed seasonal groundwater depth (metres)
Training target years: before 2021
Test target years: 2021 onward
Rainfall cutoff: one month before the previous groundwater
                 observation's month
Usable rows: {len(usable)}
Training rows: {len(train)}
Test rows: {len(test)}
Test wells: {test['station_id'].nunique()}

Ridge regression:
  MAE:  {mae:.3f} m
  RMSE: {rmse:.3f} m

Persistence baseline (previous measured depth):
  MAE:  {p_mae:.3f} m
  RMSE: {p_rmse:.3f} m

Caveats:
- Rainfall history currently starts in 2010.
- Test sample and per-well coverage may be small.
- Results are preliminary chronological holdout estimates.
- The watershed polygon has not yet been verified.
- This predicts a future groundwater observation using historical
  rainfall; it does not forecast future rainfall.
"""
(OUT / "forward_forecast_report.txt").write_text(report)

print(report)
print("Saved features:", OUT / "forward_forecast_features.csv")
print("Saved predictions:", OUT / "forward_predictions.csv")
print("Saved report:", OUT / "forward_forecast_report.txt")
