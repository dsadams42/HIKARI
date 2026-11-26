# Phase IV Objective-Driven Readiness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Complete HIKARI's persistent repeated-acquisition loop and add objective-driven and hybrid initialization through supervised pilots, reviewed demonstrations, operator surfaces, and controlled experiments.

**Architecture:** New formulation and collection coordinator services converge on the existing `ProjectPackage`, compiler, workflow runtime, evidence repository, review service, and evaluation workbench. Collection rounds are durable SQLite-backed application records; formulation outputs are deterministically assembled from bounded structured reasoning and retain epistemic origins. The Streamlit and CLI layers call these services without owning scientific behavior.

**Tech Stack:** Python 3.12+, Pydantic, SQLite, Codex CLI backend, deterministic replay acquisition, Streamlit 1.57+, pytest, `ty`.

**Spec:** `docs/superpowers/specs/2026-11-25-phase-iv-objective-readiness-design.md`

## Global Constraints

- Preserve one generalized compiler, runtime, package contract, evidence system, review service, and evaluation workbench for all onboarding modes.
- Never promote model-generated methodology or unreviewed pilot output to confirmed scientific knowledge.
- Require explicit lifecycle approval before supervised execution and explicit authorization before external transfer.
- Keep holdout references inaccessible to adaptation and execution.
- Use restricted declarative transformations only; no generated code or expanded tool permissions.
- Report live Firecrawl and independent scientific validation separately when external prerequisites are unavailable.
- Apply test-driven development to every production behavior change.

## Review Focus

- Resuming after a completed round must not repeat acquisition or duplicate observations; Task 2 adds an interruption/resume test.
- A malicious objective or source document must not change capabilities, policies, or tool permissions; Tasks 3 and 8 add security tests.
- Model hypotheses and exploratory findings must never become confirmed policies by status coercion; Task 3 adds epistemic-boundary tests.
- A corrected pilot must export the reviewed replacement and retain rejected/original history; Task 5 adds a correction-path test.
- Objective and execution treatments must not receive evaluator-owned references or cross partition boundaries; Task 8 adds exposed-context and isolation tests.

---

### Task 1: Phase IV contracts and ledger origins

**Files:**
- Create: `src/hikari/initialization/models.py`
- Modify: `src/hikari/adaptation/ledger.py`
- Modify: `src/hikari/evaluation/treatments.py`
- Test: `tests/initialization/test_models.py`
- Test: `tests/adaptation/test_knowledge_ledger.py`
- Test: `tests/evaluation/test_workbench.py`

**Interfaces:**
- Produces: `OnboardingMode`, `ProjectInitializationRequest`, `ClarificationQuestion`, `ClarificationResponse`, `InitializationTreatment`; extended `KnowledgeOrigin`.

- [ ] Write failing tests for mode input requirements, high-impact clarification structure, new knowledge origins, and separate initialization/execution treatment identity.
- [ ] Run focused tests and verify failures identify missing Phase IV contracts.
- [ ] Implement minimal frozen Pydantic contracts and enum extensions.
- [ ] Run focused tests, then the full suite, and commit.

### Task 2: Persistent multi-round collection coordinator

**Files:**
- Create: `src/hikari/collection/models.py`
- Create: `src/hikari/collection/store.py`
- Create: `src/hikari/collection/service.py`
- Modify: `src/hikari/application/services.py`
- Test: `tests/collection/test_collection_loop.py`
- Test: `tests/integration/test_phase_iv_collection.py`

**Interfaces:**
- Consumes: `ResearchApplication.execute_discovery`, `CoverageReport`, `DiscoveryObjective`, `AcquisitionProvider`.
- Produces: `CollectionRun`, `CollectionRound`, `CollectionBudget`, `CollectionRunState`, `CollectionCoordinator.start(...)`, `CollectionCoordinator.resume(...)`.

- [ ] Write a failing integration test whose first replay round lacks a required derivation component and whose second round finds it, persists both workflows, and stops satisfied.
- [ ] Write failing interruption/resume, no-new-information, and budget-exhaustion tests.
- [ ] Run focused tests and verify failures are due to the missing coordinator/store.
- [ ] Implement durable round records, targeted objective derivation, idempotent resume, budgets, and typed stop states using ordinary `ResearchApplication` runs.
- [ ] Run focused tests, then the full suite, and commit.

