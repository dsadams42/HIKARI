# Nominatim Geocoding Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add auditable forward and reverse geocoding through a provider-neutral service whose first live adapter is policy-compliant Nominatim.

**Architecture:** Immutable geocoding requests, candidates, and outcomes sit between task/project intent and existing entity/spatial resolution. A provider protocol isolates Nominatim HTTP behavior; a service owns caching, ambiguity, persistence, and authorization. The public endpoint is a deliberately enabled bounded provider, never a bulk-geocoding default.

**Tech Stack:** Python 3.12, Pydantic 2, SQLite, `urllib`, Pytest, Streamlit 1.57+

**Spec:** `docs/superpowers/specs/2026-11-26-geocoding-document-intelligence-translation-design.md`

## Global Constraints

- Preserve original place text and coordinates; geocoder results are derived candidates, not scientific truth.
- Public Nominatim: one request/second maximum, identifying User-Agent, caching, attribution, no autocomplete, and no systematic/bulk lookup.
- Require explicit external-transfer authorization and reject confidential/policy-blocked query material.
- Never fabricate coordinates or silently approve ambiguous candidates.
- Keep endpoint/provider replaceable and project-independent.

## Review Focus

- Equivalent cached requests with reordered structured fields must not trigger a second HTTP call; Task 2 tests canonical cache keys.
- Concurrent public-endpoint requests must still respect one application-wide request/second; Task 2 tests a shared limiter.
- Reverse lookup near administrative boundaries must remain a candidate requiring review rather than an authoritative region; Task 3 tests ambiguity propagation.
- Redirects or responses from an unapproved host must be rejected before content is trusted; Task 2 tests host validation.
- Secret-like or prohibited query metadata must never enter logs/cache/provider requests; Task 4 tests redaction and denial.

---

### Task 1: Geocoding contracts and capability vocabulary

**Files:**
- Create: `src/hikari/geocoding/models.py`
- Create: `src/hikari/geocoding/base.py`
- Create: `src/hikari/geocoding/__init__.py`
- Modify: `src/hikari/core/capabilities.py`
- Modify: `src/hikari/core/capability_registry.py`
- Test: `tests/geocoding/test_models.py`
- Test: `tests/core/test_capability_registry.py`

**Interfaces:**
- Produces: `GeocodingPolicy`, `ForwardGeocodeRequest`, `ReverseGeocodeRequest`, `GeocodeCandidate`, `GeocodeResponse`, `GeocodeDisposition`, and `GeocodingProvider.forward()/reverse()`.
- Produces: implemented capability `geocoding` with operations `forward_geocode`, `reverse_geocode`, `rank_candidates`, and `cache_lookup`.

- [ ] **Step 1: Write failing contract tests** for bounded results, WGS84 coordinates/bounds, safe HTTPS endpoints, explicit public-endpoint User-Agent, immutable attribution/license fields, and prohibited autocomplete/systematic modes.
- [ ] **Step 2: Run `pytest tests/geocoding/test_models.py tests/core/test_capability_registry.py -q`** and verify failures are caused by missing contracts/capability.
- [ ] **Step 3: Implement the exact interfaces** with frozen, extra-forbid Pydantic models and one provider protocol; keep transport details out of contracts.
- [ ] **Step 4: Run the focused tests and `uvx ty check src/hikari/geocoding src/hikari/core`**; expect all pass.
- [ ] **Step 5: Commit** with `feat: define generalized geocoding contracts`.

### Task 2: Nominatim provider, cache, and public-service enforcement

**Files:**
- Create: `src/hikari/geocoding/cache.py`
- Create: `src/hikari/geocoding/nominatim.py`
- Test: `tests/geocoding/test_nominatim.py`
- Test: `tests/security/test_geocoding_boundaries.py`

**Interfaces:**
- Consumes: Task 1 request/response/provider contracts.
- Produces: `GeocodingCache`, `PublicNominatimRateLimiter`, `NominatimConfig`, and `NominatimProvider`.
- `NominatimProvider` accepts injected transport, monotonic clock, wall clock, and sleeper for deterministic tests.

- [ ] **Step 1: Write failing replay-style tests** for forward/reverse parameter mapping, `jsonv2`, result bounds, structured address/name fields, attribution, canonical cache keys, cache reuse, no-match, malformed JSON, bounded bytes/results, timeout/429 behavior, redirects, and shared rate limiting.
- [ ] **Step 2: Run `pytest tests/geocoding/test_nominatim.py tests/security/test_geocoding_boundaries.py -q`** and observe the expected missing-provider failures.
- [ ] **Step 3: Implement the provider** with `urllib`, fixed accepted response fields, HTTPS/host validation, one-request/second public limiter, atomic JSON cache entries, bounded retries honoring budgets, and provider event records.
- [ ] **Step 4: Run focused tests and `uvx ty check src/hikari/geocoding`**; expect all pass.
- [ ] **Step 5: Commit** with `feat: add policy-compliant Nominatim provider`.

