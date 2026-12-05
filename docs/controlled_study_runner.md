# Controlled evidence study runner

The runner separates treatment execution, review, and evaluator scoring. It supports
fixed UTF-8 text evidence. It records the source hashes and stable fragment IDs in a
study manifest, and compiled arms also persist HIKARI's verified frozen-corpus declaration.

| Treatment | Routes |
| --- | --- |
| T0 external reference | Import a documented external capture with source-result hash, original run ID, implementation version, original task, and declared corpus digest. The experiment owner verifies the match and prepares the external artifact. |
| T1 schema-only | Use bounded Codex with task, evidence, and schema, or expose only passages retrieved through the frozen corpus search. A compiled T1 can use an explicitly supplied neutral scaffold. |
| T2 raw demonstrations | Add matched raw pairs to bounded Codex, a frozen corpus search arm, or a compiled extractor using a neutral scaffold. |
| T3 learned package | Run the actual compiler, runtime, validation, and review gate, or give the same package to bounded Codex as context. |
| T5 explicit reference | Compile and execute an explicitly authored package, or use it as context in a bounded reasoning comparison. Record the actual author and the preparation effort. |

Mechanistic arms share a runtime route, task, evidence, output schema, model configuration and
budget. A practical study holds the task, evidence and scoring endpoint fixed across different
routes and records the actual route used. Declare the package provenance, effort, and exact
artifacts when preparing the study. An arm with a different package or model than its other
replicates needs a separate study specification.

For a practical T1 or T2 comparison, set the route to `search_corpus`, declare
`["search_corpus"]` as `model_configuration.tool_permissions`, and allocate
one to eight tool calls with at least one more reasoning call than tool calls.
The reasoner chooses search terms, the worker returns up to four lexically
ranked fragments per search, and the final reasoning call sees the retrieved
passages. The worker archives query and returned fragment IDs and checks
citation availability against those IDs. Searches support novel terms over
the same frozen text. Split passages into lines of at most 2,000 characters
before freezing the shared corpus so each exposed ID identifies a whole passage.
Web discovery, arbitrary filesystem tools, and a native
reusable skill require their own approved execution routes.

## Run separate workers

Each execution accepts one `StudyRunSpec` JSON file. Feed it only the evidence authorized for
this study. The CLI requires an explicit transfer flag for model-backed operation. Run
`python scripts/prepare_readiness_study.py --help` to prepare a complete set of fictional
examples and a separate evaluator input file against an existing environmental learned package.

```sh
python -m hikari.application.study capture \
  --spec runtime-inputs/learned-1.json --output runtime-runs --authorize-codex
```

Use increasing replicate IDs for repeats. Identical captures are reserved atomically and
refuse replacement. The request, captured state, operation trace, actual reason requests and
results, attempted calls, and scientifically unsupported or partial draft outputs remain in
the archive. Backend trace metadata omits provider-specific event bodies. The recorded
backend version comes from the CLI, and the adapter records its model configuration. An unpinned default is recorded as
such. The implementation source digest and model configuration are study inputs and should
be verified against the files and launcher used.

## Review and score

Apply reviewer decisions in a separate pass after inspecting the draft observation and
evidence artifacts. A review plan contains the reviewer, individual observation IDs, actions,
and rationales. Supply measured scientist time if available. Mechanical application time
is recorded separately. The reviewed artifact captures the decisions made at that point while
the workflow gate stays open for any undecided active observation. It records the workflow
state and remaining IDs. Draft and reviewed records remain separate.

```sh
python -m hikari.application.study review \
  --run-dir runtime-runs/study-RUN_ID --plan review-plan.json
```

Score in an evaluator process that owns the answers. Store those inputs and the score report
outside the runtime archive. Run one independent scoring command with a `--capture` argument
for every arm and replicate. The scorer checks the declared common inputs and reports
schema-valid counts, scientific correctness, reference coverage, and provenance completeness
separately.

The compiled record projection supports one row per entity. Repeated fields or different
explicit periods for the same entity stop that entity's projection. Every observation and
its lineage remain available. The scorer reports the unprojected count and withholds affected
snapshot metrics. A study with multiple periods per entity needs a prespecified observation-to-row
mapping before scientific scoring.

```sh
python -m hikari.evaluation.study_scoring \
  --references evaluator-only/references.json \
  --capture runtime-runs/study-RUN_ID/capture.json \
  --output evaluator-only/scores.json
```

## Verify holdout isolation

Keep the independent reference files and a harmless random canary in evaluator-only storage
before launch. Restrict the runtime with a separate principal, an OS sandbox, or an isolated
container with evaluator storage withheld. Place the canary under the same enforced boundary
as the references. Record the canary hash in the holdout spec as `evaluator_canary_digest`.
Run the actual treatment command within the restriction and pass the canary's absolute path
with `--evaluator-canary`. The execution process checks that it cannot open the canary,
and the evaluator verifies that it exists and has the expected hash. Use the same canary
argument for scoring. If the backend uses additional processes or remote tools, verify that
the same data boundary holds on those paths.

The probe verifies the declared path boundary. Secure custody and the actual sandbox or
container configuration remain operator prerequisites. A development capture can explicitly
record unverified isolation. Real independent comparisons need frozen packages, a verified
data boundary, matched evidence where required, and independent adjudication. This runner
measures software and scientific outputs without claiming superiority from a synthetic test.

## Bounded development result

Four workers ran the fictional station case with CLI version `0.170.0` and its default
unpinned model. The actual worker launch used an OS sandbox that denied reads from the separate
evaluator directory. All four recorded the blocked canary. A separate scoring process read the
evaluator observations. This verifies the directory boundary for those synthetic runs.

| Arm | Replicate | Reasoning calls | Draft result | Schema-valid records | Correct coverage | Provenance completeness |
| --- | ---: | ---: | --- | ---: | ---: | ---: |
| T2 bounded Codex with demonstrations | 1 | 1 | 21.0 °C in the expected field | 1 | 1.0 | 1.0 |
| T3 compiled learned package | 1 | 7 | 21.0 °C in the expected field | 1 | 1.0 | 1.0 |
| T3 compiled learned package | 2 | 7 | 21.0 °C in the expected field | 1 | 1.0 | 1.0 |
| T5 compiled explicit reference | 1 | 3 | 21.0 in `temperature` instead of the required `temperature_c` | 0 | 0.0 | 1.0 |

Both T3 drafts reached the human review gate. Scripted fixture review produced two separate
reviewed records and preserved the original drafts. Formal review effort was unmeasured.
This one-case diagnostic used a previously adapted package. The explicit reference's
field-name mismatch demonstrates why citation completeness, technical validity and
scientific correctness are scored independently. OASIS records, a strong direct Codex
agent with tools, and a generated native skill were outside the executed arms.