### Task 3: Objective-driven project formulation

**Files:**
- Create: `src/hikari/initialization/formulation.py`
- Create: `src/hikari/initialization/schemas.py`
- Modify: `src/hikari/projects/models.py`
- Test: `tests/initialization/test_formulation.py`
- Test: `tests/security/test_initialization_boundaries.py`

**Interfaces:**
- Consumes: `ProjectInitializationRequest`, reasoning backend, capability registry, existing package models.
- Produces: `FormulationProposal`, `FormulationReport`, `FormulationOutcome`, `ProjectFormulationService.formulate(...)`.

- [ ] Write failing tests for objective-only formulation, alternatives, prioritized clarification, provisional package assembly, capability gaps, and model-prior epistemic status.
- [ ] Write a failing malicious-objective test proving embedded instructions cannot expand capabilities or approval.
- [ ] Run tests and verify expected missing-service failures.
- [ ] Implement bounded structured reasoning plus deterministic validation/assembly into the existing package and ledger.
- [ ] Run focused tests, full suite, and commit.

### Task 4: Hybrid initialization and clarification revisions

**Files:**
- Create: `src/hikari/initialization/service.py`
- Modify: `src/hikari/adaptation/single_pass.py`
- Modify: `src/hikari/projects/lifecycle.py`
- Test: `tests/initialization/test_hybrid.py`

**Interfaces:**
- Consumes: formulation service, optional `DemonstrationCollection`, clarification responses, package lifecycle.
- Produces: `ProjectInitializationService.initialize(...)`, `ProjectInitializationService.revise(...)` with parent-version links.

- [ ] Write failing tests showing hybrid inputs retain both demonstration and objective origins, clarification answers create a new package candidate, and prior versions remain immutable.
- [ ] Run tests and verify failures.
- [ ] Implement orchestration and versioned revision without modifying generalized execution code.
- [ ] Run focused tests, full suite, and commit.

### Task 5: Supervised pilots and reviewed-demonstration bootstrap

**Files:**
- Create: `src/hikari/pilots/models.py`
- Create: `src/hikari/pilots/service.py`
- Modify: `src/hikari/demonstrations/ingestion.py`
- Test: `tests/pilots/test_pilots.py`

**Interfaces:**
- Consumes: package lifecycle, collection coordinator, review service, scientific repository.
- Produces: `PilotService.start(...)`, `PilotDemonstrationExporter.export(...)` and standard paired folders with review attachments.

- [ ] Write failing tests that reject unreviewed pilots, export accepted/corrected outputs, preserve rejected/original history, and re-ingest the result through the existing demonstration contract.
- [ ] Run tests and verify failures.
- [ ] Implement pilot metadata and reviewed export with immutable review/evidence references.
- [ ] Run focused tests, full suite, and commit.

### Task 6: CLI integration

**Files:**
- Modify: `src/hikari/cli.py`
- Test: `tests/application/test_cli.py`
- Test: `tests/integration/test_phase_iv_cli.py`

**Interfaces:**
- Consumes: initialization, collection, and pilot services from Tasks 2-5.
- Produces: `initialize-project`, `run-collection`, `resume-collection`, `collection-status`, and `export-pilot-demonstration` commands.

- [ ] Write failing CLI tests for objective/hybrid initialization, repeated replay collection, resume, status, and reviewed-pilot export.
- [ ] Run tests and verify parser/dispatch failures.
- [ ] Implement commands with explicit budgets, authorization flags, and JSON results.
- [ ] Run focused tests, full suite, and commit.

### Task 7: Streamlit workbench integration

**Files:**
- Modify: `src/hikari/workbench/app.py`
- Modify: `src/hikari/workbench/shared.py`
- Modify: `src/hikari/workbench/app_pages/onboarding.py`
- Modify: `src/hikari/workbench/app_pages/adaptation.py`
- Modify: `src/hikari/workbench/app_pages/collection.py`
- Modify: `src/hikari/workbench/app_pages/evidence_review.py`
- Test: `tests/workbench/test_streamlit_workbench.py`

