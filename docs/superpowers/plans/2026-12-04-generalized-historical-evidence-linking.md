# Generalized Historical Evidence Linking Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the project-specific historical evidence translator with a generalized claim-first semantic evidence-linking pipeline.

**Architecture:** Deterministic preparation converts arbitrary output cells and row-associated citations into schema-v2 candidate claims and source records. A backend-neutral linker proposes exact passage relationships against bounded archived source segments; deterministic validation gates those links before bounded evidence reaches adaptation.

**Tech Stack:** Python 3.12, Pydantic v2, existing HIKARI `ReasoningBackend`, `ArtifactStore`, acquisition providers, Starlette Workbench, pytest.

**Spec:** `docs/superpowers/specs/2026-12-04-historical-source-review-design.md`

## Global Constraints

- No benchmark-specific artifact names, field names, evidence groups, formula concepts, or facility logic in `src/hikari`.
- Preparation requires no network or reasoning call.
- Source acquisition and semantic linking remain independently authorized and budgeted.
- Holdout demonstrations cannot enter source review, linking, or adaptation.
- Model output cannot create or alter historical values, sources, segments, or quotes.
- Full source bytes remain outside adaptation prompts by default.
- Codex web remains provisional; Firecrawl remains a provider-neutral future implementation.

## Review Focus

- Serialized URL lists, punctuation, and mixed text/URL cells must produce valid public citations without corrupting adjacent text; Task 2 tests this.
- Empty, URL-only, duplicate, and non-scalar cells must not create duplicate or meaningless candidate claims; Task 2 tests this.
- A linker response with an invented ID, absent quote, wrong source segment, or contradictory value/unit must fail closed; Task 3 tests this.
- One claim supported by multiple sources and one source supporting multiple claims must remain representable; Tasks 1 and 3 test this.
- Unavailable source snapshots and backend failures must leave claims unresolved without blocking legacy demonstration ingestion; Tasks 3 and 4 test this.

---

### Task 1: Schema-v2 claim and evidence-link contracts

**Files:**
- Modify: `src/hikari/demonstrations/sources.py`
- Modify: `tests/demonstrations/test_source_packets.py`

**Interfaces:**
- Produces: `HistoricalCandidateClaim`, `HistoricalCitationScope`, `HistoricalEvidenceLink`, `EvidenceRelationshipStatus`, `EvidenceVerificationStatus`, and schema-v2 `HistoricalSourcePacket(sources, claims, citation_scopes, evidence_links)`.
- Preserves: validated public URIs, safe snapshot paths, content hashes, and legacy demonstrations without packets.

- [ ] **Step 1: Write failing schema-v2 tests**
  - Assert claims do not contain source IDs or quotes.
  - Assert citation scopes associate row claims with cited sources without claiming support.
  - Assert several evidence links may reference one claim and one source may reference several claims.
  - Assert unknown claim/source IDs, duplicate IDs, invalid segment offsets, and verified links without exact quotes are rejected.
  - Assert a schema-v1 packet is rejected with a clear regeneration message.

- [ ] **Step 2: Run the packet tests and confirm RED**

Run: `uv run pytest -q tests/demonstrations/test_source_packets.py`

Expected: FAIL because schema-v2 contracts do not exist.

- [ ] **Step 3: Implement the schema-v2 models and cross-reference validators**

- [ ] **Step 4: Run the packet tests and confirm GREEN**

Run: `uv run pytest -q tests/demonstrations/test_source_packets.py`

Expected: PASS.

- [ ] **Step 5: Commit**

Commit: `Generalize historical evidence packet contracts`

### Task 2: Generic candidate and citation preparation

**Files:**
- Modify: `src/hikari/demonstrations/source_preparation.py`
- Modify: `src/hikari/cli.py`
- Modify: `tests/demonstrations/test_source_preparation.py`
- Modify: `tests/application/test_cli.py`

**Interfaces:**
- Consumes: schema-v2 packet contracts from Task 1.
- Produces: `prepare_source_packets(root: Path) -> SourcePreparationReport` with generic cell-level claims and row-associated sources.
- Removes: `format_hint`, structured artifact parsing, and all project-specific preparation tests.

- [ ] **Step 1: Write failing generic preparation tests**
  - Detect public URLs in arbitrary columns, JSON-like lists, and delimited strings.
  - Build one candidate claim per non-empty non-URL scalar cell using stable row/column identity.
  - Create one citation scope per sourced row, associating its candidate IDs and source IDs without asserting support.
  - Ignore empty cells and exact URL values, deduplicate citations, and avoid project-specific evidence files.
  - Confirm CLI no longer accepts `--format-hint`.

- [ ] **Step 2: Run preparation and CLI tests and confirm RED**

Run: `uv run pytest -q tests/demonstrations/test_source_preparation.py tests/application/test_cli.py`

Expected: FAIL because preparation still contains structured project parsing.

- [ ] **Step 3: Implement generic URL extraction and candidate generation**

- [ ] **Step 4: Run preparation and CLI tests and confirm GREEN**

Run: `uv run pytest -q tests/demonstrations/test_source_preparation.py tests/application/test_cli.py`

Expected: PASS.

- [ ] **Step 5: Commit**

Commit: `Generate generic historical candidate claims`

### Task 3: Bounded source segmentation and semantic evidence linking

