# Independent scientific evaluation

The separately conducted AI-assisted review covered 102 submissions, 141 records, and 39 explicit abstentions. The published report assigns 122 accepted and 19 partial record dispositions. Investigator adjudication remains pending. [Evaluator report](evaluation_report.md) · [Sealed manifest](evaluation_manifest.json)

- The sealed primary judgments and methodology are under [blinded_review](blinded_review/).
- The post-seal tables include [record evaluation](record_evaluation.csv), [assertion reconstruction](assertion_reconstruction.csv), and metrics by [task](task_level_metrics.csv), [configuration](configuration_level_metrics.csv), and [system](system_level_metrics.csv).
- The [adjudication packet](adjudication_required.csv) retains the evaluator's proposed cases and blank investigator decisions. The [failure analysis](scientific_failure_analysis.json), [proposed corrections](proposed_corrections.json), and [outcome figure](figures/system_task_outcomes.svg) accompany it.

## Interpretation pending adjudication

For Potsdam case `oasis-p7-e002-a01`, the frozen task objective permits synthesis of the two attendance groups when their scopes are preserved. The frozen common direct-count method explicitly prohibits computing attendance from subgroup figures. The evaluator applied the task-specific rule. The investigator should resolve which instruction governs before treating the missing aggregate and its associated abstentions as execution errors. The published tables retain the sealed judgments.

## Reproduce the recorded artifacts

Use an empty scratch directory and the original controlled archive. The first helper materializes the recorded blinded review. The second verifies the supplied seal before opening the private treatment mapping. Dependencies are Python, jsonschema, pandas, and PyArrow.

```sh
python evaluation_tools/build_blinded_review.py \
  --package "$EXPERIMENT_ARCHIVE/evaluator_package" --output "$REVIEW_OUTPUT"
python evaluation_tools/build_final_evaluation.py \
  --archive "$EXPERIMENT_ARCHIVE" --review blinded_review --output "$EVALUATION_OUTPUT"
```

The 18 files listed in the original evaluation manifest and the sealed method retain their original bytes. The publication manifest uses a logical archive identifier and preserves the original manifest's SHA-256. The script copies use portable input and output paths.
