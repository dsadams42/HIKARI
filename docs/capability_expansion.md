# Generalized capability expansion implementation plan

**Baseline.** The observation-collection framework for the OASIS comparison is `d501ae09a416eceb10a1a3348b433d6b2e61f86d`. To reproduce it without changing the development checkout, use `git worktree add --detach ../HIKARI-oasis-baseline d501ae09a416eceb10a1a3348b433d6b2e61f86d`. Use a separate runtime workspace and the baseline's locked dependencies. Record the exact package digest, source access, and model configuration in each experiment record.

## Phase I

1. Add a versioned artifact composition to the existing project package extension mechanism. Compile it through the existing approval, variable binding, and executable-report checks. Reject invalid configuration, unresolved naming, cycles, incompatible artifact types, missing required inputs, unavailable providers, and unsafe conditional dependencies. Preserve the legacy package serialization and observation compiler path.
2. Persist artifact bytes in the existing content-addressed store, with immutable SQLite metadata for task and package scope, operation identity, inputs, and draft status. Runtime messages carry artifact IDs. Reject holdout and cross-scope reads and verify bytes on use.
3. Register the existing inventory audit, coverage planning, acquisition brief, boundary comparison, and evidence feasibility services under typed operation contracts. Call the Python services through resumable workflow handlers. Authorize dataset evidence acquisition separately from scientific approval. Preserve the standalone commands.
4. Provide a bounded artifact-workflow adaptation request and a way to preview, approve, execute, review, and export the resulting artifacts. Preserve conceptual versus compiled graphs. Test local workflows and replay acquisition using fictional cases.

## Phase II through IV

| Gate | Work | Completion evidence |
| --- | --- | --- |
| II | Dataset profiling, access assessment, semantic assessment, schema mapping, harmonization, and integration | Two materially different dataset schemas and one complete bounded acquisition-to-harmonization workflow |
| III | Comparison, source relationships, claim reconciliation, scientific aggregation, and fitness for use | Compatible and incompatible quantities, repeated or revised sources, preserved conflicts, and criterion-level assessment |
| IV | Document routing, tables, vector and raster operations, geographic harmonization, sampling, uncertainty, and visual evidence | Typed contracts, negative cases, persistent lineage, and workflow/adaptation demonstrations for supported operators |

The tests and inventory must distinguish compiled support, deterministic or injected integration evidence, actual Codex experiments, and independent scientific adjudication. Keep real OASIS materials out of development fixtures.

## Implemented architecture

```mermaid
flowchart TD
    Intent[Scientific objective and declared resource roles] --> Formulate[Bounded Codex proposal]
    Catalog[Versioned capability catalog] --> Formulate
    Formulate --> Draft[Candidate project package]
    Draft --> Compile[Compiler validates policy, ports and dependencies]
    Catalog --> Compile
    Compile --> Approve[Scientist inspects actual graph and approves a version]
    Approve --> Bind[Bind this task's authorized artifacts]
    Bind --> Runtime[Existing persistent workflow runtime]
    Runtime --> Operators[Deterministic registered operators]
    Runtime --> Reason[Separately authorized bounded interpretation]
    Runtime --> Acquire[Separately authorized acquisition and budget]
    Operators --> Store[Scoped content-addressed artifacts and lineage]
    Reason --> Store
    Acquire --> Store
    Store --> Runtime
    Store --> Review[Scientist reviews declared deliverables]
    Review --> Export[Export accepted artifact bytes]
    Observation[Existing observation packages] --> Legacy[Observation compiler and acquisition controller]
    Legacy --> Materialize[Declared observation views]
    Materialize --> Store
    Legacy --> Reviewed[Reviewed observation run]
    Reviewed --> Bind
```

`artifact_workflow` is a package extension with its own version. The existing package lifecycle, task binding, operation engine, and workspace database remain authoritative. The compiler checks that capabilities are registered, bindings expose compatible types, and dependencies form a directed acyclic graph. Conditional producers can feed consumers with the same condition. Named terminal deliverables must be unconditional. Each registered adapter uses its current version and a validated Pydantic policy. The existing iterative observation controller remains the route for multiround observation collection. A declared Phase V handoff exposes selected views of scoped observations to typed artifact steps in the same run. The inventory audit also retains its bridge from already reviewed observation runs.

The artifact store records project, package digest, task and run IDs, byte hash, scientific artifact type, media type, producing operation, configuration, and parent references. It serves immutable draft artifacts to downstream operations by reference. Workflow dispatch receipts debit acquisition and reasoning independently of scientific success. A review gate records the actor, rationale, decision, and the declared artifacts covered by that decision. Export checks the exact approved artifact ID. Acceptance is an operator-supplied scientific decision in this local research environment. There is no production promotion action.

## Implemented operating envelope

