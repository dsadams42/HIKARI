# HIKARI Phase III Development Specification

**Release target:** HIKARI v0.1 — Integrated Experimental Research System  
**Governing principle:** Generalized by design. Specialized through learning.

This document records the governing Phase III specification supplied by the project owner on 2026-11-25. It supplements the foundational [research brief](research_brief.md) and [Phase II specification](phase_ii_specification.md). Where immediate implementation priorities differ, this document governs Phase III while preserving the original scientific hypothesis and architectural boundaries.

## Objective

Phase III turns HIKARI from a substrate that can ingest demonstrations and represent learned project knowledge into an integrated experimental system that operationalizes that knowledge. The complete research sequence is:

1. ingest historical task configurations and scientific output tables;
2. profile demonstrations and optional context;
3. learn explicit, abstracted, inferred, conditional, and unresolved knowledge;
4. generate, inspect, version, and approve an executable project package;
5. interpret a previously unseen task and compile a bounded workflow;
6. discover or receive evidence, acquire and parse it, extract and transform claims, synthesize observations, and execute supported derivations;
7. validate evidence support, identify gaps, perform bounded follow-up collection, and abstain when necessary;
8. present draft observations for human review, correction, and export with complete provenance;
9. evaluate treatments and refine packages using development data while keeping holdout references isolated.

HIKARI v0.1 is an experimental research system, not an enterprise production platform. Scientific equivalence to OASIS remains an untested research question until authorized PDT experiments are performed.

## Architectural subsystems

- **Project adaptation subsystem:** demonstration ingestion, knowledge extraction/abstraction/induction, ambiguity assessment, package generation, and experimental refinement.
- **Project execution compiler:** validates a package and unseen task, binds variables, evaluates conditional requirements, checks capabilities, and constructs an executable workflow.
- **Generalized execution subsystem:** performs project-independent scientific operations through explicit typed capabilities.
- **Evidence and scientific persistence subsystem:** preserves artifacts, fragments, entities, claims, observations, derivations, reviews, corrections, and complete lineage.
- **Experimental evaluation subsystem:** executes isolated treatments, matches outputs, calculates scientific and operational metrics, and compares packages.
- **Operator workbench:** a thin local application over backend services for onboarding, adaptation, execution, review, export, and experiments.

Project-specific scientific behavior must reside in validated project packages. Adaptation must not rewrite generalized source code, grant itself tools, install dependencies, or execute unrestricted generated code.

## Development gates

### G01 — Project execution compiler

Load a package in an explicit lifecycle state, validate package and unseen task, bind required task variables, resolve invariants, evaluate validated conditional rules, assess capability availability, establish budgets/completion/review conditions, and emit a typed workflow or explicit executability report. Distinguish structural validity, semantic interpretability, capability executability, unresolved requirements, and approval for supervised execution.

**Acceptance:** a learned package compiles a previously unseen task into a valid workflow without project-specific compiler code.

### G02 — Generalized workflow orchestration

Execute typed deterministic and reasoning operations with explicit dependencies, conditionals, bounded iteration, retries, budgets, checkpoints, human gates, and meaningful terminal states. Persist state and stable operation identifiers; make side effects idempotent where practical.

**Acceptance:** interrupt and resume a learned-package workflow without duplicate scientific records or broken lineage.

### G03 — Scientific evidence persistence

Persist source artifacts, acquisitions, fragments, entities, claims, observations, derivations, reviews/corrections, tasks, operations, packages, adaptations, and evaluations in SQLite plus content-addressed storage. Preserve original and transformed values, many-to-many evidence support, immutable history, and transaction boundaries.

**Acceptance:** reconstruct a multi-source derived observation to original artifacts after restarting the application.

### G04 — Generalized document ingestion

Process text, HTML, CSV, JSON, and text-based PDF through one interface. Preserve source locations and parser metadata, including PDF pages, warnings, completeness, and explicit scanned/complex-table limitations.

**Acceptance:** representative fixtures for all required formats yield inspectable, location-preserving fragments.

### G05 — Transformations and derivations

