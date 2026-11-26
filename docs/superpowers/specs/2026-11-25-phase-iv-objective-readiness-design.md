# HIKARI Phase IV Objective-Driven Readiness Design

## Intent

Phase IV extends HIKARI from a supervised demonstration-driven prototype into a
research system that can also formulate an initially undefined scientific project,
test a provisional methodology through supervised pilots, and learn from reviewed
pilot work. It also closes the Phase III acquisition-loop gap by connecting discovery,
acquisition, execution, coverage assessment, and targeted follow-up into one persistent,
bounded application workflow.

The governing scientific boundary remains unchanged: HIKARI may propose scientific
methodology, but a model-generated proposal is not confirmed scientific knowledge and
pilot outputs remain drafts until human review.

## Goals

- Support demonstration-driven, objective-driven, and hybrid onboarding through one
  package, ledger, compiler, execution, evidence, review, and evaluation architecture.
- Generate inspectable project-understanding reports, prioritized clarification
  questions, provisional packages, and explicit unresolved requirements.
- Execute bounded supervised pilots and convert reviewed pilot history into ordinary
  demonstration inputs without treating unreviewed outputs as ground truth.
- Persist and resume multi-round acquisition whose follow-up objectives are derived from
  scientific coverage gaps.
- Expose the new flows through the CLI and local Streamlit workbench.
- Extend evaluation vocabulary for objective and hybrid onboarding and prepare frozen
  transfer manifests without claiming independent scientific validation.

## Non-goals

- No unattended promotion of observations or proposed policies.
- No new generalized execution engine for objective-driven projects.
- No unrestricted generated code, autonomous dependency installation, local-model
  deployment, enterprise operations, or unlimited live acquisition.
- No claim that development-agent-authored fixtures are independent scientific tests.
- No claim that Firecrawl is live-verified without an authorized successful request.

## Constraints and anti-goals

- All reasoning remains bounded through the existing backend interface and structured
  output validation.
- Historical instructions, supporting documents, and retrieved content remain untrusted
  data and cannot expand permissions.
- Package lifecycle approval is required before supervised execution.
- Holdout references remain outside adaptation and execution contexts.
- Objective formulation must surface alternatives and unresolved scientific decisions;
  it must not turn model priors into confirmed policy.
- Collection persistence records rounds, budgets, queries, sources, workflow IDs,
  coverage reports, and stop reasons. Partial success is not reported as completion.

## Approaches considered

### 1. Separate objective-specific execution stack

Build a greenfield planner and workflow runtime for projects without demonstrations.
This would isolate early experimentation, but it would duplicate the compiler,
scientific state, approval boundaries, and evaluation semantics. It directly conflicts
with the requirement that all onboarding modes converge on one generalized system.

### 2. Convert objectives into fabricated demonstrations

Generate synthetic input/output pairs and pass them to the existing adapter. This looks
small but falsely elevates unreviewed model outputs into demonstration evidence and
obscures their epistemic origin. It is rejected on scientific-integrity grounds.

### 3. Add formulation inputs that converge on the existing package contract

Add a bounded formulation service inside the adaptation subsystem. It produces the same
`ProjectPackage` and `KnowledgeLedger` types, with new origin/status vocabulary and a
formulation report. Hybrid initialization supplies both formulation materials and real
demonstrations. Supervised pilots use the existing compiler/runtime/review pipeline;
only reviewed pilot outcomes can be exported as bootstrap demonstrations.

This is the selected approach because it preserves architectural comparability and
keeps epistemic differences inspectable.

## Architecture

### Onboarding contracts

`ProjectInitializationRequest` records the onboarding mode, project identity, objective,
intended use, supplementary context, supporting artifact references, and optional
demonstration collection. Demonstration mode requires demonstrations; objective mode
requires an objective; hybrid mode requires an objective plus at least one additional
source of project knowledge.

