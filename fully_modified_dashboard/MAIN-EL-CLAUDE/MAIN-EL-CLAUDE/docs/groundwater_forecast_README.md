# Seasonal Groundwater Quantile Forecast — v2 Baseline Package

This document describes the seasonal groundwater forecasting prototype under
`src/models/groundwater/`, its stress-classifier handoff, the commands that
reproduce the current run, the measured results on the project data, and the
limitations that must be resolved before any operational use.

**Scope statement.** This is a **station-level seasonal research prototype**. It
forecasts the **next available seasonal groundwater observation**, not a weekly
groundwater level. No verified watershed boundary polygon or complete
station-to-micro-watershed mapping exists in the repository, so `watershed_id` in
the classifier handoff is deliberately null. The stress labels are
**project-defined index rules**, not official CGWB categories.

## v2 in one paragraph

Version 2 adds a longer real rainfall history (CHIRPS 1981–2024), five simple
baselines including three drift variants, a primary evaluation restricted to
horizons of at most 365 days, paired bootstrap confidence intervals (row and
station-cluster), training-only candidate selection, split-conformal interval
calibration, gap-aware classifier hysteresis, a saved model artifact, pinned
dependencies, and explicit staleness/status audit fields in the operational
handoff. **The honest headline is unchanged:** the model beats persistence and
the best simple baseline by a small point estimate, but the confidence interval
includes zero on the primary subset. It is a benchmark, not a demonstrated
improvement, and not an operational warning system.

---

## 1. Inputs (reused, never replaced)

| File | Role | Rows used |
|---|---|---|
| `data/processed/groundwater/gw_tidy.csv` | Exact observation dates and tidy validation | 440 rows, 8 stations |
| `data/processed/groundwater/gw_seasonal.csv` | Seasonal depth values (unchanged) | 431 rows, 8 stations |
| `data/processed/groundwater/chirps_monthly_1981_2024.csv` | Monthly CHIRPS v2 rainfall used by v2 | 4,224 rows, 8 stations, 1981–2024 |
| `data/processed/groundwater/chirps_monthly_2010_2024.csv` | Original rainfall extract, preserved | 1,440 rows, 8 stations, 2010–2024 |

Measured data facts from the current files:

- `gw_tidy.csv`: 440 rows, 8 stations, 1987-05-25 to 2024-08-25, no duplicate
  station/date rows, no `is_imputed=True` rows.
- `gw_seasonal.csv`: 431 rows, 8 stations, seasons `Jan` (110), `May` (101),
  `Aug` (100), `Nov` (120). Every seasonal depth equals the tidy seasonal mean
  (max absolute difference `0`). Nine 1996 seasonal rows aggregate more than one
  tidy reading; they are retained and flagged, not deleted.
- Extended rainfall: 8 stations × 528 months = 4,224 rows, 1981-01 to 2024-12,
  no missing values, no duplicate station/month rows. It was fetched from the NOAA
  ERDDAP dataset `chirps20GlobalMonthlyP05`
  (`https://coastwatch.pfeg.noaa.gov/erddap/griddap/chirps20GlobalMonthlyP05`), units
  mm/month, nearest 0.05-degree grid cell per station, by
  `src/ingest/groundwater/10_extend_chirps_1981.py`. The script records the actual
  grid-cell coordinates so the shared-cell issue can be audited. The overlap with the
  original 2010-2024 file has max absolute difference `0.000227 mm`, mean
  absolute difference `0.000002 mm`, correlation `1.000000`.
- The two Bang Uni rainfall series (`124510077304001`, `124510077305001`) are
  **exactly identical** (max absolute difference `0.0`), consistent with a shared
  CHIRPS raster cell.
- Ten consecutive seasonal changes exceed 10 m. They are flagged
  (`suspect_jump_target`) and kept in the data.

