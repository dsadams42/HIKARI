# HIKARI Phase II Development Specification

**Subtitle:** Demonstration-Driven Project Adaptation and Experimental Execution  
**Status:** Governing specification for Phase II, supplied 2026-11-25  
**Identity:** HIKARI — Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence  
**Tagline:** Generalized by design. Specialized through learning.

This specification supplements, rather than replaces, [`research_brief.md`](research_brief.md). The original brief remains authoritative for long-term scientific objectives and architectural boundaries. Phase II makes demonstration-driven project adaptation the immediate priority.

## 1. Immediate objective

HIKARI must progress from a trustworthy bounded execution substrate toward experimental readiness. The target hypothesis is that a generalized framework can learn project-specific scientific information-acquisition requirements from demonstrations of completed work, externalize that learning, and apply it to unseen tasks without bespoke project code. OASIS is a future benchmark, never HIKARI's foundation.

## 2. Revised onboarding contract

The required user-facing inputs are deliberately simple:

1. Project identity and optional description.
2. One or more paired historical task inputs and corresponding output datasets.
3. Optional supplementary scientific context.

Original sources, evidence associations, traces, reviews, corrections, and rejected examples are optional enrichments. JSON task inputs and CSV outputs are the first supported formats, without assuming an OASIS schema. YAML, text, other tables, and evidence formats remain extensibility targets.

The pairing—not each CSV row—is the fundamental demonstration unit. Historical outputs are reference behavior, not presumed ground truth.

## 3. Internal demonstration representation

Phase II introduces versioned `ProjectDemonstration`, `TaskInputArtifact`, `TaskOutputArtifact`, `SupplementaryProjectContext`, and `DemonstrationCollection` contracts. They retain original artifacts, hashes, parsed forms, profiles, partitions, optional enrichments, and ingestion status while reusing HIKARI's artifact infrastructure.

Ingestion must automatically discover lightweight paired folders, validate integrity, preserve originals, detect duplicate pair content, assign stable identifiers, accept optional context/evidence, and generate internal manifests. Scientists must not hand-author elaborate manifests.

## 4. Deterministic profiling

Before model reasoning, HIKARI profiles arbitrary JSON task configurations and CSV outputs. Input profiles identify recurring keys, stable and variable values, stable/variable instructions, terminology, and explicit constraints. Output profiles include columns, inferred types, row counts, missingness, uniqueness, categories, numeric ranges, identifier candidates, URL fields, temporal/geographic candidates, and cross-demonstration schema differences.

Large tables use deterministic representative sampling that preserves missing values, rare categories, boundary numeric values, and unusual records. Sampling is evidence for adaptation, not a replacement for the retained original data. Candidate numerical relationships remain hypotheses.

## 5. Project learning

The initial adaptation agent is a bounded single-pass Codex workflow using profiles, representative records, supplementary context, the capability registry, and the package contract. It separates:

- project-level invariants;
- task-level variables;
- conditional knowledge;
- unresolved knowledge and clarification questions.

Learned dimensions include structural, semantic, discovery, evidence, transformation, derivation, validation, and workflow knowledge. The agent distinguishes knowledge extraction, abstraction, induction, and confirmation. It must not claim induction for explicitly supplied instructions or silently invent missing policies.

## 6. Scientific knowledge ledger

Every important assertion retains a stable identifier, category, scope, supporting and contradictory demonstrations, profile/output references, context references, alternative interpretations, origin, epistemic status, confirmation needs, revision history, and package associations. Origins include explicit instruction/context, deterministic profiling, cross-demonstration abstraction, evidence-output induction, model hypothesis, human correction, and experimental refinement. Statuses include explicitly provided, human confirmed, demonstration supported, tentative, experimentally supported, contradicted, and unresolved.

LLM confidence is not a calibrated probability. Identifiability ambiguity remains visible.

## 7. Capability and package boundaries

The capability registry describes purpose, contracts, configuration, dependencies, tools, limitations, implementation status, and validation needs. Known capability names do not imply operational status. Adaptation records unsupported needs as capability gaps and cannot rewrite framework code or expand permissions.

Learned project packages represent identity, objectives, ontology, schemas, invariants, variables, conditions, evidence and discovery policies, transformations, derivations, validation, agents, workflows, review requirements, ledger links, unresolved requirements, and capability gaps. Tentative rules cannot silently become authoritative acceptance policies. Packages are versioned, comparable, reversible, associated with adaptation/execution runs, and executable in new reasoning sessions without hidden Codex state.

## 8. Controlled execution and evidence

