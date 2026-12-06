# Scientific Evaluation Assessment

## Independent Experiment 003 calibration

The publication-safe independent evaluation found:

- 50 of 50 submitted numeric claims were supported by their cited sources.
- 35 claims were accepted, 5 accepted with qualification, and 10 were scientifically useful partial observations.
- All five distinct explicit abstentions were scientifically justified.
- 25 tasks were attained, 5 were partial, and 6 were unavailable because execution did not complete.
- No complete submitted derivation was verified.
- One conditional derivation was independently reproducible but omitted from the submission; another was appropriately withheld because a required occupancy input was absent while its room inventory remained useful.

Historical-product initialization produced more useful claims than objective-only initialization, but the publication-safe comparison attributes that difference to more completed receipts. Conditional on completion, both treatments had the same useful-observation rate and task-attainment rate. This does not establish a scientific induction advantage.

## Preliminary evaluator agreement

The preliminary HIKARI evaluator agreed with the independent evaluator on submitted measurement values, citation support, and facility attribution. Its disagreements were representational:

- six supported claims were rejected because structured temporal or scope fields were incomplete;
- five justified abstentions were labeled inadequate because the projected abstention records lacked structured missing-argument identifiers.

The current scientific-review implementation is better aligned: it can classify supported but incomplete claims as `partial_scientifically_useful` instead of false. The remaining risk lies in adapters, task requirements, and optimization objectives.

## Objective alignment

The objective is strong on unsupported-claim prevention, deterministic derivation, and explicit abstention. It is only partially aligned with OASIS/PDT fitness for use because:

- complete derivations can be required even though OASIS does not calculate PDT outputs;
- useful partial observations are recorded but omitted from mutation selection cost;
- complete rows and verified derivations are optimization dimensions;
- candidates can be rejected for unassessed assertions caused by evaluator coverage;
- technical failures can reduce apparent treatment attainment.

## Interpretation of the four experiments

The experiments demonstrate technical feasibility of generalized scientific evidence handling and mutation, but they do not yet establish that HIKARI learned a superior scientific configuration. Experiment 003's historical treatment advantage is operationally confounded. Experiment 004 applied two valid typed mutations, but neither produced verified derivation or record-level improvement and neither was retained. Four configurations lacked eligible feedback under the causal gate, one proposal changed protected fields, and one timed out.

## Fitness-for-use principle

Evaluation should report at least four axes independently:

1. assertion correctness and evidence support;
2. scientific usefulness, including partial observations;
3. method/product completeness and derivation status;
4. operational task completion and resource use.

Only then should a project-specific utility function combine them.
