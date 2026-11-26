# HIKARI Living Development Plan

This document tracks implementation status against the foundational [research brief](docs/research_brief.md). Checked items require repository evidence and passing validation.

## Current sprint: foundational execution substrate

- [x] Establish HIKARI identity, branding, independent repository, and static documentation.
- [x] Preserve the technical research brief with HIKARI naming.
- [x] Verify installed Python and Codex environments without exposing credentials.
- [x] Demonstrate one bounded, read-only, ephemeral nested `codex exec` call.
- [x] Complete and record the bounded open-source architecture review.
- [x] Establish Python 3.12 packaging and isolated dependency management.
- [x] Implement typed task, agent, backend, tool, budget, result, and trace contracts.
- [x] Implement deterministic mock and bounded Codex CLI reasoning backends.
- [x] Implement the execution engine, tool registry, and inspectable run logging.
- [x] Implement initial evidence models, content-addressed artifact storage, and lineage queries.
- [x] Implement and validate a minimal portable project package.
- [x] Run a synthetic evidence-extraction demonstration through the generalized substrate.
- [x] Complete unit, integration, architectural-isolation, and optional live-backend tests.

## Milestone status

| Milestone | Status | Exit signal |
|---|---|---|
| M0 — Architecture and environment | Complete for initial increment | Decisions, environment report, plan, framework review, and blockers documented |
| M1 — Execution substrate | Complete for bounded single-task scope | Mock and Codex backends share one validated result contract with retained metadata |
| M2 — Evidence and acquisition | Local foundation complete | Local artifacts and evidence lineage implemented; network acquisition deferred |
| M3 — Project package | Minimal contract complete | Two different validated synthetic packages load without generalized-code changes |
| M4 — Single-pass adaptation | Initial implementation complete | Paired demonstrations produce a validated package, ledger, report, and capability gaps; synthetic live Codex test passes |
| M5 — Iterative adaptation/evaluation | Isolation foundation implemented | Group-aware manifests reject partition leakage; scoring and refinement remain proposed |
| M6 — PDT preparation | Blocked on later inputs | Synthetic contracts proven and owner-approved PDT demonstrations available |
| M7 — Discovery/OASIS benchmarking | Proposed | Controlled comparable end-to-end experiments available |

## Validation commands

```powershell
uv sync --extra dev
uv run pytest
uv run python -m hikari.demo --output-root runs --run-id synthetic-environmental
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

## Outstanding inputs and blockers

- Firecrawl credentials are not present in the current process or repository; no live integration is attempted.
- No PDT/OASIS datasets or code are available or required for the generalized foundation.
- Scientific noninferiority margins and adjudication protocol must be defined before final benchmarking.
- Data-transfer authorization must be established before non-public evidence is sent to an external service.

## Next implementation increment

1. Add a demonstration manifest and ingestion contract with source-grouped split metadata.
2. Persist fragments, observations, derivations, and reviews transactionally with referential checks.
3. Implement a deterministic schema-profiling baseline and single-pass candidate package generation.
4. Add evaluation records and metrics before any iterative adaptation loop.
5. Define an acquisition-provider interface, then add cached/local replay before a credential-gated Firecrawl adapter.

## Phase II: demonstration-driven adaptation

Governing specification: [`docs/phase_ii_specification.md`](docs/phase_ii_specification.md). Execution plan: [`docs/superpowers/plans/2026-11-25-phase-ii-adaptation.md`](docs/superpowers/plans/2026-11-25-phase-ii-adaptation.md).

- [x] II-A: ingest paired JSON task inputs and CSV outputs with generated manifests.
- [x] II-A: profile arbitrary JSON and CSV deterministically with representative sampling.
- [x] II-A: preserve optional supplementary context/evidence and explicit partitions.
- [x] II-B: persist an origin-aware scientific knowledge ledger.
- [x] II-B: execute one bounded Codex-backed adaptation and emit an inspectable report.
- [x] II-C: generate a validated candidate project package with variables, conditions, unresolved knowledge, and capability gaps.
- [x] II-D foundation: parse controlled text, HTML, CSV, and JSON evidence with explicit locations and no scientific-validation claim.
- [x] II-E foundation: enforce grouped adaptation/development/holdout isolation.
- [x] Publish the concise OASIS demonstration onboarding guide once ingestion is stable.

## Next Phase II increment

1. Bind unseen task configurations to learned variables and execute a learned package against controlled evidence as draft observations.
2. Persist fragments, observations, derivations, and review decisions transactionally with package/run references.
3. Add schema-only, raw-demonstration, and single-pass-adaptation evaluation runners and record matching metrics.
4. Add deterministic transformations and declarative derivation execution.
5. Add PDF parsing with page-aware completeness reporting.
6. Implement bounded development-set refinement only after isolation and scoring are exercised.

## Phase III: integrated experimental research system

Governing specification: [`docs/phase_iii_specification.md`](docs/phase_iii_specification.md). Detailed execution plan: [`docs/superpowers/plans/2026-11-25-phase-iii-integrated-system.md`](docs/superpowers/plans/2026-11-25-phase-iii-integrated-system.md). Machine-readable status: [`docs/phase_iii_completion_ledger.json`](docs/phase_iii_completion_ledger.json).

The verified Phase III baseline is commit `aa395de`: 86 tests passed, two live integration tests were skipped by design, and 103 project checks passed. Work proceeds gate-by-gate without treating interfaces or unit tests as experimental demonstration.

- [x] G01: compile approved learned packages and unseen tasks into typed workflows.
- [x] G02: execute, interrupt, checkpoint, and resume workflows safely.
- [x] G03: persist scientific state and reconstruct lineage after restart.
- [x] G04: ingest all required local document formats, including page-aware PDF.
- [x] G05: execute restricted transformations and derivations.
- [ ] G06 application integration: deterministic entity and spatial services are
  tested, but packages requiring them are blocked with explicit capability gaps
  until their decisions are persisted in the generalized workflow.
- [x] G07: validate scientific evidence and abstain explicitly.
- [x] G08: review, correct, and export scientific records.
- [x] G09: manage immutable project-package lifecycles.
- [x] G10-G11: run isolated comparative evaluations with enforceable holdout boundaries.
- [x] G12: refine packages through bounded development-set evaluation.
- [x] G13-G15: acquire, discover, assess gaps, and conduct bounded follow-up collection.
- [x] G16 implementation: operate onboarding, adaptation, package approval, local/replay collection, evidence review/correction/export, controlled evaluation, and diagnostics through a localhost workbench.
- [x] Verify all applicable integrated scenarios and publish the Phase III report; retain authorized live Firecrawl as an explicit external blocker.

The Phase III gates have implementation evidence at different maturity levels. G06
remains a tested component rather than an application-integrated capability. The local
workbench is a thin Streamlit layer over application services; its actual localhost
runtime and controlled comparison page were exercised through Streamlit's agent API.
The deterministic suite currently passes 233 tests with five opt-in live integrations
skipped. A continuous workbench run used actual Codex for adaptation and unseen-task
extraction, reached human review, accepted six fields, and exported one record with
provenance. Live Firecrawl remains externally blocked, actual scientific treatment
comparisons remain unexecuted, and independent frozen transfer remains future work.
