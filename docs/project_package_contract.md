# Project Package Contract

## Purpose

A project package is the portable boundary between project adaptation and the generalized framework. It externalizes project-specific scientific knowledge so that generalized source code remains unchanged.

## Implemented minimum contract

The current single-file JSON/YAML package contains:

- semantic version, stable project identifier, name, and objective;
- required generalized capabilities;
- a project ontology payload;
- a Draft 2020-12 output schema;
- knowledge rules with epistemic status and supporting demonstrations;
- validated agent definitions;
- workflow metadata;
- unresolved questions and competing hypotheses;
- demonstration identifiers and extension metadata.
- project invariants, typed task variables, and conditional requirements;
- knowledge-ledger references and explicit generalized-capability gaps.
- optional typed declarative rules using a closed transformation and derivation operator vocabulary.
- optional `scientific_formulas` and `formula_bindings`. The reviewed catalog
  declares equations, units, applicability and allowed argument authorities.
  Adaptation can select bindings. The runtime applies the typed catalog
  deterministically and records either the original operand lineage or the
  reason for abstention. [Formula contract](phase_viii_formula.md)
- optional `collection_policy` with `max_rounds` from 2 to 4 and `max_requests` from 4 to 10 for complete-row discovery. The policy requires existing discovery, acquisition, and required coverage fields. A run supplies its distinct-entity row quota. The collection controller owns repeated searches and stopping.
- optional `regional_discovery_policy` with up to eight distinct reviewed place profiles. Each records its language, search terms, and preferred publisher domains. Multiple places require binding to a declared required string task parameter. Discovery and acquisition must be available, and explicit scientific coverage limits still apply. A run with an unresearched place is rejected before spending acquisition requests.
- an optional typed language policy defining working/output languages, expected sources,
  approved routes, translation scope and budgets, glossary, protected terms, ambiguity review,
  unsupported-language behavior, and epistemic status.

Supported rule states additionally include `experimentally_supported` and `contradicted`. Demonstration-supported, tentative, and conflicting rules must retain at least one supporting demonstration identifier. The richer scientific knowledge ledger separately records origin, contradictory examples, alternative interpretations, confirmation requirements, revision history, and associated package versions.

The guided induction review is stored in `extensions.induction_design_review`. It records methods modules, stage-specific acceptance checks, attempt receipts, the compiled review of each version, and the final reviewed-package digest. Blocked and stale reviews prevent guided approval. A ready review still requires explicit scientific approval. Existing packages without the extension retain their original approval contract and digest.

The journal also preserves the authorized research scope, returned source fingerprints, cited excerpts, comparative limits and outcomes, and a parent digest for research-only refreshes. A refresh may add or update a regional profile for the same scientific brief and task binding. The draft retains the prior scientific method and enters the ordinary approval lifecycle. A preferred publisher guides ranking and does not broaden the runtime provider's permissions.

The single-pass adapter produces a strict intermediate proposal. Trusted HIKARI code, rather than the reasoning model, derives and validates the executable package. Known but unimplemented requirements can remain declared while agent execution is limited to implemented capabilities; both conditions are visible in the adaptation report. Unknown requirements become capability gaps and cannot be smuggled into the controlled capability vocabulary.

## Demonstrated task scope

Guided demonstration and hybrid drafts can include `extensions.demonstration_scope`.
Its ordered `fields` contains one or two required categorical task input names. Each
entry in `cases` contains the observed `values` in field order and the supporting
`demonstration_ids`. The compiler checks the complete tuple. The run form asks for
its values explicitly, including a field with a single observed value. The scope
describes observed task inputs. Scientific rules and their authority are tracked
separately in the knowledge ledger and package review.

A guided package records the planned evidence route in the
`extensions.scientific_intent.pre_induction_proposal.evidence_mode` field. Browser
runs use it as a preferred route when the approved package allows it. The guided
proposal launch binds the route to the current compiled review and starts one
run. A live proposal can execute web discovery in a bounded pilot when the operator
authorizes that search at launch. Scientific assumptions that require fixed
evidence still restrict the pilot to supplied or replay evidence.