The seasonal table does not carry exact observation dates. Dates are recovered by
matching each seasonal row to the tidy aggregation on
`(station_id, year, season)`; the earliest reading date in the season is used as
the observation date. The seasonal CSV itself is not modified.

Station identifiers are always read as strings. A validation test rejects numeric
coercion (for example `123.0`).

---

## 2. Target and forecast horizon

```
target_change_m   = target_depth_m - depth_now_m
predicted_depth_m = depth_now_m + predicted_change_m
```

- `depth_now_m` is the observed depth at the forecast origin.
- `target_depth_m` is the **next available** observed seasonal depth for that
  station.
- The horizon is the actual elapsed time `target_date - origin_date` in days and
  weeks. It is recorded, not assumed.
- Higher depth means a deeper water table, which is the adverse direction.

**Primary evaluation subset.** Transitions with `horizon_days <= 365` are the
primary test set (n=44). Two long-gap rows are reported separately, not hidden:
the Jnanabharathi 3,560-day gap and a 233-day Bang Uni Ars Us row. The all-row
table (n=47) is retained for comparability with the earlier benchmark.

No future rainfall, future groundwater, interpolated groundwater, or target-derived
statistic is used as a feature. No weekly groundwater series is fabricated.

---

## 3. Features (42 encoded columns, fitted on training rows only)

Numeric origin-time features:

- `depth_now_m`, `prev_depth_m`
- `depth_change_1_m`, `depth_change_2_m`
- `days_since_prev_obs`, `origin_month`
- `rainfall_prev_1m_mm`, `rainfall_prev_3m_mm`, `rainfall_prev_6m_mm`,
  `rainfall_prev_12m_mm`, `rainfall_12m_coverage_months`
- Causal station history: `station_hist_mean_depth_m`,
  `next_season_hist_mean_depth_m`, `depth_anomaly_vs_next_season_m`,
  `depth_percentile_next_season`, `depth_trend_last4_m_per_year`,
  `seasonal_change_hist_m`
- Causal rainfall anomaly: `rainfall_prev_3m_anomaly_mm`,
  `rainfall_prev_12m_anomaly_mm`, `rainfall_prev_3m_z`

Categorical origin-time features (one-hot, with an explicit unseen-level flag):

- `station_id`, `well_type`, `origin_season`, `nominal_next_season`

All history features are computed strictly from observations and transitions
**before** the forecast origin. Rainfall windows end **before the origin month**;
the origin month is excluded because a monthly CHIRPS total is not known at an
observation date inside that month. A window sum is missing unless every month in
the window is present and valid; missing months are never imputed.

---

## 4. Chronological split and leakage controls

Splits use **target dates**, not random rows:

| Period | Target-date rule | Rows | Stations | Target range |
|---|---|---|---|---|
| Train | `target_date <= 2012-12-31` | 272 | 8 | 1987-11-25 – 2012-11-05 |
| Calibration | `2013-01-01` – `2020-12-31` | 96 | 8 | 2013-01-05 – 2020-11-30 |
| Test | `target_date >= 2021-01-01` | 47 | 6 | 2021-01-10 – 2024-08-25 |

Required minimum gap: 30 days. Actual target-date gaps: **61 days**
(train → calibration) and **41 days** (calibration → test).

The v1 split (`train <= 2017-12-31`, calibration 2018–2020) is superseded and is
not used for the v2 headline.

Leakage controls:

- Feature encoder levels and numeric availability are fitted on training rows only.
- Candidate selection, quantile models, and drift tables use training rows only.
- The conformal calibrator is fitted on calibration rows only.
- Classifier thresholds use observations with `obs_date <= 2012-12-31` only.
- `FeatureEncoder` refuses any column whose name contains target/future tokens.
- Unit tests append future groundwater and rainfall values and assert that
  origin-time and history features at an earlier origin are unchanged.
- No random split and no random k-fold is used anywhere.

