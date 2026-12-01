# Lake quality model upgrade: measured expansion and model retention

This is the expanded V4 **research challenger**, not a wholesale replacement of the working lake V2–V3 hybrid. Predictions displayed in the public spatial map remain within the original corridor's exactly mapped lake locations.

## Data audit

- [Lakes of Bendakaluru sources](https://lakesofbendakaluru.filtercoffee.dev/sources) links five original KSPCB PDFs from July, August, September, October and December 2023. The original files are in `raw_reports/`; `report_fetch_audit.json` records links, hashes and download status. 497 source rows extracted. August was a borderless table: the extraction uses printed station-code/Aug anchors and verified column positions. BOD values were read from the BOD column; censored/non-numeric records do not become targets. `new_reports_extraction_audit.csv` records per-report counts and exceptions.
- Previous KSPCB PDF station matches corroborate the newly accepted historical records. Additional regional KSPCB station codes are accepted only when repeatedly georeferenced by at least two independent report months and consistent lake name and coordinate evidence, not forced into original lake IDs. Additional nearby CPCB named lake/tank historical records are derived from the [NWDP biological parameters archive](https://nwdp.nwic.gov.in/dataset/surface-water-quality-manual-biological-parameters-cpcb). Source-native identities are retained. Exclude near duplicate points, invalid BOD, conflicting same-identity/month values, watercourses, and unmatched records. No invented data.
- Source observations: 4,248 → 5,557 measured lake-month records (+1,309); 102 → 135 monitoring-station series (+33). 238 additional observations are matched to existing station identities and 1,071 to regional station series; 573 accepted KSPCB and 736 additional CPCB records. The series count is not a claim of 135 distinct physical water bodies.
- Latest verified KSPCB observation remains July 2026; publicly accessible source archive has no later linked report and CPCB 2026 biological resource returned zero rows. October rainfall is available, but rainfall is not a BOD measurement. Do not label expired August temporal forecasts or November location-only estimates as current observed quality.
- Antecedent CHIRPS monthly totals/ratios, 30 m Copernicus terrain, and 2021 ESA WorldCover neighborhood fractions from the previously acquired regional V4 datasets were evaluated as new predictor features. Training inputs are available through each forecast's origin only; optional missing chemistry remains missing. No target-month water-quality observations are used as predictors.

## Benchmark and retention

Temporal candidates (persistence/seasonal blend, Ridge, histogram gradient boosting, Extra Trees; logistic/HGB/Extra Trees for classification) selected on earlier expanding chronological folds; compared with the existing routed hybrid on identical 98 July 2026 measured targets (11 corridor). Also require non-degradation on the matched 645 Dec 2025–Jun 2026 development rows. Existing July scores had previously been viewed, making this retrospective, not an independent prospective test. Neither new temporal candidate passes both promotion gates. Retain the old BOD and pollution routes, including the previously selected V2 corridor BOD regressor.

| Corridor task | Previous | Candidate | Retained |
|---|---:|---:|---|
| July BOD MAE (n=11) | 17.785 mg/L | 18.566 mg/L | Previous hybrid |
| July pollution F1 (n=11) | 0.824 | 0.824 | Previous hybrid |
| Dec–Jun BOD MAE (n=68) | 12.200 mg/L | 12.545 mg/L | Previous hybrid |
| Dec–Jun pollution F1 (n=68) | 0.761 | 0.753 | Previous hybrid |

Unseen-lake spatial candidate selected on 2025 development rows with entire lake groups held out; 2026 Jan–Jun test uses 567 records (60 corridor), training through 2025 with the entire withheld lake group excluded and nearby external sites within 1 km removed. The old seasonal neighbor method uses original 2024–25 KSPCB data on exactly the same test locations/time. Additional prior-month neighbor methods use only non-held-out observations before the target month and revert to seasonal history when fresh neighbor data are absent. These were added as a retrospective challenger after the earlier test was seen, then selected using 2025 development only. The expanded seasonal-neighbor model is selected: corridor MAE 20.04 → 19.87 mg/L; all-lake MAE 11.93 → 11.90 mg/L. This is a marginal improvement, not high accuracy or measured pollution.

## Dashboard delivery

The public map retains archived measured BOD, archived temporal forecasts and evidence coverage. New **November 2026 spatial BOD estimate** mode provides a research-only location estimate for 21 exactly mapped sites across eight original watersheds, including two previously unmeasured mapped sites. Approximate associations are not used; Byramangala's separate historical reservoir site is withheld. The model estimates BOD at the location, not a watershed-wide concentration. At the project-defined 10 mg/L criterion the visual label is a screening proxy, never a legal safety standard. Developer and user portals show same-row benchmark metrics and data freshness.

## Reproduction

Install dependencies with `pip install -r lake_upgrade/requirements.txt`. `python lake_upgrade/fetch_reports.py` retrieves exposed report links. `python lake_upgrade/extract_new_reports.py` uses pdfplumber 0.11.9 and the included positional fallback. `python lake_upgrade/prepare_lake_v4.py` creates the expanded supervised dataset. Run `python lake_upgrade/train_lake_v4.py` (or `--spatial-only` for the final spatial stage). `python build_dashboard.py` and `python build_user_portal.py` regenerate snapshots; run `python lake_upgrade/test_lake_upgrade.py`, `node test_user_portal.js`, `node test_dashboard.js`, and `node test_reuse_v2.js`.

Outputs: `results/data_audit.json`, `added_verified_observations.csv`, `measured_training_v4.csv`, `regional_kspcb_station_audit.csv`, `temporal_development_selection.csv`, `matched_july_predictions.csv`, `spatial_matched_holdout.csv`, both model bundles, `recommended_forecasts.csv`, `corridor_spatial_estimates.csv`, and `summary.json`. All original V2/V3 fitted bundles and measured files remain unchanged.
