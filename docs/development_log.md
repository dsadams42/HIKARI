# HIKARI Development Log

## 2026-11-25 — Project initialization

### Scope

Established HIKARI as an independent scientific research and software-development workspace. This initialization is limited to project identity, foundational documentation, original visual branding, a static introductory landing page, local version control, and verification.

### Decisions

- Adopted **HIKARI — Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence** as the official project identity.
- Adopted **Generalized by design. Specialized through learning.** as the official tagline.
- Defined `docs/project_identity.md` as the authoritative identity reference.
- Selected a dependency-free HTML/CSS/SVG documentation approach so the landing page can be opened directly in a browser.
- Established an original hexagonal emblem with six reconfigurable circuit connections and cyan accents.
- Preserved OASIS as a future benchmark and experimental control, not a code or architectural foundation.

### Explicitly deferred

No agent orchestration, reasoning-backend integration, crawling, Firecrawl integration, evidence model, adaptation agent, scientific evaluation framework, project-specific workflow, or local language-model infrastructure was implemented during initialization.

### Verification

- Validated 103 project-contract checks covering required artifacts, canonical identity language, intended-capability framing, SVG/XML and HTML structure, local asset resolution, responsive and print styling, status boundaries, and PNG preview signatures.
- Confirmed the landing page returns HTTP 200 from a local static server.
- Inspected the rendered landing page at desktop width and at 390 × 844 and 320 × 800 mobile viewports.
- Added a readable, reflowing mobile alternative to the conceptual architecture figure and explicitly marked the initial backend and benchmark as planned.
- Inspected PNG renders of the emblem, wordmark, light logo, and dark logo against their intended backgrounds.
- Confirmed the local Git repository has no remote configured.

### Next input

Await the comprehensive technical research and development specification before making consequential architectural decisions.

## 2026-11-25 — Initial generalized execution substrate

### Implemented

- Preserved the technical research brief under HIKARI naming and completed environment, open-source, and dependency reviews.
- Selected a lightweight custom Python 3.12 substrate rather than adopting a complete external agent framework.
- Added frozen top-level task, agent, tool, budget, request, result, validation, usage, and trace contracts, with defensive execution snapshots and independent output revalidation.
- Added deterministic mock and bounded `codex exec` backends sharing local JSON Schema validation.
- Added explicit tool registration, agent allowlists, a single-task execution engine, atomic manifests, and append-only events.
- Added generalized evidence objects, SHA-256 content-addressed bytes with distinct acquisition records in SQLite, and transitive lineage through source artifacts.
- Added a minimal JSON/YAML project-package contract with epistemic statuses, unresolved questions, stable digests, and comparisons.
- Added two distinct synthetic packages and a deterministic source-to-observation demonstration.

### Verification evidence

- The normal Python suite passed with 47 tests and one intentionally skipped opt-in live test.
- The opt-in Codex integration test passed against the locally authenticated Codex CLI 0.147.0 and returned schema-valid structured output.
- The deterministic demonstration completed successfully and wrote `runs/first-session-reviewed` with agent, artifact, fragment, observation, request, result, events, manifest, content object, and SQLite metadata.
- Generalized-source isolation tests found no PDT, OASIS, or Population Digital Twin logic in `src/hikari`.

### Explicitly deferred

No demonstration ingestion, adaptation loop, Firecrawl integration, web crawling, multi-step orchestration, experiment scoring, PDT package, OASIS comparison, or local-model inference was implemented. The successful synthetic example validates plumbing and provenance only; it is not a scientific performance result.

### Pre-merge review remediation

Independent review identified trust-boundary and reproducibility gaps before merge. The live backend now requires explicit transfer authorization, disables native execution/browser/app/plugin surfaces, and fingerprints rather than persists raw stderr. Execution now records terminal backend and serialization failures, rejects run-ID reuse, defensively snapshots and revalidates requests, activates agent instructions/criteria/budgets, records the effective budget, and blocks unimplemented capabilities including scientific validation. Artifact content deduplication now preserves separate acquisition records, SQLite handles close deterministically, lineage rejects ambiguous identifiers and reaches source artifacts, and the synthetic observation is constructed from the validated backend result with an exact source span.

