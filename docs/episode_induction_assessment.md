# Episode-based induction implementation assessment

The first implementation runs a tractable version of the proposed learning
architecture through the real HIKARI compiler, execution service, and
evaluation code. It keeps the current single-pass and reflective induction
strategies as experimental baselines. It adds local episode preparation,
controlled exposure, a bounded candidate archive, and adjudicated development
probe discovery. The ordinary Workbench still uses the preserved guided
strategy and scientist approval. The new research controls are in the CLI.

## Principal decisions

- The unit of workflow supervision is a complete task episode. Nested rows
  and claims inform scientific parameters and evidence handling.
- Learn a versioned typed configuration over the existing runtime. Use the
  compiler, scientific brief and local reference-based scorer to enforce
  admissibility. Archive alternatives outside the selected package.
- Compare separate scientific gates and cost components. Retain ambiguity
  when observed development evidence cannot discriminate configurations.
- Enlarge a cumulative suite only with separately adjudicated development
  cases. Record explicit evidence and replay fingerprints. Close and preserve
  the learner's view before opening independent evaluation.

Read the [baseline audit](induction_architecture_audit.md), the
[literature mapping](induction_literature.md), and the
[mathematical and training contracts](learning_architecture.md).

## Findings and verification

- Ran the CLI preparation command locally on the supplied OASIS product pairs.
  It produced **6 task episodes and 50 nested output rows**. The original
  bundle's legacy evidence was audited separately. Its later rechecks are
  provisional, and the six episodes are available to this development effort.
  They cannot furnish an independent benchmark. See the
  [OASIS preparation assessment](oasis_episode_preparation_assessment.md).
- Compiled distinct candidate policies. Executed and scored them with the same
  local replay and labels. Verified rejection for altered confirmed output
  fields, uncertain or tied alternatives, unstable duplicate performance,
  skipped evidence, and scored regressions. Reflective revision rechecked all
  development cases.
- Discovered an incorrect non-abstention on a previously unexamined,
  pre-adjudicated synthetic probe. Archived its failure category and added
  the case to the cumulative suite. Corrected runtime reasoning passed the
  expanded suite. No ground truth was authored by the optimizer.
- Both the preserved reflective strategy and the candidate strategy recovered
  the two expected observations in a withheld synthetic replay. The fixture
  exercised separate explicit reviewer and freeze operations. These are
  tests with injected reasoning and the actual runtime. The independent study
  isolation regression suite exercises existing formal holdout boundaries.
- The complete regression suite passed **1,054 Python tests** with thirteen
  opt-in or platform-specific skips and **42 JavaScript tests**. Focused lint
  and type checks passed. The final integration run allowed local loopback
  for the Workbench fixture.
- The machine-readable [synthetic verification summary](../benchmarks/synthetic/reviewed_induction/episode-induction-verification.json)
  is an aggregate of executed fixture receipts.

## Answers to the research questions

| Question | Current answer |
| --- | --- |
| What does HIKARI learn? | Typed project packages with workflow, task binding, scoped knowledge, executable rules, evidence and stopping policies, scientific checks, and an output contract. Objective-led configuration is formulation until evidence of demonstration learning exists. |
| What constitutes training data? | Authorized historical task/product pairs with nested supervision, a reviewed brief, and explicitly associated context. Optional provenance inventories distinguish verified claim links, later rechecks, procedure, feedback and criteria. The first exposure controls cover products and grounded sources. |
| What is the hypothesis space? | Configurations expressible by registered capabilities, typed rules, the compiler, and the approved scope. Models propose choices within that space. Runtime permissions, evaluator labels, approvals and foundation-model parameters are external. |
| What objective does it optimize? | Apply fixed scientific gates on declared development cases, then compare non-dominated provider requests, model calls, compiled operations and rule counts within the generated candidates. |
| How are scientific constraints enforced? | Server-approved transfer scope, reviewed scientific intent and output design, deterministic package and compile checks, evaluator-owned replay requirements, and explicit human approval. |
| How are configurations evaluated? | Use the same frozen development suite, evidence and within-case budgets. Archive versions, outcomes, costs and lineage. Distinguish partial references from exhaustive cases. |
| How does HIKARI resolve ambiguity? | Surface distinct non-dominated alternatives or the need for a scientist decision. The selected package remains provisional until reviewed. Calibrated ambiguity estimates and automatic discriminating questions are research work. |
| How does it learn from failures? | The critic sees observable, locally scored diagnostics. The same typed reviewer checks revisions, and admissible new probes can enter the cumulative development suite. |
| How is generalization independently measured? | Freeze the package and protocol before independent execution. Compare matched runs by task/family with evaluator-owned references, declared coverage, isolation checks and stochastic replicates. Independent transfer measurements for this revision remain pending. |
| What evidence establishes value beyond a general-purpose agent? | Current evidence establishes functional feasibility in controlled fixtures. The value of persistent learned workflows over a matched tool-using or few-shot agent remains an empirical question. |

## Next experimental studies

The [experiment protocol](episode_induction_experiment_protocol.md) specifies
authoritative controls, candidate baselines, cost reporting, and independently
prepared evaluation. Start with matched product and grounded supervision and
vary whole-episode count. Evaluate the reflective and candidate strategies
against a tool-using baseline with matched access. Report costs and
shortfalls as well as gains. Procedural and contrastive exposure, broader
document formats, independent scope-correct supervision, and live scientific
comparison remain separate increments.