Usable-row filter (origin-time availability only): a known current depth, a known
previous depth, and a complete 3-month rainfall window. This keeps **415 of 423**
seasonal transitions. No usable row lacks a 6- or 12-month rainfall window because
the extended series covers all origins.

---

## 5. Candidate selection (training only)

Five candidates are scored with two training-only schemes:

1. **Expanding-window temporal CV**: every training target year with enough prior
   data (17 folds, 210 validation rows).
2. **Leave-one-station-out CV**: fit on seven training stations, validate on the
   eighth (7 folds).

The selection score is `robust_mae_m = 0.5 * (temporal CV MAE + LOSO MAE)`. Ties
prefer the direct-target HGB candidate. The held-out test period is never used.

| Candidate | Temporal MAE | Temporal RMSE | LOSO MAE | Robust MAE |
|---|---|---|---|---|
| **`hgb_direct`** | **2.112** | **3.046** | **2.911** | **2.511** |
| `hgb_nominal_season_residual` | 2.115 | 3.021 | 2.925 | 2.520 |
| `hgb_station_residual` | 2.152 | 3.285 | 2.941 | 2.546 |
| `linear_quantile_direct` | 2.319 | 3.598 | 6.562 | 4.440 |
| `linear_quantile_nominal_season_residual` | 2.315 | 3.595 | 6.606 | 4.461 |

The linear candidates fit the temporal folds acceptably but fail badly on unseen
stations, which is exactly what the station-holdout score is meant to expose.
`hgb_direct` is selected.

---

## 6. Model and calibration

- Selected candidate: `hgb_direct` — direct target, HistGradientBoosting quantile
  regressors, one model per quantile `q10 = 0.10`, `q50 = 0.50`, `q90 = 0.90`.
- Settings: `max_iter=200`, `learning_rate=0.05`, `max_leaf_nodes=8`,
  `min_samples_leaf=10`, `l2_regularization=1.0`, `random_state=42`,
  `early_stopping=False`.
- Predicted changes are added to `depth_now_m`, clipped at 0, then sorted per row so
  that `q10 <= q50 <= q90`.
- Split-conformal calibration uses the 96 calibration rows at
  `alpha/2 = 0.10` per tail; the nominal central interval is 80%.
  Fitted adjustments: lower `1.284 m`, upper `2.729 m`.

Calibration behaviour:

| Quantity | Value |
|---|---|
| Calibration rows | 96 |
| Raw calibration coverage | 0.688 |
| Conformal calibration coverage | 0.854 |
| Test coverage, all rows (nominal 0.80) | **0.851** |
| Test coverage, primary ≤365 days | **0.886** |
| Mean test interval width, all rows | **8.667 m** |
| Mean test interval width, primary | **8.409 m** |

Calibrated coverage is close to nominal, but the intervals are wide. With 47
temporally dependent test rows, the 80% nominal level is not a guarantee; Wilson
95% intervals are reported with every coverage number.

---

## 7. Measured held-out test results

### 7.1 Primary set: horizon ≤365 days (n=44)

| Forecast | MAE (m) | RMSE (m) |
|---|---|---|
| **Model q50** | **1.950** | **2.622** |
| Persistence | 2.070 | 2.926 |
| Best simple baseline: global drift | 2.065 | 2.922 |
| Nominal-season drift | 2.117 | 2.886 |
| Station drift | 3.565 | 5.795 |
| Seasonal naive | 3.835 | 5.173 |
| Climatology | 4.524 | 5.960 |

Primary metrics: MASE `0.902`, skill vs persistence `0.104`, coverage `0.886`
(Wilson 95% CI `0.760–0.950`), mean width `8.409 m`.

Model minus best baseline MAE: **`-0.115 m`**; paired row bootstrap 95% CI
`[-0.464, +0.228]`, `P(model better) = 0.740`. The point estimate favours the
model; the interval includes zero.

