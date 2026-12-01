# Exact coordinate search for the Kengeri–Hejjala corridor

The requested rectangle is latitude 12.74–12.95 N and longitude 77.30–77.55 E. This is a geographic filter, not a watershed delineation. Results are source measurements, not interpolated or fabricated data. No sensor series is appended to a different well merely because it is nearby.

## Sources searched

* CGWB quarterly statewide Karnataka CSVs: [official NWDP catalogue](https://nwdp.nwic.gov.in/en/dataset/gwl-manual-quarterly-central-ground-water-board-department). Full statewide files filtered by latitude and longitude (no station names).
* CGWB six-hourly statewide Karnataka CSVs: [official NWDP catalogue](https://nwdp.nwic.gov.in/en/dataset/ground-water-level-telemetry-daily-cgwb-as-assam), resources [2021–2025](https://nwdp.nwic.gov.in/dataset/ground-water-level-telemetry-daily-cgwb-as-assam/resource/cd3f04e8-966a-41d3-9c18-f0122a2f3a50) and [2026–2030](https://nwdp.nwic.gov.in/dataset/ground-water-level-telemetry-daily-cgwb-as-assam/resource/b9a76d29-078e-4551-8092-e22f0e60bb45). Full statewide files filtered by coordinates.
* Karnataka monthly manual CSVs: [official NWDP catalogue](https://nwdp.nwic.gov.in/en/dataset/ground-water-level-manual-daily-karnataka). Full statewide files filtered by coordinates.
* Karnataka state six-hourly telemetry: [official NWDP catalogue](https://nwdp.nwic.gov.in/en/dataset/kwris-ground-water-telemetry-six-hourly-karnataka), all seven resources. To avoid downloading approximately 0.6 GB of statewide data, the public API first selects Bengaluru Urban/Rural and Ramanagara (including historical spelling variants) and then filters locally by the exact coordinate rectangle. No station-name or sub-basin filter is applied; source resource IDs and fetched counts are saved under `state_telemetry_raw/`. This district prefilter may omit records with incorrect district metadata.

| Source | Station keys in rectangle | Raw rows |
| --- | ---: | ---: |
| CGWB quarterly | 11 | 404 |
| CGWB six-hourly (new) | 2 | 5,862 |
| State monthly manual | 9 | 554 |
| State six-hourly | 9 | 14,580 |

Counts across networks are not counts of independent physical wells. The rows may include duplicates, missing or questionable values. The 77 legacy original records not found in the CGWB download are not included in the raw CGWB count. The existing original manual history and hybrid model remain unchanged.

## Kengeri and Hejjala

The exact original wells remain stale (Kengeri 2013-01-05; Hejjala 2016-05-15). No separate later sensor within 0.5 km of either well was found in the searched resources. Nearby candidates include the following:

| Anchor | Nearby state station | Approx. distance | Latest usable source record |
| --- | --- | ---: | --- |
| Kengeri1 | 010316 | 4.36 km | 2026-11-26 (telemetry) |
| Kengeri1 | Kumbalagodu 010321 | 4.83 km | 2026-06-01 (manual) |
| Hejjala | Kumbalagodu 010321 | 4.88 km | 2026-06-01 (manual) |
| Hejjala | Manchanayakana Hally 011116 | 5.10 km | 2026-11-26 (telemetry) |

These can inform separate local proxy estimates, but they do not fill the observation gaps at the original wells. Some state monthly reports for July–November 2026 are present but have recurring -0.05 values; they remain excluded pending source verification.

## New telemetry discoveries

* `Bang Uni Ars Ls_1` (CGWB): 2,768 raw measurements from 2023-10-04 to 2026-11-16, coordinate approximately 333 m from original LS. State `W124510077304001` has the exact original numeric ID (with `W` prefix) and original reported coordinate 12.7528, 77.5111. It contains 948 distinct valid positive readings between 2024-08-05 and 2025-11-15. The state sensor lacked sub-basin metadata, so the earlier Arkavati-only query excluded it. A comparison of 49 shared calendar days reveals nearly identical state positive depths and negated CGWB signed levels (MAE 0.0268 m, maximum difference 0.08 m, Pearson r 0.9999). This strongly supports common sensor linkage and the sign convention for this particular archive series. The overlap with the original manual well has only one date, so do not assume identical manual and telemetry measurement datum.
* `Thalaghattapurapz_1` (CGWB): 3,094 raw readings between 2023-07-18 and 2026-11-26 at the original reported coordinate 12.8694, 77.5389. Four shared manual observation days have a mean absolute difference of 0.693 m when signed telemetry is negated. This supports a plausible link but no station metadata confirms the sensor and datum. Retain separate provisional source ID and do not splice into manual history.

`cgwb_telemetry_candidate_depths.csv` retains 5,860 negative-signed records with explicitly annotated positive-depth candidate values. Two ambiguous nonnegative CGWB values are not assigned a derived depth. The 65 qualified CGWB monthly medians and 72 qualified state monthly medians use >=10 observed days spanning >=20 days in a completed month. Those are sensor-derived monthly medians, not quarterly point measurements.

## Important timestamp correction

The historical state telemetry files use ISO `YYYY-MM-DD`, while later state and CGWB telemetry files use `DD-MM-YYYY`. A generic day-first parser can transpose some ISO month/day values. `source_dates.py` distinguishes both formats explicitly, and this audit regenerates the exact-box telemetry daily/monthly outputs. The earlier telemetry-only aggregates require regeneration with the corrected parser before reuse; the manual quarterly/monthly source files use day-first dates, and the previous hybrid's original seasonal and manual monthly model evaluations did not use the telemetry aggregates. They remain valid as originally reported.

## Deliverables

`coordinate_box_station_inventory.csv` lists all candidate sensors; `distance_from_original_wells.csv` and `kengeri_hejjala_nearby_newer_candidates.csv` give geometric distances. `cgwb_telemetry_identity_review.csv`, `direct_original_id_matches.csv`, `cross_network_telemetry_same_day.csv` and `cgwb_telemetry_same_day_overlap.csv` isolate evidence for sensor identities and sign comparisons. Extracted local rows, source hashes, rejection audit, and monthly coverage are preserved. The original statewide source file URLs are documented above. The regression/stress models have not been replaced or retrained as part of this search.
