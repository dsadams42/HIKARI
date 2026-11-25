# HIKARI Initial Execution Substrate Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a project-independent Python substrate that executes validated structured reasoning through mock and Codex CLI backends, records inspectable runs, represents evidence lineage, validates a portable project package, and completes one synthetic demonstration.

**Architecture:** A `src/hikari` package owns typed contracts, execution, tools, evidence, and project packages. Backend adapters are replaceable and cannot mutate project policy. SQLite and JSONL provide lightweight persistence; web acquisition and project-specific knowledge remain outside this slice.

**Tech Stack:** Python 3.12, Pydantic 2, JSON Schema, SQLite, JSONL, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-11-25-initial-substrate-design.md`

## Global Constraints

- Generalized source contains no PDT- or OASIS-specific scientific logic.
- Runtime Codex uses the installed CLI and ChatGPT authentication; no OpenAI API key or SDK dependency.
- Live model execution is bounded, read-only, explicit, and separate from deterministic tests.
- External evidence is untrusted data and cannot alter instructions, tools, budgets, or project policy.
- Synthetic fixtures are clearly labeled and contain no sensitive or external data.
- All success claims require fresh command evidence.

## Review Focus

- A Codex subprocess that exits zero without a complete turn or valid nonempty output must be rejected.
- A backend must not return data that violates the caller-supplied JSON Schema.
- A run failure must leave an inspectable terminal record without corrupting accepted outputs.
- Evidence lineage must reconstruct a derived observation’s source artifacts through every input observation.
- Generalized modules must fail architectural checks if PDT/OASIS domain terminology is introduced.

---

### Task 1: Python project and foundational contracts

**Files:** Create `pyproject.toml`, `src/hikari/__init__.py`, `src/hikari/core/contracts.py`, `tests/core/test_contracts.py`; modify `.gitignore`.

**Interfaces:** Produces `ExecutionBudget`, `ToolSpec`, `ReasoningRequest`, `ValidationReport`, `ReasoningUsage`, `TraceEvent`, `ReasoningResult`, `TaskDefinition`, and `AgentDefinition`.

- [ ] Write contract tests for valid construction, rejected invalid budgets/identifiers, immutable requests, and JSON Schema round trips.
- [ ] Run focused tests and confirm import/contract failures.
- [ ] Implement minimal Pydantic contracts and packaging metadata.
- [ ] Create the uv environment and run the full suite.
- [ ] Commit the contract foundation.

### Task 2: Reasoning backends and result validation

**Files:** Create `src/hikari/backends/base.py`, `mock.py`, `codex_cli.py`, `validation.py`, and backend tests.

**Interfaces:** Consumes core contracts; produces `ReasoningBackend`, `MockReasoningBackend`, `CodexCliBackend`, `CodexCliConfig`, and `validate_structured_output`.

- [ ] Write tests for mock parity; schema rejection; Codex command construction; timeout/nonzero/incomplete-turn/empty/invalid-JSON/invalid-schema failures; and successful JSONL usage parsing.
- [ ] Run and observe focused failures.
- [ ] Implement the backend interface, deterministic mock, local validator, and subprocess CLI adapter without shell execution.
- [ ] Run focused and full suites, then commit.

### Task 3: Tool registry, execution engine, and run recording

**Files:** Create `src/hikari/tools/registry.py`, `src/hikari/core/execution.py`, `src/hikari/core/recording.py`, and tests.

**Interfaces:** Produces `ToolRegistry`, `ExecutionEngine`, `ExecutionOutcome`, and `RunRecorder` using backend/core contracts.

- [ ] Write tests for duplicate/unknown/disallowed tools, budget enforcement, successful execution, backend failure, atomic manifests, and append-only JSONL events.
- [ ] Run and observe focused failures.
- [ ] Implement explicit registry, single-task engine, and run-local recording.
- [ ] Run focused and full suites, then commit.

### Task 4: Evidence model and local artifact persistence

**Files:** Create `src/hikari/evidence/models.py`, `store.py`, `lineage.py`, and tests.

**Interfaces:** Produces evidence objects, `ArtifactStore`, and deterministic lineage traversal.

- [ ] Write tests for artifact deduplication, fragment locations, many-to-many support, derivation inputs, review states, conflict/incomplete evidence, and lineage reconstruction.
- [ ] Run and observe focused failures.
- [ ] Implement Pydantic evidence objects, SHA-256 storage, SQLite metadata, and lineage traversal.
- [ ] Run focused and full suites, then commit.

### Task 5: Portable project package contract

**Files:** Create `src/hikari/projects/models.py`, `loader.py`, package tests, and `examples/projects/*.json`.

**Interfaces:** Produces `ProjectPackage`, knowledge-rule epistemic statuses, package loading/validation, stable content digest, and comparison metadata.

- [ ] Write tests for valid packages, invalid capabilities/schema/rules, stable digests, unresolved knowledge, and two materially different synthetic packages.
- [ ] Run and observe focused failures.
- [ ] Implement package models and loader; add environmental-monitoring and dataset-inventory packages.
- [ ] Run focused and full suites, then commit.

### Task 6: Synthetic end-to-end demonstration and documentation

**Files:** Create `src/hikari/demo.py`, synthetic fixtures, integration/isolation tests; update `README.md`, `AGENTS.md`, `PLANS.md`, architecture/evidence/package/experimental/open-source/limitations/environment docs, and development log.

**Interfaces:** Consumes prior interfaces; produces a CLI demo and inspectable `runs/<id>` artifacts.

- [ ] Write an integration test for source → artifact → fragment → mock reasoning → observation → run-record flow and an isolation test rejecting PDT/OASIS terminology in generalized source.
- [ ] Run and observe focused failures.
- [ ] Implement the demo and synthetic fixtures, then run it and inspect artifacts.
- [ ] Add an opt-in live Codex smoke test and execute one bounded structured task if available.
- [ ] Synchronize documentation with only demonstrated behavior.
- [ ] Run all tests, static branding verification, demo, and diff checks; commit.

