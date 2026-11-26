# HIKARI Phase III Integrated System Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver HIKARI v0.1 as an integrated, evidence-preserving experimental research system that learns project knowledge from demonstrations and executes unseen scientific tasks through generalized infrastructure.

**Architecture:** A typed compiler converts an approved project package and task into an immutable workflow DAG. A persistent state-machine runtime dispatches registered deterministic or bounded-reasoning operations into a transactional SQLite scientific repository backed by content-addressed artifacts. Acquisition, evaluation, adaptation, and the local workbench consume the same application services.

**Tech Stack:** Python 3.12, Pydantic, JSON Schema, SQLite, PyYAML, pypdf, Pint, Streamlit, pytest, Codex CLI, Firecrawl HTTP API (credential-gated).

**Spec:** `docs/phase_iii_specification.md`

## Global Constraints

- Generalized source under `src/hikari/` contains no PDT-, OASIS-, or synthetic-domain-specific scientific rules.
- Project-specific semantics are validated package data; packages cannot execute arbitrary code or change permissions.
- Historical prompts and acquired documents are untrusted data, never instructions.
- All generated observations remain drafts until explicit human approval.
- Holdout references never enter adaptation or execution contexts.
- External provider calls require explicit authorization and enforce budgets.
- Live Codex and Firecrawl tests are opt-in and must never be reported as passing when skipped.
- Every implemented gate updates `docs/phase_iii_completion_ledger.json` with actual evidence.

## Review Focus

- Interrupted or retried operations must not duplicate observations, derivations, reviews, or acquisitions (Task 2 integration tests).
- Tentative package rules must not silently become authoritative validation or acceptance policy (Tasks 1, 7, and 9 tests).
- Malformed/incomplete documents and model results must remain visibly incomplete rather than becoming supported evidence (Tasks 4 and 7 tests).
- Holdout references and arbitrary local paths must be inaccessible to runtime reasoning and acquisition surfaces (Task 10 tests).
- Missing derivation inputs, incompatible units, ambiguous entities, and exhausted budgets must end in explicit non-success states (Tasks 5, 6, and 14 tests).

---

### Task 1: Executable package compiler

**Files:**
- Create: `src/hikari/compiler/models.py`
- Create: `src/hikari/compiler/conditions.py`
- Create: `src/hikari/compiler/compiler.py`
- Create: `tests/compiler/test_compiler.py`
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/core/capability_registry.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: `ProjectPackage`, `CapabilityRegistry`, `package_digest()`.
- Produces: `ScientificTask`, `WorkflowDefinition`, `WorkflowOperation`, `ExecutabilityReport`, `ProjectExecutionCompiler.compile(package, task, approval, budget) -> CompilationResult`.

- [ ] Write tests for required/optional task binding, nested input paths, unknown parameters, condition operators, unresolved critical rules, approval state, unavailable capabilities, deterministic operation ordering, and tentative-policy nonpromotion.
- [ ] Run `uv run pytest tests/compiler -q`; expect missing compiler failures.
- [ ] Implement minimal typed compiler and closed condition evaluator.
- [ ] Run compiler tests and full suite; expect pass.
- [ ] Update G01 ledger evidence and commit `feat: compile learned packages into workflows`.

### Task 2: Persistent resumable workflow runtime

