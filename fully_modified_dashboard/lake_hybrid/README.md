# Hybrid lake water quality models (V2–V3)

This is the corridor-focused research release. It combines already-fitted models without modifying or retraining either parent bundle. The V2 BOD retained here is the **frozen HGB residual ML challenger**, not the original V2 historical-mean default. The original V2 and V3 remain available for comparison and rollback.

## Routing policy

| Task | Model |
| --- | --- |
| Measured next-month BOD, original 11 corridor lakes | V2 HGB residual, frozen through Nov 2025 |
| Measured next-month BOD, other monitored lakes | V3 HGB delta |
| Pollution classification, original corridor | V3 HGB classifier, threshold 0.45 |
| Pollution classification, other lakes | V3 logistic classifier, threshold 0.45 |
| Unmonitored lake BOD estimation | V3 seasonal spatial neighbor |
| Official CPCB Byramangala Tank station | V3 corridor-scope models; distinct ID, historical only until newer measured observations arrive |

The BOD and classifier predictions are separate tasks: the pollution flag comes from the probability model, not by thresholding the BOD forecast. The class label means measured BOD >= 10 mg/L, a project-defined criterion, not a water safety or legal determination. V2's legacy training-era history is preserved for its frozen feature semantics; report-derived monthly observations after November 2025 are used for its origin history. V3 uses its audited measured dataset (4,248 observations). No new measurements were fabricated. A V3 fallback is explicit if the same origin month cannot be supplied to V2. Stale or expired forecasts must not be presented as current observations.

## Comparison against V2

Measured target months and station IDs are matched exactly. MAE is in mg/L (lower is better); polluted-class F1 is higher-is-better. The V2 comparator includes both its original selected BOD baseline and the stronger ML challenger to avoid exaggerating gains. V3 pools data across Bengaluru but corridor performance is measured separately.

| Period, scope | Task | N | Original V2 | V2 ML challenger (BOD only) | Hybrid |
| --- | --- | ---: | ---: | ---: | ---: |
| July 2026, corridor | BOD MAE | 11 | 18.100 | 17.785 | 17.785 |
| July 2026, corridor | Pollution F1 | 11 | 0.750 | — | 0.824 |
| July 2026, all matched | BOD MAE | 98 | 12.863 | 12.769 | 11.885 |
| July 2026, all matched | Pollution F1 | 98 | 0.708 | — | 0.673 |
| Dec 2025–Jun 2026, corridor | BOD MAE | 68 | 14.245 | 12.200 | 12.200 |
| Dec 2025–Jun 2026, corridor | Pollution F1 | 68 | 0.740 | — | 0.761 |
| Dec 2025–Jun 2026, all matched | BOD MAE | 645 | 10.063 | 9.804 | 9.716 |
| Dec 2025–Jun 2026, all matched | Pollution F1 | 645 | 0.651 | — | 0.687 |

The July comparison is **post-selection retrospective**: July results informed the hybrid routing itself. The earlier seven-month comparison is development evaluation, not an independent test either (V2 frozen; V3 rolling-block fits). No prospective claim is supported. In July, corridor V3 BOD MAE was 19.457; replacing it with the V2 challenger preserves 17.785. In Dec–Jun, standalone V3 BOD actually had better corridor MAE (11.703) than the hybrid (12.200). The hybrid also does not beat persistence for every task: in Dec–Jun corridor persistence MAE=11.941 and F1=0.769. All-lake July pollution F1 is worse than V2 and persistence (0.722). The hybrid is a sensible corridor-focused selection, not proven universally superior.

### Unmonitored lake estimate, same data and lake-disjoint folds

To compare the spatial methods fairly, both the V2 neighbor algorithm and V3 seasonal neighbor are assessed using exactly the same measured dataset and five held-out-lake folds. This isolates differences in method rather than comparing older and newer source datasets; it does not benchmark the original V2 frozen spatial reference exactly.

| Scope | N | V2 neighbor MAE | Hybrid V3 neighbor MAE |
| --- | ---: | ---: | ---: |
| Corridor | 310 | 13.614 | 13.329 |
| All lakes | 2,799 | 9.804 | 9.639 |

Byramangala adds 44 measured CPCB observations (2018–2021) with a separate station ID. It has no modern valid forecast. The V3 historical baseline study uses only 10 eligible 2021 pairs. Refer to `lake_v3/README.md` for source provenance, raw report processing and limitations.

## Run from the extracted package

Keep the three sibling folders `lake_hybrid`, `lake_v2`, and `lake_v3` together. Tested on Python 3.11 with pandas 3.0.3, NumPy 2.4.6, scikit-learn 1.9.0 and joblib. Use the same versions for the fitted artifacts. Load only the model files from the trusted package.

```powershell
python -m pip install -r lake_hybrid/requirements.txt
$env:OMP_NUM_THREADS='2'
python lake_hybrid/predict_hybrid.py --as-of 2026-11-27
python lake_hybrid/evaluate_hybrid.py
python -m unittest discover -s lake_hybrid -p test_hybrid.py -v
```

For new **actual** observed lake-month records, use `python lake_hybrid/predict_hybrid.py --new-observations new.csv --as-of YYYY-MM-DD`. Required columns: `lake_id,date,lat,lon,bod_mgl`. Month dates must be first-of-month and completed before the as-of month; coordinates and positive measured BOD are required. Optional observed chemistry: `cod_mgl,do_mgl,ph,nitrate_n,conductivity,temperature_c`. Existing records must not be duplicated. Forecasts for unseen locations use `--unseen-locations locations.csv` (columns `lake_id,date,lat,lon`) and are flagged as spatial estimates. No target-month observed inputs are needed.

## Outputs

* `results/next_month_forecast_hybrid.csv`: dashboard-compatible forecast schema, selected model provenance, V3 BOD challenger estimate, forecast status. On November 27, 2026, 101 estimates are expired and Byramangala's one row is blank due to stale origin. No modern monitoring data were added by combining models. Use current or historical status accurately.
* `results/same_row_temporal_metrics.csv` and `results/same_row_temporal_predictions.csv`: temporal comparison with persistence, both V2 BOD options, V3, and the hybrid, with corridor/noncorridor breakdown.
* `results/same_fold_spatial_metrics.csv` and `results/same_fold_spatial_predictions.csv`: head-to-head spatial comparison.
* The bundled V2 and V3 folders retain their source data, trained artifacts, model evaluation and documentation. This export supports the dashboard's existing forecast columns; it does not modify the original integrated project or dashboard. Preserve status and model provenance during integration.

Next step: lock the routing policy and test against genuinely new monthly KSPCB measurements (August 2026 onward), including the corridor, before declaring operational superiority. Validate the geographic corridor and station connectivity separately.
