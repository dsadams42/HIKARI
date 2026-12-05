# Experiment 002 formula execution audit

All thirteen executable configurations selected the same authorized hotel-night formula, observation selector, and analyst paths. All included entity resolution and deterministic transformation. None included a canonical entity lookup. Execution reached the rule in the observed fixed formula cases. No formula value or formula lineage was persisted for projection. [Machine-readable audit](../benchmarks/phase_ix/experiment_003/experiment-002-formula-failure-analysis.json)

| Frozen case | HIKARI runtime outcomes | Observed scientific execution blocker |
| --- | --- | --- |
| Heidelberg, complete | Five captures from six scheduled cells | Every capture retained numeric room inventory with a compatible structured date and all four analyst values. The identity resolver issued `no_match`, which blocked the room argument before arithmetic. The in-memory operand checks calculated when identity eligibility was isolated. |
| Frankfurt, complete | Five captures from six scheduled cells | Every capture retained numeric room inventory and the analyst values. Identity was unresolved. All five drafts described the opening but omitted the formula's required structured effective date. Omitting the identity blocker alone still produced no result. |
| Mannheim, withheld analyst value | Five captures from six scheduled cells | Every capture preserved the room inventory and correctly withheld calculation for the omitted occupancy fraction. Identity was unresolved, and one extraction omitted the structured effective date. The combined conflict/applicability message overstated the evidence problem. |
| Berlin planned property | Six captures from six scheduled cells | Planned inventory lacked the required operating observation. The runtime supplied no alternate value for that formula input. |
| Mainz, complete live | Three productive captures, four publisher acquisition failures and two induction-blocked cells | All three productive runs retained dated inventory. SQLite resolution records show `no_match` for the inventory entity. The collection operand filter removed those observations. The formula subsequently called the observation absent. |

The fixed complete observations checked here had no recorded token-budget deferral. Validation occurred after the rule gate and retained room components for independent review. The scientific review and the calculation gate answer different questions. A corroborated property count may be useful while it is still ineligible to enter a project calculation.

The Frankfurt excerpt describes a launch and inventory without a same-day cue or a distinct opening date. Its publication metadata establishes when the source was published. An investigator should verify the effective date before treating the originally supplied passage as a complete deterministic formula input.

Phase VIII used a model-selected binding, an exact public publisher passage, and an explicit public identity reference. Its complete run produced 350.92 people under its declared hypothetical assumptions. The paired captured-response replay preserved room inventory and withheld the output when the analyst value was omitted. This contrast isolates the relevance of the reviewed identity input and structured observation context. [Phase VIII method and receipt](phase_viii_formula.md)

## Revised state and completion

Rule diagnostics now distinguish an existing observation with an unresolved identity, a missing effective-date representation, a rejected scope, explicit conflicting evidence, absent or unauthorized task inputs, evidence shortfalls, deferred validation, and technical calculation failure. The prior abstention field carries explicit scientific or authority dispositions. Collection reporting preserves both fields. Ineligible records enter diagnosis only. The same deterministic restrictions continue to govern arithmetic.

An authoritative formula that applies to the task and whose output is declared in its schema contributes that output to existing coverage requirements. A scoped identity reference remains an operator or investigator input. The runtime does not infer it from a numeric measurement. Recorded outputs and validation statuses remain draft states unless separately adjudicated.

The Potsdam task-level sum allowance conflicts with the common direct measurement instruction. Preserve it for investigator adjudication. A capacity claim at the Münster venue remains a different measurement from attended headcount. [Experiment 002 evaluation and adjudication](../benchmarks/phase_ix/experiment_002/evaluation/README.md)