Nominal-season drift was pre-specified as the primary simple comparator (a
seasonal forecast should beat "add the average seasonal change"). On this subset
the model's MAE is also lower than nominal-season drift (`1.950` vs `2.117`,
difference `-0.167 m`), but the headline comparison uses the **best** simple
baseline on the table (global drift), which is the stricter test. No separate
bootstrap interval was computed for nominal-season drift; it is not the best
baseline here.

### 7.2 All test rows (n=47, comparability with v1)

| Forecast | MAE (m) | RMSE (m) |
|---|---|---|
| **Model q50** | **2.505** | **4.382** |
| Global drift | **2.696** | **4.999** |
| Persistence | 2.699 | 4.997 |
| Nominal-season drift | 2.765 | 4.806 |
| Station drift | 4.164 | 7.070 |
| Seasonal naive | 4.466 | 6.287 |
| Climatology | 4.876 | 6.523 |

All-row metrics: MASE `1.158`, skill vs persistence `0.123`, coverage `0.851`
(Wilson 95% CI `0.723–0.926`), mean width `8.667 m`.

Model minus best baseline MAE: **`-0.191 m`**; paired row bootstrap 95% CI
`[-0.568, +0.160]`, `P(model better) = 0.847`. Station-cluster bootstrap (6
clusters): `[-0.841, +0.160]`, `P(model better) = 0.811`.

The all-row advantage is driven partly by the single 3,560-day Jnanabharathi gap,
where persistence is badly wrong and the model is less wrong. That is why the
≤365-day subset is the primary result.

### 7.3 Verdict

**Does the model beat persistence?** On the primary subset, yes by MAE (`1.950`
vs `2.070`) and RMSE (`2.622` vs `2.926`), with positive skill `0.104`.

**Does it beat the best simple baseline?** The best simple baseline is global
drift, not persistence. The model's MAE advantage over global drift is `0.115 m`
on the primary subset and `0.191 m` over all rows. Both bootstrap intervals
include zero. The correct conclusion is:

> The model is competitive with, and point-estimate-better than, persistence and
> global drift, but the improvement is not statistically clear on this small,
> temporally dependent test set. It should be reported as a benchmark baseline,
> not as a demonstrated improvement.

### 7.4 Per-station test results

| Station | n | Model MAE | Model RMSE | Persistence RMSE | Skill | NSE | Coverage |
|---|---|---|---|---|---|---|---|
| Bang Uni Ars Ls | 11 | 3.153 | 3.788 | 4.010 | +0.055 | 0.066 | 0.727 |
| Bang Uni Ars Us | 1 | 4.748 | 4.748 | 5.890 | +0.194 | undefined | 1.000 |
| Bidadi | 11 | 2.501 | 3.162 | 3.922 | +0.194 | 0.339 | 0.909 |
| Jnanabharathi | 1 | 23.792 | 23.792 | 27.510 | +0.135 | undefined | 0.000 |
| Suggaunahalli | 10 | 1.374 | 1.618 | 1.353 | −0.196 | 0.129 | 0.900 |
| Thalaghattapurapz | 13 | 1.019 | 1.238 | 1.172 | −0.057 | 0.038 | 0.923 |

NSE is undefined where a station has one test observation. Pooled NSE is not
reported as a headline result.

### 7.5 Per-target-season test results

| Target season | n | Model MAE | Model RMSE | Persistence RMSE | Skill | Coverage |
|---|---|---|---|---|---|---|
| Aug | 13 | 2.463 | 3.316 | 3.260 | −0.017 | 0.769 |
| Jan | 14 | 1.937 | 2.526 | 3.085 | +0.181 | 0.929 |
| May | 8 | 3.709 | 8.455 | 9.820 | +0.139 | 0.875 |
| Nov | 12 | 2.409 | 2.862 | 3.303 | +0.134 | 0.833 |

### 7.6 Training-only expanding-window CV

