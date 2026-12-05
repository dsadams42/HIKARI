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
