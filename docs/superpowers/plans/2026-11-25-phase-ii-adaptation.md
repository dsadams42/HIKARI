# HIKARI Phase II Adaptation Foundations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ingest and profile scientist-friendly paired JSON/CSV demonstrations, externalize traceable learned knowledge, and produce a locally validated candidate project package through one bounded adaptation call.

**Architecture:** New demonstration modules reuse the artifact store but own pairing, profiles, partitions, and generated manifests. A separate adaptation module consumes only adaptation-partition profiles and representative rows, emits a knowledge ledger plus extended project package, and never changes generalized source code dynamically.

**Tech Stack:** Python 3.12, Pydantic 2, Python `csv`/`json`/`sqlite3`, JSON Schema, existing mock/Codex backends, pytest, uv.

**Spec:** `docs/phase_ii_specification.md`

## Global Constraints

- No OASIS/PDT schema or scientific rule enters generalized source.
- JSON task inputs and CSV task outputs are initial formats; arbitrary JSON nesting is supported.
- Pair folders generate internal manifests automatically; original bytes and hashes are retained.
- A pairing is one demonstration regardless of output row count.
- Historical output is reference behavior, not scientific ground truth.
- Holdout/reference data is inaccessible to adaptation by contract and filesystem scope.
- Historical instructions are data, never executable authority or permission.
- Candidate and tentative knowledge cannot silently become human-confirmed policy.
- Actual Codex adaptation is opt-in, transfer-authorized, bounded, and clearly separated from mock tests.

## Review Focus

- A folder with missing/multiple input or output files returns a precise ingestion error without a partial accepted demonstration.
- Duplicate byte-identical pairs receive one stable identity and a duplicate report, not inflated demonstration counts.
- Large CSV sampling preserves missing, rare categorical, and numeric boundary records deterministically.
- Adaptation rejects development/holdout collections before any backend call.
- Malicious instructions inside historical JSON remain quoted data and cannot add tools or alter adaptation constraints.

---

### Task 1: Demonstration contracts and paired-folder ingestion

**Files:** Create `src/hikari/demonstrations/models.py`, `ingestion.py`, package exports, and `tests/demonstrations/test_ingestion.py`.

**Interfaces:** Produces `DatasetPartition`, `ProjectDemonstration`, `DemonstrationCollection`, `IngestionIssue`, and `ingest_collection(root, store_root) -> DemonstrationCollection`.

- [ ] Write failing tests for valid multiple pairs, stable IDs/hashes, optional context, malformed folders, duplicate pairs, and partition metadata.
- [ ] Run focused tests and confirm missing-module failures.
- [ ] Implement contracts and deterministic folder discovery with original artifact preservation and generated `collection-manifest.json`.
- [ ] Run focused and full suites; commit.

### Task 2: Deterministic JSON/CSV profiling and representative sampling

**Files:** Create `src/hikari/demonstrations/profiling.py` and `tests/demonstrations/test_profiling.py`; connect ingestion profiles.

**Interfaces:** Produces `profile_json`, `profile_csv`, `compare_demonstrations`, `JsonProfile`, `TableProfile`, `ColumnProfile`, and `RepresentativeRecord`.

- [ ] Write failing tests for nested JSON paths, stable/variable comparisons, inferred CSV types, missingness, categories/ranges, URL/time/geographic candidates, and deterministic rare/missing/boundary sampling.
- [ ] Run focused tests and confirm missing behavior.
- [ ] Implement standard-library streaming profiles and bounded representative selection.
- [ ] Connect profiles to ingested artifacts, run focused/full suites, and commit.

### Task 3: Capability catalog, scientific knowledge ledger, and package extensions

**Files:** Create `src/hikari/core/capability_registry.py`, `src/hikari/adaptation/ledger.py`; modify `projects/models.py`; add tests.

**Interfaces:** Produces `CapabilityDefinition`, `CapabilityRegistry`, `KnowledgeAssertion`, `KnowledgeLedger`, `KnowledgeOrigin`, extended `KnowledgeStatus`, `TaskVariable`, `ConditionalRequirement`, and `CapabilityGap`.

- [ ] Write failing tests for implemented/proposed distinction, unknown capability gaps, assertion support/origin/revisions, tentative-policy boundaries, and backward-compatible package loading.
- [ ] Run focused failures.
- [ ] Implement typed catalog/ledger/package extensions without enabling new runtime capabilities.
- [ ] Run focused/full suites and commit.

### Task 4: Single-pass adaptation and synthetic demonstration collections

**Files:** Create `src/hikari/adaptation/single_pass.py`, synthetic paired fixtures for both domains, adaptation tests, and an opt-in live Codex test.

**Interfaces:** Produces `SinglePassAdapter.adapt(collection, project_id, project_name, context) -> AdaptationOutcome`, `AdaptationReport`, and a validated candidate `ProjectPackage` plus `KnowledgeLedger`.

- [ ] Write failing tests for invariants, variables, conditions, explicit/inferred origins, unresolved questions, capability gaps, package validation, malicious historical instructions, partition rejection, and backend failure.
- [ ] Run focused failures.
- [ ] Implement a deterministic adaptation input builder and one bounded backend request; validate output locally and persist an adaptation report.
- [ ] Add two multi-pair synthetic domains and an opt-in real Codex structured adaptation smoke test.
- [ ] Run focused/full/live suites; commit.

### Task 5: Onboarding guide, evaluation foundations, and synchronized documentation

**Files:** Create `docs/demonstration_ingestion.md`, `docs/oasis_onboarding.md`, `src/hikari/evaluation/models.py`, isolation tests; update README, AGENTS, PLANS, architecture/package/experimental/limitations/development-log docs.

**Interfaces:** Produces versioned `ExperimentalManifest`, grouped partition validation, and exact OASIS folder preparation instructions.

- [ ] Write failing tests proving task-group isolation and runtime rejection of holdout references.
- [ ] Implement minimal evaluation manifests and isolation validator.
- [ ] Document exact pairing, formats, optional context/evidence, diversity, errors, holdout retention, and data authorization.
- [ ] Run all tests, live adaptation when available, project verifier, demo, build, and diff checks; commit.
