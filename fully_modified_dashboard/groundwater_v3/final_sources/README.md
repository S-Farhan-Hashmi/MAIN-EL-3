# Final user-provided groundwater resources — audited and used (27 November 2026)

## Source 1 and 2: already included, confirmed byte-for-byte

Re-downloaded the public [CGWB 2026–2030 telemetry CSV](https://nwdp.nwic.gov.in/dataset/3782ba15-9b12-46a8-ae44-410b1f84020e/resource/b9a76d29-078e-4551-8092-e22f0e60bb45/download/gwl_tel_6_hourly_cgwb_ka_2026_2030.csv) (33,919,340 bytes) and [Karnataka monthly manual 2026–2030 CSV](https://nwdp.nwic.gov.in/dataset/1cbc78e5-42e2-4140-a584-ec752c994955/resource/4e393536-9a75-4ae8-a246-64a2530e16a9/download/karnataka_man_gw_wl_monthly_data_2026_2030.csv) (3,332,292 bytes). SHA-256 matches the files already collected and used in the groundwater hybrid; there are no extra measurements to count. `source_manifest.json` records the hashes, sizes, source links and download identity. The official CGWB telemetry reported `RL_MSL` is constant at 727 for Bang Uni Ars Ls_1 and 889 for Thalaghattapurapz_1. Preserve it as station metadata only: the exact measurement datum and elevation are not independently verified, so do not derive hydraulic head by subtracting depth.

## Source 3: genuinely new seasonal information

Downloaded the [acre&key pre-monsoon source compilation](https://acrenkey.com/blogs/bengaluru-groundwater-depth-by-area-cgwb-wells/) CSV and GeoJSON (64 wells each). Within the user's **12.74–12.95 N, 77.30–77.55 E** rectangle only two of those wells and four reported values qualify. All four match the underlying source layer. The compilation itself has no May 2025 value for those two local wells. To obtain a richer valid source, queried the [CGWB pre/post-monsoon Esri India Living Atlas layer](https://livingatlas.esri.in/server1/rest/services/Water/Pre_Post_Monsoon_DTWL_CGWB_2014_2024/MapServer/0) directly with the coordinate rectangle, obtaining 245 reported seasonal records at ten station-coordinate keys. No name filter was used. Coordinates, values, dates and geographic query are preserved in `raw/living_atlas_coordinate_box_raw.csv` and `source_manifest.json`. The underlying layer is a republishing of CGWB data, not a claim of separate primary collection. The official CGWB linked download page was not reachable with valid transport verification in our environment; no certificate or access controls were bypassed.

| Result of coordinate/season-round crosscheck | Records |
| --- | ---: |
| Same site and round, exact/rounding-compatible depth (≤0.055 m) | 225 |
| Possible new rounds | 17 |
| Suspected cross-well misassignments | 2 |
| No unique existing site within 25 m | 1 |
| Total | 245 |

One of the 17 possible new rounds is withheld because the underlying site identity is not corroborated. The other **16** are provisional seasonal references with repeated historical coordinate/round/value agreement. They are deliberately **not added to the primary manual training data**: the Atlas `Season Date` is a published round date, not a confirmed sample timestamp or release-time record. Historical values sometimes differ in date from acquisition records even while matching depth. The original 440 observations, 47-row test, model choices, and telemetry benchmark are unchanged. An atlas layer date alone does not justify declaring a fresh operational reading.

### Important identity finding

Bang Uni Ars Us's May 2022 and May 2023 layer values (16.12 and 11.39 m) equal the same-year/season values at the neighboring Bang Uni Ars Ls well in the official NWDP source. With zero confirmatory overlaps for the Us site, treat them as possible cross-station misassignments. The May 2024 42.08 m Us value also remains quarantined, despite appearing in the article: article and layer are the **same underlying data**, not independent confirmation. The one unmatched Raghuvanahalli historical record is reference-only. Kengeri and Hejjala's existing dates remain stale, with no new round identified.

### Five additional recent round references

| Existing well | Published round | Depth (m below ground) |
| --- | --- | ---: |
| Bidadi | 10 May 2024 | 18.50 |
| Thalaghattapurapz | 10 May 2024 | 9.28 |
| Suggaunahalli | 31 Aug 2024 | 8.90 |
| Suggaunahalli | 10 Jan 2025 | 8.24 |
| Suggaunahalli | 27 Aug 2025 | 8.35 |

The last two are new 2025 round references for an original well; Suggaunahalli has 85 independently overlapping historical rounds agreeing with its NWDP/legacy history. May 2024 Thal fills a gap within existing history; it is not later than the existing August 2024 measurement. Eleven earlier provisional gap rounds remain archived for possible future reconciliation, not new training targets. Identity/round audits and candidate classifications are saved in `atlas_round_overlap_audit.csv`, `station_link_evidence.csv`, and `atlas_new_round_candidates.csv`.

## Additional held-back comparison: actual V2 reproduction verified

The user's archived V2 model file SHA-256 matched its original model card, but the pickle's internal `_loss` module did not load in the modern environment. No unsafe serialization patch was attempted. Reconstructed its original training pipeline from the exact archived CSVs and source/config using recorded pinned versions (Python 3.11, sklearn 1.8.0, pandas 2.3.3, NumPy 2.3.5, scipy 1.17.1, joblib 1.5.3), checking the original 272 train, 96 calibration and 47 test rows. Reproduced **all original Q10/Q50/Q90 predictions to within 3.6e-15 m**. The previous V3 refined research model remains frozen. Evaluate both on the five extra 2024–25 rounds only, sequentially using known preceding observations and earlier accepted provisional rounds as retrospective origin history, not using any new target in fitting or selection. Three rounds skip the nominal next season, so this is a next-available-round study, not a regular three-month forecast. No claim of exact sample-time forecasts or prospective release-time data vintage is supported.

| Additional test scope | N | Reconstructed V2 MAE | V3 refined MAE | Persistence MAE |
| --- | ---: | ---: | ---: | ---: |
| All new 2024–25 rounds | 5 | 1.066 m | **0.798 m** | 1.064 m |
| 2025 only | 2 | 0.650 m | **0.300 m** | 0.385 m |
| Nominal-next-season aligned only | 2 | 1.639 m | **1.384 m** | 2.125 m |

Encouraging V3 challenger improvement on the additional references, but far too few source-qualified rounds to establish model superiority. On the original larger exact benchmark the V2 quantile model remains stronger (47-row MAE 2.505 m vs refined V3 2.674 m); retain V2 as primary seasonal regression and keep V3 as challenger. The telemetry 30/90-day components use different daily targets and are unchanged. The original test metrics are not pooled with this extra set.

The retained V3 stress extension applied to the verified reconstructed V2 quantiles correctly marked 3 of 4 provisional proxy critical outcomes as critical (75% recall, 100% precision on 3 flagged cases), and marked the fourth as watch. One other row was safe. This is a tiny round-level proxy test, not independent verification of real groundwater stress events or a new stress model. Existing stress policy and previously established labels remain unchanged.

## Reproduction and contents

Run `python groundwater_v3/audit_final_sources.py` with the included downloaded local CSV/GeoJSON/Atlas extracts to reproduce the overlap audit. `fetch_final_sources.py` optionally re-fetches the official public data (source snapshots may change); preserve the downloaded package for exact evaluation. `validate_final_rounds.py --stage v2 --original-zip ...` reproduces the original verified model under the pinned environment, and `--stage compare` uses its saved predictions in the existing modern project environment to evaluate V3. The old and new software dependencies are intentionally kept separate; the package excludes bulky dependency installation folders and full statewide CGWB telemetry, whose source URLs and filtered extracts are provided. No internet is needed to repeat the packaged comparisons from prepared files.

Useful outputs: `new_round_frozen_evaluation.csv`, `new_round_evaluation_metrics.csv`, `new_round_stress_metrics.csv`, `v2_reconstruction_check.json`, `validation_audit.json`; original model reference source and exact training CSVs under `v2_reference/`. Use only the project-supplied trusted code and model artifacts. No source dataset was used to replace a better model or inflate the training sample.