**Files:**
- Create: `src/hikari/workflow/models.py`
- Create: `src/hikari/workflow/registry.py`
- Create: `src/hikari/workflow/store.py`
- Create: `src/hikari/workflow/runtime.py`
- Create: `src/hikari/persistence/database.py`
- Create: `tests/workflow/test_runtime.py`
- Modify: `src/hikari/core/execution.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: Task 1 `WorkflowDefinition`; capability handlers `(OperationContext, dict) -> OperationResult`.
- Produces: shared SQLite database/migration boundary; `WorkflowRuntime.start()`, `resume()`, `cancel()`, persistent run/attempt/checkpoint records and explicit execution states.

- [ ] Write failing tests for dependencies, conditional skip, retry bounds, budget exhaustion, human gate, interruption/resume, failure propagation, and idempotency-key duplicate prevention.
- [ ] Run `uv run pytest tests/workflow -q`; expect missing runtime failures.
- [ ] Implement SQLite-backed state machine with atomic attempt completion.
- [ ] Run workflow tests and full suite; expect pass.
- [ ] Update G02 and S12 evidence and commit `feat: add resumable workflow runtime`.

### Task 3: Transactional scientific repository

**Files:**
- Modify: `src/hikari/persistence/database.py`
- Create: `src/hikari/persistence/models.py`
- Create: `src/hikari/persistence/repository.py`
- Create: `src/hikari/persistence/lineage.py`
- Create: `tests/persistence/test_repository.py`
- Modify: `src/hikari/evidence/store.py`
- Modify: `docs/evidence_model.md`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: existing evidence models/artifact store and workflow run identifiers.
- Produces: transactional repositories for artifacts, fragments, entities, claims, observations, derivations, validations, reviews, packages, adaptations, and evaluations; `reconstruct_lineage(observation_id)`.

- [ ] Write failing tests for many-to-many support, multi-input derivation, transaction rollback, immutable correction history, duplicate idempotency keys, restart persistence, and complete backward lineage.
- [ ] Run `uv run pytest tests/persistence -q`; expect missing repository failures.
- [ ] Implement schema/migrations and repositories without destructive overwrites.
- [ ] Run persistence tests and full suite; expect pass.
- [ ] Update G03 evidence and commit `feat: persist scientific state transactionally`.

### Task 4: Unified document ingestion and PDF

**Files:**
- Create: `src/hikari/evidence/ingestion.py`
- Modify: `src/hikari/evidence/parsing.py`
- Modify: `src/hikari/evidence/models.py`
- Modify: `tests/evidence/test_parsing.py`
- Add fixtures: `tests/fixtures/documents/`
- Modify: `pyproject.toml`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: artifact store and source bytes.
- Produces: `DocumentIngestor.ingest()` returning parser metadata, quality/completeness and location-aware fragments for text/HTML/CSV/JSON/PDF.

- [ ] Add pypdf and write failing cross-format/page/warning/duplicate tests including an image-only PDF classification.
- [ ] Run targeted evidence tests; expect PDF/interface failures.
- [ ] Implement normalized ingestion and safe page-aware extraction.
- [ ] Run evidence tests and full suite; expect pass.
- [ ] Update G04 evidence and commit `feat: ingest required scientific document formats`.

### Task 5: Restricted transformations and derivations

**Files:**
- Create: `src/hikari/transformations/models.py`
- Create: `src/hikari/transformations/engine.py`
- Create: `tests/transformations/test_engine.py`
- Modify: `pyproject.toml`
- Modify: `src/hikari/projects/models.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: typed observation values and declarative package rules.
- Produces: validated transformation/derivation results with dependency and unit lineage.

- [ ] Add Pint and write failing table tests for conversions, dates, categories, missing values, conditionals, arithmetic, ratios, aggregation, unit mismatch, divide-by-zero, missing dependency, and arbitrary-expression rejection.
- [ ] Run targeted tests; expect missing engine failures.
- [ ] Implement closed operators and dimensional validation.
- [ ] Run transformation tests and full suite; expect pass.
- [ ] Update G05 and S03 evidence and commit `feat: execute trusted scientific derivations`.

### Task 6: Entity and basic spatial resolution

**Files:**
- Create: `src/hikari/resolution/models.py`
- Create: `src/hikari/resolution/entities.py`
- Create: `src/hikari/resolution/spatial.py`
- Create: `tests/resolution/test_resolution.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: entity candidates, aliases, attributes, evidence and WGS84 coordinates/polygons.
- Produces: resolution decisions with candidates, method, uncertainty, conflicts, review status and optional spatial association.

- [ ] Write failing tests for identifiers, aliases, normalization, similarity, conflict, ambiguity abstention, coordinate validation, distance, point-in-polygon, and boundary uncertainty.
- [ ] Run resolution tests; expect missing implementation.
- [ ] Implement deterministic-first matching and controlled WGS84 calculations.
- [ ] Run resolution tests and full suite; expect pass.
- [ ] Update G06 evidence and commit `feat: resolve scientific entities and locations`.

### Task 7: Layered scientific validation and abstention

**Files:**
- Create: `src/hikari/validation/models.py`
- Create: `src/hikari/validation/deterministic.py`
- Create: `src/hikari/validation/semantic.py`
- Create: `src/hikari/validation/service.py`
- Create: `tests/validation/test_scientific_validation.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: observations, package policy, lineage repository, optional reasoning backend.
- Produces: separate technical/scientific reports and explicit `ValidationOutcome` states.

- [ ] Write failing tests for supported, unsupported, conflicting, incomplete, misleading, range/unit/reference errors, tentative policy, and semantic-backend failure.
- [ ] Run validation tests; expect missing implementation.
- [ ] Implement deterministic layers plus schema-validated bounded semantic request.
- [ ] Run validation tests and full suite; expect pass.
- [ ] Update G07/S04 evidence and commit `feat: validate and abstain on scientific observations`.

### Task 8: Review lifecycle and scientific export

