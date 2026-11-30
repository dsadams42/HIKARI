# HIKARI Research and Development Brief

> **Status:** Foundational technical specification, supplied 2026-11-25
> **Naming rule:** The original briefing predates the HIKARI name. “HIKARI” and “Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence” supersede generic working names throughout.
> **Implementation boundary:** Proposed capabilities in this document are research objectives unless explicitly marked implemented and tested elsewhere.

## 1. Mission and research context

HIKARI investigates generalized, autonomously adaptable agentic systems for scientific open-source intelligence collection, extraction, synthesis, validation, and storage. The first application domain is geospatial science, but the generalized architecture must avoid domain- or project-specific assumptions.

The motivation originates in OASIS, a purpose-built system for Population Digital Twin (PDT) scientific information acquisition. OASIS supports geographic contextualization, evidence discovery and acquisition, direct and component-based extraction, multi-observation synthesis, entity and geographic resolution, evidence-quality assessment, human validation, storage, and coverage-gap assessment. Those behaviors are specialized around PDT terminology, evidence structures, and workflows.

HIKARI examines an alternative to re-engineering such a system for every project: learn project-specific scientific information-acquisition behavior from paired demonstrations of source evidence and accepted work. This is a study of learned scientific workflow specialization, not merely crawler development.

## 2. Central research hypothesis

> A generalized agentic framework, autonomously specialized through demonstrations of previous scientific work, can achieve comparable scientific information-acquisition performance to a purpose-built system while substantially reducing project-specific software engineering.

Research questions cover recoverable project knowledge; inference of semantics, evidence rules, derivations, and validation policies; explicit learned specifications versus few-shot context; dynamic capability composition; learning curves; limits requiring human instruction; portable model-independent knowledge artifacts; and eventual local open-weight inference.

OASIS and PDT are the immediate experimental control and treatment domain, not HIKARI’s architectural foundation.

## 3. Development philosophy and scope

Treat HIKARI as a research prototype with a path to operational maturity. The initial approximately two-week window prioritizes architectural clarity, modularity, scientific defensibility, reproducibility, inspectability, experimental flexibility, model portability, evidence provenance, minimal project-specific engineering, and controlled experimentation.

Do not initially optimize for production UI, distributed infrastructure, enterprise authentication, Kubernetes, a dedicated graph database, local-model optimization, model-weight fine-tuning, unrestricted code generation, or production-scale crawling. Preserve extension points without prematurely implementing them.

## 4. Codex as the initial reasoning backend

Development-time Codex and runtime Codex are distinct responsibilities. The framework—not Codex prompts—owns agent definitions, task decomposition, workflow state, tools and permissions, persistent memory, evidence, project configuration, validation, budgets, human-review policy, evaluation, and traces.

Investigate installed Codex capabilities, including noninteractive CLI execution, structured output schemas, JSON traces, SDKs, app-server, exec-server, and MCP integration. Prefer the simplest bounded, reproducible mechanism. Test nested invocation instead of assuming it.

Define a model-agnostic reasoning interface accepting instructions, context, project knowledge, tool specifications, output requirements, constraints, and optional prior state. It returns structured results, proposed actions, validation status, metadata, available usage, failures, and observable traces. Implement a deterministic mock and an initial Codex backend. Local inference is deferred.

Codex is an agent harness, not a raw model; its implicit behavior and costs are experimental dependencies that must be recorded.

## 5. Bounded open-source review

Inspect actual code and documentation for Firecrawl Web Agent, Deep Agents, LangGraph, Jina DeepResearch, Crawl4AI, and DSPy. For each, record architecture, license, maintenance, components, dependencies, strengths, limitations, compatibility, and an adopt/adapt/inspiration/avoid decision. Additional repositories require justification.

Do not rename an external platform. Lightweight custom orchestration remains valid when a dependency introduces more complexity than it removes. Preserve the conclusion in an architecture decision record.

## 6. High-level architecture

HIKARI contains two independently testable systems connected by explicit contracts:

1. **Generalized agentic information-acquisition framework:** project-independent procedural capabilities for discovery, acquisition, extraction, transformation, synthesis, resolution, validation, storage, and coverage assessment.
2. **Project adaptation agent:** learns project-specific requirements from demonstrations, documentation, and feedback, then produces an executable project package.