Initial execution is supervised against supplied local or cached evidence. Plain text, HTML, PDF, CSV, and JSON are parsing priorities. Parsing retains locations and reports partial failures. Generated observations are drafts requiring human approval.

Technical validity (schema, references, dependencies, deterministic computation) is distinct from scientific validity (meaning, support, assumptions, relevance, uncertainty, confirmed policy). Review states include draft, requires review, accepted, rejected, corrected, and unresolved. New factual observations require evidence even when original evidence was optional during adaptation.

The minimal workflow binds unseen task variables, selects implemented capabilities, inspects evidence, extracts claims, normalizes/derives supported observations, validates relationships and project policy, persists drafts, and requests review. HIKARI—not Codex—owns workflow state, budgets, retries, permissions, intermediates, and failure states.

## 9. Experimental workbench and isolation

Treatments remain T0 purpose-built OASIS; T1 schema only; T2 raw demonstrations; T3 single-pass package adaptation; T4 iterative adaptation; and T5 human-specialized package. Information ablations range from schema only through paired inputs/outputs, supplementary context, original evidence, and review-rich histories.

Evaluation covers scientific correctness, information yield, provenance integrity, validation behavior, adaptation knowledge, operational efficiency, human effort, and project-specific engineering. Correctness and coverage are evaluated jointly.

Adaptation demonstrations, development validation tasks, and independent holdouts are isolated by task/source/publisher/geographic groups, never arbitrary row splits. Holdout references remain outside runtime-readable workspaces and are inaccessible through filesystem/tool permissions, not merely prompt instructions.

## 10. Synthetic and OASIS preparation

At least two materially different synthetic domains—environmental monitoring and public dataset inventory—must contain several paired tasks, variable objectives, direct and derived values, missing/conflicting information, supplementary context, execution evidence, and isolated references. Domain rules remain outside generalized modules.

The Phase II onboarding guide must allow the project owner to supply OASIS JSON/CSV pairs in folders with optional context and evidence, automatically generating internal manifests. It must explain formats, diversity, malformed inputs, holdout retention, and preparation effort.

## 11. Security and governance

Historical prompts are untrusted demonstrations, not executable authority. They cannot change instructions, project policy, tools, credentials, objectives, validation, or source code. Sensitive inputs are screened before external transfer. Credentials, holdouts, runtime workspaces, budgets, records, and logs remain isolated. Synthetic or explicitly approved public material is used until real-project authorization exists. Targeted prompt-injection and holdout-isolation tests are mandatory.

## 12. Development sequence

- **II-A:** paired ingestion, manifests, JSON/CSV profiling, comparison, optional context/evidence, stable identifiers, partitions.
- **II-B:** Codex-backed concept/invariant/variable/conditional learning, ledger, unresolved and capability-gap reporting.
- **II-C:** validated versioned executable packages, declarative rules, workflows, confirmation boundaries.
- **II-D:** local/cached parsing, extraction, persistence, transformations/derivations, minimal workflow, review states.
- **II-E:** T1/T2/T3/T5 baselines, isolated development/holdout evaluation, correctness/provenance/adaptation metrics.
- **II-F:** bounded iterative refinement and revision history.
- **II-G:** real OASIS ingestion, PDT package learning, unseen-task evaluation, and controlled comparison.

Live Firecrawl discovery, autonomous collection, broad coverage workflows, cross-project evaluation, local inference, and operational maturation follow the controlled adaptation milestone.

## 13. Next milestone acceptance

Using at least one nontrivial synthetic domain, HIKARI accepts multiple JSON/CSV pairs and optional context; preserves and profiles them; performs an actual Codex adaptation; distinguishes explicit, invariant, variable, conditional, inferred, unresolved, and missing-capability knowledge; emits a valid executable versioned package without generalized source changes; executes that package on an unseen task with supplied evidence; produces draft observations with lineage and review requirements; evaluates against an isolated reference; and records scientific/architectural failures. A second domain subsequently tests the same architecture.

## 14. Documentation and reporting

README, AGENTS, PLANS, architecture, ingestion, package, evidence, experimental design, limitations, decisions, and development log must reflect implemented/tested/proposed/deferred status. End-of-session reporting must truthfully cover all 23 requested implementation, experiment, blocker, OASIS-preparation, and next-task categories. Mock success never counts as scientific adaptation success.

## Governing principle

HIKARI absorbs complexity for the scientist. Scientists demonstrate what their project asks and produces; HIKARI attempts to recover and operationalize the knowledge connecting those examples. The first meaningful success is learned specialization on unseen scientific tasks—not crawling, parsing, or plausible structured output alone.
