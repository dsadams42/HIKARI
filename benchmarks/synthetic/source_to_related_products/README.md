# Phase V controlled source-to-product benchmark

Seven displacement-style cases start with fictional publisher documents and stage a GeoParquet geometry layer and a related Parquet population table. A fictional OASIS-style venue observation and a fixed-input water temperature analysis exercise two other workflow shapes.

## Source-to-product execution

The replay provider searches the frozen case corpus and retrieves the declared document bytes. The runner passes those bytes and an ordered content seal to `ResearchApplication.execute_fixed_evidence`. HIKARI ingests the source documents, records exact evidence fragments, validates extracted observations, materializes typed views, and executes the compiled artifact graph. The injected reader interprets a small sentence grammar and returns only source-stated values, site identifiers, dates, scope and citations. Its interface has neither reference labels nor prepared product rows.

The graph builds a geographic dataset from stated point geometry. A separate branch creates a locator lookup under declared field mappings. HIKARI performs a many-to-one left join that requires an exact publisher site code and reporting date. The population table keeps the original subject, date, count, scope, and source evidence, with a nullable composite mapping to the geography layer. The joined row retains the mapped site's source evidence separately. A count appears once in the population table, including when the map or relationship is missing. The geometry layer carries no population allocation. The runtime reads back both artifacts, validates composite keys and GeoParquet metadata, and records link and row lineage. The exact code-and-date rule is a stipulated scientific requirement for these fixtures.

| Case | Reference behavior |
| --- | --- |
| `case-001` | Read geometry and count from separate passages in the same document. The site links on code and date. |
| `case-002` | Link compatible map and count records from separate documents. Preserve both sources on the relationship. |
| `case-003` | Keep 91 people once at the scope of the declared three-site cohort. The two mapped features carry no allocation or implied membership. |
| `case-004` | Preserve 23 people at reporting-area scope and leave the site link unresolved. |
| `case-005` | Preserve the count and map for the same source-stated identifier at their different dates. Leave the composite relationship unresolved. |
| `case-006` | Retain the count and its claimed locator. Stage a typed, empty geometry layer and leave the link unresolved. |
| `case-007` | Retain the map record. Stage a typed, empty population product. |
| `case-008` | Extract an opening-year observation, validate its evidence, and stage it as Parquet. |
| `case-009` | Compute two group means over a supplied CSV through the scientific aggregation operator with zero acquisition and extraction calls. |

The evaluator verifies the staged product fingerprints and compares the decoded products to separately sealed targets. It checks values, dates, geometry, scope, empty cases, link correctness, cardinality, technical execution, draft review status, and evidence provenance down to the source passage. Scientific scoring uses the fictional specification. Runtime validation verifies observation and citation contracts, and the artifact readback is structural. All cases stop for human review. The runner copies scoped synthetic drafts for the local evaluator and verifies the normal export interface holds release.

## Reproduction

Run from the repository root with the development environment active. Each destination must be a fresh directory.

```sh
python scripts/run_phase_v_source_benchmark.py run benchmarks/synthetic/source_to_related_products/tasks.json runs/phase-v-source-manual
python scripts/run_phase_v_source_benchmark.py score benchmarks/synthetic/source_to_related_products/evaluator/references.json runs/phase-v-source-manual/result.json
python scripts/run_phase_v_source_benchmark.py run benchmarks/synthetic/source_to_related_products/tasks.json runs/phase-v-source-injected --inject-formulation
python scripts/run_phase_v_source_benchmark.py score benchmarks/synthetic/source_to_related_products/evaluator/references.json runs/phase-v-source-injected/result.json
python -m pytest tests/integration/test_phase_v_source_benchmark.py -q
```

`run` consumes the task manifest and writes package definitions, compiled operations, individual runtime workspaces, draft products, fingerprints, and resource counts. `score` receives the sealed evaluator file in a separate process and exits with a failure code on a failed check or a broken task seal. Local workspaces include newly assigned evidence artifact IDs, so repeated runs can have different publication hashes while preserving the same scientific values, source fingerprints, cases, and scores.

The baseline directly loads three manually authored packages. The injected treatment uses composed formulation to propose named views and artifact graphs for the two observation workflows. It uses the same underlying formulation service for the fixed-input artifact workflow. Its mock backend returns the stipulated graph in each case. The mock sees the capability catalog and contract metadata while evidence interpretation occurs later through the common runtime reasoning interface. The shared compiler and runtime execute all three configurations. The fixture reader encodes the controlled document grammar. The package supplies the scientific compatibility and scope policy. The core operators perform lookup, binding, validation and publication.

These developer-authored fixtures establish execution feasibility under controlled conditions. The benchmark ran without a live backend or demonstration exposure. Its scientific scores describe the sealed synthetic cases. Assessing demonstration-driven learning and out-of-sample scientific performance requires frozen configurations and evaluator-held cases outside this development corpus.

[Recorded verification](verification.json)