**Files:**
- Create: `src/hikari/demonstrations/source_linking.py`
- Create: `tests/demonstrations/test_source_linking.py`
- Modify: `src/hikari/demonstrations/source_preparation.py`
- Modify: `tests/demonstrations/test_source_review.py`

**Interfaces:**
- Consumes: reviewed schema-v2 source packets, archived source bytes, and `ReasoningBackend`.
- Produces: `link_prepared_sources(root: Path, workspace: Path, backend: ReasoningBackend, *, limits: SourceLinkingLimits = ...) -> SourceLinkingRunReport`.
- Persists: stable source segments, immutable linker proposal results, deterministic validation results, and updated packet evidence links.

- [ ] **Step 1: Write failing segmentation tests**
  - Stable segment IDs derive from source hash and character offsets.
  - Segment boundaries and bounded context remain reproducible.
  - Missing snapshots leave claims unresolved.

- [ ] **Step 2: Write failing linker and validation tests**
  - Valid exact-quote proposals become verified evidence links.
  - Multi-source and multi-claim proposals are preserved.
  - Invented IDs, absent quotes, wrong segment/source relationships, and numeric contradictions are rejected.
  - Malformed first output receives one bounded repair attempt; terminal failure leaves claims unresolved.
  - Holdout linking is rejected.

- [ ] **Step 3: Run linking tests and confirm RED**

Run: `uv run pytest -q tests/demonstrations/test_source_linking.py tests/demonstrations/test_source_review.py`

Expected: FAIL because the linker does not exist.

- [ ] **Step 4: Implement deterministic segmentation, reasoning requests, and fail-closed verification**

- [ ] **Step 5: Run linking tests and confirm GREEN**

Run: `uv run pytest -q tests/demonstrations/test_source_linking.py tests/demonstrations/test_source_review.py`

Expected: PASS.

- [ ] **Step 6: Commit**

Commit: `Add generalized historical evidence linking`

### Task 4: Adaptation, CLI, and Workbench integration

**Files:**
- Modify: `src/hikari/adaptation/source_context.py`
- Modify: `tests/adaptation/test_source_context.py`
- Modify: `src/hikari/cli.py`
- Modify: `tests/application/test_cli.py`
- Modify: `src/hikari/workbench/browser/source_reviews.py`
- Modify: `src/hikari/workbench/browser/server.py`
- Modify: `src/hikari/workbench/browser/static/app.js`
- Modify: `tests/workbench/test_browser_workspace.py`

**Interfaces:**
- Consumes: schema-v2 packets and `link_prepared_sources`.
- Produces: bounded adaptation context containing candidate counts plus verified, ambiguous, unsupported, and unresolved link summaries.
- Adds: an explicit CLI linking action and a Workbench linking action using the configured reasoning backend.

- [ ] **Step 1: Write failing adaptation-context tests**
  - Verified links expose exact quote, bounded excerpt, source fidelity, and link status.
  - Unsupported and unresolved claims are counted but cannot masquerade as verified evidence.
  - Context limits remain deterministic across fields and observations.

- [ ] **Step 2: Write failing CLI and Workbench tests**
  - Preparation, live review, and semantic linking remain distinct.
  - Linking requires explicit external-reasoning authorization.
  - Workbench reports candidate, linked, unsupported, ambiguous, unavailable, and verified counts.
  - Existing legacy workflows remain loadable.

- [ ] **Step 3: Run integration tests and confirm RED**

Run: `uv run pytest -q tests/adaptation/test_source_context.py tests/application/test_cli.py tests/workbench/test_browser_workspace.py`

Expected: FAIL because schema-v2 context and linker controls are absent.

- [ ] **Step 4: Implement adaptation, CLI, server, and UI wiring**

- [ ] **Step 5: Run integration tests and confirm GREEN**

Run: `uv run pytest -q tests/adaptation/test_source_context.py tests/application/test_cli.py tests/workbench/test_browser_workspace.py`

Expected: PASS.

- [ ] **Step 6: Commit**

Commit: `Integrate generalized evidence linking into adaptation`

### Task 5: Corpus regeneration, documentation, and verification

**Files:**
- Modify: `README.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/development_log.md`
- Modify: `docs/superpowers/plans/2026-12-04-historical-source-review.md`
- External generated corpus: `/Users/q8v/Documents/Codex/HIKARI_OASIS_Germany_Demonstrations_2026-11-30`

**Interfaces:**
- Consumes: Tasks 1-4.
- Produces: regenerated generic schema-v2 Germany packets without reading project-specific trace files and current operator documentation.

- [ ] **Step 1: Update documentation to describe candidate preparation, source review, semantic linking, provisional fidelity, and experimental conditions**

- [ ] **Step 2: Regenerate Germany source packets using output tables and citations only**

- [ ] **Step 3: Run a bounded linker pass on the regenerated development demonstrations**

- [ ] **Step 4: Re-ingest all six demonstrations and verify no project-specific trace file was read**

- [ ] **Step 5: Run complete verification**

Run:

```bash
uvx ruff check --isolated --select E4,E7,E9,F,I src tests
uvx ty check src/hikari
uv run pytest -q
git diff --check
```

Expected: all commands exit zero.

- [ ] **Step 6: Commit**

Commit: `Document generalized historical evidence linking`
