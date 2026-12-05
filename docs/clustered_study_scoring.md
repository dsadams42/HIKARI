# Paired study scoring by task episode

The evaluator can declare an optional `cluster_id` on each reference task and add `paired_comparisons` to the evaluator's reference file before viewing treatment outputs. Give related tasks the same cluster ID when they use the same source episode, site, or other unit with shared dependence. A task with no cluster ID forms a cluster by itself.

This example declares a comparison within the development partition.

```json
{
  "comparison_id": "raw-versus-schema",
  "comparison": "practical",
  "partition": "development",
  "left": {"treatment": "t1_schema_only", "route": "bounded_codex"},
  "right": {"treatment": "t2_raw_demonstrations", "route": "bounded_codex"},
  "task_ids": ["task-a", "task-b", "task-c"],
  "replicates": [1, 2],
  "metric": "correct_coverage",
  "stage": "draft"
}
```

Run `python -m hikari.evaluation.study_scoring` with the existing evaluator-owned reference file and capture paths. Clusters, comparison declarations, and reference records stay outside the runtime archive. Existing per-run scoring also works with reference files that omit the new fields.

To compare two packages under the same treatment and route, give each runtime study specification a distinct `arm_id` and use the same IDs in the evaluator's left and right arm selectors. This allows two compiled `t3_learned_package` strategies to be paired under one task and replicate. An omitted `arm_id` selects the unnamed arm.

The scorer computes right minus left separately for each declared task and replicate with two scoreable arms. It averages those differences within a task, then weights the scored tasks within each cluster equally. The overall difference gives each scored cluster equal weight. The report retains within-task replicate scores, counts the scored pairs, tasks, and clusters separately, and shows both arms' status for missing or unscoreable pairs. Operational measurements are available in the individual run scores.

The point estimate describes the observed, scoreable pairs. Missing captures, failed captures, missing reviews, and undefined scores remain visible and are excluded from the estimate. A comparison with no scoreable pairs has a null estimate.

## Scheduled task attainment

Before execution, the evaluator can add `"attainment": {"minimum_correct_coverage": 1}` to require full correct coverage. Use `minimum_appropriate_abstention` for tasks with declared abstention references. When both thresholds are present, each task must have at least one applicable reference and attain every applicable threshold. The default also requires zero diagnosed unsupported observations and zero unexpected records under exact reference semantics. The evaluator can change `maximum_unsupported_observation_rate` and `require_no_unexpected_records` in the declaration.

Attainment measures confirmed success across all declared cells. Each arm gets one for an attained cell and zero otherwise. Missing, failed, missing-review, unscoreable, integrity-failure, and scientific-failure cells have separate counts. The paired scientific metric retains its observed quality values and never receives a scientific loss imputed from those technical or missing outcomes. The attainment estimate averages all declared replicates within each task, all tasks within a cluster, and all clusters equally, including clusters with missing captures. Outcome counts refer to raw cells and can differ from cluster-weighted rates. A predeclared pairing schedule can report missing cells even when no captures are available.

Appropriate abstention can attain a task if it meets the applicable reference criteria. Per-run diagnostics distinguish appropriate, incorrect, and missed abstentions when the evaluator supplies abstention labels. A technical failure cannot attain a task. An unscored run with partial or missing projection remains unscoreable unless the capture itself already records a failed execution. These reports are descriptive. They do not attach confidence intervals to small groups of related tasks or treat execution repeats as independent learning runs.

## Frozen candidate replay

Development suite authors can declare an `evaluation` object with `execution_replicates` (one to three) and an optional `minimum_completion_rate` (zero to one). Each repeat runs the same compiled candidate with a fresh application repository and acquisition cache. An attempt with a technical failure has no conditional coverage or abstention score. Supported evidence may score on an incomplete replay, while declared stopping behavior contributes separately to completion. For scientific selection, the evaluator requires no observed hard integrity failures, at least one completed repeat for each case, and the declared minimum completion rate. Unreached evidence and missing expected observations count against quality. Contradicted values, false positives on abstention cases, unsupported or incorrectly cited observations, missing required fields, and unlisted observations under exact references are integrity failures.

The report averages defined scientific scores across repeats within each task and then across tasks. It includes the per-repeat coverage, appropriate and incorrect abstention, operational costs, per-task completion and integrity rates, and cases with varying verdicts. Abstention on a development case requires access to its declared evidence, and an explicit missing-value observation is counted as incorrect abstention only where the evaluator expects a supported value. Runtime and provider/reasoning totals include failed attempts. Token totals are available when the backend reports usage for every attempted reasoning call. Configuration digest repetition alone does not establish consistent behavior. The original binary gate continues to require every case and repeat to pass before comparing operations, rules, provider requests, and reasoning calls.
