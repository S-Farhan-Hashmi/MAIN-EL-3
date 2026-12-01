# Project assumptions and limitations

## Groundwater forecast prototype (v2, current)

The full method, measured results and verification checklist are in
[`groundwater_forecast_README.md`](groundwater_forecast_README.md). Key assumptions:

- Groundwater depth is metres below ground level; higher means a deeper water table.
  Source provenance, units and measurement definitions still require verification.
- `gw_seasonal.csv` is the authoritative seasonal table. Exact dates come from the
  tidy aggregation; the earliest tidy reading in a nominal season is used as the
  observation date.
- The forecast target is the next available observed seasonal reading, not a fixed
  weekly horizon. No weekly groundwater series is fabricated.
- Rainfall is monthly CHIRPS v2 (`chirps_monthly_1981_2024.csv`), sampled at the
  nearest 0.05-degree grid cell. It is not future rainfall and not weekly rainfall.
- The model is pooled across stations with `station_id` as a categorical feature.
- The v2 split is chronological by target date: train <= 2012-12-31, calibration
  2013-01-01 to 2020-12-31, test >= 2021-01-01. The primary evaluation subset is
  transitions with horizon <= 365 days.
- Stress labels are project-defined index rules, not official CGWB categories.
- No verified watershed boundary or station-to-micro-watershed mapping exists.
  `watershed_id` is deliberately null; station IDs are never used as watershed IDs.
- Latest-origin target dates are nominal, not observed. Rows flagged `stale_origin`
  or `target_date_in_past` must not be presented as current forecasts.
- No extraction, borewell-density, irrigated-area, population or recharge values were
  invented; those modifiers remain disabled.

The superseded v1 benchmark is preserved in
[`groundwater_benchmark_history.md`](groundwater_benchmark_history.md).