| Area | Supported operation | Remaining limits |
| --- | --- | --- |
| Existing operator services | Inventory audit, aggregate coverage planning, acquisition brief, boundary release comparison, and dated-evidence feasibility are callable through both the artifact workflow and their existing standalone commands. | The audit consumes accepted observations from a completed same-project run. It does not introduce a new independent-search and entity-matching workflow inside that artifact graph. |
| Dataset profiling | CSV, TSV, JSON, JSONL, GeoJSON, and optional Excel and Parquet readers. Provides field completeness and profiler statistics, record counts, and sample scope. | Current readers handle bounded material. Metadata mode does not stream entire remote holdings. GeoPackage is unsupported, and profiles do not certify scientific representativeness. |
| Sample access | Replay or approved direct HTTP byte retrieval from an explicit endpoint, with separate sample bytes and access report. | Integrated browser acquisition is unavailable. CLI verification uses replay. Automatic discovery of previously unknown sample endpoints and orchestration across different live providers remain open. Catalog information and replay success are insufficient evidence of live endpoint quality. |
| Semantics and mappings | Tool-free bounded interpretation of selected profile columns and optional documentation. Verbatim checks constrain proposed documented interpretations. Mapping proposals accept field name matches and matching documented interpretations. | The scientist confirms meaning. Mapping proposals are draft artifacts. Staged transforms require a reviewed policy in the package. Complex semantic matching and automated integration of all data dictionaries remain open. |
| Staging and integration | Explicit rename, selection, type/unit/date/text/category/identifier transformations, rejected-record reports, bounded append and exact-key left joins. | Shipped tabular joins support one-to-one and many-to-one. Spatial or fuzzy record joins, arbitrary composites, and production writers are outside this slice. |
| Scientific comparison | Exact typed keys, bounded findings, ambiguity and missing identifiers, explicit difference types, preserved snapshots. | A data difference alone cannot establish a physical change. |
| Reconciliation | Declared source reuse and revisions, scope-specific conflicts, and explicit unresolved independence. | Source links are grounded in typed input and citations. Automatic inference of source families and writeback into the observation-collection working set remain open. |
| Aggregation and fitness | Count, sum, mean, weighted mean, pooled ratio, explicit scientific compatibility, and calculation lineage. Criterion-level assessment checks declared required fields, full-profile completeness and unresolved judgment. | Independent review is required. Additional statistics, generalized uncertainty-aware aggregation, broader criterion schemas and scientific source-quality adjudication remain open. |
| Documents | Format routing, positioned evidence, OCR-needed status, sparse workbook cell extraction, and heuristic ruled PDF candidate tables when the layout dependency is installed. | The graph reports scans for OCR. Complex PDF headers, table hierarchy, units, footnotes, and visual quantities require further interpretation. Standalone OCR remains available with a configured provider. |
| Geography | Boundary comparison and staged crosswalk reuse the existing geography operation. Vector analysis covers two-dimensional point-in-polygon and polygon intersection in a specified metric projection. Raster analysis reports extent, resolution, NoData and cell samples for small single-band ASCII grids in their declared CRS. | Geographic identity and population allocation remain scientific decisions. Unsupported CRS, out-of-area features, unsafe candidates and invalid geometries are reported. GeoTIFF, raster reprojection, clipping, and zonal statistics remain open. |
| Sampling and uncertainty | Seeded simple-random, stratified, systematic, and targeted samples from a supplied frame. Exact two-operand interval arithmetic handles zero-containing denominators and incompatible additive units. | No population representativeness claim, automatic frame design, inferred uncertainty distributions, covariance method, or Monte Carlo operation. |
| Visual evidence | Existing technical assets remain readable through the supported text/image route. | Model-backed visual interpretation requires a suitable authorized backend and benchmark. It remains unavailable as an artifact capability. |

### Related scientific products

The artifact runtime publishes bounded scientific tables as ordinary Parquet
and CRS84 GeoJSON features as GeoParquet 1.1 with WKB. Typed separate ports
preserve feature IDs, nullable references, and the original row grain.
Geometry input validation rejects malformed raw positions, invalid rings,
unsupported CRS and over-budget geometry before serialization. Review and
content-addressed provenance follow the existing artifact lifecycle.
[Phase IV prospective assessment](phase_iv_prospective_assessment.md)

Phase V adds tabular staging, geographic construction, and readback to this
path. `dataset_harmonization` selects rows by declared typed scalar equality,
applies explicit mappings, and records source rows that were staged, excluded,
or rejected. A target schema can specify string or integer primary keys,
nullability, calendar dates, and date-interval bounds. Numeric type conversion
rejects changed values. Input row lineage and a typed empty result distinguish
an empty selection from a missing schema.