Conceptual flow:

```text
Project demonstrations and requirements
  → Project adaptation agent
  → Learned project package
  → Generalized agentic framework
  → Project-specific scientific information acquisition
  → Evidence-backed scientific outputs
```

Neither core system may depend on PDT or OASIS concepts.

## 7. Foundational capabilities

Agents are configurable execution units combining capabilities, instructions, tools, context, state, completion criteria, budgets, and review policy. The initial capability vocabulary includes:

- iterative planning, dependencies, delegation, retries, blocking, budgets, stopping, and human intervention;
- project-guided discovery, query refinement, source ranking, and gap-driven follow-up;
- provider-neutral acquisition with source preservation, metadata, caching, deduplication, and failure tracking;
- schema-aware evidence extraction with stable source locations and explicit ambiguity;
- deterministic transformations for units, dates, classifications, structures, and calculations;
- multi-observation synthesis with derivation dependencies, conflict handling, and abstention;
- optional entity and spatial resolution with uncertainty and anti-conflation safeguards;
- deterministic and bounded-semantic scientific validation; and
- optional coverage and gap assessment governed by the project package.

Firecrawl is the preferred first web provider once credentials and authorization are available, but it must sit behind an acquisition interface. Runtime acquisition uses explicit tools rather than relying only on native model browsing.

## 8. Generalized evidence representation

Evidence provenance is a first-class requirement. Initial conceptual objects are:

- **SourceArtifact:** stable ID, URI, retrieval time, type, content hash, publisher, language, storage reference, and metadata.
- **EvidenceFragment:** stable ID, artifact reference, content, page/section/table/cell/spatial location, and extraction method.
- **Entity:** project-typed subject such as an object, organization, location, or dataset.
- **Claim:** source assertion or processing inference linked to evidence.
- **Observation:** structured value with entity, attribute, unit, time, geography, evidence, type, review state, and uncertainty.
- **Derivation:** result linked to input observations, rule, computation, assumptions, uncertainty, and evidence.
- **ReviewDecision:** human or automated accepted, rejected, unresolved, or human-review-required decision.
- **CollectionTask:** objective and execution history.

The representation must support many-to-many evidence relationships, multi-input derivations, conflicts, incomplete evidence, corrections, rejection, full lineage, and project extensions without modifying core classes. Use lightweight relational persistence initially; consider W3C PROV concepts without requiring full compliance.

## 9. Generalized agent definitions

An agent definition includes identifier, purpose, instructions, capabilities, tools, input/output contracts, accessible knowledge/evidence/state, backend settings, delegation permissions, budget, completion criteria, failure handling, and review requirements. Definitions load from validated project packages. Agent count and specialization are configurable and potentially learnable, not assumed performance improvements.

## 10. Project adaptation agent

The adaptation agent is HIKARI’s central research contribution. It learns an inspectable, executable representation of project knowledge without changing model weights and must not be reduced to prompt generation.

### Inputs

Primary onboarding uses many-to-many paired demonstrations: historical output tables/rows and schemas, original source evidence, and record-evidence associations. Examples should vary in formats, publishers, observation types, entities, derivation complexity, geography, missingness, evidence quality, and valid output patterns.

Optional inputs include documentation, data dictionaries, explicit definitions and policies, rejected examples, corrections, calculations, search histories, traces, sampling objectives, review decisions, and explicit constraints. Positive-only operation is required, but insufficiency and non-identifiability must be surfaced rather than invented away.

### Knowledge categories

Infer structural, semantic, evidence, transformation, derivation, discovery, validation, and workflow knowledge. Search strategy may require histories or live exploration and must not be claimed as uniquely recoverable from accepted outputs alone.

### Epistemic status

Measure recovery, scientist confirmation, executable representation, and observed runtime effect separately in the experiment. Record manual rule authoring as project-specific engineering. Scientific proposals that cannot bind to a supported operation remain unresolved with a capability gap.

Important rules carry one of: explicitly provided, human confirmed, supported by demonstrations, tentatively inferred, conflicting evidence, or unresolved. Retain supporting demonstration references. Competing hypotheses trigger additional examples, targeted questions, explicit uncertainty, or conservative provisional policy.

## 11. Iterative adaptation

