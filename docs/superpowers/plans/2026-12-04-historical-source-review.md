# Superseded Historical Demonstration Source Review Plan

> This provisional plan is retained as development history only. It included an
> OASIS-specific translator that is no longer part of HIKARI. The active generalized
> design and implementation plan are:
>
> - `docs/superpowers/specs/2026-12-04-historical-source-review-design.md`
> - `docs/superpowers/plans/2026-12-04-generalized-historical-evidence-linking.md`
>
> Do not implement the project-specific adapters or schema-v1 contracts described below.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give HIKARI portable claim-linked historical source packets, bounded adaptation evidence context, and explicitly authorized Codex-web source review.

**Architecture:** Add typed source-packet contracts beside existing demonstration models, ingest snapshots through `ArtifactStore`, and construct compact evidence context deterministically. A provider-neutral review service uses the existing `AcquisitionProvider` interface; Codex web is selected by CLI/workbench initially and Firecrawl can be substituted later.

**Tech Stack:** Python 3.12, Pydantic v2, existing HIKARI acquisition providers and artifact store, argparse/browser workbench, pytest.

**Spec:** `docs/superpowers/specs/2026-12-04-historical-source-review-design.md`

## Global Constraints

- Preserve legacy demonstration manifests and existing paired JSON/CSV ingestion.
- Codex-web retrieval is always `model_mediated_provisional` and requires human review.
- Live review requires explicit authorization and cumulative request/result/byte budgets.
- Never mutate historical source records when adding a live recheck.
- Do not expose holdout demonstrations during adaptation or source review.
- Do not add a second artifact store or acquisition stack.
- Do not store credentials, complete prompts, or model reasoning.

## Review Focus

- Manifest paths that escape the demonstration folder must fail before file access; Task 1 tests traversal.
- Duplicate URLs across claims must create one source retrieval; Task 3 tests deduplication.
- Non-UTF-8 or binary source artifacts must remain storable while adaptation uses only textual excerpts; Tasks 1 and 2 test this split.
- A changed current webpage must remain a recheck rather than replacing historical content; Task 3 tests immutability.
- Holdout source packets must never enter adaptation or live review; Tasks 2 and 3 test partition denial.

---

### Task 1: Portable source packets and ingestion

**Files:**
- Create: `src/hikari/demonstrations/sources.py`
- Modify: `src/hikari/demonstrations/models.py`
- Modify: `src/hikari/demonstrations/ingestion.py`
- Test: `tests/demonstrations/test_source_packets.py`

**Interfaces:**
- Produces: `HistoricalSource`, `HistoricalClaimLink`, `HistoricalSourcePacket`, `load_source_packet(folder: Path) -> HistoricalSourcePacket | None`.
- Produces: backward-compatible `ProjectDemonstration.source_packet`.

- [ ] Write failing tests for valid packet ingestion, legacy compatibility, traversal rejection, hash mismatch, invalid public URI, and binary artifact preservation.
- [ ] Run `uv run pytest tests/demonstrations/test_source_packets.py -q` and verify failures are due to missing contracts.
- [ ] Implement source contracts, validation, artifact persistence, and collection identity inclusion.
- [ ] Run the focused ingestion tests and existing demonstration tests to green.
- [ ] Commit the task.

### Task 2: Bounded evidence context

**Files:**
- Create: `src/hikari/adaptation/source_context.py`
- Modify: `src/hikari/adaptation/single_pass.py`
- Test: `tests/adaptation/test_source_context.py`

**Interfaces:**
- Consumes: `ProjectDemonstration.source_packet` from Task 1.
- Produces: `build_source_context(demonstration, *, limits: SourceContextLimits = ...) -> dict[str, Any]`.

- [ ] Write failing tests for claim-linked excerpts, field/observation diversity, deterministic limits, binary omission, and holdout denial.
- [ ] Run `uv run pytest tests/adaptation/test_source_context.py -q` and verify RED.
- [ ] Implement deterministic selection and replace opaque-only adaptation evidence context with the bounded packet summary while retaining artifact IDs for compatibility.
- [ ] Run focused adaptation and existing single-pass tests to green.
- [ ] Commit the task.