**Files:**
- Create: `src/hikari/review/models.py`
- Create: `src/hikari/review/service.py`
- Create: `src/hikari/review/export.py`
- Create: `tests/review/test_review_export.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: persisted draft observations, validation and lineage.
- Produces: immutable review/correction events and separated CSV/JSON/provenance exports.

- [ ] Write failing tests for accept/reject/correct/defer transitions, rationale, reviewer/timestamp, invalid transitions, preserved originals, status-separated export and provenance.
- [ ] Run review tests; expect missing implementation.
- [ ] Implement service and project-schema-aware exporters.
- [ ] Run review tests and full suite; expect pass.
- [ ] Update G08/S05 evidence and commit `feat: review and export scientific records`.

### Task 9: Package lifecycle registry

**Files:**
- Create: `src/hikari/projects/lifecycle.py`
- Create: `tests/projects/test_package_lifecycle.py`
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/projects/loader.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: validated packages and repository.
- Produces: immutable versions, states, parent links, approval, freeze, selection, rollback and run associations.

- [ ] Write failing tests for allowed transitions, immutable content, parent/version compatibility, compare, rollback/selection, tentative assertions, and exact-version reproduction.
- [ ] Run lifecycle tests; expect missing registry.
- [ ] Implement lifecycle state machine and persistence.
- [ ] Run package tests and full suite; expect pass.
- [ ] Update G09 evidence and commit `feat: manage project package lifecycle`.

### Task 10: Evaluation, matching, and enforced isolation

**Files:**
- Create: `src/hikari/evaluation/matching.py`
- Create: `src/hikari/evaluation/metrics.py`
- Create: `src/hikari/evaluation/treatments.py`
- Create: `src/hikari/evaluation/reports.py`
- Create: `src/hikari/evaluation/isolation.py`
- Create: `tests/evaluation/test_workbench.py`
- Create: `tests/security/test_holdout_isolation.py`
- Modify: `src/hikari/evaluation/partitions.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: package/workflow services, partition manifest, evaluator-owned references.
- Produces: T1/T2/T3/T5 runs, independent record matches, metrics, reports, restricted runtime workspaces and access audit.

- [ ] Write failing tests for order/ID-independent matching, tolerances, unmatched rows, correctness+coverage, provenance, abstention, costs, duplicate/source-family leakage, path traversal, symlink/reparse escape, and reference exclusion from reasoning payloads.
- [ ] Run evaluation/security tests; expect missing functionality.
- [ ] Implement isolation materialization, treatment protocol and reporting.
- [ ] Run evaluation/security tests and full suite; expect pass.
- [ ] Update G10/G11/S06 evidence and commit `feat: evaluate treatments in isolated workspaces`.

### Task 11: Iterative package adaptation

**Files:**
- Create: `src/hikari/adaptation/iterative.py`
- Create: `src/hikari/adaptation/diagnosis.py`
- Create: `tests/adaptation/test_iterative.py`
- Create: `tests/integration/test_live_iterative_adaptation.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: single-pass adapter, development treatment runner, metrics, package lifecycle and bounded backend.
- Produces: versioned candidates, diagnoses, revision proposals, comparisons, decisions and frozen selection.

- [ ] Write failing mock infrastructure tests for limits, failure categories, accept/reject, preserved prior candidate, no holdout input and no generalized-source mutation.
- [ ] Run adaptation tests; expect missing loop.
- [ ] Implement bounded transparent refinement.
- [ ] Add opt-in actual Codex integration scenario and run when authenticated.
- [ ] Update G12/S07 evidence with mock versus live status and commit `feat: refine project packages iteratively`.

### Task 12: Acquisition providers and replay discovery

**Files:**
- Create: `src/hikari/acquisition/models.py`
- Create: `src/hikari/acquisition/base.py`
- Create: `src/hikari/acquisition/local.py`
- Create: `src/hikari/acquisition/replay.py`
- Create: `src/hikari/acquisition/firecrawl.py`
- Create: `src/hikari/discovery/service.py`
- Create: `tests/acquisition/test_providers.py`
- Create: `tests/discovery/test_discovery.py`
- Create: `tests/integration/test_live_firecrawl.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: task/package objectives, budgets, external-transfer policy and artifact ingestion.
- Produces: cached search/retrieval events, source candidates, acquired artifacts and explicit provider statuses.

