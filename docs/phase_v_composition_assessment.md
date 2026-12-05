# HIKARI Phase V implementation and research assessment

Phase V connects HIKARI’s source-backed observation workflow to its typed artifact operators. A compiled workflow can validate observations, hand scoped datasets to deterministic operations, and stage multiple deliverables for scientific review. It can also represent multiple scientific products in a historical example and expose bounded, reviewed profiles to formulation.

## Preserved baseline

Phase IV is preserved at `4dbdc37be8c646379475fc3097389d9245dd7067`. That checkpoint contains the [public displacement intake](../benchmarks/prospective/displacement/intake.json), the [prospective and frozen replay record](../benchmarks/prospective/displacement/prospective_verification.json), and the [Phase III comparison checkpoint](../benchmarks/prospective/displacement/phase_iii_checkpoint.json). To reproduce the baseline, check out that commit in a clean worktree, install the repository development environment, and use the commands in [the Phase IV evaluation protocol](phase_iv_displacement_evaluation_protocol.md). This branch retains separate Phase V evidence and leaves the baseline records intact.

## Architecture and capability decisions

A project configuration is `θ = (G, K, R, P, V)`. $G$ is the typed, task-bound graph. $K$ records project knowledge and its authority. $R$ contains declarative scientific rules and known capability requirements. $P$ contains evidence, scoping, execution and review policies. $V$ contains product schemas, validation and release criteria. A candidate hypothesis can select portable operators, bindings, data views and policies within this space. The compiler validates graph ports and policy configurations, and the runtime preserves the execution history. Scientific adequacy is evaluated separately. Existing objective-only, demonstration, and hybrid strategies still construct project packages through the existing initialization and adaptation services. Each operator has declared input types `Iₖ`, a bounded configuration `Cₖ`, and output types `Oₖ`. The selected design compiles the observation workflow and artifact DAG into the existing execution definition, with one typed adapter between them. A binding is valid only when its upstream output matches the destination port’s artifact contract. See the [learning architecture](learning_architecture.md) and [project package contract](project_package_contract.md).

~~~mermaid
flowchart LR
    T["Objective and reviewed historical profiles"] --> P["Proposed views and artifact graph"]
    P --> C["Typed compiler"]
    E["Authorized evidence"] --> O["Extract and validate observations"]
    C --> O
    O --> D["Materialize scoped datasets"]
    D --> W["Run deterministic artifact operators"]
    W --> R["Inspect deliverables and readback"]
    O --> H["Review source observations"]
    R --> G["Review and release deliverables"]
    H --> G
~~~

| Capability decision | Implementation and boundary |
| --- | --- |
| Connect existing source capabilities | Keep evidence acquisition and replay, parsing, task binding, extraction, resolution, transformation, validation and coverage. For a composed package, run the observation stages before the deterministic artifact graph. The multi-round collection controller remains on its existing path. |
| Add the compiler-owned handoff | Materialize each named view from validated observations in the current project, package, scientific task and run. Bind views to the artifact graph as `scientific_dataset` ports and record row counts and excluded dispositions. The internal `observation_materialization` step cannot be selected as an external artifact operator. |
| Extend existing dataset operators | Dataset harmonization applies explicit field definitions, conservative conversion, scope filtering and key checks. Dataset integration uses declared deterministic conditions, including composite keys. Aggregation offers typed results and a report. Parquet and GeoParquet preserve declared empty schemas. |
| Add narrowly scoped operators | `geographic_dataset_construction` constructs geometry from declared CRS84 coordinate or encoded geometry fields. `artifact_readback` checks published Parquet or GeoParquet against declared schema, key, cardinality and geometry constraints. A failed executed readback stays available as a diagnostic and blocks release. |
| Preserve scientific review | Export requires explicit artifact acceptance and acceptance of retained observations and their computational inputs. Normalization preserves the raw lineage while reviewing the normalized record. A revoked or absent source decision blocks release. Artifact-store inputs link downstream outputs to exact upstream artifacts. |
| Defer specialized methods | Scientific identity inference, acceptable date differences, independent field-to-row assembly without a reviewed key, release permission for sensitive geometry, and statistical claims all require additional evidence or a scientist’s decision. The controlled workflow used a stipulated exact key and reporting date. |

The general relationship contract in this increment uses declared associations
in historical bundles, proposed bindings in model drafts, verified or unresolved
key results in integration and readback, and accepted or rejected products in
lifecycle review. An independent, per-association adjudication ledger remains
open. Existing entity resolution, boundary crosswalk, vector containment,
intersection, and source reconciliation operators cover their documented
contracts. A join across different reporting periods, row-expanding joins,
arbitrary pivoting, and general field-to-row assembly require reviewed project
rules or an additional operator when a task demands them.

