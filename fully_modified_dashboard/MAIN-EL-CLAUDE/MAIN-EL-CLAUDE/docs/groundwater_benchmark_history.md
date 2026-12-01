# Groundwater benchmark history

This file preserves the **v1 prototype benchmark** so that earlier results remain
available after the shared report directory was regenerated for v2. The v1 numbers
below are the recorded results of the v1 run; they were not recomputed or edited
for v2. The v1 report artifacts in
`reports/groundwater_quantile_forecast/` were replaced by the v2 run, which is why
this summary exists.

## v1 prototype (superseded)

Configuration:

- Rainfall: `chirps_monthly_2010_2024.csv` (original 2010–2024 extract)
- Split by target date: train `<= 2017-12-31` (86 rows), calibration 2018–2020
  (36 rows), test `>= 2021-01-01` (47 rows)
- Model: HGB quantile forecaster, conformal calibration, v1 features
- Primary metric: MAE/RMSE of q50 against the next observed seasonal depth

### All 47 test rows

| Forecast | MAE (m) | RMSE (m) |
|---|---|---|
| Model q50 | 2.785 | 4.796 |
| Persistence | 2.699 | 4.997 |
| Nominal-season drift | 2.629 | 4.907 |

Pooled skill vs persistence: **+0.040** (RMSE based).

### Primary subset: horizon <= 365 days (n=44)

| Forecast | MAE (m) | RMSE (m) |
|---|---|---|
| Model q50 | 2.186 | 3.001 |
| Persistence | 2.070 | 2.926 |
| Nominal-season drift | 1.961 | 2.850 |

- Model minus drift MAE: **+0.225 m** (model worse).
- Paired row bootstrap 95% CI: `[-0.133, +0.594]`.
- Station-cluster bootstrap 95% CI: `[-0.043, +0.525]`.
- Interval coverage: 33/44 = **0.750**, Wilson 95% CI `[0.606, 0.854]`.

### v1 verdict

The v1 model did **not** beat persistence and did not beat the nominal-season drift
baseline. On the primary subset it was worse than both. This was the main finding
that motivated the v2 rebuild: longer real rainfall history, causal history and
anomaly features, a later test split, pre-specified baselines, and paired
uncertainty estimates.

### v1 stress classifier (context)

- 27 threshold groups; 42 known / 5 unknown actual labels; 3 actual critical events.
- Raw forecast critical precision/recall: 0.500 / 0.667.
- Hysteresis precision/recall: 0.500 / 1.000.
- Persistence precision/recall: 0.750 / 1.000.

## v2 final run (current)

See [`groundwater_forecast_README.md`](groundwater_forecast_README.md) for the full
method and limitations. Headline comparison:

| Set | Model MAE | Persistence MAE | Best simple baseline MAE |
|---|---|---|---|
| All rows, n=47 | 2.505 | 2.699 | 2.696 (global drift) |
| Primary <=365 d, n=44 | 1.950 | 2.070 | 2.065 (global drift) |

The v2 model is point-estimate-better than both persistence and the best simple
baseline, but the paired bootstrap intervals include zero on the primary subset.
The honest conclusion is unchanged: this is a competitive research benchmark, not
a demonstrated improvement or an operational warning system.
