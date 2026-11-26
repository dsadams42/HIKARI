# Codex Web Acquisition Provider Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add explicitly authorized live scientific discovery and provisional retrieval through the authenticated Codex CLI, plus reproducible Codex-versus-Firecrawl acquisition comparison infrastructure.

**Architecture:** `CodexWebSearchProvider` implements the existing provider-neutral acquisition contract and directly owns isolated `codex --search exec` sessions; ordinary reasoning remains search-disabled. Search and retrieval results use strict structured outputs, existing cache/budget/event contracts, and explicit provisional-snapshot metadata. A separate acquisition-provider evaluator compares provider behavior without conflating it with T1-T5 reasoning treatments.

**Tech Stack:** Python 3.12, Pydantic, subprocess, Codex CLI 0.147.0 native Responses web search, SQLite/content-addressed evidence through existing application services, Streamlit, pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-codex-web-acquisition-design.md`

## Global Constraints

- Codex web search is disabled by default and requires explicit per-run external-transfer authorization.
- No API key is introduced; authentication remains owned by the installed Codex CLI.
- Ordinary adaptation, formulation, extraction, and validation calls retain native-tools-disabled behavior.
- Search-result text is provisional provider content, not an exact byte-for-byte webpage snapshot.
- Native shell, apps, plugins, computer use, browser automation, image generation, and unrelated tools remain disabled.
- Every live call is bounded, observable, cached, and distinguishable from replay and Firecrawl.
- Retrieved content remains untrusted evidence and cannot modify policy, permissions, packages, or source code.

## Review Focus

- A denied search must invoke no subprocess and persist no misleading success event; Task 2 tests it.
- A cached search or retrieval must consume the configured acquisition request/result/byte budget consistently while avoiding a second Codex call; Task 2 tests it.
- Model-returned private/local URLs must be rejected before entering candidate or artifact results; Task 2 tests it.
- Structured output may succeed while JSONL lacks a completed turn or contains malformed usage; Task 1 tests failure mapping and redacted diagnostics.
- Provider comparison must not silently equate different provider rankings or corpora; Task 4 records raw candidates and limitations alongside aggregate metrics.

---

### Task 1: Bounded Codex web session and strict result contracts

**Files:**
- Create: `src/hikari/acquisition/codex_web.py`
- Create: `tests/acquisition/test_codex_web.py`

**Interfaces:**
- Consumes: `AcquisitionProvider`, `AcquisitionBudget`, existing Codex CLI authentication, `subprocess.CompletedProcess`.
- Produces: `CodexWebConfig`, injectable `Runner`, strict search/retrieval result models, and the internal bounded session used by Task 2.

- [ ] **Step 1: Write failing command and result-parsing tests**

  Assert that an authorized provider command begins `codex --search exec`, uses ephemeral/read-only execution, disables non-search native features, writes a strict output schema, accepts `turn.completed`, retains usage/web-search event metadata, and redacts raw stderr.

- [ ] **Step 2: Run tests and verify RED**

  Run: `uv run pytest tests/acquisition/test_codex_web.py -q`
  Expected: import or API failure because `CodexWebSearchProvider` does not exist.

- [ ] **Step 3: Implement bounded session contracts**

  Add `CodexWebConfig(executable, scratch_root, timeout_seconds, external_transfer_authorized, model, allowed_domains)` and strict Pydantic wire models. Implement ephemeral command construction, output-schema writing, JSONL parsing, usage extraction, terminal-state validation, and redacted diagnostic fingerprints.

- [ ] **Step 4: Run focused tests and verify GREEN**

  Run: `uv run pytest tests/acquisition/test_codex_web.py -q`
  Expected: command/result tests pass.

- [ ] **Step 5: Commit**

  Commit: `feat: add bounded Codex web sessions`

### Task 2: Provider search, provisional retrieval, caching, and security

**Files:**
- Modify: `src/hikari/acquisition/codex_web.py`
- Modify: `src/hikari/acquisition/models.py`
- Modify: `tests/acquisition/test_codex_web.py`
- Modify: `tests/acquisition/test_providers.py`

**Interfaces:**
- Consumes: Task 1 bounded session; `SearchRequest`, `RetrievalRequest`, `SearchResponse`, `RetrievedArtifact`, `AcquisitionCache`, `BudgetTracker`.
- Produces: complete `CodexWebSearchProvider.search()` and `.retrieve()` behavior compatible with discovery and collection services.

- [ ] **Step 1: Write failing provider behavior tests**

  Cover authorization denial without invocation, sensitive-query rejection, public-URL enforcement on both model output and requested retrieval, cumulative budgets, cache reuse, duplicate detection, citation/provider metadata, provisional snapshot flags, timeout/nonzero/malformed failures, and secret non-disclosure.

- [ ] **Step 2: Run tests and verify RED**

  Run: `uv run pytest tests/acquisition/test_codex_web.py tests/acquisition/test_providers.py -q`
  Expected: search/retrieve assertions fail because only session plumbing exists.

- [ ] **Step 3: Implement provider operations**

  Implement strict search/retrieval prompts, cache keys, live/cached events, request/result/byte accounting, candidate/result construction, content hashing, duplicate tracking, and metadata including `snapshot_fidelity="model_mediated_provisional"` and `human_review_required=true`.

- [ ] **Step 4: Run focused tests and verify GREEN**

  Run: `uv run pytest tests/acquisition/test_codex_web.py tests/acquisition/test_providers.py -q`
  Expected: provider tests pass without a live network call.

- [ ] **Step 5: Commit**

  Commit: `feat: acquire provisional evidence with Codex search`

### Task 3: CLI, workbench, diagnostics, and collection-loop integration

**Files:**
- Modify: `src/hikari/cli.py`
- Modify: `src/hikari/workbench/app_pages/collection.py`
- Modify: `src/hikari/workbench/app_pages/diagnostics.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Modify: `tests/application/test_cli.py`
- Modify: `tests/workbench/test_streamlit_workbench.py`

