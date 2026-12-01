# Groundwater hybrid — continuation checkpoint

**Update — telemetry challenger implemented.** See [TELEMETRY_PHASE.md](TELEMETRY_PHASE.md) for the completed 30/90-day refinement, test results, and current recommended research routing. The initial implementation checklist below is preserved as historical context. Next: obtain verified new post-November 2026 sensor observations, assess independent prospective error/stress events, verify the two CGWB sensor datums and GIS connectivity, and then integrate the distinct telemetry layer if supported. Do not rerun collection or change historical model-selection denominators unnecessarily.

**Final additional resource audit completed.** See [final_sources/README.md](final_sources/README.md). Both user-provided NWDP CSVs are byte-identical to previously used snapshots. The Esri/CGWB round data expanded the audit by 245 corridor records, yielding 16 provisional new rounds; five 2024–25 rounds provided an extra test (not training). Verified original V2 reconstruction at archived prediction precision; V3 refined challenger MAE 0.798 vs V2 1.066 on only five new references, insufficient for promotion. Preserve the V2 seasonal primary and V3 stress extension, use telemetry as distinct research layer. User has exhausted their resources; no further personal data hunt is required for the prototype.

## Retained model

Keep the original V2 quantile HGB forecasting model as primary and V3 raw stress extension as the proposed upgraded classification policy. The Phase 2 benchmark and model artifacts are preserved in `groundwater_v3_phase2_rainfall_and_stress.zip`. The seasonal V3 alternatives did not beat V2 on the original 47-row test. No retraining or dashboard replacement has happened after the coordinate audit.

## New data to use next

The coordinate audit requested by the user uses **12.74–12.95 N, 77.30–77.55 E**. All filtered files are in `groundwater_v3/bbox_audit/` and the shareable package `groundwater_coordinate_box_audit.zip`.

* Bang Uni Ars Ls_1 CGWB telemetry: 2,768 raw readings through 16 November 2026; 911 daily candidate depths and 32 completed months meet coverage criteria. State W124510077304001 has matching original numeric station ID and coordinates; 948 nonnegative measured readings. Cross-network sign normalization agrees on 49 overlapping days (MAE 0.0268 m), strong evidence of linked telemetry sensors. Keep telemetry separate from the original quarterly manual series to avoid datum/cadence mismatch and duplicate samples.
* Thalaghattapurapz_1: 3,094 raw telemetry readings through 26 November 2026; 1,004 daily candidate depths and 33 qualified monthly medians. Identical reported coordinates to original station, four manual overlap dates with MAE 0.693 m after negating signed values. Sensor identity/datum is less certain and must be labeled provisional.
* Kengeri1 and Hejjala still lack exact newer observations. Kengeri nearby 010316 has state telemetry through November 2026; Kumbalagodu 010321 and Manchanayakana Hally 011116 provide nearby, distinct station time series. Never label these as measured Kengeri or Hejjala values.
* Corrected ISO/DD-MM timestamp parsing in `source_dates.py`; use the corrected exact-box telemetry outputs instead of the initial telemetry aggregates. The prior manual quarterly and monthly model results remain unaffected.
* CHIRPS v3 monthly archive in `data/chirps_v3_monthly.csv` covers Jan 1981–Oct 2026. Nearby original-coordinate rain series can be linked only by verified grid-cell coordinates; fetch any missing sensor grid cell explicitly.

## Next implementation stage

1. Build separate CGWB telemetry training tables from `bbox_audit/cgwb_telemetry_candidate_daily.csv` and `cgwb_telemetry_candidate_monthly_coverage.csv`, preserving coverage and conditional identity/datum annotations. Keep the state telemetry duplicate at Bang Uni as corroboration, not extra independent targets.
2. Check sampling intervals, suspicious jumps, gaps, repeated measurements, and source availability; keep negative-signed raw values and normalized candidate depths with provenance. Compare overlap against the original manual points; never append unverified data to the old well history.
3. Train a separate monthly and/or 30-/90-day telemetry forecasting challenger with persistence, seasonal naïve, causal Ridge and HGB, using only origin-known rainfall and history. Use chronological development/holdout and report two station results separately. Do not change V2 seasonal benchmark denominators.
4. Extend the stress proxy labels using frozen training-only sensor history and keep unknown labels where evidence is insufficient. Evaluate on later observed measurements and quantify critical events before claiming improvement. Compare with the retained hybrid only on genuinely comparable targets; otherwise report separate sensor-network metrics.
5. Test and package the selected candidates; integrate only if supported by evidence. Preserve freshness flags and non-verified station relationships in the dashboard.

Resume prompt: **Continue from the groundwater hybrid checkpoint and use the coordinate-matched telemetry data to train and validate the new challenger.**
