# Lake Water Quality V3 — measured-data and corridor-focused research model

This package supersedes V2 as a **new research candidate**, not an unconditional deployment upgrade. The original `final_all_baseline_models.zip` and V2 bundle have not been changed. The V3 training and inference workflow is standalone with the prepared dataset; the data-rebuild and frozen-V2 comparison utilities additionally require the existing adjacent `lake_v2` workspace.

## Data collected and verified

The [Lakes of Bendakaluru source archive](https://lakesofbendakaluru.filtercoffee.dev/sources) linked the original KSPCB monthly PDFs. All **31 reports** from January 2024 through July 2026 were obtained, including March 2024 and the raw July 2026 report. The extraction validates table headers and sampling month, retains raw measurement strings, reported station codes, file/page provenance and SHA-256 source hashes, and conservatively matches existing lake identifiers by name and coordinates or corroborated station ID. Unmatched, duplicate and censored/nonpositive BOD records are not accepted as targets. The original cleaned V1/V2 BOD labels are not used in V3.

| Data source | Usable lake-month observations |
|---|---:|
| Original KSPCB measured PDF reports | 2,900 |
| Matched historical CPCB observations with exact timestamp chemistry joins | 1,304 |
| Official Byramangala Tank station, 2018–2021 | 44 |
| Total | **4,248** |

The data cover 102 distinct station/lake identifiers, including 536 observations for the original 11 project-defined corridor lakes and 44 additional Byramangala observations. The smaller lake inventory than V2 is intentional: only corroborated raw measurements were retained, rather than forcing ambiguous matches. Twelve historical lake-months from the earlier V2 accepted pool could not be safely rejoined to a unique source record and were excluded.

The official CPCB sources are the National Water Data Portal [BOD/COD](https://nwdp.nwic.gov.in/dataset/surface-water-quality-manual-biological-parameters-cpcb), [chemical parameters](https://nwdp.nwic.gov.in/dataset/surface-water-quality-manual-chemical-parameters-cpcb), and [physical parameters](https://nwdp.nwic.gov.in/en/dataset/surface-water-quality-manual-physical-parameters-cpcb). The existing V2 data audit and Byramangala source documentation contain the direct download links. No digitized Mapping Malnad chart estimates or undated academic samples are used in training. The official Byramangala point is a monitoring station, not a verified reservoir-wide representation.

## Model and evaluation

* Target: next month's measured BOD. Only consecutive lake-month pairs qualify, giving 3,885 pairs. Predictor features use the observation history through the origin month: previous BOD, one-to-three-month lags, robust recent/historical/seasonal statistics, measured origin chemistry, coordinates and source indicator. No actual target-month rainfall/chemistry or future observations are used.
* Compare persistence, expanding lake-history mean, recent median, seasonal shrinkage, fixed blends, residual Ridge, and histogram gradient boosting predicting log-BOD change. Compare historical pollution prevalence, persistence/blends, logistic regression, histogram gradient boosting and always-polluted classification. Test both pooled and corridor-upweighted ML candidates.
* Candidate choice and classification probability thresholds use four expanding chronological windows: Jan–Jun 2025, Jul–Nov 2025, Dec 2025–Mar 2026, Apr–Jun 2026. Corridor selection uses its own 185 validation rows; all-lake selection uses 1,693 rows. Earlier observed months may be used as origin history, but the fitted model for each block only uses targets before that block.
* July 2026 is excluded from fitting, model selection and threshold decisions until the locked retrospective comparison is made. There are 98 eligible observed next-month test pairs, including 11 corridor lakes. Since an earlier version's July results were viewed in development, this is a chronological retrospective evaluation, not a pristine prospective test. A separate future-period test is still required.
* Final research model fit after the comparison includes measured observations through July 2026. The `lake_v3_model.joblib` bundle retains per-scope model policies. BOD ≥10 mg/L remains a **project-defined classification target**; it is not an official general-purpose water safety or reuse standard.

### Selected V3 modelling policies

| Scope | BOD regression | Pollution classifier | Decision threshold |
|---|---|---|---:|
| Original 11 corridor lakes | HGB residual (change from previous BOD) | HGB classifier | 0.45 |
| All lakes | HGB residual | Logistic regression | 0.45 |

### Development-period comparison: Dec 2025–Jun 2026

These rows took part in V3 model selection and must not be described as independent final performance. V2 was frozen and V3 used expanding-block retraining, so this is a comparison of development workflows on common measured targets.

| Scope / metric | Persistence | V2 | V3 |
|---|---:|---:|---:|
| Corridor BOD MAE (n=68), mg/L | 11.941 | 12.200 (ML challenger) | 11.703 |
| Corridor polluted-class F1 (n=68) | 0.769 | 0.740 | 0.761 |
| All matched lakes BOD MAE (n=645), mg/L | 12.644 | 9.804 (ML challenger) | 9.663 |
| All matched lakes polluted-class F1 (n=645) | 0.604 | 0.651 | 0.687 |

The full pre-July rolling validation corridor MAE is 11.334 mg/L vs persistence 13.735, and F1 is 0.750 vs persistence 0.714. This is validation used for selection, not a separate test.

### Locked July retrospective comparison on the same raw measured labels

| Scope / metric | Persistence | V2 | V3 |
|---|---:|---:|---:|
| Corridor BOD MAE (n=11), mg/L | 21.273 | 17.785 (ML challenger) | 19.457 |
| Corridor polluted-class F1 (n=11) | 0.706 | 0.750 | 0.824 |
| All matched lakes BOD MAE (n=98), mg/L | 14.411 | 12.769 (ML challenger) | 12.073 |
| All matched lakes polluted-class F1 (n=98) | 0.722 | 0.708 | 0.673 |

The V3 regression is better than persistence for the corridor, but the V2 ML challenger is stronger on July's 11 corridor regression targets. V3 corridor classification outperforms V2 and persistence on those same 11 records (7 correct positives, no false positives, 3 misses). V3 all-lake classification does not beat V2 or persistence in July. Both sample size and distribution shift are important; no guarantee of operational improvement is claimed. Retain V2 as a challenger/rollback option rather than replacing every task indiscriminately.

### Unseen lake and Byramangala studies

Five lake-grouped held-out folds, using 2,799 KSPCB measured observations before July 2026, evaluate spatial-only cold start. Seasonal spatial-neighbor history achieves MAE 9.639 mg/L vs global mean 10.239; log-scale R² improves from −0.015 to 0.069. On the 310 corridor rows this method gives MAE 13.329 vs 14.061 and R² 0.115 vs −0.044. These are cross-validation results, not a stronger independent external test than V2, and not a watershed pollution interpolation claim.

Byramangala's 44 genuine observations enter the historical training pool under a distinct ID. A separate 2021 historical baseline comparison has only 10 contiguous targets, and does not establish contemporary forecast performance. No Byramangala forecast value is emitted because its last actual measurement is December 2021 and the final model was fitted after its next nominal target month.

## How to use

Tested with Python 3.11, pandas 3.0.3, NumPy 2.4.6, scikit-learn 1.9.0 and joblib. A suitable environment with pdfplumber is required only for re-extracting the original raw PDFs. Normal training starts from the included prepared dataset.

```powershell
cd lake_v3
python -m pip install -r requirements.txt
$env:OMP_NUM_THREADS='2'
python train_v3.py --as-of 2026-11-27
python -m unittest -v test_v3
python predict_v3.py --as-of 2026-11-27
```

In the original workspace, with adjacent `lake_v2/`, use `python prepare_measured_data.py`, `python train_v3.py --rebuild-data`, and `python compare_v2.py` to reproduce source extraction, combined data assembly and frozen V2 comparisons.

For new **observed** monthly lake records, supply a CSV with `lake_id`, `date` (`YYYY-MM-01`), `lat`, `lon`, `bod_mgl` and optional measured `do_mgl`, `ph`, `cod_mgl`, `conductivity`, `nitrate_n`, `temperature_c`. Reconcile duplicate observations before calling inference. Never fill missing target BOD or create fake dates. `predict_v3.py --new-observations new.csv --as-of YYYY-MM-DD` preserves forecast freshness.

For an unseen lake, supply a separate CSV with `lake_id`, `date`, `lat`, `lon` to `predict_v3.py --unseen-locations locations.csv`. The result is a spatial estimate, not a measured observation or calibrated forecast.

## Deliverables

* `raw_reports/`: 31 KSPCB PDFs indexed by report month; `data/monthly_coverage.csv` records hashes, raw and matched counts.
* `data/measured_kspcb_matched.csv`, `data/kspcb_rejected_records.csv`, `data/raw_kspcb_extracted.csv`: traceable source and audit files.
* `data/v3_model_ready_observations.csv`: measured and verified monthly training/holdout inputs, including Byramangala.
* `results/lake_v3_model.joblib`: fitted local model bundle (load only the trusted artifact you generated).
* `results/validation_model_selection.csv`, `results/validation_folds.csv`, `results/rolling_validation_predictions.csv`: candidate selection and validation.
* `results/july_2026_holdout_metrics.csv`, `results/same_row_v2_v3_july_comparison.csv`, `results/same_row_v2_v3_dec_jun_development.csv`: comparisons with fixed rows and clearly described evaluation periods.
* `results/unseen_lake_group_metrics.csv`, `results/byramangala_2021_historical_baselines.csv`: separate spatial and Byramangala evaluations.
* `results/next_month_forecast_v3.csv`: dashboard-compatible lake ID, origin and target months, BOD estimate, pollution score/flag, model version and freshness status. All July-origin forecasts are expired as of 27 Nov 2026; the older Byramangala row has blank estimates and a stale-origin status. Dashboard integration should preserve these labels.

Remaining limitations: monthly data are not a continuous pollution sensor, the 11 corridor IDs are a project convention pending GIS verification, and newer independent data and upstream connectivity remain necessary. The old integrated dashboard is not overwritten by this package.