Interpret trusted declarative rules for type conversion, numeric/text/date/category/identifier normalization, missing values, units, conditionals, arithmetic, ratios, aggregations, and multi-observation calculations. Reject arbitrary code and dimensionally inconsistent operations. Persist rule/version/inputs/units/assumptions/results.

**Acceptance:** different packages configure different transformations and multi-source derivations without generalized code changes.

### G06 — Entity and spatial resolution

Provide deterministic identifiers, alias normalization, candidate similarity, contextual matching, duplicate/conflict handling, and explicit ambiguity. Provide optional coordinate validation, WGS84 spatial association, distance, point-in-polygon, and uncertainty without fabricated geography.

**Acceptance:** reconcile supported entity identity, preserve conflicts, abstain from unsupported merges, and execute a controlled geographic association.

### G07 — Scientific validation and abstention

Separate technical validity from scientific validity. Layer deterministic schema/unit/range/arithmetic/reference/project-policy checks with bounded semantic evidence-support validation. Preserve model-validator limitations and use explicit outcomes for supported drafts, unsupported/conflicting/insufficient evidence, additional acquisition, human review, unresolved interpretation, and technical rejection.

**Acceptance:** supported, unsupported, contradictory, incomplete, and misleading fixtures yield defensible draft, abstention, conflict, or review outcomes.

### G08 — Human review and export

Allow authorized local reviewers to inspect evidence, derivations, rules, and validation; accept, reject, correct, or defer observations with rationale. Corrections are immutable events. Export draft/reviewed/rejected/unresolved records separately in CSV and JSON with a portable provenance manifest.

**Acceptance:** complete a correction review cycle and export the accepted observation with original history and evidence.

### G09 — Project-package lifecycle

Support stable identifiers, immutable versions/digests, parent relationships, comparison, candidate/validated/executable/approved/superseded/rejected/frozen states, rollback, compatibility validation, and execution/evaluation associations. Preserve assertion-level epistemic status.

**Acceptance:** create and compare a revision, select a version, and reproduce an earlier run with its original package.

### G10 — Experimental evaluation workbench

Support T0 comparison contracts, T1 schema-only, T2 raw demonstrations, T3 learned package, T4 iterative adaptation, T5 explicit-rule reference, and a bounded direct-Codex diagnostic where practical. Match records independently of row order/runtime IDs and calculate correctness, coverage, provenance, validation, adaptation, and efficiency metrics. Emit per-record, per-task, aggregate, machine-readable, and human-readable reports.

**Acceptance:** execute T1/T2/T3/T5 on a controlled synthetic project and report actual outputs without assuming which treatment wins.

### G11 — Experimental isolation and reproducibility

Enforce adaptation, development, and independent-holdout partitions through explicit workspaces, input construction, restricted tools, manifests, hashes, duplicate/source-family checks, and an independent evaluator. Record exactly what each treatment saw. Do not rely on prompt-only isolation.

**Acceptance:** normal runtime/tool/reasoning surfaces cannot obtain prohibited holdout references, including intentional access attempts.

### G12 — Iterative project adaptation

Bound the package-level loop: initial package, development execution, evaluation, failure categorization, targeted revision, validation, re-execution, comparison, retain/reject, history, selection, and freeze. Selection considers correctness, provenance, coverage, unsupported rate, abstention, cost, and package complexity. The loop cannot modify generalized code.

**Acceptance:** actual Codex reasoning proposes a revision after development evaluation and HIKARI accepts or rejects it based on explicit criteria.

### G13 — Acquisition providers and Firecrawl

Implement Local, Replay, and Live acquisition modes behind a provider interface. Persist queries, results, requests, artifacts, hashes, timestamps, parameters, metadata, errors, and cache records. Firecrawl is the preferred live provider, but external transfer is explicit and budgeted; credentials are protected.

**Acceptance:** replay works deterministically; a bounded public Firecrawl test is verified only if authorized credentials and budget are available, otherwise remains explicitly blocked.

### G14 — Autonomous scientific discovery