Each materialized record carries its observation and entity identifiers, value and unit, reference date and source contexts, evidence artifact IDs and hashes, fragment locators, and derivation data where applicable. Scope and provenance travel in persisted run records and immutable artifact references. Operator policies determine which columns flow into each final deliverable. The project package and intermediate artifacts retain the auditable links even when publication intentionally projects a smaller schema. Publication remains explicitly reviewed. See [the operator audit and limits](capability_expansion.md) and [the machine-readable registry inventory](capability_inventory.json).

## Training and Workbench

A historical episode can hold several named tables, geographic vectors and reports alongside its task input. Bundle files retain content fingerprints, role and authority; declared relationships can represent links or unresolved associations. The previous single-output format keeps its original identity. Preparation builds deterministic profiles. Reviewed selection bounds the exposure and separates development and holdout material. Composed formulation consumes only the selected schema and relationship subset, bound to the exposure receipt. See the [multi-product episode contract and migration notes](multi_product_episode_contract.md).

Workbench supports proposing an artifact graph from an observation draft, inspecting the graph and its dataset-view bindings, running eligible local-evidence workflows and reviewing observations, evidence lineage, generated artifacts and deliverables. It also supports local preparation and review of a historical product bundle in the Artifacts view. Historical schema and relationship transfer requires explicit authorization. The existing guided scientific route remains available for the single-output onboarding format. The Workbench local execution path uses the configured scientific evidence policy; discovery and multi-round execution still use the corresponding scientific interfaces. See the [Workbench walkthrough](browser_workbench_handoff.md).

## Verification and evaluation boundaries

The final Python suite passed 1,202 tests with 13 opt-in or platform skips.
All 43 JavaScript tests passed. The capability inventory matched the
registered contracts, and scoped type checks passed.

Workbench rendering was inspected at 1,280 and 390 CSS pixels with keyboard
focus visible, reduced motion enabled, and no horizontal page overflow. An
offline smoke run also exercised the normal scientific discovery entry point
with one selected fictional publisher report and reached the artifact review
gate with related products. This run used provider replay and an injected
reader.

| Evidence | Result |
| --- | --- |
| Supplied OASIS archive | Phase IV and V both prepared six episodes and 50 records with the same collection digest, `c47458e099379957a7fe029585c69707ce5d8298f76c454b03660de4e5fbb88e`. Existing school reconciliation, stadium citation correction and quarantine decisions remain in the curation record. Preparation verifies compatibility and structure. The archive’s open-world outputs keep their provisional status. [OASIS curation](oasis_episode_stage_ii_audit.md) |
| Controlled source-to-product benchmark | Manual, frozen repeat and injected formulation each scored 9/9. Seven displacement cases used fictional source documents, actual runtime extraction interfaces, in-process materialization, actual GeoParquet/Parquet, and a separate evaluator process. Included two supported links and four unresolved count associations. A group count appeared once. Empty products were typed. Two other cases used an OASIS-style venue observation and a fixed-input aggregation. Every benchmark run reached the human review gate. [Benchmark](../benchmarks/synthetic/source_to_related_products/README.md) |
| Live objective-only public displacement trial | Two bounded tool-free Codex calls produced a provisional observation package and a structured unresolved compositional response. The artifact stage required a reviewed binding between geometry, feature identity and source CRS, and between counts, reporting dates, scope and group or entity identity. The model also flagged assembly of separate observations into product rows. The trial produced no composed graph, external retrieval, spatial records, or scientific run. [Trial receipt](../benchmarks/prospective/displacement/phase-v/verification.json) |
| Live objective-only fictional station trial | One actual Codex call proposed two branches from one named observation dataset. The compiler checked the candidate, and the frozen graph ran against a fictional source using an injected extractor. After fixture-only review, it exported an evidence-linked Parquet observation and an independent profile of the same row. [Candidate](../benchmarks/synthetic/source_to_related_products/real-formulation/candidate.json) · [Live backend receipt](../benchmarks/synthetic/source_to_related_products/real-formulation/backend-receipt.json) |
| Independent scientific evaluation | Pending. Developer-authored fixtures and injected reasoning measure execution feasibility. The available sources do not provide an authorized adjudicated multi-product training corpus or evaluator-held comparable cases. |