Implement a bounded loop: ingest demonstrations; profile schemas and sources; relate evidence to outputs; propose knowledge; generate a candidate package; execute on adaptation-development examples; compare with independent references; categorize discrepancies; revise project artifacts; repeat; and emit a versioned package plus report.

Bound iteration count, reasoning calls, budget, improvement criteria, and validation. Preserve every candidate and evaluation. The adaptation agent may see development results but never final holdout outputs. It modifies project artifacts, not generalized framework code; missing generalized behavior becomes a recorded capability gap. Arbitrary generated extensions are deferred.

## 12. Learned project package

The portable, human- and machine-readable package externalizes project identity, ontology, output schema, semantics, discovery, extraction, derivations, validation, workflow, agents, demonstration references, a knowledge ledger with epistemic status and history, unresolved questions, and evaluations. Start with fewer files if clearer. Packages require explicit validation, versioning, comparison, rollback, and reproducible execution.

## 13. Intended onboarding experience

A scientist supplies representative accepted outputs, source evidence and associations, plus optional documentation and negative/review examples. HIKARI reports learned concepts and rules, surfaces ambiguities, tests on development examples, revises, emits a validated package for scientist approval, and then produces evidence-backed observations with lineage. Initial interaction is CLI and local files; this eventual experience guides architecture.

## 14. PDT and OASIS experimental use case

OASIS is the purpose-built control. Do not inspect, copy, import, or incorporate its code during initial development. PDT-specific ontology, schemas, rules, and policies must be learned from later owner-provided demonstrations, not hardcoded.

Use source-grouped adaptation and independent evaluation data. OASIS outputs are historical references, not infallible ground truth; manually adjudicate an independent subset when feasible.

## 15. Experimental workbench

Accommodate treatments T0–T6: OASIS control; schema-only generalized; few-shot raw demonstrations; single-pass learned package; iterative learned package; human-authored package on the same framework; and augmented adaptation with negative examples or explicit policies.

Key comparisons isolate raw examples, explicit knowledge induction, iterative refinement, automated versus human specialization, generalized versus purpose-built performance, and decision-boundary evidence. Control model, configuration, tools, corpus, objectives, budgets, review, and metrics where possible; record unavoidable differences.

## 16. Progressive experiments

- A: evidence-to-output extraction with supplied unseen documents.
- B: multi-evidence synthesis and derivation.
- C: validation across valid, invalid, incomplete, conflicting, and ambiguous evidence.
- D: autonomous discovery from a collection objective.
- E: end-to-end acquisition against OASIS.
- F: demonstration quantity/diversity learning curves (proposed 5, 10, 25, 50, 100).
- G: frozen cross-project transfer without generalized-code changes.

## 17. Evaluation metrics

Support deterministic and human-adjudicated measures across scientific correctness, acquisition effectiveness, evidence integrity, validation behavior, operational efficiency, and adaptation burden. Jointly evaluate correctness and coverage so neither unsupported yield nor universal abstention appears successful.

Support repeated runs, package versions, cached replay, live discovery, budgets, per-task/aggregate results, failure categorization, variability, and exportable tables. Separate adaptation, development validation, and independent test data. Prevent source leakage by grouping on artifact, family, publisher, or scientifically appropriate units. Predefine comparability and noninferiority margins before final benchmarking.

## 18. Technical implementation preferences

Prefer Python, typed contracts, JSON Schema, SQLite, content-addressed artifact storage, YAML/JSON configuration, Codex reasoning, a provider-neutral Firecrawl adapter, document parsers, pytest, and only justified workflow libraries. Keep the codebase small, modular, understandable, and runnable against cached or synthetic evidence offline.

## 19. Repository organization

Use a `src/hikari/` package with focused modules for core contracts/orchestration, reasoning backends, tools, capabilities, evidence, adaptation, evaluation, and project packages. Keep `projects/`, `benchmarks/`, `runs/`, `examples/`, `tests/`, and `docs/` separate. Add architectural isolation checks against PDT/OASIS terminology in generalized modules.

## 20. Execution logging and reproducibility

Each run records identifiers and versions, backend/model configuration, objective, inputs, agent definitions, observable reasoning requests/responses subject to data rules, tool calls/results, hashes, intermediates, validation, derivations, errors, budgets, and outputs. Never claim hidden chain-of-thought access. Preserve snapshots and timestamps for live web work. Failed or interrupted runs must not corrupt accepted knowledge or evidence; support resumption where practical.

