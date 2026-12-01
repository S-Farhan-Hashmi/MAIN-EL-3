# Byramangala lake and dam outlet: source-qualified water-quality data

Collected for the Vrishabhavathi Valley research prototype. The files here deliberately distinguish the officially named CPCB tank monitoring point, the Mapping Malnad dam-outlet chart, and academic lake/channel/groundwater studies. The records must not be assumed to represent the same sample or sampling location.

## Primary measured monthly history (candidate V3 training input)

`cpcb_byramangala_model_ready.csv` contains 44 positive measured BOD observations from January 2018 through December 2021, each with measured dissolved oxygen, pH and conductivity. `cpcb_byramangala_station_all_samples.csv` preserves all 46 records, including the two missing BOD targets; missing targets are never filled in. The official station coordinate is 12.803496° N, 77.398553° E, as listed in the CPCB CSVs; this is a monitoring coordinate, not the reservoir centroid or a verified GIS polygon. All COD fields are blank in this release.

Joined biological, chemical and physical measurements only on exact station name, agency, source coordinates and acquisition timestamp. The station was omitted from V2 because matching was restricted to its preexisting lake inventory. The explicit new identifier `byramangalatank_cpcb` avoids inventing a match to a different reservoir or outlet site.

Official data:

- [CPCB biological parameters source, Karnataka](https://nwdp.nwic.gov.in/dataset/surface-water-quality-manual-biological-parameters-cpcb), historical and 2021–2025 resources (actual latest dates in downloaded sources are 2020 and 2021).
- [CPCB chemical parameters source, Karnataka](https://nwdp.nwic.gov.in/dataset/surface-water-quality-manual-chemical-parameters-cpcb), historical and 2021–2025 resources.
- [CPCB physical parameters source, Karnataka](https://nwdp.nwic.gov.in/en/dataset/surface-water-quality-manual-physical-parameters-cpcb), historical and 2021–2025 resources.

The raw BOD CSVs are in the existing V2 `external/` folder; the raw chemical/physical CSVs were downloaded into `byramangala/`. `build_byramangala.py` regenerates the exact station tables and the chart audit.

## Mapping Malnad (2020–2024 outlet chart)

[State of the Vrishabhavathi River, Nirmala Gowda, Mapping Malnad (10 March 2026)](https://mappingmalnad.com/state-of-vrishabhavathi-river/) presents a compilation of KSPCB BOD monitoring at the Byramangala dam overflow. Its graph is a raster image, not a machine-readable raw measurement table. `mappingmalnad_outlet_bod_approximate.csv` digitizes 57 bar heights; March 2020, May 2021 and December 2021 remain missing. Numeric values are approximate, never labelled measured, and excluded from the primary training data pending verification against original KSPCB records. The chart's highest estimated BOD is about 80 mg/L in June 2023.

The overlap between the chart and CPCB station records is informative but not sufficient to verify station identity. In particular, July 2021 is roughly 2.6 mg/L on the chart but 27 mg/L in the CPCB tank source. `chart_station_overlap_review.csv` retains both values without silently correcting either. The raw chart can be viewed [at Mapping Malnad](https://mappingmalnad.com/wp-content/uploads/2026/03/Image_12_BOD-Graph_2020_24.jpg).

## Academic reference evidence

- [Venkata Ramaiah et al. (2024), Water Quality Assessment of Byramangala Lake and its proximate Ground water](https://doi.org/10.53555/AJBR.v27i4S.7554), Tables 1–2: four lake/channel observations are preserved in `academic_lake_channel_reference_2024.csv`. Reported lake BOD is 108 and 112.2 mg/L, with DO reported absent. The authors refer to March and June but a sampling year is not established in the paper's results section. The summary Table 4 also disagrees with Tables 1–2 on COD, so the reported COD values are not interchangeable. These are reference data, not a dated monthly training series; no zero oxygen values are fabricated from text. This article is published in the African Journal of Biomedical Research.
- [Simha and Babu (2015), Evaluation of Water Quality in and around Byramangala Reservoir](https://www.researchgate.net/publication/334824883_Evaluation_of_Water_Quality_in_and_around_Byramangala_Reservoir_Ramanagaram_District_Karnataka_India): sampling took place in February, April and June **2012**, not 2015. The study reports low reservoir DO and multiple chemical/metal concerns. It does not provide a dated monthly BOD target series; retain as historical environmental context rather than model training data.

## Integration decision

The 44 official observations can enter a future training-only data pool as a separately labelled Byramangala monitoring station. Outlet chart estimates and academic measurements must remain separate from this table unless validated against the primary sampling records. No existing V2 model weights or July 2026 validation targets have been changed. Obtain original 2022–2024 KSPCB outlet data and actual 2025/2026 records before making a current reservoir forecast.
