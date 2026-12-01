# Groundwater V3: initial data expansion and monthly forecasting pilot

**Phase 1 completed; this is a research work-in-progress, not a replacement for the original groundwater V2 module.** The original archive and its results remain untouched. This section documents the initial data expansion and first monthly-network pilot. The subsequent rainfall, seasonal forecasting and stress-extension results are documented in [PHASE2.md](PHASE2.md).

Latest retained routing and 30/90-day telemetry results: [TELEMETRY_PHASE.md](TELEMETRY_PHASE.md). The final additional resource audit and new seasonal-round validation are in [final_sources/README.md](final_sources/README.md). Preserve the original seasonal V2 model, V3 stress extension and distinct telemetry research layer. See [CONTINUE_NEXT.md](CONTINUE_NEXT.md) for the latest checkpoint.

## Study-area scope and provenance

The original project uses eight monitoring wells. To locate additional candidate wells, use the bounding box 12.72–12.97 N, 77.29–77.57 E around those wells. This is a deliberately modest project study window, **not a verified Vrishabhavathi watershed boundary**. Report supplementary stations as candidates until the GIS boundary and connectivity are established. State data are further restricted to the reported Arkavati sub-basin; one station's changing sub-basin metadata caused the entire ID to be excluded pending review. No new station has been declared identical to an original CGWB well merely because it is nearby.

### Public sources downloaded