## 21. Security and data governance

Treat retrieved content as untrusted evidence, never instructions. It cannot change system or project policy, expand permissions, execute software, access unrelated files or credentials, or modify accepted records without validation. Separate system instructions, project configuration, demonstrations, and external evidence. Use least privilege and existing sandboxes; environment/approved secret storage; no credentials in source or traces; visible and configurable external transfers; rate/license/access compliance; and synthetic or approved public evidence initially.

Do not upload sensitive, proprietary, controlled, or organization-restricted information to external services without explicit authorization. Local inference is a future control mechanism, not a complete governance solution.

## 22. Milestones

0. Architecture/environment investigation, Codex and Firecrawl feasibility, framework review, decisions, plan, and blockers.
1. Typed execution substrate: tasks, agents, backend interface, mock and Codex implementations, tools, logs, state, budgets, and predictable errors.
2. Evidence/acquisition: models, storage, fragments, observations, derivations, review, Firecrawl/local adapters, and replay.
3. Project package: ontology, schema, evidence requirements, rules, agents, workflow, knowledge status, validation, versioning, and two synthetic packages.
4. Demonstration ingestion and single-pass adaptation.
5. Iterative adaptation and evaluation with isolated test data and rollback.
6. PDT preparation after synthetic success and owner-provided data.
7. Autonomous discovery and controlled OASIS benchmarking.

## 23. Flexible two-week sprint

Days 1–2 establish architecture and backend execution; 3–4 evidence/persistence/acquisition; 5–6 package and single-pass adaptation; 7–8 iteration/evaluation/baselines; 9–10 PDT preparation if data exists; 11–12 discovery/comparison/ablations/second project if feasible; 13–14 synthesis, limitations, burden analysis, reporting, and next steps. Reduce breadth before compromising provenance, data separation, or evaluation rigor.

## 24. Initial synthetic domains

Create at least two clearly synthetic and materially different domains:

- environmental monitoring with locations, dates, units, measurements, and deterministic derivations;
- public dataset inventory with publishers, coverage, attributes, resolution, and licensing.

Include direct observations, multiple observations per source, multi-source relationships, one deterministic derivation, missing and conflicting information, abstention, and different source formats. Do not let generalized code memorize these benchmarks.

## 25. Persistent development memory

Maintain `README.md`, `AGENTS.md`, `PLANS.md`, this brief, `docs/architecture.md`, decision records, package/evidence/experimental-design/open-source-review/limitations documents, and a dated development log. Keep them synchronized with implementation and label functionality proposed, implemented, tested, or deferred.

## 26. Immediate first-session scope

Inspect the environment; perform the bounded architecture review; preserve this brief; establish the plan and package structure; implement typed task/agent/backend/result contracts, deterministic mock backend, initial Codex backend where feasible, bounded structured execution, tool registry, logging, initial evidence and package contracts, tests, and—if foundations are sound—a minimal synthetic extraction demonstration. A live-Codex blocker must be documented while mock work continues.

Do not initiate expensive/unbounded crawling, assume an API key is needed, or add unexplained services. Proceed on reversible decisions; ask only for material cost, permission, exposure, or research-direction changes.

## 27. First-session report requirements

Report actual implementation, repository structure, decisions, framework review/dependencies, Codex and Firecrawl status, interfaces/evidence objects, exact test/demo commands and results, artifacts, blockers, unverified assumptions, next tasks, and justified deviations. Never present planned behavior or fabricated tests as completed.

## 28. Governing principles

- The generalized framework knows no scientific project by default.
- Project knowledge is inferred, supplied, or confirmed through explicit adaptation.
- Evidence and derivations retain complete lineage.
- Uncertainty, ambiguity, and competing rules remain visible.
- The adaptation agent does not invent scientific policies.
- More agents are not presumed better.
- Deterministic computation replaces model reasoning when appropriate.
- Experimental success requires independent evidence.
- Project performance cannot come from covert project logic in the core.
- Codex is an initial backend, not a permanent architectural dependency.
- The objective is demonstration-learned scientific work, not an autonomous crawler alone.
