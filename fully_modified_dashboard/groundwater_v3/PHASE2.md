# Groundwater V3 – rainfall, original-well regression and stress extension

## Outcome

The rainfall data and causal feature pipeline are substantially improved. However, the existing **V2 ground-water quantile HGB remains the strongest original-well point forecaster**. Keep it as the primary regression model. The refined V3 model and causal Ridge are challengers, not replacements. The V3 stress extension has better coverage while retaining the V2 raw stress decisions for previously supported station-season groups. Its new fallback labels are lower-evidence project-defined indicators—not official assessments of groundwater stress or externally established ground truth.

## Rainfall archive completed

Extracted 550 consecutive final monthly rasters from the official [CHIRPS v3 source](https://www.chc.ucsb.edu/data/chirps3) using only local raster windows. The downloaded pixels cover January 1981 through October 2026, inclusive. There are 24,200 station-month records, 44 monitoring **IDs across networks** (not 44 independent physical wells), and 24 distinct 0.05-degree grid cells. All requested months are present, and no negative or missing rainfall targets were filled. Preserve source URLs, station and grid-cell coordinates in `data/chirps_v3_monthly.csv`; `raw/chirps_v3_local/` contains the per-month extracted tables, and `data/chirps_v3_fetch_status.csv` records download status.

The local study window remains 12.72–12.97 N, 77.29–77.57 E around the project wells; it is not a GIS-verified watershed boundary. CHIRPS data are gridded precipitation estimates rather than direct observations at each well. The final CHIRPS product is typically produced in the third week of the subsequent month. For every model, use rainfall through two calendar months before the issue month, conservative against the usual publication lag. Actual historical release-vintage availability is not reconstructed, nor is a rainfall forecast used. The feature windows (1/3/6/12 months), season-specific historical anomalies and standardized anomalies use only the data available through that cutoff, and sums remain missing if any month is unavailable.

## Seasonal regression – exact original V2 test records

The expanded quarterly data yield 898 seasonal panel observations and 875 consecutive seasonal transitions, of which 423 are original eight-well transitions; data availability dates respect the latest constituent observation of a grouped seasonal value. All 875 pairs have a complete 12-month rainfall history. Realized target date, depth and horizon are never predictor features; nominal next season is determined from the origin. The original 47 test targets through August 2024 (44 primary targets with horizons <=365 days) match on station ID, origin date, target date and measured depth. The historic holdout has already been inspected during earlier development—it is a retrospective comparison, not a new prospective test.

The first candidate study used 2013–17 development, 2018–20 interval calibration and a separate 2021–24 retrospective test. The selected Elastic Net had worse performance: MAE 3.798 m overall and 3.376 m on the primary subset. The expanded-pool and no-rain variants were also explored. `seasonal_results/` preserves these results rather than discarding them.

The refined study compared persistence, station drift, legacy-style HGB with CHIRPS v3, shrunk HGB (25% or 50% persistence), causal Ridge and a V3 feature-set HGB. Choice used annual expanding validation and leave-one-original-well-out evaluation on the **pre-2013 period only**. Selected: original-network HGB predicting change in depth, with 25% shrinkage toward persistence. Fit 272 transitions through 2012, calibrate individual quantile tails on 96 transitions from 2013–20. The selected alternative was not trained on the 2021–24 test. It does not beat V2 on the test, so do not promote it.

| Same-row test measure | Existing V2 | Refined V3 | Persistence |
| --- | ---: | ---: | ---: |
| MAE, all 47 (m) | **2.505** | 2.674 | 2.699 |
| RMSE, all 47 (m) | **4.382** | 4.656 | 4.997 |
| MAE, primary 44 (m) | **1.950** | 2.124 | 2.070 |
| RMSE, primary 44 (m) | **2.622** | 2.867 | 2.926 |
| Interval coverage, primary 44 (nominal 80%) | 88.6% | 84.1% | — |
| Mean interval width, primary 44 (m) | 8.409 | 7.953 | — |

The refined intervals are narrower but slightly lower-coverage. V2 remains preferable for its point accuracy and coverage. Without new original-well observations after 2024, we cannot establish contemporary skill. Rainfall alone does not resolve missing pumping, local hydrogeology or long sampling gaps.

## Causal Ridge baseline

The original Ridge reference used rainfall before the **target observation month**, which may not have been available at the earlier forecast issue date. The new causal Ridge uses origin-only rainfall with the conservative final-product lag. Scope was selected on pre-2013 folds (expanded), then trained on qualified pre-2021 rows. The original 47 targets match exactly.

| Same-row measure | Original retrospective Ridge | V3 causal Ridge |
| --- | ---: | ---: |
| MAE, all 47 (m) | 2.708 | 2.760 |
| MAE, primary 44 (m) | 2.277 | 2.339 |

This establishes a fairer forecast baseline, but is not numerically better. V2 quantile and persistence are better on MAE. The two Ridge methods use different information timing so treat the old numbers as reference only, not a deployable forecast benchmark.

## Stress classification extension

`stress_fallback_v3.py` preserves **all 21 original V2 reference labels and raw decisions**. The V2 raw decisions are preferred as a provisional decision-policy alternative to hysteresis (on the already-reviewed test, raw precision 75% versus hysteresis 54.5%, recall unchanged at 75%). This is not a newly learned classifier beating V2 raw.

Where V2 lacks a supported threshold, try training-era station-season shrinkage, then station-history fallback when history permits. If still unsupported, use exclusively pre-2021 station measurements (the prior calibration period), not any 2021–24 test measurement. Threshold source cutoffs and evidence grades are included in the exported rows. V2's known thresholds are unchanged. Insufficient history remains `unknown`; do not use a regional absolute depth threshold for an unfamiliar aquifer. Raw V2 quantile estimates map to approximate exceedance probabilities using a piecewise-linear CDF, not a calibrated probability guarantee.

| On the **same 21** previously known test labels | V2 hysteresis | V3 raw with fallback (same as V2 raw here) |
| --- | ---: | ---: |
| Critical precision | 54.5% | 75.0% |
| Critical recall | 75.0% | 75.0% |
| Critical F1 | 0.632 | 0.750 |

Coverage increases from 21/47 = 44.7% to 46/47 = **97.9%**: 25 additional labels. The extended set contains eight proxy critical events (all already among the original labels), and yields precision 66.7%, recall 75.0% and F1 0.706 over the 46 supported cases. No newly supported case is critical under the new fallback definitions, so the test does not establish recall for formerly unsupported locations. The remaining unsupported case is Bang Uni Ars Us (sparse history). This coverage change must not be confused with independently verified classification skill. The raw decision policy may increase false alarms in future periods; audit on genuinely new observations and consider hysteresis only if validated. `seasonal_results/adaptive_stress_metrics.csv` preserves the alternative dynamic-threshold model experiment; its labels differ and are not selected for the primary extension.

`apply_stress_extension.py` accepts a V2 forecast handoff CSV and adds separate stress fields with provenance and freshness status. This is not a re-forecasting engine. Maintain V2 regression outputs and apply the extension to issued forecast rows only. Stale or already-past target rows abstain; fallback thresholds must predate the issue. No current forecast is warranted for original wells given the age of their last measurements.

## Monthly network update

All 1,209 qualifying monthly state-network transitions have complete 12-month rainfall features. Retest on the same 252 2025–26 test targets as Phase 1. The 2023 development-selected HGB regression still prefers history-only features (MAE 4.483 m, RMSE 9.002 m), and persistence remains ahead on MAE (4.288 m). The selected stress baseline remains persistence, F1 0.571 (246 supported labels). Rainfall-enabled candidates tested, but not promoted. This is a separate station network and time resolution; its scores cannot be used as direct comparisons with the eight original seasonal wells.

## Package and reproduction

All generated datasets and results are included, so no new network calls are needed for the model studies. Optional `rasterio` is required only to re-fetch rain; `fetch_chirps_v3.py` uses the official COG URL and only a small local window. The original `final_all_baseline_models.zip` is not modified and is required only to rebuild certain legacy-reference inputs.

```powershell
python -m pip install -r groundwater_v3/requirements.txt
$env:OMP_NUM_THREADS='2'
python groundwater_v3/seasonal_v3.py
python groundwater_v3/refine_seasonal_v3.py
python groundwater_v3/compare_ridge_v3.py --original-zip C:\path\to\final_all_baseline_models.zip
python groundwater_v3/stress_fallback_v3.py
python groundwater_v3/monthly_rain_v3.py
python -m unittest discover -s groundwater_v3 -p 'test_*.py' -v
```

Example dashboard handoff preparation when a fresh V2 forecast is available:

```powershell
python groundwater_v3/apply_stress_extension.py --handoff path\to\forecast_handoff_latest.csv --as-of 2026-11-27
```

The old dashboard has not been modified. To continue, obtain actual location-verified original-well measurements and a verified watershed boundary, explore pumping/well/aquifer metadata and 30/90-day telemetry models, and validate any promoted stress policy prospectively. Existing weather and monitoring data limitations remain scientifically important.
