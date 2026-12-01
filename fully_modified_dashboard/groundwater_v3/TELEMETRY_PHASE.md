# Groundwater hybrid — telemetry extension, 27 November 2026

## Model routing

**Retain the original V2 seasonal quantile HGB and V3 seasonal stress extension.** Their previous benchmark is unchanged. The newly available telemetry series are a *separate* short-horizon challenger; they are not spliced into the older manual quarterly history or used to manufacture missing values at Kengeri and Hejjala. The refined telemetry policy selected on pre-2026 outcomes is:

| Sensor | 30-day forecast | 90-day forecast | Evidence |
| --- | --- | --- | --- |
| Bang Uni Ars Ls_1 | Half persistence, half capped 30-day trend | Same blend | Strong cross-network sign and station-link evidence, manual datum still unverified |
| Thalaghattapurapz_1 | Half persistence, half last-year seasonal observation | Last-year seasonal observation | Same reported coordinates, provisional sensor/datum link |
| KGWA 010316 (near Kengeri) | Persistence | Persistence | Distinct state monitoring location, not Kengeri1 |
| KGWA 011116 (near Hejjala) | Persistence | Persistence | Distinct state monitoring location, not Hejjala |

No existing dashboard or original models were overwritten. Forecasts remain research candidates, not validated operational warning outputs.

## Data and quality audit

`telemetry_results/telemetry_daily_model_ready.csv` contains 4,543 observed daily medians across ten distinct sensor identifiers within the user's coordinate rectangle (12.74–12.95 N, 77.30–77.55 E): 1,915 CGWB daily sensor medians and 2,628 state daily medians. The state W-prefixed Bang Uni comparison sensor is deliberately *not* counted as an additional independent target. All input levels have source and location annotations. No missing groundwater depth was imputed. The CGWB normalized values were already supported by the coordinate audit, with weaker datum evidence at Thalaghattapura, and the raw signed observations are retained separately in `bbox_audit/`.

Both CGWB sensors exhibit a long reporting gap in 2026 (maximum gaps 135 and 129 days respectively); neither has a consecutive-day jump greater than 3 m. Bang Uni had a long nearly flat level in 2024 and state sensor 011233 has many marked 3 m jumps; retain flags and do not claim independently verified sensor quality. `daily_data_audit.csv` identifies missing-day gaps, consecutive-day jumps, repeated levels and single-sample daily medians.

All ten sensor locations map into the previously extracted official CHIRPS v3 monthly grid archive; exact location and cell checks are in `rainfall_cell_mapping.csv`. Bang Uni uses its confirmed original coordinate rather than its rounded CGWB coordinate. Rainfall features use complete prior months through two calendar months before issue (allowing for final-product publication lag). The 1/3/6/12-month accumulations and anomalies are known at the forecast origin. No target rain, groundwater, or future extraction data enter training features.

## Chronological benchmarking

Each target is the actually recorded daily median on exactly the date 30 or 90 days after issue. Both the origin and target must exist, with at least 14 past observations and seven observed days in the prior 30-day window. No nearest-future substitution or interpolation. Compare persistence, seasonal naïve, seasonal change, capped historical trend, regularized Ridge/HGB with and without rainfall, and pooled vs network-specific models. Use expanding validation windows April 2024–March 2025 with target outcomes through June 2025. Final model-training outcomes end June 30, 2025; calibration issues July–September 2025 with outcomes before 2026; test issues from Jan 1, 2026 only. The initial test had 641 and 476 matched 30/90-day rows respectively on four focal locations. These are overlapping forecasting origins, not independent samples. Coverage excludes periods without observed exact-day targets, notably the long CGWB outage.

The first-pass selection is in `telemetry_results/`. After reviewing that test, the second-pass refinement introduces pre-specified simple trend/season/persistence blends, uses **pre-2026 monthly balanced error** for selection, and requires ≥2 validation folds and ≥6 target months before selecting more than persistence. The 2026 targets do not participate in revised selection, but because the earlier test has been viewed, report the second pass as a **retrospective** result, not an independent future test. The two state proxy sites fall back to persistence because they lack multiple validation windows. No test-only optimum is promoted.

### 2026 exact same row point forecasts