* [CGWB quarterly manual groundwater level](https://nwdp.nwic.gov.in/en/dataset/gwl-manual-quarterly-central-ground-water-board-department): Karnataka historical, 2021–25 and 2026–30 CSVs. The historical release has actual 1996–2020 dates; the second actually ends August 2024 (despite its name), and the 2026 resource was header-only. All eight legacy names and coordinates match; 363 of the original 440 readings are verified exactly on station/date/depth. No genuinely additional readings at the original eight wells were found. The other 77 legacy readings are retained with a distinct provenance flag.
* [Karnataka monthly manual groundwater level](https://nwdp.nwic.gov.in/en/dataset/ground-water-level-manual-daily-karnataka): 1971–2020, 2021–25 and 2026–30 release files, with actual observations through November 2026. In the study window there are 15 candidate station codes, 14 retained. Codes use an explicit six-digit zero-padding normalization; they remain separate from CGWB IDs. 70 negative-values (repeated -0.05) are excluded pending source verification, as are 61 records from the station with inconsistent reported sub-basin.
* [Karnataka six-hourly telemetry](https://nwdp.nwic.gov.in/en/dataset/kwris-ground-water-telemetry-six-hourly-karnataka): all seven listed resources audited via the public NWDP filtered API; older 2018–22 resources returned no matching local rows. 2023–2026 resources returned 21,029 local raw records, with actual coverage through 26 November 2026. Source IDs, filters and counts are preserved in `raw/telemetry_*_local.json`. Inconsistent same-timestamp values, missing/negative values and contradictory basin metadata are rejected, not corrected by fabrication.
* Legacy monthly CHIRPS v2 rainfall (1981–2024, 8 original wells) is retained for the original benchmark. [CHIRPS V3](https://www.chc.ucsb.edu/data/chirps3) is the intended next meteorological source. The NOAA v2 service coverage check timed out; the larger CHIRPS v3 regional extraction has not yet been completed. The pilot deliberately uses only measured groundwater history and seasonal features, not invented rainfall or pumping data.

## Audited data

| Network | Usable observations | Separate station IDs |
| --- | ---: | ---: |
| Original 8 wells, quarterly | 440 | 8 |
| Additional local CGWB quarterly | 467 | 15 |
| Combined quarterly table | **907** | 23 |
| Karnataka state monthly manual | **1,231** | 14 |
| Karnataka raw telemetry | 14,056 valid timestamps | 13 |
| Karnataka daily telemetry medians | 3,974 | 13 |
| Qualified monthly telemetry medians | **120** | 7 |

Manual monthly and telemetry monthly median targets are different measurements, even when their same state station code and coordinates match. There are 104 overlapping qualified manual/telemetry months for comparison. They are not combined into duplicate training targets. Monthly telemetry medians are formed from observed daily medians, requiring at least 10 observed days spanning at least 20 days of a completed calendar month. Incomplete November is excluded from that aggregate; the November monthly manual *point observation* can still be used if available. Raw telemetry remains available for future daily/30/90-day modeling. Missing target values are never filled.

Files in `data/` include the three observation networks, raw-data source hashes, coverage metadata, rejection audits, original-to-official overlap audit and a station inventory. The original V2 test prediction and stress-label files are preserved for exact future comparisons.

## Initial monthly forecasting pilot (new state network)

Targets are consecutive **monthly manual point measurements**, not weekly estimates, quarterly CGWB readings, or telemetry medians. 1,209 consecutive transitions: train through 2022 (671); model/threshold selection in 2023 (130); interval calibration in 2024 (156); final retrospective test 2025–November 2026 (252 across 14 stations). The test data do not participate in selection. All features use the origin and earlier measurements. Project-defined stress thresholds are computed from origin-only station history: seasonal 75th/90th percentiles are shrunk toward all-season station thresholds, with explicit unknown for insufficient (<12) history. These are not regulatory stress categories.

| Held-out monthly test measure | Result |
| --- | ---: |
| Persistence MAE | 4.288 m |
| Ridge residual MAE | 4.939 m |
| Elastic Net residual MAE | 4.838 m |
| Selected HGB residual MAE | 4.483 m |
| Persistence RMSE | 9.309 m |
| Selected HGB residual RMSE | 9.002 m |
| HGB interval coverage (nominal 80%) | 88.5% |
| Mean interval width | 19.11 m |
| Known stress label coverage | 246/252 (97.6%) |
| Selected stress baseline (persistence) F1 | 0.571 |
| Persistence critical precision / recall | 0.625 / 0.526 |
| HGB classifier F1 | 0.526 |
| Logistic classifier F1 | 0.462 |

The history-only candidate improves RMSE but **does not beat persistence MAE**. The critical classifier selected by development F1 is the simple persistence baseline. The 97.6% label coverage is encouraging on these new stations but not directly comparable to V2's 21/47 known labels because the stations, cadence and stress threshold algorithm differ. Test labels are proxy indicators, not independently verified hydrological stress ground truth. Wide intervals and low recall remain important problems. Keep the original V2 models and do not promote the pilot based on these results. The included fitted prototype is retrospective; it is not a fresh operational forecast.

## Reproduce and continue

Python 3.11, pandas 3.0.3, NumPy 2.4.6, scikit-learn 1.9.0, joblib. With the original archive supplied:

```powershell
python groundwater_v3/prepare_groundwater.py --original-zip C:\path\to\final_all_baseline_models.zip
$env:OMP_NUM_THREADS='2'
python groundwater_v3/monthly_pilot.py
python -m unittest discover -s groundwater_v3 -p test_data_and_pilot.py -v
```

To rerun just the pilot, the prepared dataset already included in this package suffices; no external downloads needed. `fetch_telemetry.py` re-fetches the public filtered telemetry sources if required; the original downloaded extracts and manifests are bundled to avoid changing retrospective targets.

Next stage priorities:

1. Obtain site-matched rainfall across all candidate wells through 2026; separately verify aquifer/well type, depth units and station identities, and validate the corridor GIS boundary.
2. Build the expanded seasonal CGWB V3 candidates on the quarterly table. Compare against the exact original 47-row V2 holdout (and the primary 44 rows with horizon <=365 days), acknowledging that this old test has already been inspected. Keep the new monthly network as a separate time-resolution study.
3. Add rainfall deficits and rainfall/recharge lags, re-evaluate HGB/Ridge/Elastic Net, stress probabilities and uncertainty, and choose candidates using training-only / development validation. Preserve unknown classifications and compare critical precision, recall and coverage on matched labels.
4. Test on genuinely newer data and integrate only models that show credible improvements over persistence and V2. Keep original dashboard exports untouched until then.
