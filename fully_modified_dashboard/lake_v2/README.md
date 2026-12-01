# Lake water quality — V2 research upgrade

This independent upgrade uses the lake tables from `final_all_baseline_models.zip` and real public CPCB historical observations. The original archive and dashboard are not modified. Run the pipeline to reproduce data matching, training-only model selection, chronological evaluation, the spatial generalization experiment and dashboard-compatible forecast CSVs.

## 1. Run

Tested with Python 3.11, pandas 3.0.3, NumPy 2.4.6 and scikit-learn 1.9.0. Install the requirements if your environment does not already have them.

```powershell
cd lake_v2
python -m pip install -r requirements.txt
$env:OMP_NUM_THREADS='2'
python lake_v2_pipeline.py --as-of 2026-11-27
python -m unittest -v test_lake_v2
python predict_lake_v2.py --as-of 2026-11-27
python predict_lake_v2.py --as-of 2026-11-27 --ml-challenger --out results/ml_challenger_inference.csv
```

For new measured lake observations, prepare a CSV with `date` (month label `YYYY-MM-01`), `lake_id`, `lat`, `lon`, and `bod_mgl`. Add optional measured `log_rainfall_mm`, `log_cod_mgl`, `do_mgl`, `ph`, `log_nitrate_n`, `temperature_c`, and `log_conductivity` when available, using the same definitions/units as the original cleaned tables. Reconcile any duplicate lake-months before use. Missing optional observations remain missing. Do not fill missing BOD targets, fabricate measurements, or enter forecast-month rainfall as observed origin rainfall.

```powershell
python predict_lake_v2.py --new-observations new_clean_observations.csv --as-of YYYY-MM-DD
```

## 2. Downloaded data and inclusion audit

All four CSV files in `external/` were retrieved from the National Water Data Portal on 27 November 2026. The actual years and matched records are recorded in `results/data_and_model_audit.json`, which includes file SHA-256 values.

