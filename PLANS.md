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
| M4 — Single-pass adaptation | Proposed | Paired demonstrations produce a candidate package with supported/unresolved rules |
| M5 — Iterative adaptation/evaluation | Proposed | Bounded package revision improves measurable development performance without test leakage |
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

- [ ] II-A: ingest paired JSON task inputs and CSV outputs with generated manifests.
- [ ] II-A: profile arbitrary JSON and CSV deterministically with representative sampling.
- [ ] II-A: preserve optional supplementary context/evidence and explicit partitions.
- [ ] II-B: persist an origin-aware scientific knowledge ledger.
- [ ] II-B: execute one bounded Codex-backed adaptation and emit an inspectable report.
- [ ] II-C: generate a validated candidate project package with variables, conditions, unresolved knowledge, and capability gaps.
- [ ] II-D: prepare controlled local-evidence execution contracts without claiming scientific validation.
- [ ] II-E foundation: enforce grouped adaptation/development/holdout isolation.
- [ ] Publish the concise OASIS demonstration onboarding guide once ingestion is stable.