| Validation year | n train | n validation | Model MAE | Model RMSE | Persistence RMSE | Drift RMSE | Skill vs persistence |
|---|---|---|---|---|---|---|---|
| 2010 | 233 | 19 | 1.434 | 2.022 | 2.161 | 2.043 | +0.064 |
| 2011 | 252 | 11 | 1.959 | 2.966 | 2.011 | 2.556 | −0.475 |
| 2012 | 263 | 9 | 4.541 | 6.327 | 7.057 | 6.589 | +0.103 |

The fold-level results are inconsistent; this CV is a diagnostic, not evidence of
consistent skill.

---

## 8. Stress-classifier handoff

There is **no existing `stress_classifier.py` in the repository**. The module
`src/models/groundwater/stress.py` is a documented project-defined implementation.
It does not claim to reproduce official CGWB categories.

### 8.1 Handoff schema

`reports/groundwater_quantile_forecast/forecast_handoff.csv` contains 47 rows.
`watershed_id` is null because no verified mapping exists; `station_id` is never
copied into it. `recharge_class` is null because no defensible recharge
classification exists.

Required columns:

| Column | Meaning |
|---|---|
| `watershed_id` | null in the prototype |
| `spatial_unit_type` | always `station` |
| `spatial_unit_id` | station identifier used for threshold lookup |
| `station_id` | monitoring station identifier (string) |
| `station_name` | station display name |
| `origin_date` | date of the latest observed groundwater depth |
| `target_date` | date of the next available observation |
| `season` | target season (`Jan`/`May`/`Aug`/`Nov`) |
| `origin_season` | season at the forecast origin |
| `depth_now` | observed origin depth, metres below ground |
| `q10` | calibrated lower depth forecast |
| `q50` | median depth forecast |
| `q90` | calibrated upper depth forecast |
| `horizon_weeks` | elapsed weeks; not a fixed weekly model |
| `forecast_horizon_days` | elapsed days |
| `forecast_horizon_weeks` | elapsed days / 7 (audit only) |
| `recharge_class` | optional; null here |

Audit columns: `interval_nominal`, `interval_calibrated`, `model_version`,
`forecast_issue_note`, `target_date_basis`, `horizon_basis`, `origin_age_days`,
`stale_origin`, `forecast_status`.

`target_date_basis` and `horizon_basis` are `observed` for evaluation rows and
`nominal` for target-free latest inference. `forecast_status` is one of
`current`, `stale_origin`, `target_date_in_past`, or
`retrospective_evaluation`.

The handoff intentionally excludes actual groundwater (`target_depth_m`) so the
classifier cannot see ground truth. Evaluation re-joins actuals separately.

### 8.2 Project-defined classifier rules

- Station-and-season thresholds fitted on training-period observations only
  (`obs_date <= 2012-12-31`); **16 threshold groups** from 288 training
  observations.
- Watch threshold: training-period 75th percentile of depth.
- Critical threshold: training-period 90th percentile of depth.
- Minimum 8 training observations per station-season group; otherwise `unknown`.
  13 groups are below this minimum.
- Probability classification uses a piecewise-linear CDF through
  `(q10, 0.1)`, `(q50, 0.5)`, `(q90, 0.9)` as an approximate predictive
  distribution.
- `critical` if `P(depth >= critical threshold) >= 0.50`.
- `watch` if `P(depth >= watch threshold) >= 0.50` or
  `P(depth >= critical threshold) >= 0.20`.
- Hysteresis: promotion after 1 consistent step, demotion after 2. Hysteresis is
  **reset** when the gap between successive evaluation dates exceeds
  `hysteresis_max_gap_days = 400`; this prevents a stale label from persisting
  across a multi-year gap.
- Optional rate-of-change escalation and absolute depth cap are implemented but
  **disabled** (no locally defensible values are configured).
- Recharge modifier is implemented but **disabled** (no defensible recharge class).
- Unsupported stations, seasons or insufficient history return `unknown`.