Guided observation packages can also contain `extensions.output_design`. It
records the selected measurement names and scalar types, historical column
mappings, an optional resolved entity identifier column, and per-measurement
source columns. The package's `output_schema` describes extracted measurements.
Chat revisions to the design remain in intake until the scientist confirms the
fields and any scope exclusions.
The objective in a new package reflects the intake wording used for its
reviewed brief. An accepted chat edit changes the intake objective and requires
new feasibility and a new draft before that version can be approved.
The export projection adds the agreed identity and source columns. For a
confirmed design, each exported row keeps one observation and its own references
to source URIs and archived fragment locators. Repeated measurements at one
entity can share the same entity identifier.

## Reusable collection and review policies

`induced_scientific_rules` links tentative scientific assertions to an executable `declarative_rules` entry or a validation constraint. Packages with pending scientific confirmation are restricted to experimental pilots. Scientific confirmation creates a new version. Review of an observation remains part of the observation's history. Older packages omit the new empty fields when serialized so their digests remain stable.

A method proposal without a demonstration citation remains tentative in the
scientific ledger and unresolved in the package. Its binding remains available
for scientist review. Confirmation changes its authority through the existing
review process and preserves its recorded evidence references.

A descriptive conditional requirement can carry an evaluated predicate for inspection. The compiler reports it as enforced only when its linked executable rule is present, its condition matches, and the relevant authority requirements are met. Bound conditions use native values compatible with the declared task-variable types.

- `search_probe_policy.query_templates` accepts ordered query templates with the
  placeholders `{terminology}`, `{geography}`, `{temporal}`, and `{attributes}`.
  Declare `information_discovery` and `information_acquisition` to use this policy.
  Collection rounds persist completed queries, including those that yield no usable source.
- `coverage_objective.entity_evidence_alternatives` accepts alternative lists of required
  attributes. Each entity needs one complete list. The existing evidence and source-family
  thresholds apply to the supported records for each attribute. When no list is complete,
  follow-up targets the missing attributes of the closest one. Package order breaks ties.
- `validation_policy.quote_requirements` accepts entries with `attribute_id` and an optional
  `require_literal_value` flag. Declare `scientific_validation` to use this policy. A human
  can review the exact original excerpt before acceptance. Quote-only mode supports values
  normalized from a different source representation.
- `location_resolution_policy` takes `query_attribute`, `scope`, and `max_lookups` (1 to 10).
  Declare `geocoding`, `evidence_extraction`, and `scientific_validation`. Scope can include
  country code, locality, locality aliases, postal code, entity name, and minimum precision.
  The operator supplies an authorized provider. Candidate assessments remain in review.

New policies are optional. Existing packages keep their previous digest and default behavior.

Demonstration-driven adaptation and objective-driven formulation can propose these settings
through an optional typed `research_policies` response. HIKARI checks the referenced
output attributes, derives required capabilities, and records the proposed configuration
and rationale in a tentative knowledge-ledger assertion. Demonstration references must
identify supplied adaptation examples. Formulation proposals link to the scientist's
objective. Hybrid onboarding retains proposals from both paths in the ledger and prefers
the demonstration-derived configuration when both paths propose the same policy type.
Selected policies must refer to fields in the hybrid package's historical output schema.

Review the proposed policies before approving the package for supervised experimentation.
Approval leaves each assertion's epistemic status intact. Geocoding still requires a
configured provider, an operator authorization, and a lookup budget. Search probes use
the separately selected acquisition provider and its authorization and budgets.
Optional local terminology scouting is a runtime discovery setting. It can change
search language and lexical screening within the supplied scope. Scientific acceptance
rules and package digests remain tied to the approved package.

