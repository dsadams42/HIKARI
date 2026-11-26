# Phase III Integrated System Design

## Status

Approved for implementation by the project owner's explicit Phase III directive on 2026-11-25. The owner supplied the complete requirements and directed continuous implementation without routine design checkpoints.

## Design summary

HIKARI v0.1 will remain a lightweight, custom Python system. A typed execution compiler converts a validated project package and unseen task into a workflow DAG. A resumable state-machine runtime executes registered deterministic or bounded-reasoning operations. SQLite transactions and content-addressed artifact storage preserve scientific state, while project packages carry all project-specific semantics and declarative rules.

The design deliberately avoids adopting a large agent framework during v0.1. Existing contracts, the Codex/mock backend abstraction, artifact store, package models, and demonstration subsystem are retained. External frameworks remain reference patterns, not runtime foundations.

## Component boundaries

### Compilation

`hikari.compiler` owns task schemas, variable binding, condition evaluation, executability assessment, and workflow construction. Conditions use a closed operator vocabulary. Compilation produces immutable typed workflow definitions and never performs scientific work.

### Workflow runtime

`hikari.workflow` owns operation definitions, states, dependency scheduling, retries, budgets, checkpoints, cancellation, human gates, and resumption. Capability implementations register explicit handlers. The runtime owns state; Codex handles bounded cognitive operations only.

### Scientific persistence

`hikari.persistence` owns the SQLite schema, migrations, transactions, and repositories for tasks, runs, operations, artifacts, fragments, entities, claims, observations, derivations, validations, reviews, package versions, adaptations, and evaluations. Existing content-addressed files remain the artifact payload store.

### Evidence processing

`hikari.evidence` retains document ingestion and source locations. PDF extraction uses a maintained deterministic library and reports parser quality. `hikari.transformations` interprets safe declarative rules. `hikari.resolution` handles generalized entity and basic WGS84 spatial operations.

### Scientific policy

`hikari.validation` layers deterministic checks and optional bounded semantic validation. `hikari.review` records immutable review events and exports. Scientific policy comes only from approved package versions; tentative rules cannot become authoritative implicitly.

### Research infrastructure

`hikari.evaluation` owns treatment runners, matching, metrics, isolation manifests, and reports. `hikari.adaptation.iterative` refines packages using development evaluation only. `hikari.acquisition` owns local/replay/live providers, and `hikari.discovery` owns query planning and gap feedback.

### Interfaces

A CLI remains the canonical automation surface. The local workbench is a thin Streamlit layer over application services and binds to localhost by default. No scientific logic lives exclusively in the UI.

## Key decisions

1. **Explicit DAG/state machine over an agent framework.** Current needs are bounded and inspectable; package semantics and persistence remain portable if a more capable orchestrator is adopted later.
2. **SQLite plus content-addressed files.** This supports transactions and graph-shaped lineage without a graph database.
3. **Closed declarative rule language.** Packages may configure operators and conditions but cannot execute code.
4. **Pydantic contracts at every boundary.** Package, task, workflow, operation, evidence, review, evaluation, and provider results are validated before persistence or execution.
5. **At-least-once-safe orchestration.** Operation attempts use idempotency keys and transactional result commits so resume cannot duplicate promoted records.
6. **Human approval is an explicit state transition.** New scientific observations remain draft or requires-review; runtime cannot silently promote them.
7. **Isolation by materialization.** Agent workspaces receive only permitted copied inputs. Holdout references remain in evaluator-owned storage and are never passed through runtime paths.
8. **Replay before live.** Discovery and acquisition are first proved against deterministic corpora; live Firecrawl remains credential-, authorization-, and budget-gated.

## Data flow

`demonstrations -> adaptation -> candidate package -> lifecycle approval -> compiler(task) -> workflow runtime -> acquisition/parsing -> claims/observations -> transformations/derivations -> validation -> review/export -> evaluation -> optional package refinement`

Every arrow emits a persisted identifier and digest. Final observations can be traversed backward through review, validation, workflow operation, package digest, scientific rule, input observations/fragments, and original artifacts.

## Failure behavior

- Missing required variables: compilation blocked with explicit paths.
- Unavailable capabilities: compilation returns gaps; it does not build a dishonest workflow.
- Interrupted operation: committed artifacts remain; uncommitted transaction rolls back; resume retries only safe operations.
- Parsing uncertainty: fragments include quality/warning state; scientific validation cannot treat incomplete parsing as complete evidence.
- Missing derivation inputs or incompatible units: no result observation; record unresolved dependencies.
- Ambiguous entity or geography: preserve candidates and require review; never auto-merge below policy thresholds.
- Unsupported/conflicting evidence: abstain or require review according to approved package policy.
- Provider/auth/budget failure: explicit blocked/budget state with cached evidence retained.
- Holdout access attempt: deny and audit.

## Testing strategy

Each plan task follows red-green-refactor. Unit tests pin contracts and failure behavior. Integration tests use real SQLite transactions, artifact files, parsers, replay acquisition, and service APIs. Opt-in tests exercise actual Codex and authorized Firecrawl. Integrated scenarios produce durable run artifacts. The baseline before Phase III is 86 passing tests, two correctly skipped live tests, and 103 passing repository checks at commit `aa395de`.

## Honest limitations

HIKARI v0.1 will not claim comprehensive OCR, complex PDF table reconstruction, independent semantic adjudication, enterprise isolation, or model portability. A live-provider gate may remain blocked by missing credentials. Frozen transfer requires independently prepared fixtures to support a meaningful generalization claim.