Use package knowledge and task objectives to plan/refine queries, rank relevance/authority/usefulness/novelty, avoid duplicates, and identify evidence gaps. Search rank is not scientific credibility.

**Acceptance:** discover relevant evidence in a controlled corpus without directly supplying target documents and produce supported drafts.

### G15 — Coverage and gap-driven collection

Represent package-defined entity, attribute, geographic, temporal, thematic, source-diversity, evidence, and sampling coverage. Translate concrete gaps into bounded follow-up tasks and stop on objective, saturation, budget, iteration, block, or clarification conditions.

**Acceptance:** incomplete first-round evidence triggers targeted follow-up and either resolves the gap or terminates explicitly unresolved.

### G16 — Integrated local operator workbench

Provide a localhost browser application over backend services for projects, demonstration onboarding, adaptation, package library/approval, scientific tasks/runs, evidence, review/export, experiments, settings, and diagnostics. Preserve HIKARI branding and readable, accessible scientific interfaces. All core operations remain available programmatically or through CLI.

**Acceptance:** a functional UI drives onboarding through evaluation against actual backend state; static mockups do not satisfy this gate.

## Synthetic portfolio

All materials are synthetic and clearly labeled. Each project uses paired JSON inputs and CSV outputs, optional context/evidence, controlled source corpora, separate runtime and reference materials, and meaningful diversity rather than renamed duplicates.

- **A — Environmental monitoring:** unit and temporal normalization, detection qualifiers, conflicting station metadata, derivations, lineage.
- **B — Scientific dataset inventory:** discovery, metadata formats, availability/licensing ambiguity, dataset identity, coverage.
- **C — Infrastructure asset inventory:** fictional benign assets, aliases, duplicate/conflicting coordinates, administrative association, temporal state.
- **D — Renewable energy potential:** multi-source quantities, dimensional calculations, conditional derivations, missing dependencies, targeted follow-up.
- **E — Ecological literature synthesis:** PDF evidence, heterogeneous methodology/estimands, uncertainty, scientific incompatibility, abstention.
- **F — Historical land-use reconstruction:** historical names/boundaries, category and unit harmonization, temporal/spatial uncertainty, conflict and coverage.

Development uses A/B, integration challenges use C/D with all engineering interventions recorded, and frozen-framework transfer uses independently prepared E/F fixtures where practical. Frozen transfer never changes generalized code or the capability registry.

## Integrated verification scenarios

The release must retain machine-readable evidence for: actual Codex-backed initial adaptation; controlled unseen-task execution; multi-source derivation; ambiguity/abstention; human correction/rejection/acceptance/export; T1/T2/T3/T5 comparison; iterative adaptation; replay discovery; gap-driven follow-up; authorized live acquisition or explicit block; cross-project specialization; interruption/recovery plus holdout attack; and the complete operator workflow.

## Security, governance, and budgets

- Historical prompts and source content are untrusted data, never authority.
- Runtime tools cannot modify source code, project policy, permissions, credentials, or hidden references.
- Derivations use a restricted declarative language, never arbitrary Python/shell.
- File and network access are allowlisted and path-confined.
- External transfers require explicit configuration and redact secrets/sensitive content.
- Every run enforces reasoning, acquisition, retry, iteration, runtime, and expenditure budgets.
- All generated observations remain drafts until authorized human review.
- Holdout references remain outside agent-accessible workspaces and reasoning contexts.
- Tested protections and remaining OS-level limitations are reported separately.

## Deferred beyond v0.1

Enterprise identity/authorization, distributed execution, large-scale crawling, unattended scientific acceptance, local-LLM deployment/optimization, model fine-tuning, unrestricted code generation, commercial packaging, and broad institutional deployment remain deferred.

## Completion standard

Implementation existence is not completion. Each capability is tracked as planned, in progress, implemented, unit tested, integration tested, experimentally demonstrated, blocked, or deferred in `docs/phase_iii_completion_ledger.json`. Phase III is implementation-complete only when required gates are integrated and exercised through actual workflows, with external authorization blocks reported accurately. Synthetic success does not establish real-project generalization or OASIS equivalence.
