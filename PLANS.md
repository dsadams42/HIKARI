# HIKARI Living Development Plan

This document tracks implementation status against the foundational [research brief](docs/research_brief.md). Checked items require repository evidence and passing validation.

## Current sprint: foundational execution substrate

- [x] Establish HIKARI identity, branding, independent repository, and static documentation.
- [x] Preserve the technical research brief with HIKARI naming.
- [x] Verify installed Python and Codex environments without exposing credentials.
- [x] Demonstrate one bounded, read-only, ephemeral nested `codex exec` call.
- [ ] Complete and record the bounded open-source architecture review.
- [ ] Establish Python 3.12 packaging and isolated dependency management.
- [ ] Implement typed task, agent, backend, tool, budget, result, and trace contracts.
- [ ] Implement deterministic mock and bounded Codex CLI reasoning backends.
- [ ] Implement the execution engine, tool registry, and inspectable run logging.
- [ ] Implement initial evidence models, content-addressed artifact storage, and lineage queries.
- [ ] Implement and validate a minimal portable project package.
- [ ] Run a synthetic evidence-extraction demonstration through the generalized substrate.
- [ ] Complete unit, integration, architectural-isolation, and optional live-backend tests.

## Milestone status

| Milestone | Status | Exit signal |
|---|---|---|
| M0 — Architecture and environment | In progress | Decisions, environment report, plan, framework review, and blockers documented |
| M1 — Execution substrate | In progress | Mock and Codex backends share one validated execution path with retained metadata |
| M2 — Evidence and acquisition | Started narrowly | Local artifact and evidence lineage work; network acquisition deferred |
| M3 — Project package | Started narrowly | One validated synthetic package executes without generalized-code changes |
| M4 — Single-pass adaptation | Proposed | Paired demonstrations produce a candidate package with supported/unresolved rules |
| M5 — Iterative adaptation/evaluation | Proposed | Bounded package revision improves measurable development performance without test leakage |
| M6 — PDT preparation | Blocked on later inputs | Synthetic contracts proven and owner-approved PDT demonstrations available |
| M7 — Discovery/OASIS benchmarking | Proposed | Controlled comparable end-to-end experiments available |

## Validation commands

```powershell
uv sync --extra dev
uv run pytest
uv run python -m hikari.demo
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

## Outstanding inputs and blockers

- Firecrawl credentials are not present in the current process or repository; no live integration is attempted.
- No PDT/OASIS datasets or code are available or required for the generalized foundation.
- Scientific noninferiority margins and adjudication protocol must be defined before final benchmarking.
- Data-transfer authorization must be established before non-public evidence is sent to an external service.