Threshold groups with insufficient training history (13):
`Bang Uni Ars Ls` Aug (2), May (2), Nov (3); `Bang Uni Ars Us` Jan (1), Nov (2);
`Thalaghattapurapz` Aug (5), Jan (6), May (4), Nov (6); `Jnanabharathi` Aug (3),
Jan (6), May (4), Nov (7). All use station IDs `124510077304001`,
`124510077305001`, `125210077322001`, `125610077304001` respectively.

### 8.3 Classifier evaluation

Of 47 handoff rows, **21 have known actual labels** and **26 are `unknown`**
because no training threshold exists. Actual critical prevalence among known rows
is `0.381` (8 events). With so few events, precision and recall are fragile.

| Predictor | Critical precision | Critical recall | Critical caught as watch/critical |
|---|---|---|---|
| Forecast, raw | 0.750 | 0.750 | 1.000 |
| Forecast, hysteresis | 0.545 | 0.750 | 1.000 |
| Persistence label | **0.800** | 0.500 | 0.750 |
| Always-safe baseline | undefined | 0.000 | 0.000 |

Brier score for the critical probability: `0.172`. All eight actual critical
events fall inside the calibrated q10–q90 interval. For the eight caught critical
events, lead time is 41–140 days (median `66.5` days). Hysteresis raises recall
relative to persistence but lowers precision; the raw forecast is the better
precision/recall trade-off on this sample.

Threshold sensitivity (actual labels recomputed under each setting):

| Watch / critical percentiles | Threshold groups | Actual critical | Forecast precision | Forecast recall | Persistence precision | Persistence recall |
|---|---|---|---|---|---|---|
| 70 / 85 | 16 | 8 | 0.750 | 0.750 | 0.714 | 0.625 |
| 75 / 90 | 16 | 8 | 0.750 | 0.750 | 0.800 | 0.500 |
| 80 / 95 | 16 | 6 | 0.600 | 0.500 | 0.800 | 0.667 |

---

## 9. Operational (latest-origin) inference

The CLI writes a target-free forecast for the latest observation available at or
before `--as-of` (default: the last observation in the panel). The target date is
a **nominal** next-season date derived from the station's historical median
day-of-month; no target observation exists.

Current run (`as_of = 2024-08-25`, 8 stations):

| Status | Rows | Meaning |
|---|---|---|
| `current` | 1 | origin is recent and target date is after as-of |
| `target_date_in_past` | 4 | nominal target date already passed |
| `stale_origin` | 3 | latest observation is more than 400 days old |
| Total | 8 | only **1 of 8** is usable as a live forecast |

The one current forecast is `Thalaghattapurapz` (origin 2024-08-25, nominal target
2024-11-05). The stale rows include Hejjala (2016) and Kengeri1 (2013). These are
reported explicitly so a stale nominal target cannot be mistaken for a current
forecast. See `forecast_handoff_latest.csv` and `metrics.json`
→ `latest_inference`.

---

## 10. Commands

Run from the repository root (the directory containing `src/`).

Install pinned dependencies:

```powershell
python -m pip install -r requirements-groundwater.txt
```

Re-create the extended rainfall series (network access required; writes a new
file and preserves `chirps_monthly_2010_2024.csv`):

```powershell
python src/ingest/groundwater/10_extend_chirps_1981.py
```

Full pipeline on the real project data:

```powershell
python -m src.models.groundwater.cli `
  --data-dir data/processed/groundwater `
  --out-dir reports/groundwater_quantile_forecast
```

Skip plots or latest inference:

```powershell
python -m src.models.groundwater.cli --no-plots
python -m src.models.groundwater.cli --no-forecast-latest
```

Run against the preserved legacy rainfall extract (this still uses the v2 split and
features; it is **not** a reproduction of the v1 benchmark):

```powershell
python -m src.models.groundwater.cli --rain-file chirps_monthly_2010_2024.csv
```

The original v1 numbers are preserved in
[`groundwater_benchmark_history.md`](groundwater_benchmark_history.md).

