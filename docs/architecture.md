# HIKARI Architecture

## Scientific validation and formal evaluation boundary

The compiler and application treat validation allowances, recorded evidence, internally supported drafts, independently assessed observations and product release as separate contracts. The two application checks reuse the same reasoning, evidence, validation, artifact and persistence infrastructure. Live discovery records selected candidates separately from retrieved sources. Spatial resolution can explicitly admit a qualified point reference, with geometry and temporal scope preserved in the review record. See the [readiness behavior audit](../benchmarks/formal_evaluation_readiness/configuration-behavior-matrix.json).

Objective-driven formulation and demonstration adaptation use the same versioned typed formula specifications and binding validation when an investigator supplies catalog authority. Bindings remain provisional, and automatic execution still requires the scoped task, sourced argument values, and review controls.

Opt-in composed formulation can obtain an observation package and a separate typed partial artifact graph with explicit omitted deliverables. Each stage retains its own validation and diagnostics. The extraction prompt keeps untranslated source text in its original fragment and includes a secondary language view only when interpretation or translation adds information. [Formal functional evaluation](../benchmarks/formal_functional_evaluation/06_report_ready/final-assessment.md)

## Status key

- **Implemented:** present in the repository and covered by tests.
- **Tested live:** exercised against the installed external runtime.
- **Proposed:** part of the research design, not yet implemented.
- **Deferred:** deliberately outside the first substrate increment.

The [scientific working-state architecture](scientific_working_state.md) describes how the approved package, scientific observations, and operational receipts remain distinct during multi-round collection. It also describes the compiled approval report and the optional reasoning-assisted strategy.

[ADR 0007](architecture_decisions/0007-reviewed-induction.md) describes task-specific methods and domain research, bounded search comparison, candidate compilation, and fresh critique before scientific approval in guided induction.

