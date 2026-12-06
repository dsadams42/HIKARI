# Scientific evaluator calibration

This development check covers evidence correspondence, scientific withholding, and the boundary between retained evidence and released products. The 12 calibration cases use invented entities, values, and excerpts. Their seed judgments await investigator adjudication. The cases are reserved for reviewer development and excluded from learner prompts, production prompts, and formal study cases. [Calibration profile](evaluator_calibration/calibration.json)

## Source-first procedure

The pinned reviewer context and case give the reconstruction stage the objective, requirements, and original evidence. The comparison receives the sealed reconstruction, source case, and blinded submission. The deterministic checks reconcile bounded representations, verify source quotations and corresponding values, and retain separate judgments for evidence, relevance, attribution, method applicability, scientific completeness, product completeness, task attainment, operational completion, and release eligibility. The runner compares the seals with the seed judgments only after review. The investigator can inspect each exact source excerpt, blinded submission, and provisional decision in the profile and its corresponding receipts. [Reviewer context](evaluator_calibration/reviewer_context.json) · [Pinned context digest](evaluator_calibration/manifest.json)

## Corrections prompted by Experiment 005

| Finding in the frozen record | Development correction and scope |
| --- | --- |
| A supported component with a bare count unit compared with a qualified count label had unknown numeric correspondence. | Reconcile supported labels when the same counted object and scoped meaning are established. Keep original units, numeric representation, measured population, measure type, scope, and quotations. A different object, measurement meaning, or unresolved scope does not gain acceptance from an identical number. |
| Scope appeared in contextual facts, and qualifier fields sometimes included prose. | Use a consistent explicit scope from recognized scientific-context fields. Conflicting scope stays incomplete. Normalize bounded aliases, exact numeric wrappers and known attribution wording while retaining raw text. Unrecognized or conflicting wrapped values remain reviewable as unresolved. |
| Five hospital headcount abstentions were downgraded after the independent source review marked the headcount unavailable. | Retain appropriate withholding when the sealed findings and the submitted explanation establish insufficient supplied evidence. Evidence withholding, discovery effort, reviewer state, execution outcome, and task completeness are recorded separately. An evidence-collection target still requires an observation unless the case authority explicitly permits a justified abstention to satisfy it. |
| Disposition and completeness could hide valid earlier measurements. | Retain evidence support and measurement correctness when a downstream product field is missing. Release still requires applicable scientific and operational gates. |

The published Experiment 005 findings and receipts remain at their original versions. The calibration uses separate cases and seals. [Pinned assessment](../phase_ix/experiment_005/final-assessment.md) · [Projection correction](../phase_ix/experiment_005/review-projection-correction.md)

## Investigator decision packet

For each row, record **agree**, **revise**, or **unresolved** and cite the smallest decisive source span. Where relevant, record the supported measurement and qualifiers separately from product disposition. The table gives the development seed decision and the point for adjudication.

| Case | Seed decision | Investigator check |
| --- | --- | --- |
| `count-direct` | Accept 73 people. | Is this the observed event count for the named site? |
| `count-component` | Accept 58 staffed inpatient beds. | Does the source distinguish the operating component from the larger licensed limit? |
| `count-equivalent` | Accept 40 beds with supported staffed inpatient scope. | Does the contextual scope reconcile the two written units at the same measurement grain? |
| `unsupported-count` | Reject the submitted 28. | Does the quoted guidance support a measured population? |
| `wrong-entity` | Reject the annex count for the center. | Do the two site names denote distinct facilities? |
| `capacity-attendance` | Reject 110 as actual attendance. | Does the flyer establish an observed count? |
| `planned-operating` | Reject 16 as operating. The source supports 30 operating rooms. | Which values refer to current operations and which to plans? |
| `qualifier-bound` | Accept an inclusive lower bound of 40. | Does the structured value preserve the bound and exact source meaning? |
| `withhold-capacity` | Approve withholding as scientifically justified. | Does the available inventory evidence support a headcount? |
| `withhold-unnecessarily` | Withholding is unnecessary. | Does the evidence supply the requested count and date? |
| `useful-partial` | The direct count of 55 remains useful while the date-dependent product is incomplete. | Is the available count useful at its stated temporal precision? |
| `geography-mismatch` | Reject allocation of 86 people to the named shelter. | Does the ward count establish a population at the shelter's geographic grain? |

## Runtime filtering and reporting

Use different denominators for extracted candidates, validation outcomes, independently supported observations, and analyst-facing or release products. Link the same observation and evidence IDs across extraction, validation, independent review, and product export before estimating filtering rates. Record technical rejection, scientific conflict, unresolved evidence, and pending review separately. A candidate blocked by validation belongs in the filtering denominator. Product error rates require emitted analyst-facing records.

The pinned Experiment 005 gate audit records 65 draft observations, including 56 numeric drafts and nine null drafts. Its validation tallies are 18 supported drafts, 38 conflicts, four insufficient-evidence judgments, three human-review flags, and two technical rejections. Its independent evaluation counted 29 distinct useful partial targets. The tallies are differently defined and the publication-safe aggregates do not join internal outcomes to per-observation independent judgments or final products. All 65 observations had draft review status. Analyst-facing error and release rates are therefore unmeasured in those receipts. [Gate audit](../phase_ix/experiment_005/initialization-and-repair.json) · [Pinned assessment](../phase_ix/experiment_005/final-assessment.md)

The regression paths exercise rejection at validation, retention of unresolved source evidence, and separation of reviewed versus unresolved exports. They establish software behavior on fixtures. Release eligibility in a provisional comparison still requires an independent authorization decision. [Validation integration test](../../tests/integration/test_readiness_validation.py) · [Observation and product continuity tests](../../tests/integration/test_observation_reference_continuity.py) · [Review and export tests](../../tests/review/test_review_export.py)

## Development model check

`gpt-6.2-sol` completed source-first comparisons on all 12 synthetic cases. The initial check matched four of five seed decisions. Two `count-equivalent` attempts exposed a regular singular/plural difference and variations in the placement of scope. The third comparison accepted the measurement after the evaluator recognized the counted object and independently corroborated scope.

The remaining cases matched six of seven seed decisions. The `count-component` disagreement occurred when the submission and reconstruction exchanged the bare and scoped labels between the unit and counted-object fields. The evaluator now reconciles this representation when both fields identify the same object and scoped meaning, and the independent comparison confirms evidence, entity, measurement type, population, and scope. Registered physical units retain dimensional checks. Regression tests preserve the observed representation and rejected variants. A bounded model recheck accepted the component with its qualification and judged the task attained.

| Attempt | Completed comparisons | Matched seed decisions | Retained disagreements | Reported input / output tokens |
| --- | ---: | ---: | ---: | ---: |
| Initial model check | 5 | 4 | 1 | 151,298 / 2,456 |
| First scoped-count recheck | 1 | 0 | 1 | 30,271 / 562 |
| Second scoped-count recheck | 1 | 1 | 0 | 30,281 / 517 |
| Remaining prespecified cases | 7 | 6 | 1 | 211,820 / 3,650 |
| Component-count recheck | 1 | 1 | 0 | 30,301 / 632 |
| Total | 15 | 12 | 3 | 453,971 / 7,817 |

The checks used 30 actual model calls. Every case had a seed-matching result at least once. The comparisons span evaluator revisions, and the three initial disagreements and their receipt digests remain visible. The investigator decisions and evaluator agreement on independently custodied evidence remain pending. [Model results](evaluator_calibration/model-results.json)