Across the public trial, the backend reported 60,790 input tokens and 2,986 output tokens. The fictional formulation used 26,021 input and 290 output tokens. All three calls used `gpt-6.2-sol` via Codex CLI with native tools disabled. Scientific execution and human review in the fictional replay are separately exercised by a repository test. Reproducing the live calls requires explicit authorization and can return different proposals. The frozen candidate runs without live calls. See the [reproduction script](../scripts/run_composed_prospective.py).

To reproduce the bounded public trial from the repository root, run each
stage into a new directory with explicit transfer authorization.

```sh
python scripts/run_composed_prospective.py --authorize-public-source-transfer --destination runs/phase-v-observations observations benchmarks/prospective/displacement/intake.json
python scripts/run_composed_prospective.py --authorize-public-source-transfer --destination runs/phase-v-products artifacts runs/phase-v-observations/observation-package.json benchmarks/prospective/displacement/phase-v/artifact-brief.json
python -m pytest tests/integration/test_phase_v_real_formulation_replay.py -q
```

## Displacement training readiness

The Phase IV source review remains the record of actual available source material. UNICEF reports 18,055 people across 86 transitional camps as of 11 October 2026. Retain that as one scoped aggregate. The reviewed materials establish neither a camp roster behind that aggregate nor a verified correspondence to HOT’s shelter layer. Differences in wording across sources still require review of the population definition. The public inventory contains leads from Indonesia, Haiti, Vanuatu and Nepal. Those are prospective preparation packets, with release-safe geometry, record-level dates and linkage decisions outstanding. Phase V performed no additional live acquisition. See the [source review and preparation inventory](phase_iv_displacement_training_inventory.md).

## Answers to the Phase V assessment

1. **Composition.** Yes. One project package can compile and run source-backed observations, named dataset materialization, and a typed artifact graph with separately reviewed outputs.
2. **Added data handling.** The observation handoff, CRS84 construction and Parquet/GeoParquet readback close the execution gap. Harmonization, aggregation and publication gained stricter contracts and typed empty products.
3. **Reused capabilities.** Existing parsing, discovery and replay, evidence extraction, resolution, validation, declarative transformation, profiling, integration, aggregation, artifact storage and publication remain the core components.
4. **Intermediate products.** Typed named views are stored as scoped artifact references and supplied to graph ports. Empty views retain schemas for downstream use.
5. **Provenance.** Observations carry evidence and derivation lineage. Artifact references bind the exact upstream bytes, operator version and configuration. Review and export use persisted run scope and decisions.
6. **Training representation.** Yes. Episodes support multiple named products, source and role metadata, structural links and explicit unresolved relationships. Legacy paired outputs still load.
7. **Learning relationships.** The learner can propose output structures and bindings from bounded, selected schemas and relationships, with type checking and unresolved-decision reporting. Scientific relationship learning from genuine reviewed multi-product demonstrations remains unmeasured.
8. **OASIS compatibility.** Existing paired preparation preserves the original collection digest. The generalized runtime also executed the OASIS-style controlled case. Comparative prospective OASIS performance remains to be measured.
9. **Displacement execution.** Controlled source documents generated related spatial and population products inside the actual runtime. The live public workflow is blocked on additional scoped bindings and scientific review.
10. **Learned, specified and engineered behavior.** The live public model proposed observation fields and surfaced open linkage decisions. The exact locator/date rule, disclosure scope and group-count retention were specified in the fictional cases. Materialization, joins, cardinality and release checks were engineered and tested.
11. **Generality of mechanism.** All three controlled configurations use the same typed artifact formulation interface, compiler infrastructure and runtime. One fictional workflow also used actual Codex formulation. These results demonstrate composability across shapes.
12. **Available genuine material.** There are six OASIS historical draft episodes with linked candidate evidence, plus the public displacement source inventory and candidate case packets. Their scientific and evaluation-readiness states are recorded separately.
13. **Human decisions.** Review source-to-entity linkage, scientific and temporal compatibility, count scope, geographic accuracy and permission to release locations. Curate corrections and contrasts, reconcile OASIS run-specific assumptions, and entrust holdout materials to an evaluator.
14. **End-to-end evidence.** The benchmark produced real draft artifacts from controlled sources and passed a separately sealed scorer. The code-review regressions exercise budget propagation, prerequisite observation review and structural release blocking. The live fictional graph was separately frozen, executed, reviewed and read back.
15. **Unknowns.** Generalization to independent projects, learning advantage over objective-only baselines, the amount of supervision needed, and scientific correctness on ambiguous real sources require independent evaluation. Full artifact composition after multi-round discovery also remains outside this phase’s verified execution path.