Other useful arguments: `--train-end`, `--calib-start`, `--calib-end`,
`--test-start`, `--min-gap-days`, `--max-iter`, `--max-leaf-nodes`,
`--min-samples-leaf`, `--random-state`, `--candidate`, `--bootstrap`,
`--primary-max-horizon-days`, `--watch-percentile`, `--critical-percentile`,
`--min-classifier-obs`, `--hysteresis-max-gap-days`, `--as-of`.

Unit tests (stdlib `unittest`; `pytest` is not installed in this environment):

```powershell
python -m unittest discover -s tests -v
```

Expected result: `Ran 30 tests ... OK`.

---

## 11. Outputs

Written to `reports/groundwater_quantile_forecast/`:

- `report.txt` — human-readable results with the honest verdict and limitations.
- `metrics.json` — full machine-readable metrics, candidate scores, bootstrap
  results, classifier results, latest-inference status, and limitations.
- `model_card.json` — intended use, config, feature manifest, input SHA-256
  hashes, exact library versions, resolved CLI arguments, artifact SHA-256, and
  known limitations.
- `data_quality.json` — measured input-quality facts.
- `split_summary.csv`, `feature_availability_counts.csv`.
- `qualified_features.csv`, `test_predictions.csv`.
- `baseline_comparison.csv`, `candidate_selection_cv.csv`.
- `per_station_metrics.csv`, `per_season_metrics.csv`, `largest_errors.csv`.
- `training_only_cv.csv`.
- `forecast_handoff.csv`, `handoff_schema.csv`.
- `forecast_latest.csv`, `forecast_handoff_latest.csv`.
- `classifier_evaluation.csv`, `classifier_thresholds.csv`,
  `classifier_per_station.csv`, `classifier_per_season.csv`,
  `classifier_threshold_sensitivity.csv`.
- `artifacts/seasonal_groundwater_v2.joblib` — encoder, selected candidate,
  calibrator, and model config. Load it with the pinned environment and the
  repository root on `sys.path`, because the pickle references project classes:

  ```python
  import joblib
  bundle = joblib.load("reports/groundwater_quantile_forecast/artifacts/seasonal_groundwater_v2.joblib")
  model, encoder, calibrator = bundle["model"], bundle["encoder"], bundle["calibrator"]
  ```

  The artifact is tied to the pinned versions in `requirements-groundwater.txt`;
  loading it under a different scikit-learn version may fail.
- `observed_vs_predicted.png`, `forecast_intervals.png`,
  `persistence_comparison.png`, `per_station_errors.png`,
  `stress_timeline.png`, `interval_calibration.png`.

The CLI writes only into the chosen output directory. It does not overwrite the raw
inputs, `baseline_predictions.csv`, or the existing
`reports/groundwater_forward_forecast/` outputs.

---

## 12. Code layout

| Path | Purpose |
|---|---|
| `src/models/groundwater/config.py` | Constants, split/model/classifier config, rainfall filenames |
| `src/models/groundwater/data.py` | Validation, date recovery, transitions, causal history/rainfall features, latest-origin rows, splits |
| `src/models/groundwater/features.py` | Train-only one-hot encoder and leakage guard |
| `src/models/groundwater/baselines.py` | Persistence, drift, seasonal-naive, climatology baselines |
| `src/models/groundwater/candidates.py` | Candidate definitions, temporal + station-holdout CV, robust selection |
| `src/models/groundwater/model.py` | Quantile HGB and split-conformal calibrator |
| `src/models/groundwater/evaluation.py` | Metrics, Wilson intervals, paired bootstrap, baseline comparison, CV |
| `src/models/groundwater/stress.py` | Project-defined classifier, gap-aware hysteresis, sensitivity |
| `src/models/groundwater/handoff.py` | Documented forecaster → classifier schema with status audit fields |
| `src/models/groundwater/plots.py` | Required figures |
| `src/models/groundwater/cli.py` | End-to-end command-line pipeline |
| `src/ingest/groundwater/10_extend_chirps_1981.py` | CHIRPS 1981–2024 extraction via NOAA ERDDAP |
| `tests/test_groundwater_forecast.py` | Validation, leakage, baseline, bootstrap, latest-origin, handoff tests |
| `tests/test_stress_classifier.py` | Classifier threshold, probability, hysteresis, gap-reset tests |
| `requirements-groundwater.txt` | Pinned versions for the v2 run |
| `docs/groundwater_benchmark_history.md` | Preserved v1 benchmark and v1→v2 comparison |

