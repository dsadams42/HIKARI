# Experiment 001 OASIS comparative feasibility

The Phase IX study scheduled three fixed-evidence tasks for each of four arms. A separate AI-assisted evaluator reviewed 12 records, 12 submissions, and three abstentions. Its sealed primary review assigned ten accepted and two partial dispositions. Final authority for consequential findings remains with human adjudication. [Evaluator report](evaluation_report.md)

| Treatment | Produced | Accepted by the evaluator | Partial | Tasks attained |
| --- | ---: | ---: | ---: | ---: |
| T0 Native OASIS | 4 | 4 | 0 | 3/3 |
| T1 HIKARI objective only | 0 | 0 | 0 | 0/3 |
| T2 HIKARI with historical products | 4 | 3 | 1 | 2/3 |
| T3 HIKARI with products and methodology | 4 | 3 | 1 | 2/3 |

T1 failed before extraction because its frozen configuration requested unavailable language services. The two partial attendance records had dates in the original HIKARI captures that the blinded projection omitted. Restoring those dates would give T2 and T3 three attained tasks each under the proposed sensitivity analysis. The sealed review retains the original dispositions. The study supports fixed-evidence feasibility across this small roster, with higher execution cost for the HIKARI arms and equal numeric yield for T2 and T3. [System metrics](system_level_metrics.csv) · [Pending adjudications](adjudication_required.csv)

## Files

- The evaluator manifest lists the original result hashes. This publication replaces its machine-specific source path with a logical archive identifier and records the original manifest hash. The 13 listed result files retain their original bytes. [Evaluation manifest](evaluation_manifest.json)
- Record findings in CSV and Parquet accompany per-task and system-level metrics, failure analysis, and proposed corrections. Missing operational or scientific measures retain their original representation. [Record CSV](record_evaluation.csv) · [Record Parquet](record_evaluation.parquet) · [Task metrics](task_level_metrics.csv) · [Failure analysis](scientific_failure_analysis.json) · [Proposed corrections](proposed_corrections.json)
- The shared public case roster, scientific requirements, and receipt record the compared implementations, frozen conditions, and actual training exposure. Use these files for evaluation and study reproduction. [Study summary](study/study-summary.json) · [Case roster](study/cases.json) · [Evaluation criteria](study/evaluation-criteria.json)
- The local experiment archive remains the custody location for the exact learned configurations, restricted historical inputs, full original captures, and private blinding key. The separately prepared configuration-learning package remains an unblinded analysis resource.

## Reproduce the recorded evaluation

The helper scripts materialize the recorded evaluator judgments and recompute the unblinded tables with the original private source archive. Use a fresh scratch output directory. Dependencies are Python, pandas, PyArrow, and jsonschema. The unblinded helper checks the judgment seal before using the private mapping.

```sh
python evaluation_tools/build_blinded_review.py --archive "$EXPERIMENT_ARCHIVE" --output "$REVIEW_OUTPUT"
python evaluation_tools/build_unblinded_outputs.py --archive "$EXPERIMENT_ARCHIVE" --output "$REVIEW_OUTPUT"
```