**Interfaces:**
- Consumes: Tasks 2-5 services.
- Produces: three onboarding modes; formulation/clarification report; provisional approval; pilot/repeated collection; reviewed demonstration export.

- [ ] Read Streamlit `best-practices`, `layouts`, `session-state`, `testing`, and `data-display` references before editing.
- [ ] Write failing `AppTest` assertions for the three onboarding choices and objective fields, plus service-level tests for repeated collection controls.
- [ ] Run tests and verify failures.
- [ ] Implement native Streamlit controls while keeping business logic in services.
- [ ] Run focused tests and type checks; verify the real localhost app through the agent API; run the full suite and commit.

### Task 8: Onboarding evaluation, isolation, and greenfield fixtures

**Files:**
- Create: `src/hikari/evaluation/initialization.py`
- Modify: `src/hikari/application/experiments.py`
- Create: `benchmarks/synthetic/greenfield/generate_greenfield.py`
- Test: `tests/evaluation/test_initialization_experiments.py`
- Test: `tests/benchmarks/test_greenfield_portfolio.py`
- Test: `tests/security/test_initialization_boundaries.py`

**Interfaces:**
- Consumes: initialization and execution treatments, formulation/adaptation services, partition isolation.
- Produces: initialization-treatment manifests, metrics for ambiguity/clarification/review burden, controlled greenfield projects.

- [ ] Write failing tests for O1-O4/D1/H1 context exposure, holdout exclusion, malicious embedded instructions, and greenfield manifest/reference separation.
- [ ] Run tests and verify failures.
- [ ] Implement treatment protocol, machine-readable reports, and at least two controlled greenfield scenarios with meaningful incompatible interpretations.
- [ ] Run focused tests, full suite, and commit.

### Task 9: Firecrawl compatibility and provider completion

**Files:**
- Modify: `src/hikari/acquisition/firecrawl.py`
- Modify: `tests/acquisition/test_providers.py`
- Modify: `tests/integration/test_live_firecrawl.py`
- Modify: `docs/environment_report.md`

**Interfaces:**
- Consumes: current official Firecrawl API documentation and existing acquisition provider contract.
- Produces: verified response normalization, async crawl polling, bounded retry/error behavior, and accurate live-gate status.

- [ ] Review current official Firecrawl documentation and record endpoint/schema assumptions.
- [ ] Write failing deterministic tests for polling success, terminal failure, rate limiting, malformed responses, cache replay, and authorization denial.
- [ ] Implement minimal provider updates and run focused/full tests.
- [ ] If and only if credentials, transfer authorization, and budget are present, run the bounded live test; otherwise record the gate blocked and commit.

### Task 10: Comparative experiments, transfer readiness, and release evidence

**Files:**
- Create: `examples/phase_iv/run_comparative_experiment.py`
- Create: `docs/independent_transfer_onboarding.md`
- Create: `docs/phase_iv_report.md`
- Create: `docs/phase_iv_completion_ledger.json`
- Modify: `PLANS.md`
- Modify: `README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/operator_runbook.md`
- Modify: `AGENTS.md`
- Test: `tests/integration/test_phase_iv_scenarios.py`
- Test: `tests/verify-project.ps1`

**Interfaces:**
- Consumes: all prior tasks.
- Produces: reproducible deterministic scenarios, opt-in actual Codex comparisons, frozen-framework manifest, Phase IV ledger/report, exact operator commands.

- [ ] Write failing integrated verification for objective→package→pilot→review→demonstration→refinement and repeated acquisition.
- [ ] Add a bounded comparable experiment runner and run deterministic plumbing tests.
- [ ] Run actual Codex comparisons only with explicit authorized external transfer; preserve outputs and report null/negative results without reinterpretation.
- [ ] Freeze implementation/capability digests and document independently supplied benchmark requirements and OASIS readiness.
- [ ] Run `uv run pytest`, `uv run ty check src`, project verification, and applicable opt-in integrations; inspect artifacts; update the ledger with exact evidence and commit.