Table-as-Search is an opt-in collection setting. Its rows are scientific entities and
its columns come from the package's output fields and declared coverage requirements.
`coverage_objective.required_attributes` applies to every in-scope row.
`entity_evidence_alternatives` adds one eligible group of evidence fields per row, and
`required_entities` restricts the rows when present. Only approved package versions
can govern recurring collection through the browser and CLI. Search table snapshots
retain evidence and observation references and leave scientific review to the existing
observation workflow.

Guided output fields can explicitly declare `required: true` or `required: false`.
During package creation, these choices update coverage requirements. Optional fields
remain in the output schema for opportunistic extraction. Legacy field definitions
without a role preserve the existing workflow policy. Scientific review and export
can still work with individual supported observations from an incomplete row. A row
quota is a task-run setting and does not change the approved package digest.

Packages may only declare identifiers from HIKARI's controlled foundational-capability vocabulary, and agents may only reference capabilities declared by their package. At execution time, the engine separately rejects an agent capability that is known but not yet implemented by that runtime. Packages declare a contract version and an independent project-package version. They receive a canonical SHA-256 content digest; comparisons report changed top-level sections. JSON and YAML loading are implemented.

Declarative rules cannot contain Python, shell commands, or arbitrary expressions. The trusted rule engine supports explicit type, unit, date, category, text, and identifier normalization; missing-value coalescing; allowlisted arithmetic; weighted combinations; and aggregations. It uses Pint for dimensional validation and retains package-declared output-unit labels, input values, units, assumptions, evidence fragments, rule version, and observation dependencies. Missing inputs do not produce a value. Dimensional mismatches and division by zero fail explicitly. Pint 0.26.x is used under its BSD-3-Clause license; see the [official package record](https://pypi.org/project/Pint/).

A language policy requires both multilingual capability identifiers. Adaptation and formulation
may propose languages, routes, and terminology, but cannot select provider executables, local
model paths, downloads, or tool permissions. Demonstration-supported policies retain their
support status; objective-only model proposals remain tentative. Provider/model availability is
validated independently at execution time.

## Spatial coverage policy

A package may configure deterministic vector spatial sampling through
`coverage_objective.spatial_policy`. This is an exact minimal package example accepted by the
current contract:

```json
{
  "contract_version": "1.0.0",
  "package_version": "0.1.0",
  "project_id": "regional-monitoring",
  "name": "Regional monitoring",
  "objective": "Collect supported measurements across the declared study area.",
  "required_capabilities": [
    "evidence_extraction",
    "spatial_coverage_planning",
    "coverage_assessment"
  ],
  "ontology": {
    "entity_types": ["station"],
    "attributes": ["measurement"]
  },
  "output_schema": {
    "type": "object",
    "properties": {}
  },
  "agents": [
    {
      "agent_id": "extractor",
      "purpose": "Extract supported station measurements.",
      "instructions": "Use supplied evidence and preserve coordinates.",
      "capabilities": ["evidence_extraction"],
      "completion_criteria": ["Return cited observations or abstain."]
    }
  ],
  "coverage_objective": {
    "required_attributes": ["measurement"],
    "minimum_supported_observations": 1,
    "spatial_policy": {
      "policy_id": "regional-grid",
      "version": "1.0.0",
      "study_area": {
        "polygon_id": "study-area",
        "vertices": [
          {"latitude": 0.0, "longitude": 0.0},
          {"latitude": 0.0, "longitude": 2.0},
          {"latitude": 2.0, "longitude": 2.0},
          {"latitude": 2.0, "longitude": 0.0}
        ],
        "crs": "EPSG:4326"
      },
      "analysis_crs": "EPSG:6933",
      "cell_size_m": 100000.0,
      "max_cells": 100,
      "minimum_supported_observations_per_cell": 1,
      "maximum_distance_to_supported_observation_m": 150000.0,
      "priority_zones": [],
      "count_reviewed_only": false,
      "knowledge_status": "explicitly_provided"
    }
  }
}
```

Omitted fields use their declared defaults. `analysis_crs` must be an EPSG identifier for a
metre-based projected CRS whose registered area of use contains the study polygon; arbitrary
PROJ pipelines, geographic CRSs, mismatched areas of use, and projected CRSs using feet or other
non-metre horizontal units are rejected. The study
area must be a valid non-self-intersecting WGS84 polygon within the supported non-polar,
non-antimeridian extent. Cell size, distance, observation thresholds, and cell count are bounded;
the current global grid ceiling is 100,000 cells. A learned policy may
be explicit, human-confirmed, demonstration-supported, tentative, conflicting, experimentally
supported, contradicted, or unresolved. Passing schema validation does not make a tentative
sampling design scientifically authoritative.

The current executable subset requires automatic detection, direct source-to-working-language
routes, preservation of original names, and `all_text_fragments` scope. Other policy values are
rejected during package validation instead of being accepted but ignored. A configured preferred
detector/provider must match the runtime, and missing installed routes surface as capability gaps.

## Lifecycle and reproducibility

Registered package content is immutable: changing scientific content requires a new version, and revisions retain a parent digest. The lifecycle distinguishes candidate, validated, executable, approved-for-supervised-experimentation, frozen-for-evaluation, superseded, and rejected states. Approval is a package-level execution decision; it does not erase tentative or unresolved assertion-level epistemic status.

An explicit active-package selection controls new supervised runs. Rollback changes that selection without rewriting history. Execution, adaptation, and evaluation run identifiers can be associated with the exact immutable package digest, allowing a later process to reproduce the configuration even after newer packages become active.

## Synthetic packages

`examples/projects/environmental-monitoring.json` and `examples/projects/dataset-inventory.json` are deliberately different, explicitly synthetic packages. They validate through the same generalized loader and demonstrate domain isolation. They are fixtures, not learned packages or scientific findings.

## Deferred contract features

Package directories split across ontology, discovery, extraction, derivation, validation, workflow, and ledger files are deferred until the adaptation loop demonstrates a need. Cryptographic signatures, enterprise identity-backed approval, scientific appropriateness adjudication of mathematically valid rules, and iterative adaptation-history selection are not yet implemented.
# Guided scientific-intent packages

Guided packages carry `extensions.scientific_intent` with the intake-session
ID, reviewed revision and brief SHA-256, workflow ID, shared project conventions
version, deliverable, acceptance checks, evidence modes, and execution gaps.
New guided packages also record the basis digest of their pre-build feasibility
report. The exact plan is retained in the saved scientific task brief.
Preparation that stops at feasibility retains the report on the intake. A
requested revision is checked against the same scientific and capability
requirements before a package can be built.
Applying a checked replacement plan from Chat changes the feasibility basis.
Packages tied to the previous basis require a new build for approval.
When guided induction consumes linked historical packets, the package records
`extensions.scientific_intent.historical_evidence_sha256`. It binds the draft to the
reviewed packets and their readiness records for the authorized pairs. Updated
historical evidence requires a revised draft before guided approval.
An explicit guided episode selection records its content fingerprint, selected
episode IDs, quantity, seed and supervision exposure in
`extensions.scientific_intent.training_exposure`. The candidate competition
archive stays outside the package and cannot confer approval. Its candidates
also carry `extensions.candidate_development_inputs`, which binds the local
development suite and replay fingerprints into the reviewed package.
Reviewed complete-row policies can record a shared completion rule or one rule
per demonstrated task binding. Always-required fields and alternative
sufficient sets must use declared scientific attributes. Every rule preserves
confirmed required and optional field designations. Approved task parameters
select a rule before coverage and follow-up are evaluated.
Generated calculation capabilities with neither a planned step nor an
executable rule are omitted from the guided package and its agent declarations.
A calculation requested by the plan still requires an executable rule.
Intake recommendations describe a source file's possible role and usefulness.
The browser's first **Assess these materials** action records eligibility for
both files in each selected pair and for the selected context files, then
authorizes preview assessment for that intake revision. Assessment and build
use separate authorization. An invalid suggested output design is omitted from
the assessment. The build still requires valid, confirmed output fields for an
observation workflow.
Selected supporting excerpts may inform the candidate, while the brief retains
the recommendation and the resource identifier for review.
The browser sequences questions after the first material discussion. Required
scientific decisions still follow the intake and package approval checks.
Follow-up file assessment preserves the same revisioned eligibility and excerpt
authorization boundary. A chat review request can accompany the authorized
assessment as scientist context.
The Chat pilot receipt stores the case, counting unit, result target, evidence
route, approved limits, and compiled review digest. The collection validates the
same review and evidence route before repeated acquisition. Saving uses the
existing supervised approval transition and records accepted coverage in its rationale.
Guided rule support resolves eligible historical uploads to canonical demonstration
IDs. Context citations remain separate, and model-proposed decisions require
explicit scientist confirmation to become authoritative.
Packages keep the existing version and digest contracts. Confirmed scientist
decisions become scoped knowledge rules linked to the ledger. Proposals remain
inspectable there. The compiler enforces the approved objective, task variable
contract, pre-pilot blockers and pilot-only restrictions. See the
[scientific intent contract](scientific_intent.md).

## Artifact workflow extension

Packages may declare `extensions.artifact_workflow` version `1.0`. The extension describes named input artifact types, steps with registered capability IDs, typed policies and named input bindings, and named terminal deliverables. Step dependencies include the producers of bound artifacts and any explicitly declared prerequisites. The compiler rejects unknown ports, incompatible types, capability gaps and cycles. Task predicates use the existing condition contract. Store a revised package version when changing scientific rules or bindings.

The [coverage example](../examples/artifact-workflows/coverage/package.json) uses `coverage_counts` as a workflow input name and binds it to the `coverage_summary` capability port. Its `ranked_for_review` deliverable binds to the `plan` output of `rank_gaps`. The [capability inventory](capability_inventory.json) exposes current policy schemas and versions. The [runbook](operator_runbook.md#artifact-workflows) describes selection, compiled inspection, execution, review, and export.

The artifact registry includes `parquet_export` for bounded scientific tables
and `geoparquet_export` for bounded CRS84 GeoJSON vector layers. These
capabilities accept separately prepared input artifacts and can appear as
distinct named deliverables in one artifact package. Existing artifact lineage,
run scoping and human review govern export. Field and relationship semantics
belong to the project and evaluator. [Prospective publication verification](phase_iv_prospective_assessment.md)

### Observation-to-artifact composition

Set `extensions.observation_handoff` to version `1.0` and declare named views in
`datasets`. Each view lists attribute IDs from the scientific output schema and
may project named scalar fields from `scientific_context`, `geographic_context`,
or `temporal_context`. Declare the same view names as `scientific_dataset` input
ports in `artifact_workflow`.

```json
{
  "version": "1.0",
  "datasets": {
    "measurements": {
      "attributes": ["temperature"],
      "fields": {"station_code": "scientific_context.station_code"}
    }
  }
}
```

The compiler binds the scientific observation stage to a run-scoped
materialization operation. Named views retain one row per eligible observation.
They carry draft status, supporting fragment locators, source hashes, and
derivation and observation context. Deterministic artifact operations can consume
the views in separate branches and publish different deliverables. Retain
distinct scientific units and specify any relationship or aggregation policy
explicitly. Computation requires a single evidence execution scope. An external
artifact cannot be substituted for a generated view.

Opt-in formulation may propose a typed subset of artifact deliverables and record omitted ones alongside the observation package. In generated readback configurations, product keys identify declared input ports. A deliverable alias can be normalized during formulation when it resolves to exactly the same producer and output port as one declared input and introduces no key collision. Compiler and runtime validation still require the canonical port key.

Approval and review remain separate. The artifact review requires acceptance of
the underlying observations and their reviewed computation inputs, and any
executed structural readback must pass. Reopen the original run to inspect its
draft artifacts and the source of each field. Existing observation-only and
artifact-only packages retain their format and execution route.
