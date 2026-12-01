# Circular water reuse optimization — research screening

This module integrates the four supplied agricultural GIS polygons, a real satellite cropland mask, regional crop and irrigation statistics, historical weather and Doddabele operating evidence. It is a watershed-level preliminary allocation model, not an approved irrigation plan or a water-safety assessment.

## Data and provenance

| Input | Source and processing |
| --- | --- |
| Cropland | [ESA WorldCover 2021 v200](https://esa-worldcover.org/en/data-access), class 40, actual 10 m COG cutout from N12E075. Polygon center-in-pixel masks with WGS84 geodesic pixel area; 100% valid mapped coverage in all four supplied polygons. Class 40 represents herbaceous cropland and does not necessarily include orchards, plantations or irrigated area. Crop-weighted reference coordinates are representative centers, not parcel or pipeline locations. |
| Crop area | [NABARD Ramanagara PLP 2025–26](https://www.nabard.org/auth/writereaddata/tender/pub_1301250418341330.pdf), PDF page 23 (printed p.17, Table 3). The source identifies the Department of Agriculture, Ramanagara. Four major crop categories, 2021–22 through 2023–24; district-level only, not cropped area within individual watersheds. |
| Irrigated share | Same NABARD PDF p.23, Table 4 and Water Resources Table 1. 2021–22 net irrigated area 41,000 ha / net sown area 175,000 ha = 23.4286%; applied as a transparent editable proxy, not local measurement. |
| Crop coefficient | [FAO-56 Table 12](https://www.fao.org/4/x0490e/x0490e0b.htm), generic midseason values: millet analogue 1.0, rice 1.2, field maize 1.2, dry pulses 1.15. The 2023–24 district areas weight those four categories, producing 1.0284. This is not a validated crop calendar, does not represent all crops and does not model soil storage or paddy-specific water losses. |
| Reference evapotranspiration | [Open-Meteo Historical Weather API](https://open-meteo.com/en/docs/historical-weather-api), ERA5, FAO reference ET0, 2021-01-01 to 2025-12-31. Four centroid queries, each 1,826 nonmissing daily values. ERA5 spatial resolution is coarse; returned coordinates lie in two grid cells. The initial ERA5-Land ET0 fetch contained 100% null values; it is retained as a rejected-source audit and not used. |
| Rainfall | Existing CHIRPS v3 monthly grid records, 2021–25, nearest available grid center for each polygon centroid (~1.34–3.65 km). Four 60-month series; 240 paired months. Not measured at farm level. |
| STP reports | User-provided `7_Karnataka - February 2026.pdf` PDF pages 16–17 (reuse table) and 26 (general compliance); `10_Karnataka - March 2026.pdf` PDF page 27 (utilization and general compliance). Volumes are reported table values, not validated sample dates or current effluent flow. The February combined note includes treatment processes and downstream nala; the unknown remainder is not assumed available. Source excerpts accompany the extracted table. |
| Historical recovery and quality | Existing 1,845-row Doddabele training CSV (2018–2023). Median outlet/inlet recovery from positive inlet and 0≤outlet≤inlet pairs; 8 and 71 excluded physical inconsistencies respectively. Archived pH, BOD, COD, TSS summary only; independent current chemical and microbiological testing is still needed. |
| Geometric connections | Supplied GIS handoff plant points crosswalk by name/capacity; coordinate differences relative to STP model are about 1.21 / 1.09 km. The eight distances are WGS84 geodesic straight lines to cropland-weighted references. No real pipe route, capacity, cost, access, or agricultural eligibility is established. |

The Bidadi 2 Hobli summer crop survey landing page is listed at https://karnataka.data.gov.in/resource/crop-survey-bidadi-2-hobli-ramanagar-taluk-ramanagara-district-karnataka-summer-season, but no downloadable aggregate rows were obtained from that page. It was not used as data or fabricated. More local survey data would improve the crop mix/irrigation assumptions.

User-provided source report SHA-256: February `26d661d86603b36cf661d86841335430a53b7531f6d8e0d62b7d7a8fc4887ed9`; March `7f5eba3b73ba4af94622577ceb90a381fa86b25849b774339571d0978eb12a6d`. Public data download checksums are in `data/download_manifest.json`. ESA attribution: © ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium. Dataset DOI: https://doi.org/10.5281/zenodo.7254221 (CC BY 4.0).

## Demand model

For an agricultural watershed and historical month, apply the editable irrigation fraction to mapped herbaceous cropland. Let ET0 be the monthly reference evapotranspiration, Kc a representative crop coefficient, P the monthly rainfall, f an assumed effective rainfall fraction, and η an assumed application efficiency. The estimated daily volume is `area_ha × irrigated_share × max(0, Kc × ET0 - f × P) × 10 / (η × days_in_month)` m³/day. The default Kc and irrigated fraction are sourced proxies; efficiency 75%, effective rainfall 70% and hypothetical diversion 25% are declared scenario assumptions, not verified site measurements. The selected month is ranked across synchronized historical years 2021–25 by estimated total demand; wet = lowest, typical = median, dry = highest. No weather forecast, planting dates, soil water balance or crop-specific irrigation recommendation is provided.

## Allocation model

For each modeled Doddabele facility, calculate a hypothetical hydraulic screening bound `max(0, min(design capacity, Feb reported utilization) × historical recovery - Feb reported reuse)`. Do not infer that this is available or approved effluent. Default verified mode provides no allocation because required quality/access/route evidence is absent. Conditional mode permits only scenario flows within an editable diversion fraction of this bound and a geometric distance cutoff. Unknown downstream commitments are not removed or assumed available in reality. An independent approval and quality/delivery assessment must occur before any practical diversion.

Linear program: maximize total allocated volume with supply and demand upper bounds, then minimize total m³·km/day among maximum-flow solutions. The second objective is a distance proxy, not a rupee cost. This is a continuous transportation model; it does not predict which farmer receives water, require fairness, or calculate installed pipeline infrastructure. There is no assumption of freshwater savings except as a theoretical upper bound, conditional on actually displacing freshwater.

## V2 — multi-objective allocation

V1 is retained as the minimum-distance baseline. V2 preserves its maximum feasible delivered volume, then optimizes a coverage floor, then minimizes the same geometric transport proxy. For each positive-demand watershed with a candidate connection from a plant having a positive scenario supply, let `D_j` denote estimated demand, `q_j = sum_i x_ij` allocated volume and `w_j` its priority multiplier. Solve the following lexicographic stages:

1. Maximize `sum_ij x_ij` under the original supply and demand caps and hypothetical edge cutoff.
2. Hold that maximum volume fixed and maximize `t` subject to `q_j >= t × w_j × D_j` for reachable positive-demand watersheds; constrain `t <= min_j(1 / w_j)`. Watersheds without candidate connectivity or scenario supply receive zero and remain visible in the all-watershed worst-coverage metric. No positive quota is invented for them.
3. Hold maximum volume fixed, enforce `q_j >= fairness_strength × t_max × w_j × D_j`, then minimize `sum_ij distance_ij × x_ij`. Strength 100% enforces the maximum feasible floor; 0% reproduces the distance-only objective. Intermediate strengths permit a coverage/transport trade-off.

The three policies are **distance** (V1), **balanced** (V2 equal normalized coverage, recommended default), and **historical stress sensitivity** (V2 with an optional adjustable multiplier between 1 and 2 only for an archived observed/reference critical classification). All four agricultural zones have unknown current stress. `05-ARK-AGR-03` contains Suggaunahalli's exact within-polygon well and its 5 January 2024 observed/reference critical label (depth 9.2 m); that evidence is historical, not current. `AGR-01` and `AGR-04` contain separate unclassified telemetry points; `AGR-02` has no mapped local stress label. Unknown zones retain a neutral weight of 1, not a safe classification. The AHP risk classes are not used as current groundwater stress or validated irrigation priority. The recommended balanced policy does not use the historical multiplier.

The separate V2 browser solver checks quota feasibility using min-cost flow and finds the max feasible normalized floor; it extends the quota flow without letting a zone drop below its floor. `multiobjective.py` independently solves the same three linear programs using SciPy HiGHS. The 471 reference cases include the original 255 cases plus 216 new PMKSY profile cases across months, weather and authorization mode; `node test_reuse_v2.js` compares demand, delivered volume, transport objective, individual coverage and the coverage floor. The V1 72-case checks remain unchanged. These checks are mathematical, not field validation.

V2 also provides a 3×3 scenario sensitivity grid (wet/typical/dry historical demand analogues; 0.5×, 1× and 1.5× the selected hypothetical diversion, capped at 100%). Each cell is independently reoptimized; the table is not a forecast probability, a calibrated confidence interval, or a single allocation that is robust across all cases. The default verified mode stays at zero confirmed allocation. The farmer interface continues to present area-level estimates, not conditional delivery recommendations.

Default conditional case (March, typical 2023 analogue, 25% diversion, 23.43% district irrigation proxy, strength 100%): V1 serves 1/4 zones, V2 balanced serves 4/4 at roughly 20.3% per-zone demand coverage, and optional archived-stress 1.25× serves all four with AGR-03 at 22.58% coverage and the others at 18.07%. All preserve 14.472 MLD total hypothetical allocation. The V2 balanced geometric distance-weighted proxy rises about 41.5% relative to V1. This is an explicit equity–distance trade-off, not increased monetary cost or increased verified supply.

## Supplemental agricultural evidence (28 November 2026)

The original NABARD/manual 23.43% all-crop proxy remains the default. The official [Ramanagara District Irrigation Plan (2016)](https://pmksy.gov.in/mis/Uploads/2016/20161224054326271-1.pdf), PDF pages 45, 47, 50, 62–63 (printed pages 37, 39, 42, 54–55), adds three **historical sensitivity** profiles, not replacements for measured irrigation:

- Annual field crop share: 8,200 / 102,078 gross field crop hectares (8.03%). The plan separately reports horticulture and mulberry; WorldCover class 40 mainly maps herbaceous cropland and need not encompass those categories.
- Seasonal field crop share: irrigated hectares in Kharif (7,083), Rabi (251), summer (866) divided by the historical peak Kharif field area (97,893 ha), yielding 7.24%, 0.26%, 0.88%. Illustrative month mapping is June–October, November–February, March–May. These are not measured current active areas.
- Taluk-weighted all-crop share: the included clipped Karnataka GIS taluk mirror geometry (source link and SHA-256 in `kgis_boundary_provenance.json`) is reprojected and overlaid pixel-by-pixel with the four agricultural polygon masks and ESA class 40. The matching historical taluk ratio is net irrigated / net sown land. Unmatched Bangalore-South and Harohalli portions use an explicit 2016 Ramanagara district fallback (36,322 / 153,661), not a matched estimate. Matching covers 95.36%, 95.35%, 97.96%, and 100% of AGR-01 through AGR-04 cropland; the corresponding mixed proxies are 20.91%, 20.91%, 18.98%, 20.78%.
- All PMKSY profiles use the plan's 30% effective-rainfall assumption (PDF pp.62–63), rather than the previous editable 70%. The representative crop coefficient and irrigation efficiency remain assumptions. Both irrigation share and effective rainfall change simultaneously, so differences are scenario sensitivity, not validation or isolated causal effects.

The GIS overlay covers the four supplied agricultural watershed polygons, not arbitrary administrative areas. Historical taluk demand transcriptions are included as contextual model estimates; 2020 figures are projections and are not measured withdrawals. The source has a discrepancy in the Channapatna field-demand subtotal (0.039340 BCM reported vs 0.038730 summed), preserved as reported. The source's dated water demand is not used as current watershed demand. The original irrigation report, secondary contextual PDF, transcriptions, exact clipped geometries and overlay tables are in `data/supplementary/`. OpenCity 2023 effluent records/audit downloads were not accessible (HTTP 403); no new treatment-performance values are invented. Actual current effluent EC, microbiological suitability, delivered volumes, pipeline feasibility and authorization remain unknown.

Default March conditional comparison with the same 25% diversion cap and 100% fairness:

| Demand profile | Estimated demand MLD | Conditional allocation MLD | Worst coverage |
| --- | ---: | ---: | ---: |
| NABARD/manual | 71.31 | 14.47 | 20.30% |
| PMKSY annual field | 24.82 | 14.47 | 58.31% |
| PMKSY seasonal field | 2.73 | 2.73 | 100% |
| PMKSY taluk weighted | 61.59 | 14.47 | 23.50% |

The much lower seasonal result simply demonstrates the historical field-area assumption; 100% conditional coverage is **not** verified reuse sufficiency. All profiles have zero confirmed allocation. Results are exported in `pmksy_profile_comparison.csv`.

## Rebuild and validation

Data files and prebuilt browser exports are included. The project runs with its existing local portal server and requires no new runtime package for viewing. For optional rebuilding, install `requirements-reuse.txt`, then run these commands from project root:

```
python reuse_optimization/fetch_public_data.py
python reuse_optimization/build_pmksy_profiles.py
python reuse_optimization/build_reuse_data.py
python reuse_optimization/optimize.py
python reuse_optimization/multiobjective.py
node test_reuse.js
node test_reuse_v2.js
```

The first command requires internet access. The source COG is window-read; only a local crop cutout is retained. `build_reuse_data.py` uses the included cutout, existing CHIRPS data, GIS handoff, report transcriptions and raw ERA5 responses. `optimize.py` is a two-stage SciPy linear-programming reference. `test_reuse.js` compares the browser's min-cost maximum-flow solver with all 72 reference scenarios, including zero verified flow and boundary constraints. These are algorithmic consistency checks, not field validation.

## UI

Developer portal → **Water reuse optimization**: adjustable month, historical weather, crop/irrigation coefficients, screening mode, diversion rate, distance cutoff; watershed-demand table, STP source/quality evidence, hypothetical connection map, allocation and unmet-volume exports, downloadable data.

Farmer portal: selected agricultural watershed → mapped cropland, historical month estimate and explicit unknown verified supply. No conditional allocation is presented as a water-use recommendation.