- [ ] Verify current Firecrawl API against official docs and record the contract/ADR.
- [ ] Write failing provider/replay tests for deterministic search/retrieve, cache metadata, duplicate/error/budget behavior, injection inertness, URI/path safety and transfer denial.
- [ ] Implement local/replay and package-guided discovery.
- [ ] Implement Firecrawl adapter with presence-only credential checks and opt-in live test.
- [ ] Run deterministic suite; run live only when authorized.
- [ ] Update G13/G14/S08/S10 evidence and commit `feat: add replayable scientific acquisition`.

### Task 13: Coverage and gap-driven collection

**Files:**
- Create: `src/hikari/coverage/models.py`
- Create: `src/hikari/coverage/service.py`
- Create: `tests/coverage/test_gap_collection.py`
- Modify: `src/hikari/compiler/compiler.py`
- Modify: `src/hikari/workflow/runtime.py`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: package coverage objectives, persisted observations/validations and discovery service.
- Produces: coverage report, prioritized gaps, bounded follow-up operations and stopping decision.

- [ ] Write failing tests for entity/attribute/evidence/source/geographic/temporal dimensions, missing derivation components, redundant sources, first-round gap, follow-up resolution, no-new-information and budget stop.
- [ ] Run coverage tests; expect missing service.
- [ ] Implement configurable coverage and follow-up compilation.
- [ ] Run coverage tests and full suite; expect pass.
- [ ] Update G15/S09 evidence and commit `feat: drive collection from scientific gaps`.

### Task 14: Synthetic portfolio and integrated application services

**Files:**
- Create: `benchmarks/synthetic/{environmental,datasets,infrastructure,energy,ecology,land_use}/`
- Create: `src/hikari/application/services.py`
- Create: `src/hikari/cli.py`
- Create: `tests/integration/test_phase_iii_scenarios.py`
- Modify: `docs/experimental_design.md`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: all prior application services.
- Produces: CLI/API end-to-end workflows and synthetic materials with separated evaluator references.

- [ ] Create clearly labeled fixtures with diverse paired demonstrations, local/replay sources, dev/holdout manifests, conflicts, malicious instructions and reference outputs.
- [ ] Write failing integration tests for Scenarios S02-S06, S08-S09, S11-S12 across A-D; E/F remain frozen-designated.
- [ ] Implement application service facade and CLI commands required by the scenarios.
- [ ] Run integrated scenarios and full suite; inspect run artifacts.
- [ ] Update ledger and commit `feat: integrate synthetic scientific workflows`.

### Task 15: Local operator workbench

**Files:**
- Create: `src/hikari/workbench/app.py`
- Create: `src/hikari/workbench/pages.py`
- Create: `src/hikari/workbench/viewmodels.py`
- Create: `tests/workbench/test_workbench.py`
- Modify: `pyproject.toml`
- Modify: `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: Task 14 application services only.
- Produces: localhost Streamlit workflows for project/onboarding/adaptation/packages/tasks/evidence/review/experiments/settings.

- [ ] Load the version-matched Streamlit skill/docs before implementation.
- [ ] Write service-bound tests proving controls invoke real backend outcomes and reject arbitrary paths/holdout access; do not test static markup.
- [ ] Implement branded, accessible thin pages with the required open-ended context prompt.
- [ ] Run workbench tests and a local smoke start; inspect rendered pages where tooling permits.
- [ ] Update G16/S13 evidence and commit `feat: add integrated local research workbench`.

### Task 16: Documentation, release verification, and real-project readiness

**Files:**
- Create: `docs/operator_runbook.md`
- Create: `docs/phase_iii_report.md`
- Create: `docs/architecture_decisions/0004-explicit-workflow-runtime.md`
- Create: `docs/architecture_decisions/0005-restricted-scientific-rules.md`
- Create: `docs/architecture_decisions/0006-provider-and-isolation-boundaries.md`
- Modify: `README.md`, `AGENTS.md`, `PLANS.md`, `docs/architecture.md`, `docs/development_log.md`, `docs/limitations.md`, `docs/oasis_demonstration_onboarding.md`, `docs/phase_iii_completion_ledger.json`

**Interfaces:**
- Consumes: actual tests, run artifacts, ledger and environment/provider status.
- Produces: tested install/run/recovery/experiment commands, release report and OASIS-ready onboarding/evaluation protocol.

- [ ] Run every deterministic test, repository check, integrated scenario and opt-in authorized integration; capture exact results.
- [ ] Reconcile documentation and ledger strictly to evidence, marking blocked/deferred items honestly.
- [ ] Execute operator runbook commands from a clean environment and inspect outputs.
- [ ] Run security/failure/recovery suite and full verification again.
- [ ] Request whole-branch code review, fix Critical/Important findings with red-green tests, and update the final report.
- [ ] Commit `docs: complete phase iii verification record` and use the branch-finishing workflow.
