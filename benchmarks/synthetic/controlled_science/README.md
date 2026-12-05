# Controlled synthetic science benchmark

The benchmark measures bounded scientific execution independently of the OASIS archive. The thirteen fictional cases use the HIKARI compiler and runtime. The replay cases use the collection coordinator, cross-round working state, evidence repository, declarative rules and coverage stopping. The fixed-input cases use the frozen evidence and analytical transformation path, with zero acquisition requests. An injected reader translates a six-column fixture grammar into observations with units, scope, period and fragment IDs. The workflow decides whether to bind, derive, abstain, continue or stop.

## Task design

| Condition | Stipulated scientific outcome |
| --- | --- |
| Published rate | Preserve the cited rate and stop after one round. No ratio computation is necessary. |
| Same-report derivation | Divide the matching case count by the eligible cohort count and stop without another round. |
| Multistage derivation | Seek the missing denominator. Combine the two sources only when entity, cohort and period match. Ignore the extra entity's denominator. |
| Conflict and incomplete evidence | Leave the rate absent when numerators disagree or when the denominator is missing, belongs to another entity or reports a different period. |
| Fixed-input energy calculation | Multiply compatible capacity and duration for the same installation and interval. Normalize watts to kilowatt-hours through the calculation. |
| Analytical abstention | Keep energy absent when inputs refer to different years or carry incompatible physical dimensions. A workflow error is recorded as an execution failure. |

Every quantitative reference comes directly from a stipulated report or elementary arithmetic. The valid two-source evaluation result is 9 ÷ 15 = 0.6. The fixed-input unit conversion case yields 0.5 kW × 3 h = 1.5 kWh. Each case can declare multiple equivalent value and unit outcomes. The scorer checks the expected stop or bounded round count, coverage status, derivation, source fragment presence and whether execution failed.

## Partitions and evidence custody

The task manifest declares two induction cases, two development cases, four active counterexamples, two configuration-validation cases and three reserved evaluation cases. The induction examples provide paired inputs and outputs for the two induction cases. Entities, report URLs and cohorts are distinct across these partitions. Public IDs identify cases without encoding outcomes. The evaluator reference contains the SHA-256 of the frozen task manifest. The execution command consumes the task manifest and generates observed outputs. A separate scoring command reads the evaluator reference and checks the seal and selected case roster.

These repository fixtures are public, developer-authored diagnostic cases. The evaluation partition exercises the separation mechanism and is reserved within this benchmark. Independent evaluation requires privately authored and frozen task and reference manifests, evaluator custody of outputs, and a learner workspace that contains only the authorized inputs and evidence. Preserve the private case group roster and source hashes before any method sees the tasks. Keep independently adjudicated references outside the learner workspace and score after the run is sealed.

## Reproduction

```sh
python scripts/run_controlled_science.py run benchmarks/synthetic/controlled_science/tasks.json runs/controlled-science
python scripts/run_controlled_science.py score benchmarks/synthetic/controlled_science/evaluator/references.json runs/controlled-science/result.json
```

Use `--partition evaluation` for the three reserved tasks or another partition name for its scope. Supply `--replay-package` or `--local-package` to test a compiled project configuration for that route. The harness supplies the same task-level coverage objective to the candidate and reference configurations and uses fixed runtime budgets. The package digests and extraction type appear in the execution report. The scoring command exits with a nonzero code if one or more cases fail and still emits the full score report.

## Recorded execution

The initial execution met 12 of 13 expectations. The incompatible-dimensional fixed-input case withheld the output but raised a terminal transformation error. The runtime now records a rule abstention for this dimensional incompatibility and preserves the review boundary. Rerunning the same sealed task manifest and references met all 13 expectations, including the three reserved synthetic evaluation cases.

Compatible source synthesis completed in two acquisition rounds. Published rates and same-report compatible derivations stopped after one round. Period, identity, contradictory-source and missing-data cases retained no unsupported derived value. Both analytical negative cases recorded abstention and held at the review boundary. [Structured verification record](verification.json).

This run verifies compiler, runtime and scoring mechanics under controlled conditions. The injected reader and stipulated package leave learning quality, reasoning quality on natural sources and generalization outside the covered claims.
