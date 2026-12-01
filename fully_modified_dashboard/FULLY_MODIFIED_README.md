# Fully modified — Vrishabhavathi Water Intelligence

Consolidated research project, as of 27 November 2026. This archive combines the original integrated dashboard and baseline models with the latest upgraded groundwater and lake packages. It preserves the original implementation and all prior model comparisons.

## Model inventory

| Module | Current research version | Location |
| --- | --- | --- |
| Seasonal groundwater | V2 quantile retained, V3 seasonal and causal Ridge challengers | `MAIN-EL-CLAUDE/MAIN-EL-CLAUDE/`, `groundwater_v3/` |
| Groundwater stress | V3 raw decision and fallback threshold extension | `groundwater_v3/stress_fallback_results/` |
| Groundwater telemetry | Refined 30/90-day research forecasts, distinct sensor network | `groundwater_v3/telemetry_refined_results/` |
| Groundwater final source validation | Audited new 2024–25 seasonal reference rounds; verified V2 reconstruction | `groundwater_v3/final_sources/` |
| Lake BOD | V2 corridor regression + V3 elsewhere | `lake_hybrid/` |
| Lake pollution classification | V3 | `lake_hybrid/`, `lake_v3/` |
| Unmonitored-lake estimation | V3 seasonal neighbor | `lake_v3/` |
| Byramangala evidence | Qualified historical dataset, distinct monitoring station | `lake_v2/byramangala/`, `lake_v3/` |
| STP inflow, overflow, reuse estimation | Original integrated Doddabele model | `doddabele_stp_model/` |
| Project landing page | Template-inspired project introduction, genuine model-data preview, direct module links | `index.html`, `landing.css`, `landing.js`, `landing_preview.js` |
| Integrated dashboard | New offline UI connected to hybrid lake and groundwater exports, rainfall, and exact STP model weights | `dashboard.html`, `dashboard.js`, `dashboard.css`, `dashboard_snapshot.js` |
| GIS and AHP integration | Supplied polygons and scores connected to model station IDs; 18 watersheds, 51 mapped assets, 2,550 geometric distance pairs | `gis_handoff/`, `build_gis.py`, `gis_snapshot.js`, `gis_ui.js` |
| Farmer and developer portals | Separate role-gated local interfaces and login, farmer water screening and irrigation volume calculator | `farmer.html`, `login.html`, `portal_server.py`, `START_PORTALS.bat` |
| Circular reuse optimization | V1 distance baseline and V2 multi-objective research screening: maximum delivery, fair coverage, optional archived-stress priority, minimum distance, uncertainty sensitivity; sourced cropland, climatic history, district crops and STP utilization. Verified supply and routes remain unconfirmed. | `reuse_optimization/`, `reuse_snapshot.js`, `reuse_solver.js`, `reuse_solver_v2.js`, `reuse_ui.js` |
| Original dashboard | Retained for reference and comparison | `legacy_dashboard.html`, `app.js`, `data/`, `dashboard_data/` |

## Important integration status

- The new dashboard integrates the latest lake hybrid, seasonal groundwater V2, V3 stress extension, telemetry research results, CHIRPS v3 rainfall and original STP predictor. All model source code and legacy exports remain intact. `build_dashboard.py` builds the offline snapshot from the actual packaged CSV and JSON results.
- The dashboard preserves distinct source/location IDs, stale forecasts, uncertainty, measured values, source provenance and retrospective model comparisons.
- The retained original groundwater V2 artifact was reconstructed using its original recorded dependencies for the new source validation; the original 47-row test results are preserved. New telemetry is not a replacement for the seasonal target.
- The newest STP model from the original project has not undergone new refinement in this archive. Reusable water remains an assumption-based hydraulic estimate, not a verified effluent suitability assessment.
- The supplied GIS/AHP scores and polygons are integrated. All 38 exact-within mappings passed the polygon containment cross-check. Nearest-edge assignments remain approximate, and Doddabele's facility crosswalk is by name and capacity with coordinate differences disclosed. AHP weights, drainage/pipeline connectivity and water-safety validity are not established by this handoff. Circular reuse optimization is now implemented as a conditional research screening model with real land/climate/report inputs; actual availability and suitability remain unknown. Explainability, integrated recommendation/risk validation, STP refinement and independent field validation remain research objectives.

## Documentation and execution

Open the **User portal** from the landing page for the four integrated public-facing maps, including groundwater vulnerability/intervention priorities and agricultural demand/circular reuse. No login is required for this read-only summary. Farmer and developer account permissions remain unchanged. The public portal contains 144 V2 scenarios, dated evidence and CSV exports; its intervention ranking uses supplied AHP scores with separate model evidence. No conditional link is a confirmed pipeline or water-delivery recommendation.

The water reuse component now includes 2016 Ramanagara PMKSY irrigation-plan evidence and a WorldCover/KGIS cropland overlap for all four agricultural watersheds, with annual/seasonal field and taluk-weighted scenario profiles. Default V2 assumptions are unchanged; the new scenarios narrow the evidence gap about historical land use without establishing current irrigation, treatment suitability or delivery. 471 independent V2 optimization cases and 72 V1 cases are included.

- Groundwater: `groundwater_v3/README.md`, `groundwater_v3/PHASE2.md`, `groundwater_v3/TELEMETRY_PHASE.md`, `groundwater_v3/final_sources/README.md`.
- Lake: `lake_hybrid/README.md`, `lake_v3/README.md`, `lake_v2/README.md`.
- STP: `doddabele_stp_model/README.md`.
- The original project quick-start is in `README.md`.

Start `START_PORTALS.bat` (Windows) or `python portal_server.py` and open `http://127.0.0.1:8000/`. Set a developer account on first launch; farmer self-registration is available from Login. This loopback server enforces roles, hashes passwords and serves the project without external dependencies. The raw offline files remain available for users with filesystem access without enforced login. For model retraining, use the model-specific readmes; run `python build_dashboard.py` to regenerate the dashboard and GIS exports.

Latest verified automated model tests at packaging time: 36 groundwater checks and 8 lake hybrid checks (separate suites). The original project archive is unmodified. Version-control internals, local `.env` secrets/configuration, platform metadata, bytecode caches, and installed dependency directories are omitted; recreate local environment configuration using the included examples where necessary. Large statewide CGWB telemetry downloads are not duplicated; the exact local extracts, source links, and source hashes are provided.