### Task 3: Project policy, persistence, and scientific-resolution integration

**Files:**
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/compiler/compiler.py`
- Modify: `src/hikari/application/services.py`
- Modify: `src/hikari/persistence/database.py`
- Modify: `src/hikari/persistence/repository.py`
- Modify: `src/hikari/persistence/models.py`
- Test: `tests/projects/test_geocoding_policy.py`
- Test: `tests/persistence/test_geocoding_repository.py`
- Test: `tests/integration/test_geocoding_workflow.py`

**Interfaces:**
- Produces: optional `ProjectPackage.geocoding_policy: GeocodingPolicy | None` requiring the `geocoding` capability.
- Produces: `GeocodingRecord` persistence and repository methods `add_geocoding_record()`, `get_geocoding_record()`, and `geocoding_records_for_run()`.
- Produces: application handler `_geocode_entities()` ordered before `entity_resolution` and `spatial_resolution`.

- [ ] **Step 1: Write failing tests** proving package validation, compiler ordering, immutable persistence/restart, request/result lineage, forward lookup for candidate entities lacking coordinates, reverse lookup only when explicitly requested, and ambiguous/no-match outcomes requiring review.
- [ ] **Step 2: Run the three focused files** and verify failures identify the missing policy, migration, and handler.
- [ ] **Step 3: Implement policy validation, schema migration, repository records, and handler integration**; associate candidates through existing resolvers without automatically confirming them.
- [ ] **Step 4: Run focused tests plus `tests/resolution/test_resolution.py` and source type checking**; expect all pass.
- [ ] **Step 5: Commit** with `feat: integrate geocoding with scientific resolution`.

### Task 4: CLI, workbench, and operator diagnostics

**Files:**
- Modify: `src/hikari/cli.py`
- Create: `src/hikari/workbench/app_pages/geocoding.py`
- Modify: `src/hikari/workbench/app.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Test: `tests/application/test_geocoding_cli.py`
- Test: `tests/workbench/test_geocoding_workbench.py`
- Test: `tests/security/test_geocoding_boundaries.py`

**Interfaces:**
- Produces CLI `geocode forward`, `geocode reverse`, and `geocode status` diagnostics with `--authorize-external-transfer` and bounded budgets.
- Produces workbench diagnostics/candidate inspection with visible attribution and no unrestricted endpoint or credential exposure.

- [ ] **Step 1: Write failing CLI/workbench/security tests** for diagnostic lookup, cached status, missing authorization, redacted logs, ambiguity display, attribution, and exact endpoint/User-Agent diagnostics.
- [ ] **Step 2: Run focused tests** and confirm missing-command/page failures.
- [ ] **Step 3: Implement thin CLI and Streamlit surfaces** over the service; diagnostic calls never promote observations.
- [ ] **Step 4: Run focused tests and Streamlit AppTest**; expect all pass without new warnings.
- [ ] **Step 5: Commit** with `feat: expose geocoding operator tools`.

### Task 5: Live verification, documentation, and full validation

**Files:**
- Create: `tests/integration/test_live_nominatim.py`
- Modify: `README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/evidence_model.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/open_source_review.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/phase_iv_completion_ledger.json`

**Interfaces:**
- Produces an opt-in live test gated by explicit environment authorization and a valid identifying User-Agent.
- Documents public-service restrictions and provider replacement/self-hosting path.

- [ ] **Step 1: Write the opt-in test** for one forward and one reverse lookup, cache replay without an extra request, attribution, and candidate review state; default execution must skip.
- [ ] **Step 2: Run deterministic geocoding/security/integration tests** and verify the live test skips without authorization.
- [ ] **Step 3: Execute the bounded live test only with approved public query text and authorization**, retaining the result/cache artifact; if unavailable, record the exact blocker rather than pass it.
- [ ] **Step 4: Update documentation and completion ledger** with implemented/tested/live status and limitations.
- [ ] **Step 5: Run full `pytest -q`, `uvx ty check src`, `tests/verify-project.ps1`, JSON validation, and `git diff --check`**; expect green except accurately gated live skips.
- [ ] **Step 6: Commit** with `test: verify generalized geocoding`.