The [capability expansion report](capability_expansion.md#implemented-architecture) describes the typed artifact-workflow path, how it shares the persistent runtime with the observation path, and where the two can exchange reviewed data. The [capability inventory](capability_inventory.json) records the registered operations and their verification status.

The [Phase VIII continuity report](phase_viii_continuity.md) describes how
compiled artifact steps receive both scoped observation views and declared
scientific references. The [Phase VIII assessment](phase_viii_scientific_assessment.md)
records configuration repair, authoritative formula binding and the evidence
reached by the real scientific runs.

## Implemented substrate

```text
Validated ProjectPackage
          │
          ▼
AgentDefinition + ReasoningRequest ──► ExecutionEngine
          │                                 │
          │                      permission/budget boundary
          │                                 │
          ▼                                 ▼
MockReasoningBackend ◄──────── ReasoningBackend ────────► CodexCliBackend
          │                                 │
          └──────────► ReasoningResult ◄────┘
                              │
                              ▼
                  run manifest + JSONL events

SourceArtifact ─► EvidenceFragment ─► Observation ─► Derivation lineage
       │
       └──── content-addressed bytes + SQLite metadata
```

The implementation is deliberately small and synchronous. The generalized source contains no PDT or OASIS scientific logic. Project semantics live in validated project packages.

## Inventory quality and coverage

The inventory CLI exposes two entry points around the existing research runtime.
`inventory audit` reconciles an external sample against observations in a saved
scientific run. It reads review events and citation lineage from the existing
repositories and emits a separate comparison report. Identifiers, units and
comparisons are configured per audit. Findings never write back to a baseline.

`inventory plan` ranks deficits from eligible and labeled counts. `inventory brief`
binds a selected area and attribute to the existing discovery and acquisition
providers, excludes configured holdings before retrieval, and preserves document
artifacts and fragment locations. An import boundary accepts established source,
holdings and endpoint-probe JSON shapes, with no runtime dependency on another
project. The coverage summary is the boundary for large warehouses. Package
execution and the browser workbench currently use their existing entry points.

## Scientific intent and guided intake

The browser offers detected historical pairs as a single local selection. It
uses the existing pair and transfer-eligibility endpoints, then presents a
separate authorization for assessment. Individual files remain configurable
under Files and permissions.

The browser renders intake as a conversation derived from saved assessments,
open issues, and scientist responses. It presents one required decision at a
time. Previous prompts are recovered from intake revisions. The chat uses the
existing response and authorization endpoints.

The project library indexes persisted browser candidates across workflow scopes.
It opens the newest saved output for each project. Archiving marks the project
metadata and leaves the candidate and run records accessible by their IDs.

`Elicitation` persists versioned intent, resources, assessments and scientist
responses in SQLite. A `ScientificTaskBrief` enters the existing initialization
service and links to the resulting package and knowledge ledger. The compiler
keeps responsibility for executable capabilities. The browser maintains
separate workflow scopes and versioned shared project conventions. See the
[scientific intent architecture and capability audit](scientific_intent.md).

Folder intake keeps relative source paths and associates historical pairs
within task folders. The local workbench groups the inventory by path and sends
explicit resource IDs for versioned bulk eligibility changes. The model assessment
processes up to 60 new eligible previews per reasoning call within a separately
authorized assessment, preserving earlier per-file recommendations. User-selected
roles take precedence.
The material review validates selected historical pairs before browser reasoning,
using the same validators as guided build and reporting original source paths.
Eligible unclassified files can be assessed before the scientist confirms a
historical pair or provides an objective for feasibility and drafting.
Transfer withdrawal invalidates derived current intake state when the material was
used. Browser approvals and execution check the resulting scope revision.
Eligible primary and supporting recommendations can supply excerpts to guided
formulation and demonstration adaptation. Evaluation and operational partitions
stay outside reasoning requests.

Before a guided build, the tool-free reasoning backend proposes a pilot sequence.
A deterministic verifier checks it against the compiler order, capability catalog,
artifact contracts, authorization scope, and the brief's scientific gates.
Compiled, operator-assisted, and blocked routes use the same saved report.

## Implemented Phase II adaptation path

The proposal contract now includes a bounded subset of the existing declarative operators and typed value constraints. A trusted assembler connects each supported proposal to a package rule, its ledger assertion, and a runtime consumer. Unsupported dependencies or predicates remain unresolved. A linked rule needs explicit scientific confirmation for recurring execution. The workbench records confirmation or an unresolved decision in a child version and displays observed rule use in the corresponding run record.

```text
paired input.json + output.csv + optional context/evidence
                         │
                         ▼
      preservation + deterministic profiles + sampling
                         │
          adaptation partition gate + secret redaction
                         │
                         ▼
       bounded Codex AdaptationProposal (no tools)
                         │
                         ▼
       trusted local assembly and contract validation
            ┌──────────┼──────────┐
            ▼          ▼          ▼
       knowledge     candidate     adaptation
         ledger       package        report
```

The adapter compares historical configurations, supplies only bounded representative output records, and keeps extraction/abstraction/induction origins distinct. Codex does not emit an executable package directly. HIKARI derives the output schema deterministically, validates demonstration references, applies stable identifiers, records unavailable capabilities as gaps, and marks learned policy as requiring confirmation. Development and holdout partitions are rejected before reasoning.

Deterministic controlled-evidence parsing is implemented for UTF-8 text, visible HTML text, CSV cells, and JSON scalar values. Fragments retain character spans, sections/JSON pointers, or table row/column coordinates. PDF is explicitly unsupported rather than silently treated as complete.

`ExperimentalManifest` rejects a group identifier shared across partitions and creates runtime views that omit every reference-output path. This is an isolation contract, not yet an OS sandbox or complete experimental runner.

### Runtime boundaries

`ReasoningBackend` accepts a frozen top-level `ReasoningRequest` and returns a `ReasoningResult`. The engine makes independent defensive snapshots before invocation and revalidates successful output against the original schema, so a backend cannot bypass validation by mutating nested dictionaries. Both the deterministic mock and the Codex CLI adapter use the same local JSON Schema validator.

A Codex result succeeds only when external transfer is explicitly authorized, native shell/browser/app/plugin tool surfaces are disabled by CLI feature flags, the subprocess exits successfully, JSONL includes `turn.completed`, the final-message file contains a JSON object, and the object passes local validation. The run records the observed CLI version, backend configuration, a redacted diagnostic fingerprint, and reported usage. The model remains explicitly marked unpinned when the CLI default is used.

`ExecutionEngine` currently runs one bounded reasoning operation. It checks requested tools against both the agent allowlist and the explicit registry, rejects capabilities not present in the runtime implementation set, applies agent instructions and completion criteria, and intersects agent/request budgets before backend invocation. A new run ID cannot reuse an existing execution record. Backend exceptions become terminal failed records. Every run records the effective request, agent, result, atomic manifest, and append-only observable events.

### Evidence boundaries

Retrieved content is untrusted data. `ArtifactStore` hashes bytes with SHA-256, stores one immutable content object per digest, and records every acquisition as a distinct source-artifact row in SQLite so identical content from different URIs retains both provenance records. Project-extensible Pydantic objects represent fragments, entities, claims, observations, derivations, review decisions, and collection tasks. Lineage traversal requires observation and fragment mappings and returns source-artifact identifiers as well as observation/derivation identifiers.

### Project boundary

`ProjectPackage` contains project identity, ontology, output schema, knowledge rules with epistemic status, agent definitions, workflow metadata, unresolved questions, and demonstration references. Stable digests make package content identifiable and comparable.

## Implemented Phase III services

The Phase III branch now includes a package-to-workflow compiler; persistent,
resumable workflow execution; transactional scientific records; restricted
transformations and derivations; entity and controlled spatial resolution;
layered validation and abstention; immutable review, export, and package lifecycle
services; isolated treatment evaluation; bounded package refinement; local, replay,
explicitly authorized Codex native-web and credential-gated Firecrawl acquisition;
deterministic project-guided discovery;
and explicit coverage assessment with bounded follow-up collection.

Coverage objectives are package data. The compiler serializes them into a typed
`coverage_assessment` operation, while the coverage service distinguishes draft
from reviewed coverage and emits targeted gaps for missing entities, attributes,
evidence, source diversity, geography, time, derivation inputs, conflicts, and
minimum supported observations. The collection loop owns budgets and stopping;
the application layer supplies the approved acquisition callback. Dynamic workflow
graph mutation is deliberately avoided at this layer.

`ResearchApplication` now joins these services into local and replay execution
paths, persists immutable run resources for restart, and exposes review and export.
The localhost Streamlit workbench is a thin layer over those services. A complete
synthetic operator run used actual Codex adaptation and extraction, reached a human
review gate, accepted six fields, and exported one schema-valid record with
provenance. This verifies end-to-end integration, not real scientific performance.

The compiler verifies every required capability against the registry and inserts
missing required operations into the workflow. Integration tests execute all
registered generalized capabilities, preventing a capability from being labeled
implemented while lacking a runtime handler. Discovery and acquisition may occur
before controlled execution; their workflow handlers preserve and audit supplied or
preacquired evidence without falsely relabeling it as live retrieval.

Model-returned composite records are split into field observations only when fields
match the validated package output schema. This keeps downstream review and export
project-configurable while preserving the original fragment citation on every split
observation.

## Implemented Phase IV paths

Phase IV adds one convergent initialization boundary:

```text
historical demonstrations ─┐
scientific objective ──────┼─► ProjectInitializationService
optional context/material ─┘             │
                                         ▼
                         package + knowledge ledger + questions
                                         │
                     clarification / supervised pilot / review
                                         │
                                         ▼
                            reviewed paired demonstrations
```

The objective formulation call is bounded, receives no tools, and returns a strict typed
proposal. Trusted local code assembles the package and marks model-prior methodology
tentative. Clarification creates an immutable child package. Human-reviewed pilots re-enter
the existing demonstration contract; unreviewed outputs cannot become reference outputs.
Demonstration-led adaptation can also retain an uncited method as a tentative
ledger proposal with an unresolved package rule. The linked method remains
reviewable under the existing provisional execution and confirmation gates.

`MultiRoundCollectionCoordinator` owns durable replay collection state. Each round discovers
and acquires authorized artifacts, calls the existing scientific execution application,
persists resulting evidence and observations, calculates aggregate coverage, creates targeted
follow-up objectives, and records budget or no-new-information stopping. Restart resumes from
the stored round without duplicating previously persisted scientific records.

### Vector spatial coverage planning

An optional `coverage_objective.spatial_policy` is the sole authority for spatial collection
bounds. The policy contains a WGS84 study polygon, metre-based projected EPSG analysis CRS, metric square
cell size, cell-count guard, per-cell observation threshold, optional nearest-observation
distance threshold, priority zones, review-state rule, and epistemic status. Package validation
requires both `spatial_coverage_planning` and `coverage_assessment`. Tentative model-prior
policies remain tentative and require experimental approval; evidence text cannot modify the
study area or create runtime operations.

`SpatialCoveragePlanner` validates the polygon, rejects antimeridian-crossing and polar areas,
projects the boundary with pyproj, generates clipped Shapely vector cells, assigns eligible
point observations conservatively, calculates threshold/distance status, and emits stable
policy, report, cell, and gap identifiers. Cell priority combines the observation deficit,
distance gap, and package-defined priority-zone weight; missing-observation deficits always rank
ahead of distance-only gaps. The compiler schedules this
deterministic operation after scientific validation and before aggregate coverage assessment.
No reasoning call or external tool is involved.

The collection coordinator recalculates coverage from all persisted eligible observations at
the end of each round. A selected spatial gap becomes a closed typed discovery target containing
only the approved cell identifier, centroid, WGS84 bounds, provider-readable bounds label, and
required attributes. On start or
resume the coordinator regenerates the package grid and rejects any target that does not match
an approved cell exactly. Reports and round objectives live in durable collection state, so
restart preserves identifiers and prevents completed acquisition from being repeated.

The engine performs vector polygon validation, CRS transformation, grid intersection,
point-in-cell assignment, centroid/bounds calculation, distance measurement, and priority-zone
intersection. It does not implement raster analysis, terrain or route accessibility, external
geocoding, boundary-version reconciliation, antimeridian wrapping, or polar grids. A completed
cell grid measures compliance with the declared sampling rule only; it is not evidence of
representativeness, authority, lack of bias, or scientific completeness.

`CodexWebSearchProvider` is a separate acquisition adapter, not an expansion of ordinary
runtime reasoning permissions. It starts an ephemeral, read-only Codex CLI session with native
web search enabled while shell, code mode, browser automation, apps, and plugins remain disabled.
Search and retrieval enforce public HTTP(S) targets, optional domain allowlists, sensitive-query
screening, cumulative budgets, caching, and redacted observable event metadata. Search candidates
are live source discovery results. Retrieval is explicitly labelled
`model_mediated_provisional`; it preserves citations and completeness statements but is not a
byte-exact webpage snapshot. Firecrawl remains a distinct provider and experiment treatment.

## Dependency posture

The default local browser workbench uses Starlette and Uvicorn with separate HTML, CSS, and
JavaScript assets. Its SQLite job records track browser-requested builds and runs separately
from HIKARI's scientific state. The workbench uses the project package to render the task form
and uses the existing initialization, lifecycle, collection, evidence, and export services.
The server binds to loopback and checks allowed host names and request origins before mutation.
On quit, the browser server records queued and running jobs as interrupted, cancels
queued work, stops owned provider processes, and releases its workspace lock on exit.
The workflow diagram uses the verified intake feasibility report as a read-only view of
proposed dependencies, capability gaps, and review boundaries. It loads from local workbench
assets and does not compile or execute the proposal.
The separate Workflows tab lists active approvals across project scopes. Its run preview
compiles the approved package without scientific execution. During a run the view polls
the browser job and the persisted operation graph, so the highlighted step follows the
scheduled handler. The browser job retains the package and evidence route for reloads,
and scientific results and review remain tied to the original workflow run.
New browser launches use the Codex web discovery route and send task settings without
evidence files. CLI and programmatic callers can still use fixed evidence or replay for
controlled comparisons. A package's approved route and transfer authorization govern
execution separately.

The browser derives example coverage from validated, deduplicated historical JSON/CSV
pairs. It profiles observed categorical inputs, output rows, source fields, and recorded
review labels. A scientist can adjust the suggested scope fields before drafting. Guided
adaptation saves the selected combinations with their demonstration identifiers and
requires the caller to supply those fields. The compiler and discovery entry points
validate the combination before execution. Linked source and review previews use the
current eligible material selection and the existing redaction and transfer boundaries.

The guided workspace opens in Chat. Learning materials, Output fields, and
Workflow each have a separate tab. The first
reply describes the suggested example pairs and context files from filenames
and roles. The scientist can change the proposed selection before authorizing
assessment in chat. The assessment records file-linked observations separately
from hypotheses about the historical process. The browser first invites feedback
on this interpretation. A saved chat reply opens the required question queue,
which counts outstanding decisions and shows one at a time. Attachment requests
linked to the current decision appear with its answer options.
For later uploads, the browser compares the current file inventory with the last
recorded assessment. It offers the new local files in Chat and uses the existing
eligibility and assessment actions after explicit approval. A re-review message
is held in the browser until the scientist authorizes the selected files.
An invalid optional output-field
proposal is omitted if the rest of the assessment validates. Output fields still
require their own validation and review. Chat can record an explicit answer and respond to
a follow-up in one turn. A reviewed objective edit updates the intake revision
and invalidates feasibility that depended on the previous objective.
The guided workspace uses persisted intake and package state to show the next
decision, the proposed workflow graph, and run progress. Chat links to the
relevant review tab. The Workflow tab contains plan and approval, runs, and
artifacts. The scientist can plan web discovery before feasibility
planning. A route edit can rewire an existing source entry and run the feasibility
verifier locally. Stage chat proposes typed draft edits under a revision check.
A file-role suggestion matching the current role is omitted. The local apply action uses
the normal intake mutations and records the accepted turn in the intake history.
Chat can stage a complete replacement of the current plan. The verifier checks its
capabilities and dependencies before the scientist can use it. Applying the revision
updates the feasibility basis so a previously compiled draft requires rebuilding.
Guided assembly omits generated calculation capabilities that the verified
plan did not request when the package contains no executable calculations.
Preparation can correct an older affected draft locally against its current
feasibility report and preserve the original as its parent.
An unsuccessful preparation keeps the current feasibility report visible in Chat.
A new preparation uses the updated intake or sends a scientist-requested plan
revision with the prior report's findings. Live-pilot prerequisites participate
in the same question queue as other required scientific decisions.
The combined approval and launch requires the current compiled review digest, a
demonstrated task scope, and explicit execution authorization. A discovery pilot
uses the existing collection coordinator under a persisted review digest, counting
unit, target, evidence route, and total budget. The coordinator checks accumulated
coverage, advances from unresolved gaps, and stops at the target, exhaustion, or
a limit. The browser shows the planned case, operations, conditional return to
discovery, and stop conditions before launch. It retains reviewable work from each
round. Saving completes each analyst gate and uses the existing package approval
lifecycle. A scientist can accept a numerical shortfall when policy requirements
are satisfied and at least one cited result was accepted.

The Output fields stage confirms a scientist-reviewed measurement vocabulary and
the desired export columns before planning. A validated chat edit saves a revised
draft in the intake history. The scientist reviews its mappings and proposed scope
exclusions before either enters planning. The confirmed mappings project each
historical output to the selected measurements, a historical entity label when
provided, and source references. The package uses the selected measurement schema
during extraction. The exporter generates identity and source columns from
resolved observations and archived fragment locators.

The implemented runtime uses Python 3.12, Pydantic, JSON Schema, PyYAML, SQLite from the standard library, pypdf, Pint, Shapely, pyproj, and the locally installed Codex CLI. The orchestration layer is custom. Shapely package metadata declares BSD-3-Clause and pyproj declares MIT; they provide the native vector geometry and CRS operations respectively. Codex native search uses the existing authenticated CLI and does not require a Firecrawl key. Firecrawl v2 remains an optional credential-gated HTTP provider rather than a required runtime dependency. No external agent framework or graph database is required.

## Multilingual evidence processing

Multilingual processing is an explicit pair of generalized capabilities between acquisition
and extraction: `language_identification` and `evidence_translation`. A project package may
declare its working and output languages, expected source languages, allowed routes, glossary,
protected terms, budgets, ambiguity policy, and unsupported-language behavior. The compiler
orders identification and translation ahead of extraction and does not accept model paths or
executables from learned package content.

The local implementation uses Lingua for identification and a provider interface whose first
adapter is CTranslate2. It supports legacy SentencePiece language-pair artifacts and a pinned
M2M-100 418M many-to-many strategy with exact language-code mapping, target-language prefixes,
bounded segmentation, and deterministic reassembly. Model installation is an operator action,
never a workflow action. The installer displays resource estimates, requires explicit
authorization, downloads only allowlisted files from an immutable revision, converts in a
temporary directory, atomically activates a complete model, and records a directory digest.
Ordinary launches perform local manifest/digest verification and never contact Hugging Face.

For each source fragment, HIKARI preserves four distinct layers: original evidence, detector
output, literal translation, and optional bounded terminology interpretation. The original is
the citation authority. Literal text is never overwritten by interpretation. Deterministic
checks cover numbers, dates, coordinates, URLs, units, identifiers, and protected terms. Batch
records commit transactionally before extraction, and observations retain translation and
interpretation identifiers in lineage. Unsupported routes abstain or fail by package policy;
preservation failures and ambiguous interpretations require review.

## Document intelligence and geocoding

Document intelligence remains below scientific interpretation: strict decoding, delimited
tables, Calamine-backed workbooks, pypdf text, pdfplumber layout candidates, and optional
OCR-derived PDFs all emit located evidence while preserving original bytes. No document parser
may grant instructions or tool authority.

Geocoding is an explicit provider boundary beside spatial resolution. Canonical cached forward
and reverse requests produce reviewable WGS84 candidates with provider identifiers, attribution,
and ambiguity state. The Nominatim adapter owns HTTPS/host checks and public-service limits;
project reasoning cannot change the endpoint, authorize transfer, or promote a candidate.

An approved package can bind a validated text attribute to a bounded forward-geocoding
operation after scientific validation. The application uses the configured provider and records
candidate scope assessments, provider provenance, and review status in the existing resolution
repository. Candidate coordinates remain separate from observation coordinates. An optional
provider cascade stops on authorization denial.

### Source verification and repeated discovery

Adaptation and formulation share a typed proposal for exact quotations, entity evidence
alternatives, search probes, and location assessment. Trusted assembly checks output
attributes and adds capability dependencies before assembling the candidate package.
The knowledge ledger preserves model-proposed configuration and rationale as tentative.
The lifecycle and provider boundaries govern supervised execution and external transfers.

Direct HTTP retrieval archives the exact response from an explicitly allowed public host
and reuses the document parsers and artifact store. Quote checks compare a submitted
excerpt and an optional literal value against cited original fragments. They run as part
of deterministic scientific validation and enforce the package's acceptance requirements.

Project-authored query templates make discovery attempts visible in collection status.
The coordinator persists completed probes and consumed budgets even when a later provider
operation fails, and resumes eligible collections with unattempted queries. An optional
entity coverage policy describes alternative groups of supported attributes. Coverage
assessment sends gaps from the closest group to the existing follow-up objective builder.

The discovery service also retries its default query variants when a response is empty
or no lead passes relevance screening. Optional terminology scouting requests short,
sourced phrases from the first search response. HIKARI checks each phrase against its
cited candidate title or snippet and prioritizes scoped queries using eligible local
equivalents. The local terms inform relevance screening for those queries. It records
query origins, screening outcomes, and term provenance. Search and retrieval use the same
provider budget, with a request reserved for retrieval.

An approved recurring collection can opt in to Table-as-Search. Each round projects
task-scoped observations into a persistent table keyed by entity and workflow field.
The approved coverage requirements determine which cells control completion. The
collector uses cited public names and location qualifiers to target a missing field,
and keeps the identity anchored when applying local terminology. It tracks attempted
queries and already acquired URIs across rounds. A round advances the table when it
adds a grounded identity, supports a new field, or adds corroboration toward a required
threshold. Unproductive targets yield to other outstanding gaps. Required-cell
completion, lack of further progress, unresolved identity, and budget exhaustion are
recorded separately. Individual observations retain their normal review lifecycle.

Scientist-confirmed required and optional measurement roles become the recurring
workflow's coverage policy. A run can set a quota for distinct rows with all required
cells supported. It prioritizes filling gaps in known entities and broadens scoped
discovery when those opportunities run out and the quota is still open. The stored
run preserves the target, completed-row count, remaining shortfall, and stop reason.

The comparison evaluator checks citations against each treatment's evidence and uses
evaluator-owned reference annotations for claim support. Reference annotations stay outside
the treatment request. Reports identify observations whose support remains unassessed.

Deterministic fake providers verify orchestration without claiming language quality. The local
int8 model was opt-in verified on 2026-11-26 for Spanish, Russian, and Arabic to English plus
English to French. All smoke-case preservation checks passed; this does not establish semantic
quality across the model's 100 languages or scientific fitness for use.