| Sensor | Horizon | N | Persistence MAE (m) | Initial challenger MAE (m) | Refined MAE (m) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Bang Uni Ars Ls_1 | 30 | 96 | 1.575 | 1.575 | **0.936** |
| Bang Uni Ars Ls_1 | 90 | 62 | 4.681 | 4.681 | **3.521** |
| Thalaghattapurapz_1 | 30 | 96 | 0.519 | 0.305 | **0.283** |
| Thalaghattapurapz_1 | 90 | 62 | 1.056 | 0.227 | **0.227** |
| 010316 | 30 | 215 | 0.112 | 0.547 | **0.112** |
| 010316 | 90 | 169 | 0.163 | 0.717 | **0.163** |
| 011116 | 30 | 234 | 2.426 | 3.077 | **2.426** |
| 011116 | 90 | 183 | 3.425 | 7.415 | **3.425** |

Bang Uni 30-day MAE is about 40.6% lower and 90-day MAE 24.8% lower than persistence on these measured target pairs. Thalaghattapura 30-day MAE is 45.5% lower and 90-day MAE 78.5% lower. The Bang Uni 90-day R² remains negative; the test range is limited. Nearby 010316 and 011116 do not establish gains beyond persistence. The selected policies do not use rainfall directly; the rainfall-enabled models were assessed but were not sufficiently reliable on the available development sample to promote.

The first-pass intervals used split calibration residuals. The refined bands use error quantiles from earlier out-of-fold forecasts plus disjoint calibration predictions, grouped by nominal target season; because development errors helped choose models, the bands are **empirical**, not guaranteed conformal coverage. Coverage (nominal target 80%) is variable: Bang Uni 30-day 63.5%, Thal 30-day 78.1%, Bang 90-day 100% (very wide 9.37 m), Thal 90-day 100%. Do not present these as certain ranges. See `telemetry_refined_results/combined_refined_regression.csv` for all sites and widths. The earlier month-block paired bootstrap estimates are descriptive only because blocks are few and overlapping forecasts are correlated.

## Telemetry stress prototype

Frozen station-specific training-only 75th/90th percentile thresholds use earlier data through June 2025. A season threshold requires at least 60 observed days, three observed months and two years; otherwise use a flagged whole-station historical fallback only if enough history, else unknown. These are **project proxy labels**, not official CGWB stress or verified dry-well events. Fit candidate logistic/HGB classifiers and compare against threshold crossing of current depth or central regression forecast. Select probability/decision threshold from development only. F1 is not meaningful when the test has no actual critical events.

| Sensor | 30-day critical F1 | 30-day positive targets | 90-day critical F1 | 90-day positive targets |
| --- | ---: | ---: | ---: | ---: |
| Bang Uni Ars Ls_1 | n/a | 0 | n/a | 0 |
| Thalaghattapurapz_1 | 0.750 | 3 | n/a | 0 |
| 010316 | 0.895 | 187 | 0.862 | 144 |
| 011116 | 0.000 | 4 | 0.000 | 6 |

The two proxy sites selected persistence for their stress decisions; the 010316 results do not establish improvement over that baseline and 011116 misses rare events. The CGWB tests contain too few critical days to validate sensitivity. **Retain the existing V3 seasonal stress extension as the primary research policy.** Telemetry stress predictions are separate experimental results, not a validated model upgrade. The refined latest regression export keeps initial stress outputs in distinct columns rather than misrepresenting them as classification from the refined point forecast.

## Handoff

`telemetry_refined_results/refined_latest_forecast.csv` contains all four sites and both horizons with location, observed origin depth, issue/target date, interval, model provenance and freshness. On 27 November 2026, Bang Uni's latest reading has an age of 11 days, so its forecasts are suppressed under the seven-day freshness rule. The other three sites have November 26 origin readings; their outputs are marked `candidate_fresh_research_only`. No new measured value for Kengeri/Hejjala is implied. The older V2 seasonal hybrid remains separate, unchanged, and is not claimed live. The telemetry export is suitable for a distinct research dashboard layer, but must not overwrite existing seasonal ports/IDs or omit evidence labels.

## Reproduce

The prepared inputs and sources are included. Python 3.11, pinned requirements as in `requirements.txt`.

```powershell
$env:OMP_NUM_THREADS='2'
python groundwater_v3/telemetry_challenger.py --as-of 2026-11-27
python groundwater_v3/refine_telemetry_challenger.py
python -m unittest discover -s groundwater_v3 -p 'test_*.py' -v
```

Keep the original `final_all_baseline_models.zip` for the retained V2 primary model. This package supplies the V3 seasonal stress extension, monthly and refined telemetry prototype, source audits, forecasts and datasets. Existing pretest artifacts remain unchanged. A future independent evaluation on new telemetry (December 2026 onward) with measurement-datum verification and more critical events is necessary before operational promotion.
