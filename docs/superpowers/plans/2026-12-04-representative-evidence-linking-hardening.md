# Representative Evidence Linking Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make generalized historical evidence linking representative, batched, resumable, and operationally readiness-aware.

**Architecture:** A shared deterministic selector chooses a bounded cross-field and cross-observation claim sample. The linker batches citation scopes, persists each terminal batch, and reports readiness that adaptation and the Workbench expose without treating it as scientific sufficiency.

**Tech Stack:** Python 3.12, Pydantic v2, existing `ReasoningBackend`, atomic JSON artifacts, pytest.

**Spec:** `docs/superpowers/specs/2026-12-04-representative-evidence-linking-hardening-design.md`

## Global Constraints

- No project-specific field names, formulas, or benchmark logic.
- Existing verified links remain immutable inputs unless their packet/source identity changes.
- Model output remains subject to current exact-quote and deterministic validation.
- Holdout demonstrations remain inaccessible.
- No mandatory parallel model calls.

## Review Focus

- More fields than the claim cap must still preserve observation diversity.
- Interrupted runs must not repeat completed batches or duplicate links.
- Changed source content must invalidate stale batch completion.
- Unsupported outcomes must count as completed review without becoming verified evidence.
- Adaptation must prioritize verified representative claims.

### Task 1: Shared representative claim selection

**Files:**
- Create: `src/hikari/demonstrations/source_selection.py`
- Create: `tests/demonstrations/test_source_selection.py`
- Modify: `src/hikari/adaptation/source_context.py`
- Modify: `tests/adaptation/test_source_context.py`

- [x] Write failing tests for deterministic field/observation diversity and verified-first selection.
- [x] Implement `select_representative_claims(...)` with a default cap of 32.
- [x] Replace adaptation's private selector with the shared selector.
- [x] Run focused tests and commit.

### Task 2: Batched resumable linking

**Files:**
- Modify: `src/hikari/demonstrations/source_linking.py`
- Modify: `tests/demonstrations/test_source_linking.py`

- [x] Write failing tests for four-scope batching, stable IDs, checkpoint writes, resume, and source-change invalidation.
- [x] Add typed checkpoint, batch, and per-demonstration readiness models.
- [x] Persist packet links and checkpoint after every terminal batch.
- [x] Run focused tests and commit.

### Task 3: Readiness integration and verification

**Files:**
- Modify: `src/hikari/adaptation/source_context.py`
- Modify: `src/hikari/workbench/browser/source_reviews.py`
- Modify: `src/hikari/workbench/browser/static/app.js`
- Modify: `README.md`
- Modify: `docs/operator_runbook.md`
- Modify tests for adaptation, Workbench, and CLI reporting.

- [x] Write failing tests for ready, partial, and unavailable summaries.
- [x] Expose operational readiness in adaptation and Workbench status.
- [x] Document that readiness is not scientific validation.
- [x] Run focused lint, type, integration, and full pytest verification.
- [x] Commit.