**Interfaces:**
- Consumes: `CodexWebSearchProvider`; existing `MultiRoundCollectionCoordinator` and `ResearchApplication` provider-neutral entry points.
- Produces: `codex_web` operator mode with explicit authorization, request/result/byte budgets, allowed-domain input, and provider-fidelity display.

- [ ] **Step 1: Write failing operator tests**

  Assert CLI help/argument validation includes `codex_web`, refuses missing authorization before constructing a provider, and passes bounded configuration into collection. Assert the workbench exposes Codex web separately from replay/live Firecrawl, requires an authorization checkbox, and diagnostics reveal availability/authorization only.

- [ ] **Step 2: Run tests and verify RED**

  Run: `uv run pytest tests/application/test_cli.py tests/workbench/test_streamlit_workbench.py -q`
  Expected: operator controls or accepted mode assertions fail.

- [ ] **Step 3: Implement operator integration**

  Add provider construction at the existing provider-selection boundary. Keep Firecrawl separately labeled and continue to block it without credentials. Display provisional-snapshot limitations in collection output/evidence metadata.

- [ ] **Step 4: Run focused tests and verify GREEN**

  Run: `uv run pytest tests/application/test_cli.py tests/workbench/test_streamlit_workbench.py -q`
  Expected: CLI and workbench tests pass.

- [ ] **Step 5: Commit**

  Commit: `feat: expose Codex web collection to operators`

### Task 4: Acquisition-provider comparison workbench

**Files:**
- Create: `src/hikari/evaluation/acquisition_providers.py`
- Create: `tests/evaluation/test_acquisition_providers.py`
- Modify: `src/hikari/workbench/app_pages/experiments.py`
- Modify: `tests/workbench/test_streamlit_workbench.py`

**Interfaces:**
- Consumes: provider-neutral `search()`/`retrieve()`, identical `SearchRequest` tuples, evaluator-declared relevant URLs, and provider budgets.
- Produces: machine-readable provider comparison containing raw candidates, unique/duplicate/relevant-source yield, failures, requests, bytes, runtime, provider identity, and limitations.

- [ ] **Step 1: Write failing comparison tests**

  Use deterministic injected providers to assert the same queries and limits reach both providers, raw candidates remain visible, duplicate and relevant-source metrics are correct, a failure is retained rather than aborting the other provider, and the report labels unavoidable corpus/ranking differences.

- [ ] **Step 2: Run tests and verify RED**

  Run: `uv run pytest tests/evaluation/test_acquisition_providers.py -q`
  Expected: import failure because the evaluator does not exist.

- [ ] **Step 3: Implement comparison service and workbench surface**

  Add typed specs/results and JSON/Markdown reporting. The workbench configures approved providers and budgets but never displays credential values. Do not combine these metrics with T1-T5 scientific correctness unless an explicit downstream experiment does so.

- [ ] **Step 4: Run focused tests and verify GREEN**

  Run: `uv run pytest tests/evaluation/test_acquisition_providers.py tests/workbench/test_streamlit_workbench.py -q`
  Expected: comparison and workbench tests pass.

- [ ] **Step 5: Commit**

  Commit: `feat: compare scientific acquisition providers`

### Task 5: Live verification, documentation, and release evidence

**Files:**
- Create: `tests/integration/test_live_codex_web.py`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/architecture.md`
- Modify: `docs/experimental_design.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/phase_iv_completion_ledger.json`
- Modify: `README.md`

**Interfaces:**
- Consumes: completed provider and operator integration.
- Produces: one explicitly authorized bounded live public-science search, durable local acquisition artifacts, updated operational instructions, and accurate completion status.

- [ ] **Step 1: Write the opt-in live test before invoking it**

  Gate on `HIKARI_RUN_LIVE_CODEX_WEB=1`, require an authenticated `codex` executable, permit one search with at most two candidates, and use a benign public query restricted to `usgs.gov` or another approved scientific domain.

- [ ] **Step 2: Run deterministic verification**

  Run: `uv run pytest -q`
  Expected: all deterministic tests pass; live provider tests skip unless explicitly enabled.

- [ ] **Step 3: Run the authorized bounded live test**

  Run: `$env:HIKARI_RUN_LIVE_CODEX_WEB="1"; uv run pytest tests/integration/test_live_codex_web.py -q`
  Expected: one live search succeeds, returns one or two public HTTPS candidates, and persists redacted acquisition events. If the installed runtime blocks search, report the actual blocker and retain deterministic completion.

- [ ] **Step 4: Update documentation and completion ledger**

  Record exact commands, live result or blocker, provisional evidence limitations, provider-comparison boundaries, and the distinction between implemented, deterministic-tested, and live-verified behavior.

- [ ] **Step 5: Run final verification**

  Run: `uv run pytest -q; uvx ty check src; powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1; git diff --check`
  Expected: zero failures and a clean diff check.

- [ ] **Step 6: Commit**

  Commit: `docs: verify Codex web acquisition`