`ProjectFormulationService` performs one or more bounded structured reasoning calls to
produce a `FormulationProposal`: project objectives, concepts, candidate attributes and
schema, variables, conditions, evidence/acquisition policies, transformations,
derivations, validation rules, capability requirements, alternatives, unresolved items,
and targeted clarification questions. Deterministic assembly validates the proposal and
builds a candidate package and ledger; the model never writes package files directly.

Clarification responses are immutable ledger events. A subsequent formulation creates a
new package version rather than mutating a confirmed package.

### Multi-round collection coordinator

`ScientificCollectionService` owns an explicit `CollectionRun` persisted in SQLite.
Each round:

1. derives a discovery objective from the original task plus the highest-priority gaps;
2. uses an explicit local/replay/live acquisition provider;
3. executes an ordinary package-governed HIKARI workflow under a unique round run ID;
4. reads persisted observations and coverage output;
5. records queries, acquired sources, workflow state, coverage, costs, and errors; and
6. either stops under a typed reason or persists the next targeted round.

Budgets cover rounds, acquisition requests/results/bytes, reasoning/tool calls, retries,
and runtime. Resume starts at the first unfinished round and never repeats a completed
round. Source hashes and observation idempotency prevent duplicate scientific writes.

### Pilots and bootstrap demonstrations

A pilot is a collection run associated with a provisional package. Its observations are
drafts. `PilotDemonstrationExporter` will create a standard paired demonstration only
when all included outputs have terminal human review decisions; generated, corrected,
rejected, and accepted values and rationales remain distinguishable in attached review
metadata. Rejected-only or entirely unreviewed pilots cannot become positive output
demonstrations.

### Evaluation and transfer readiness

Evaluation adds initialization treatments O1-O4, D1, and H1 without conflating them with
execution treatments T1-T5. Experiment manifests record initialization treatment,
execution treatment, exposed materials, package digest, budgets, and partition. Frozen
transfer preparation records the implementation revision and capability-registry digest;
external independent fixtures remain a declared blocker until supplied.

### Workbench

The onboarding page presents three modes: Learn from examples, Start with an objective,
and Combine both. Objective/hybrid forms preserve the two scientist-facing prompts from
the specification and optional files. Adaptation displays understanding, alternatives,
clarifications, origins, unresolved requirements, and a provisional package. Collection
supports bounded repeated replay collection and pilot designation. Review can export a
reviewed pilot as demonstrations. Business logic stays in services, not page scripts.

## Verification strategy

- Unit tests enforce onboarding-mode contracts, epistemic origins, clarification
  prioritization, package assembly, and reviewed-pilot eligibility.
- Integration tests use a replay corpus where round one is intentionally insufficient
  and round two supplies the missing derivation component; they inspect persisted rounds,
  workflows, evidence, observations, coverage, lineage, stop reason, and resume behavior.
- CLI tests exercise objective initialization, repeated collection, resume, pilot export,
  and status.
- Streamlit tests and the localhost agent API exercise the three onboarding choices and
  the repeated-collection path.
- Security tests inject instructions into objectives, demonstrations, and source content
  and verify they cannot change tools, policy, package state, or holdout access.
- Codex-backed experiments are opt-in and reported separately from deterministic tests.
- Firecrawl compatibility is verified against official documentation; live verification
  requires credentials, explicit transfer authorization, and a request budget.

## Builder decisions

- Use focused Phase IV modules under `adaptation/`, `collection/`, and `pilots/` rather
  than expanding `application/services.py` into a monolith.
- Use SQLite for durable collection coordination and existing content-addressed storage
  for artifacts.
- Keep objective formulation single-agent and multi-call only where context size or
  validation failures require it.
- Preserve present package schema compatibility by adding optional fields or using
  existing extensions until a schema-version change is scientifically necessary.
- Treat actual comparative scientific results as a separate evidence-producing task;
  infrastructure completion does not imply positive scientific performance.
