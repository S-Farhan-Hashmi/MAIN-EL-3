# December 2025–June 2026 fresh KSPCB reports

The seven source PDFs are stored in `monthly_reports/` with their original public links in `SOURCES.md`. These are the lake-specific monthly reports, not the statewide NGT progress dossiers.

## Data extraction and scope

The extractor uses the changing table headers, checks the sampling month against the file month, preserves original raw measurements, and matches lake names plus reported coordinates (or a station code corroborated by coordinates in another month). All BOD targets used in the new evaluation are positive, explicitly numeric measurements. No missing/censored BOD value is treated as measured. Broad Bengaluru records are retained only if they match the existing project lake inventory. A separate file contains the existing dashboard's 11 corridor lakes; the corridor list is not a verified watershed polygon.

| Month | Raw table rows | Matched lakes | Corridor lakes |
|---|---:|---:|---:|
| Dec 2025 | 137 | 95 | 11 |
| Jan 2026 | 137 | 100 | 11 |
| Feb 2026 | 135 | 99 | 11 |
| Mar 2026 | 126 | 92 | 10 |
| Apr 2026 | 121 | 88 | 8 |
| May 2026 | 122 | 90 | 9 |
| Jun 2026 | 130 | 98 | 11 |
| Total | 908 | 662 | 71 |

Missing or unmatched rows are retained for review. Some lake months lack a contiguous origin observation and are not eligible for next-month evaluation. The old cleaned July 2026 targets are evaluated separately, because their original missing-BOD labels were not retained.

## Frozen model evaluation

No new reports were used to train, select thresholds, or update the frozen V2 model weights. At each target month, earlier measured observations are available as forecast history; no target-month chemistry is used as a feature. The baseline and ML challenger are compared on the same records. New reports have no rainfall column; the existing frozen ML imputer handles missing origin rainfall (a limitation).

On the 645 eligible newly recovered lake-months, the ML challenger achieved MAE 9.804 mg/L vs fixed lake mean 10.185 and persistence 12.644. The selected classifier achieved F1 0.651 vs persistence 0.604. For the 68 corridor-only eligible observations, persistence remained slightly better on raw BOD MAE (11.941 vs ML challenger 12.200 mg/L) and pollution F1 (0.769 vs V2 0.740). This indicates that additional corridor-specific modelling and validation are needed. It would be inappropriate to claim a verified improvement across the pilot area based solely on the broader dataset.

The July 2026 legacy comparison now has June origin observations for 98 lakes, including all 11 corridor lakes. These are a separate evaluation of older cleaned labels; they are not newly extracted July measurements.

## Output files

* `monthly_raw_observations.csv`: extracted table records including raw data strings.
* `monthly_matched_observations.csv`: model-ready matched observations.
* `corridor_monthly_observations.csv`: 71 lake-months for the pilot corridor.
* `monthly_rejected_observations.csv`: records not safely matched or without an eligible BOD measurement.
* `monthly_coverage.csv`: monthly counts.
* `frozen_v2_rolling_predictions.csv`: row-level predictions, including July separately flagged.
* `frozen_v2_fresh_metrics.csv`: regression/classification metrics for both all matched lakes and the corridor subset.

Run in the V2 directory using `pdfplumber` for extraction, then the previously tested V2 Python environment for evaluation:

```shell
python extract_kspcb_monthly.py
python evaluate_fresh_reports.py
```

The original V1 archive and the V2 model bundle are unchanged. Continue collecting August–October/November 2026 reports if available for a later prospective assessment before replacing the deployed model.