| Local file | Source | Downloaded records | Actual coverage / use |
|---|---|---:|---|
| `cpcb_ka_historical.csv` | [CPCB Karnataka historical](https://nwdp.nwic.gov.in/dataset/e97bcc1b-895e-4eb9-a826-09d52f7b5ca0/resource/01aad372-9366-4d55-8b66-ff818656b23b/download/swq_manual_biological_parameters_cpcb_ka_1961_2020.csv) | 7,446 | 2018–2020; matched local lakes only |
| `cpcb_ka_2021_2025.csv` | [CPCB Karnataka 2021–2025](https://nwdp.nwic.gov.in/dataset/e97bcc1b-895e-4eb9-a826-09d52f7b5ca0/resource/49e2be45-6e31-4c11-8f95-a901186f29d7/download/swq_biological_parameter_manual_cpcb_ka_2021_2025.csv) | 3,019 | The delivered file only contains 2021 |
| `cpcb_ka_2026.csv` | [CPCB Karnataka 2026 release](https://nwdp.nwic.gov.in/dataset/e97bcc1b-895e-4eb9-a826-09d52f7b5ca0/resource/8562374e-c2bd-4781-898a-e809485e5995/download/swq_biological_parameter_manual_cpcb_ka_2026_2030.csv) | 0 | Header only; not used |
| `kspcb_ka_2005_2022.csv` | [KSPCB historical archive](https://nwdp.nwic.gov.in/dataset/ec1592da-829b-48b8-810e-b85538624a77/resource/ec197a09-d702-4657-9ad6-4c55b4fdedcc/download/water_quality_karnataka_2005_2022.csv) | 1,451 | No local district observations in the released file; not used |

Conservative matching requires a local district, an exact normalized lake name matching the original training set, valid positive measured BOD, a date strictly before the original training period, and a coordinate separation no greater than 1 km. Multiple observations for a matched lake/month are reduced to their median, not counted as independent monthly examples. The audit retains source filenames, original station names and sample dates. Spatial matches are candidate matches, not proof that sampling protocols are identical.

Results: 1,359 accepted CPCB sample records, **1,316 additional lake-months across 46 lakes (2018–2021)**. Combined with the original 2,329 training rows, there are 3,645 observed or supplied lake-months. Comparable contiguous forecast pairs increase from 2,063 to 3,206. No 2026 historical targets are added to training. No synthetic observations are created.

## 3. Method

* Forecast next month's BOD only from the prior completed calendar month: prior lake history, 1–3 month lags, recent six-month statistics, seasonal history, current observed chemistry/rainfall and calendar month. Missing chemistry indicators from the original dataset are restored to missing values, and imputers are fitted within the training fold. No actual target-month rainfall is used.
* Compare persistence, historical/recent/seasonal lake means, regularized residual regression, and histogram gradient boosting residual regression. Compare historical pollution frequency, persistence, logistic regression, and histogram gradient boosting for the BOD ≥ 10 mg/L **project-defined** risk indicator.
* Model and decision threshold selection use three expanding chronological validation windows ending before July 2025. The 618 original July–November 2025 target rows are evaluated on the same rows as V1, with earlier observations available in rolling one-month-ahead evaluation. The holdout was previously reported by V1 and is therefore not a new prospective evaluation.
* The unseen-lake experiment holds out entire lake IDs in five group folds. It compares global mean, spatial-neighbor history, ridge and gradient boosting using latitude, longitude and seasonal information. These are spatial cross-validation comparisons, not time-forward predictions; the best cross-validation candidate requires independent verification.
* The separate 131-lake July 2026 test lacks June 2026 origin observations. Treat the July comparison as a long-gap historical estimate, not a verified next-month forecast. The final deployed models are fitted on records through November 2025 only. July 2026 observations are used after evaluation only as the origin for subsequent historical August estimates.

## 4. Results and recommendation

Reported metrics are in the `results/` CSVs. The conservative regression selected before the chronological holdout is an expanding historical lake mean (original data only): MAE 8.269 mg/L versus fixed lake-history baseline 8.818 mg/L. The separate validation-selected ML challenger is residual histogram gradient boosting (original data only), MAE 8.155 mg/L. The historical-data residual ridge candidate reports 7.997 mg/L and historical-data HGB reports 8.072 mg/L on the old holdout, but these candidates are not selected using that holdout. They need a new prospective test. The old next-month gradient boosting MAE was 8.189 mg/L under a different, potentially leaky feature protocol.

The selected pollution classifier uses the expanded historical pollution frequency with a validation-selected probability threshold of 0.30: F1 **0.611**, recall 0.767, precision 0.507, accuracy 0.647. Old ML F1 was 0.470; the fixed historical frequency baseline scores 0.584. The improved recall trades off precision and accuracy. This empirical frequency is not a calibrated probability of harm or an official water-quality classification.

In grouped unseen-lake cross-validation, spatial-neighbor history scores MAE **8.917 mg/L** and R² **0.0514** on the log scale (old gradient boosting: 9.171 mg/L, R² −0.025). This is a small positive improvement, not reliable high-accuracy prediction of individual unseen lakes. July 2026 history-based long-gap estimates remain about 11.4 mg/L MAE; no meaningful improvement has been demonstrated for that task.

## 5. Outputs and integration

| Output | Purpose |
|---|---|
| `data_and_model_audit.json`, `accepted_external_records.csv`, `rejected_external_records.csv` | Traceable data acquisition and candidate-match review |
| `matched_historical_lake_months.csv` | Additional monthly history used by augmented candidates |
| `validation_model_selection.csv`, `temporal_holdout_metrics.csv` | Validation-only decisions and held-out metrics |
| `selected_regression_predictions.csv`, `selected_classification_predictions.csv` | Selected models' held-out predictions |
| `validation_selected_ml_challenger_predictions.csv` | Separate ML-only challenger results |
| `unseen_lake_metrics.csv`, `july_2026_long_gap_metrics.csv` | Independent task definitions and scores |
| `lake_v2_model.joblib` | Locally produced model bundle with selected strategies and challenger |
| `next_month_forecast_v2.csv` | Existing lake dashboard-compatible columns plus freshness/status fields |

The forecast CSV retains `lake_id`, `latest_month`, `forecast_month`, `pred_bod_mgl`, `prob_polluted`, and `pred_polluted`. The added fields `forecast_status`, `model_version`, and `as_of` must be preserved in dashboard integration. The included forecasts are expired as of November 27, 2026. The existing dashboard outputs should remain as V1 until the V2 dataset linkage and prospective validation are reviewed.

**Important limitations:** the original preprocessing report indicates some BOD values were imputed but the supplied cleaned table does not retain BOD missingness flags. Thus the exact original observed-only labels cannot be recovered from the ZIP; obtaining raw KSPCB reports is the next essential data-quality task. The downloaded recent CPCB file contains only 2021, and the 2026 file is empty. Current predictions require newly measured lake data; the system does not manufacture it. No reuse-suitability or public-health conclusion is implied by a BOD prediction.