---

## 13. Assumptions

1. `gw_seasonal.csv` values are the authoritative seasonal depths; exact dates come
   from the tidy aggregation, not from new measurements.
2. The earliest tidy reading inside a nominal season represents that seasonal
   observation date.
3. Depth is metres below ground level and higher means deeper. Units/provenance
   still require verification.
4. Monthly CHIRPS totals are valid at the station coordinates and are not treated as
   weekly observations.
5. The model is pooled across stations, with `station_id` as a categorical feature.
6. The calibration period is separate from training and is used only for conformal
   adjustment.
7. The project-defined stress thresholds are not official CGWB categories.
8. No watershed polygon or station-to-watershed mapping is assumed; the prototype
   stays station-level.
9. Latest-origin nominal target dates approximate the next seasonal observation;
   they are not observed targets.

---

## 14. Limitations and required verification

1. Only eight monitoring stations and 431 seasonal observations are available;
   usable modelling rows are 415 and the test set is 47 rows from six stations.
2. The model's advantage over persistence and global drift is not statistically
   clear; bootstrap intervals include zero on the primary subset.
3. Groundwater source provenance, units and measurement definitions still require
   verification.
4. Rainfall is monthly CHIRPS v2 (1981–2024), not observed weekly rainfall. Weekly
   forecasting is not claimed and should only be added with genuine weekly data.
5. The watershed boundary polygon and station-to-micro-watershed mapping are not
   verified. The current spatial bounding box is not a watershed boundary.
6. The two Bang Uni rainfall series are identical and may share a raster cell; they
   are not independent stations for rainfall.
7. Ten consecutive seasonal changes exceed 10 m. They are flagged, not deleted;
   their causes need investigation.
8. Groundwater extraction is not metered. No borewell density, irrigated area,
   population density, recharge score or extraction rate was invented.
9. Future rainfall is not available as an input; historical rainfall features are
   not a rainfall forecast.
10. Calibrated intervals are wide (mean ~8.4–8.7 m) and coverage rests on 47
    temporally dependent rows. They are not reliable enough for operational
    warning.
11. The classifier's critical-event metrics rest on 8 actual critical observations
    among 21 known labels; 26 rows are `unknown`. Estimates are fragile, and
    persistence has better precision.
12. Only 1 of 8 latest-origin rows is currently usable as a live forecast; the
    rest are stale or have nominal target dates in the past.
13. `watershed_id` is null. Do not present these outputs as validated
    micro-watershed predictions.
14. This is a research prototype, not a validated operational groundwater warning
    system.

### Verification checklist before operational use

- [ ] Confirm groundwater provenance, units and measurement definitions.
- [ ] Obtain and validate the watershed boundary polygon.
- [ ] Confirm a complete station-to-micro-watershed mapping.
- [ ] Replace station-level spatial joins with verified watershed joins.
- [ ] Verify the CHIRPS extraction and the shared raster cell for the Bang Uni pair.
- [ ] Investigate the ten >10 m depth changes and the long Jnanabharathi gap.
- [ ] Add genuine weekly observations before any weekly model or horizon sweep.
- [ ] Re-estimate interval coverage and baseline differences on a larger,
      independent test period.
- [ ] Obtain defensible recharge and extraction proxies before enabling modifiers.
- [ ] Refresh station observations so latest-origin forecasts are actually current.