`geographic_dataset_construction` accepts one declared WKT or GeoJSON field
or separate longitude and latitude fields on a `scientific_dataset`. It
requires an explicit `OGC:CRS84` declaration and checks the supplied
two-dimensional positions, geometry, optional geometry types, and optional
unique feature identifier. Null geometry requires an explicit policy.
Construction derives one feature per source row and retains the input
artifact and row correspondence. The `field_types` configuration on both
publishers preserves declared scalar column types for zero-row products and
all-null columns.

`artifact_readback` runs the same structural inspector as the offline
related-products command. Its `products` configuration names the `dataset`
port and, when linked products need review, the `related_dataset` port. The
inspector checks real Parquet contents, WKB geometry and CRS, unique primary
keys, declared foreign keys and cardinality, and optional Arrow types,
row counts, nullability, exact scalar checks, and SHA-256 digests. A nullable
all-null relationship stays unresolved. A partial-null or dangling
relationship fails the structural checks. Scientific correspondence and
provenance interpretation remain review decisions.

`scientific_aggregation` also exposes a `scientific_dataset` with scoped
group rows, calculation or abstention status, exact values, measurement
metadata, and operand row references. Its companion report carries the
complete method and exclusions. Scope-compatible aggregation requires a
declared policy. Dataset staging and exact-key integration operate on
already declared rows and relationships. Assembling separately evidenced
fields into a single observation and adjudicating identities across sources
remain open.

## Verification and experimental scope

- The legacy observation path verifies the preservation of scientific observation creation. Existing synthetic tests cover adaptation, extraction, derivation, review, and provenance. The pinned OASIS baseline remains independently runnable.
- Integrated artifact runs exercise audit against a reviewed observation, replay-based coverage and acquisition, scoped interruption recovery, staged crosswalks, and insufficient-evidence feasibility.
- Two bounded fixtures measure different quantities with distinct source and target schemas. Each run starts with coverage counts, discovers one replay candidate, verifies sample access, archives CSV bytes, profiles the sample, validates an injected semantic proposal, produces a tentative mapping, and stages a package-approved unit conversion. Missing rows remain reportable. Actual Codex did not interpret these datasets.
- Further integration exercises compare two releases, decline to extrapolate sample completeness, preserve ambiguous spatial correspondence, abstain from interval division by a possible zero, and reproduce a stratified sample given the same frame and seed.
- The local browser workflow has an offline approval/run/review/export test and a desktop/mobile render check. The [Codex rehearsal notes](capability_expansion_rehearsals.md) record one invalid real proposal and one unchanged valid proposal that entered a bounded offline pilot. The two proposals had different task complexity. Neither establishes independent scientific effectiveness.
- The original capability expansion regression suite passed **866 tests**, with **12 skips** for opt-in external integrations and a platform-specific process test. The workbench JavaScript suite passed **31 tests**. A final focused group across artifact composition, scientific execution, CLI, browser, and formulation passed **34 tests** after the pilot approval controls were exercised.
- The tracked CLI pilot reproduced the accepted coverage result with SHA-256 `cde315722c3ea3a566528e227eb5db6ef5f79eb00170ebd61fd35497307359fb` after pausing and resuming. The [tracked package and inputs](../examples/artifact-workflows/coverage) allow this check without external reasoning or acquisition.

## Remaining work

1. Evaluate demonstration-led and hybrid composition with genuine adjudicated examples. Phase V connects the observation draft to an artifact graph and supports a separately authorized historical product profile, scoped local execution, and artifact review. Automatic proposal of scientific relationships and independent transfer remain open. [Phase V assessment](phase_v_composition_assessment.md)
2. Add provider routing and resumable GUI acquisition for artifact graphs. Evaluate genuinely discovered sample endpoints with explicit execution-time authorization and confirm supported scientific data-service formats. Acquisition request counts persist across resume. Retained-byte and result ceilings are enforced by the supplied provider, so cumulative accounting across replacement provider instances remains open.
3. Complete evidence-to-inventory audit composition, cross-round artifact working state and artifact-aware bounded planning. The current engine moves typed DAG artifacts between registered operations. It does not run an adaptive artifact acquisition controller.
4. Extend scientific verification for complex documents, spatial and raster operations, dataset interpretation, and approved method selection. Preserve the division between verified computation and claims of scientific suitability.
5. Compare the new artifact library on held-out independently designed objectives after freezing the version, including reproducibility, scientist review burden, missing capability detection, and cases where a simpler deterministic workflow performs equally well.

The [operator runbook](operator_runbook.md#artifact-workflows) gives commands, and the [machine-readable inventory](capability_inventory.json) records capability versions, bindings, configuration schemas, and verification scope. Rebuild the inventory with `uv run python scripts/capability_inventory.py` and check it with `uv run python scripts/capability_inventory.py --check`.
