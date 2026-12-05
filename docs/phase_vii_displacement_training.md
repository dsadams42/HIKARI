# Phase VII displacement training collection

The new episodes pair published U.S. Census Bureau Household Pulse Survey estimates with state reporting geography. Each contains one estimate per selected state, its published standard error, a scope table, four valid state polygons, and declared relationships between products. The source figures describe adults age 18 and older who reported that a natural disaster displaced them from home in the year before their response. A survey estimate is a weighted experimental statistic. A state boundary supports the geography of the survey estimate. It supplies no information about the location of the initial home, the disaster, a shelter, a destination, or someone’s current displacement status. [Survey method](https://www2.census.gov/programs-surveys/demo/technical-documentation/hhp/Phase3-8_Source_and_Accuracy_Week57.pdf) · [Questionnaire, page 22](https://www2.census.gov/programs-surveys/demo/technical-documentation/hhp/Phase_4-2_HPS_Questionnaire_ENGLISH.pdf#page=22)

| Episode | Survey collection dates | Persons or estimates | Geographic supervision |
| --- | --- | --- | --- |
| Census HPS Week 55 | 1–13 March 2023 | Four weighted state estimates and four published standard errors | Florida, Georgia, Louisiana and Texas in the 2023 state boundary release. |
| Census HPS Week 57 | 26 April–8 May 2023 | Four weighted state estimates and four published standard errors | The same reporting states with separate dated observations. The two waves have overlapping recall windows and must remain separate. |
| Haiti earthquake | 22 April 2022 | One gathering-site cohort | Empty geography and unresolved geographic support. |
| Lombok earthquake | 12–16 September 2018 | One assessment cohort | Empty geography and unresolved geographic support. |
| Nepal earthquake | 15 September–20 November 2015 | One assessment cohort | Empty geography and unresolved geographic support. |

The 2023 observations come from the two published Natural Disaster Table 1 workbooks and their standard-error companions. Each retained state worksheet names the state and exposes its two-letter state code as the worksheet name. The exact estimate and sampling standard error come from cell `C9` in their respective workbooks. That cell intersects the total row for all adults with the total for people answering yes to displacement under any disaster type. Individual disaster types can overlap. The paired published total supplies the measurement. The survey collection interval, publication date and respondent-relative prior-year recall basis are retained separately. [Week 55 release](https://www.census.gov/data/tables/2023/demo/hhp/hhp55.html) · [Week 57 release](https://www.census.gov/data/tables/2023/demo/hhp/hhp57.html)

The geographic source is the Census Bureau’s annual 1:20,000,000 state cartographic boundary file. The state worksheet code matches `STUSPS`, the state name corroborates `NAME`, and `STATEFP` supplies a stable, two-character identifier within a U.S. Census state namespace. The bundle declares this scientific correspondence and the `geometry_entity_id` to `entity_id` foreign key. The boundary file’s vintage and identifier are carried independently of the survey wave. The geometry is generalized for small-scale display. The preparation converts native NAD83 (`EPSG:4269`) to GeoJSON longitude/latitude (`OGC:CRS84`) and checks that each selected polygon or multipolygon is valid and nonempty. The map supports state-level display and cannot establish exact boundaries, areas, site containment or exposure. [2023 boundary release](https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.2023.html) · [Boundary-file limitations](https://www.census.gov/programs-surveys/geography/technical-documentation/naming-convention/cartographic-boundary-file.html)

The U.S. Census Bureau created both new sources and released the survey tables under its public-use guidance. Federal Census materials are public domain, with credit requested. Source archive and workbook fingerprints are pinned. The legacy IOM cases are unchanged HIKARI draft factual records with existing citations. The merged staging tool does not acquire or copy any IOM report or site list. IOM DTM applies separate terms to direct source extraction and redistribution. Use the dedicated two-episode Census path for a public-domain-only treatment. [Census citation guidance](https://www.census.gov/about/policies/citation.html) · [Census reproduction guidance, page 12](https://www2.census.gov/geo/pdfs/maps-data/data/tiger/tgrshp2023/TGRSHP2023_TechDoc.pdf#page=12) · [IOM DTM terms](https://dtm.iom.int/terms-conditions-use-and-privacy-policy-dtm-website-and-information-products) · [Source fingerprints](../benchmarks/phase_vii/displacement/source-fingerprints.json)

## Coverage and supervision

| Sampling condition | Evidence in this collection |
| --- | --- |
| A. Explicit geographic identifiers | Exact match between publisher state worksheet code and geographic `STUSPS`. The joined namespace uses `STATEFP`. |
| B. Geographic names in separate datasets | Census tables name states independently of the boundary release. Names corroborate identifiers. The separate development case also supplies codes, so it does not measure names-only performance. |
| C. Hierarchical context | Each state resolution requires the United States parent context and state level. An ambiguous same-name administrative hierarchy is absent. |
| D. Cross-source site linkage | The survey and mapping releases are distinct source products describing the same state entities. No shelter-level correspondence is shown. |
| E. Verified group support | The containment or membership of sites was not established for the inherited groups. The state estimates have direct geographic support at state grain. |
| F. Unresolved relationships | The three inherited Phase VI groups retain a single population row and explicit unresolved geography. The separate Venezuela development pilot remains evidence of appropriate abstention. |
| G. Multiple periods | The 2023 waves retain separate collection intervals. The later development case uses the 2024 boundary vintage and a separate 2024 survey cycle. Neither exercise establishes a historical boundary change or supports harmonizing incompatible vintages. |

The named bundles use the existing preparation path. HIKARI assigns `historical_draft` authority to each prepared episode, including the Census bundle joins derived by the project. The Census Bureau provides the source data, survey methodology and reference boundary product. Preparation verifies workbook scope and identifiers, geometry validity and hashes. Independent domain adjudication remains pending.

The products-only learner receives selected task fields, table field profiles and representative permitted values, geographic product record counts/types/CRS, and declared relationship metadata. Coordinates, raw source documents, source locators and URLs are outside the projected context. Both the public development source excerpts and the artifact-only fallback input are stored outside the training episode directory. Selection and digest receipts provide the evidence for the actual learner exposure. The existing selection controls can support a later geography-supervision ablation on matched data. No ablation occurred in this preparation. [Phase VI displacement review](phase_vi_displacement_review.md) · [Phase VII preparation receipt](../benchmarks/phase_vii/displacement/preparation-receipt.json)

## Reproduce the preparation

From the HIKARI checkout with its project environment active, stage the expanded collection and prepare the learner projections. Omit staging and set `--corpus` to `benchmarks/phase_vii/displacement/episodes` for Census-only intake. Use an unused staging and receipt directory.

```sh
python benchmarks/phase_vii/displacement/prepare_census.py --stage-episodes /tmp/displacement-phase-vii-episodes
PYTHONPATH=src python scripts/run_phase_vii_adaptation.py \
  --scope benchmarks/phase_vii/displacement/scope.json \
  --corpus /tmp/displacement-phase-vii-episodes \
  --output /tmp/displacement-phase-vii-preparation prepare
```

To rebuild the Census products from publisher bytes, use HIKARI’s existing geospatial and Arrow dependencies plus `openpyxl` 3.1.5 and `pyshp` 3.1.10. The preparation script checks all eight publisher SHA-256 digests before extracting. The tracked CSV, GeoJSON, and JSON files reproduced byte-for-byte. Parquet bytes can depend on the Arrow version, so compare its dated rows and source hashes when rebuilding with a different environment.

```sh
PYTHONPATH=src python benchmarks/phase_vii/displacement/prepare_census.py \
  --download-cache /tmp/displacement-phase-vii-publisher \
  --output /tmp/displacement-phase-vii-rebuild
```

Source identification, download and inspection, factual projection, boundary selection, correspondence declaration, and case authoring were agent-assisted research preparation. The preparation receipt records elapsed wall times for the measured actions. Human scientist preparation time, review time, and fine-grained active agent time were unavailable. The publisher charged no acquisition fee. Generalized software engineering and live model execution effort belong to their own receipts. [Preparation script](../benchmarks/phase_vii/displacement/prepare_census.py)