### Task 3: Provider-neutral live source review

**Files:**
- Create: `src/hikari/demonstrations/source_review.py`
- Test: `tests/demonstrations/test_source_review.py`

**Interfaces:**
- Consumes: `HistoricalSourcePacket`, `AcquisitionProvider`, and `ArtifactStore`.
- Produces: `HistoricalSourceReviewer.review(packet, *, allow_search: bool = True) -> HistoricalSourceReview` and immutable recheck/candidate models.

- [ ] Write failing tests for authorization denial, one retrieval per URL, quote location, retrieval failure, one moved-source search, unchanged historical records, provisional Codex fidelity, and holdout denial.
- [ ] Run `uv run pytest tests/demonstrations/test_source_review.py -q` and verify RED.
- [ ] Implement bounded retrieval, normalized quote matching, immutable rechecks, and optional single discovery search using the existing provider API.
- [ ] Run source-review and acquisition-provider tests to green.
- [ ] Commit the task.

### Task 4: Source packet preparation and Codex-web CLI

**Files:**
- Create: `src/hikari/demonstrations/source_preparation.py`
- Modify: `src/hikari/cli.py`
- Test: `tests/demonstrations/test_source_preparation.py`
- Test: `tests/application/test_cli.py`

**Interfaces:**
- Produces: `prepare_source_packets(root: Path, *, format_hint: str = "auto") -> SourcePreparationReport`.
- Produces CLI command `hikari review-demonstration-sources` with explicit Codex authorization and acquisition budgets.

- [ ] Write failing tests for generic source-column discovery, OASIS item/bundle/attribute/quote mappings, URL deduplication, portable files, dry preparation, and authorization-required live review.
- [ ] Run focused tests and verify RED.
- [ ] Implement generic preparation, the bounded OASIS adapter, and Codex-web CLI wiring.
- [ ] Run focused preparation and CLI tests to green.
- [ ] Commit the task.

### Task 5: Browser workbench source-review controls

**Files:**
- Modify: `src/hikari/workbench/browser/server.py`
- Modify: `src/hikari/workbench/browser/static/app.js`
- Modify: `src/hikari/workbench/browser/static/app.css`
- Modify: `src/hikari/workbench/viewmodels.py`
- Test: `tests/workbench/test_browser_workspace.py`
- Test: `tests/workbench/test_intake_conversation.mjs`

**Interfaces:**
- Consumes: Task 4 preparation and Task 3 review service.
- Produces: source coverage status plus explicit `Review cited sources live` action using Codex web.

- [ ] Write failing backend/UI structure tests for source counts, disabled-by-default authorization, visible budgets/fidelity, and review status.
- [ ] Run focused workbench tests and verify RED.
- [ ] Add API and UI controls without granting browsing to the adaptation model.
- [ ] Run workbench Python and JavaScript tests to green.
- [ ] Commit the task.

### Task 6: Germany corpus retrofit, documentation, and full verification

**Files:**
- Modify: `README.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/development_log.md`
- External output: `/Users/q8v/Documents/Codex/HIKARI_OASIS_Germany_Demonstrations_2026-11-30/**/evidence/source-*.json`
- External output: `/Users/q8v/Documents/Codex/HIKARI_OASIS_Germany_Demonstrations_2026-11-30/**/evidence/source_artifacts/`

**Interfaces:**
- Consumes: the source-preparation CLI and Codex-web review command.
- Produces: upgraded portable Germany demonstration corpus and documented operator workflow.

- [ ] Run dry preparation against all six demonstrations and verify every sourced output row is indexed and duplicate URL retrieval is deduplicated.
- [ ] Write the portable packet files to the Germany corpus; run live Codex review only when explicit network authorization is available.
- [ ] Re-ingest the upgraded corpus and verify a sampled value resolves to its source and excerpt.
- [ ] Update operator documentation with provider fidelity and future Firecrawl switch instructions.
- [ ] Run `uv run ruff check .`, `uv run ty check`, `uv run pytest -q`, and `git diff --check`.
- [ ] Request a whole-branch code review, fix critical/important findings with RED-to-GREEN tests, and commit the final result.
