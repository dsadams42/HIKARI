# Experiment 003 · Evaluation-driven induction

This paired factorial feasibility study tests whether historical product examples affect initial HIKARI configurations and whether one round of scientific development feedback improves their performance on unseen fixed-evidence tasks. The four treatments share the same scoped scientific authority and runtime.

| Treatment | Initial information | Development decision |
|---|---|---|
| T1 | Objective and common authority | Freeze the initial configuration |
| T2 | Objective, common authority, and the same 14 masked historical product rows | Freeze the initial configuration |
| T3 | Shares each T1 initialization | Consider a revision after scientific feedback |
| T4 | Shares each T2 initialization | Consider a revision after scientific feedback |

Three independent initializations per supervision condition yield six paired origins. Four development clusters cover reported attendance, a complete formula, an incomplete formula, and repeated inventory collection. Six previously unexposed test clusters cover the same scientific modes. The schedule contains 24 initial development cells, up to 24 revision cells, and 72 held-out cells. Identical final configurations within a pair share an empirical held-out receipt. The ledger identifies shared receipts and unused slots. The study excludes live acquisition and a sampling-only control.

The closure rule permits one technical repair of an initialization and one scientific revision per executable origin. The reviewer reconstructs each case before seeing a submission. The objective compares accepted unique yield, scientific task attainment, unsafe claims, abstention, execution failures, and reasoning calls using separate dimensions. A proposal must preserve the authority and safeguards, satisfy scientific admissibility, and improve the relevant outcome vector without worsening another dimension. The comparison retains rejected revisions and unresolved tradeoffs.

The model is `gpt-6.2-sol` through Codex CLI. Each individual execution is capped at 12 calls and 360 seconds for a single measurement or formula and 32 calls and 540 seconds for repeated collection. The reviewer and revision stages use at most one call each. At most three jobs run concurrently. The dispatch ceiling is 2,332 calls across the entire primary study. The 18–24 million reported token planning range includes a 23 million reported token dispatch pause that leaves room for in-flight calls. Missing usage stays visible.

The scientific authority covers ordinary public German venues and hotel inventories, independently evidenced dates and qualifiers, and the pinned conditional formula only under named hypothetical assumptions. The manifest identifies the fixed inputs by digest. Developer-curated independent test cases remain inaccessible to initialization and development. OS probes verify evaluator custody during every scientific execution. The underlying runtime emits supervised experimental drafts. An evaluator and later human adjudication determine scientific quality.

## Recorded outcome

All 120 slots reached a terminal disposition. The run attempted all six initializations and all 24 baseline development cells. Two scientific revision proposals were generated. One changed protected metadata and one timed out. All six initial configurations advanced unchanged, so the 72 held-out assignments share 36 distinct test execution receipts.

In the preliminary source-first review, historical-product initialization attained six of 18 held-out tasks and objective-only initialization attained four of 18. The difference came from repeated collection. The preliminary reviewer recorded 21 and 14 source-supported unique matches respectively. A successful revision effect remains unmeasured. The separate blinded handoff preserves original evidence, partials, and failures for independent review.

[Outcome assessment](results/assessment.md) · [Machine-readable results](results/experiment-003-outcome.json) · [Operational metrics](results/operational-metrics.json) · [Interpretation limits](results/measurement_limitations.md) · [Independent scientific evaluation](independent_evaluation/evaluation_report.md)

## Reproducing the workflow

`run_study.py` freezes the verified private archive and resumes from the ledger. The archive contains the protected case roster, common authority, exact masked training inputs, initialization driver, reviewer inputs, outputs from earlier verification calls, and the execution ledger. Keep restricted source materials and unblinded mappings in that archive.

```sh
PYTHONPATH=src:scripts python benchmarks/phase_ix/experiment_003/run_study.py freeze \
  --archive "$experiment_archive" \
  --context benchmarks/phase_ix/experiment_003/evaluator_context/reviewer_context.json
PYTHONPATH=src:scripts python benchmarks/phase_ix/experiment_003/run_study.py run \
  --archive "$experiment_archive"
```
