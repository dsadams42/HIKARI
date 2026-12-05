# Phase IV displacement comparison and independent evaluation

**Protocol status.** Proposed. The Phase III study and artifact commands are available at `f6c6d741762f2bad0605e46d5da47e0a3d22fbf7`. Independent displacement execution requires scientist-adjudicated material, an execution-approved frozen package for every eligible HIKARI arm, and a benchmark owner with separate evidence custody. Record any unmet prerequisite and its affected arms. Follow the [independent transfer protocol](independent_transfer_protocol.md) for framework freeze and isolation.

## Objective-driven and demonstration-driven comparison

Give each arm the same scientific request, authority, evidence corpus, requested outputs, task schedule and, where possible, model revision, evidence access, time and execution budget. Record the actual settings and resource use. Use one scientist-approved definition of displacement, population, temporal compatibility, spatial disclosure and abstention. Record any differences in information, access, budget or development feedback before comparing arms.

| Arm | Treatment | Existing route and eligibility |
| --- | --- | --- |
| A | General-purpose reasoning with objective and approved tools | `t1_schema_only` with `search_corpus` for bounded search over a fixed text corpus. |
| B | Same general-purpose reasoner with historical demonstrations | `t2_raw_demonstrations` with `search_corpus`. Use the same adjudicated task/output episode IDs as D–F. Record raw versus packaged exposure. |
| C | HIKARI objective-driven formulation | Fresh-intake matrix with `supervision: objective` and a declared formulation strategy. The example uses reflective formulation so C versus E can hold strategy fixed. |
| D | HIKARI demonstration-driven single-pass induction | Fresh-intake matrix with `strategy: single_pass` and `supervision: products`. |
| E | HIKARI reflective induction | Fresh-intake matrix with `strategy: reflective` and the D episode view. |
| F | HIKARI task-conditioned candidate induction | Fresh-intake matrix with `strategy: candidate`, `hypothesis_strategy: task_conditioned`, a declared population of two or three, and the D episode view. |

Start with development tasks that exercise evidence-to-claim binding, a group total and missing evidence. A versus B measures the effect of raw examples under the same route. C versus E measures the effect of historical supervision under the same fresh-intake strategy. D versus E versus F compares strategies on matched episode IDs and records differences in candidate generation and feedback. A or B versus a compiled package is a practical comparison across routes. The study worker supplies compiled arms with the text corpus and limits search arms to retrieved fragments. Report actual exposure and compare under those conditions. A separate fixed-text diagnostic can use `bounded_codex` for A/B with the corpus supplied directly and tool calls set to zero.

Form a common scientist-authored `authority.json` before using the fresh-intake matrix. Attach and authorize only eligible adaptation pairs in its source intake. Declare the historical input and product fields. A shared analyzed intake brief may summarize the information being ablated. Use `--authority` for independent intake in each arm. Retain the training-exposure manifest, selected episode IDs, proposed and compiled configurations, design review, issues, selection receipts, failures and terminal development replay. Development scores and diagnostics can inform review where declared. Keep raw evaluator references out of reasoning contexts. Record human clarifications and decisions by arm. Preserve each completed or blocked cell under its original strategy.

Run this development command from the repository root in an activated HIKARI environment. The authority, adaptation intake, development suite and replay corpus are operator inputs. Supply the transfer flag only for materials approved for the configured backend.

```sh
python -m hikari.cli intake --workspace "$INTAKE" experiment "$SESSION" \
  --project-name "$PROJECT" --output "$MATRIX_OUTPUT" --spec "$MATRIX_SPEC" \
  --authority "$AUTHORITY" --development-suite "$DEVELOPMENT_SUITE" \
  --development-replay "$DEVELOPMENT_REPLAY" --model "$MODEL" \
  --authorize-external-transfer
```

A minimal C–F matrix for an eligible observation diagnostic is below. Replace the illustrative episode cap and seed with the preregistered values and record actual episode IDs. Set adaptation and evaluation call caps and limits on proposal revisions in the matrix before a real launch. Omit unavailable demonstration arms from execution and retain them as unscheduled or blocked in the study ledger.

```json
{
  "replicates": 1,
  "arms": [
    {"arm_id": "objective", "strategy": "reflective", "max_revisions": 0,
     "training_selection": {"supervision": "objective"}},
    {"arm_id": "single-pass", "strategy": "single_pass",
     "training_selection": {"supervision": "products", "max_episodes": 2, "seed": 17}},
    {"arm_id": "reflective", "strategy": "reflective", "max_revisions": 0,
     "training_selection": {"supervision": "products", "max_episodes": 2, "seed": 17}},
    {"arm_id": "task-conditioned", "strategy": "candidate", "max_revisions": 0,
     "hypothesis_strategy": "task_conditioned", "candidate_population": 2,
     "training_selection": {"supervision": "products", "max_episodes": 2, "seed": 17}}
  ]
}
```

Zero revisions bounds this example to one proposal per candidate. If the study tests feedback-driven revision, set a positive common cap for C, E and F before launch. D stops after its single pass. The Phase III matrix exercises guided observation induction, including a complete-row restriction on single-pass arms. Its terminal development replay and the fixed-evidence study scorer use observation projections. Treat these as bounded diagnostics. Running the full displacement comparison requires an eligible route for the two related Parquet products and scope-preserving relationships. Record arms that fail admission before execution.

See the [episode induction experiment protocol](episode_induction_experiment_protocol.md) for sidecar exposure and matrix preparation.

## Independent evaluation of a frozen configuration

1. **Prepare cases and references.** The independent provider creates separate adaptation, development and holdout bundles. Group cases that share an event, source family, derivative or publisher group with shared evidence. Reject cross-partition duplicates and overlapping family IDs. The scientist records admissible alternatives and locks matching criteria, thresholds, hard failures and abstentions before seeing predictions. Predeclare the task schedule, replicates and cluster IDs. Select multiple task clusters where feasible and vary event, geography, source organization, format, point versus polygon representation, reporting scope, evidence sufficiency and temporal compatibility. Record coverage and empty strata. Keep OASIS material in its separate study.
2. **Freeze framework and package.** Record source revision, clean state, registry and schema digests, dependencies, backend and model, tool/transfer permissions, budgets, evaluation method and versions before receiving benchmark material. After development and scientific approval, record each eligible package digest, resolved assumptions, approval and compiled graph before revealing the independent tasks. Use the same approved package on every scheduled task of that arm. A new approval following a defect belongs to a new version and requires a fresh independent case set.
3. **Enforce custody.** The execution operator sees only task inputs, approved evidence and the frozen package, with references and scoring criteria that encode expected answers under evaluator-only custody. Run each worker and subprocess with that directory withheld by OS policy, a separate principal or a container mount boundary. Keep a harmless evaluator-only canary next to references and retain the runtime denial and evaluator hash verification. Keep known outcomes out of runtime-visible manifests, caches, paths and filenames. Without verified isolation, record an unverified development exercise.
4. **Execute and archive.** Use a unique task, arm and replicate identifier, and isolated task state and caches so prior task results stay out of execution contexts. Apply the same predeclared retry limits. Preserve draft artifacts, operation and evidence lineage, exact inputs and outputs, approval and freeze receipts, timing and costs. Preserve blocked, failed, partial, invalid, abstained and unscoreable runs. Record every exception. Keep model development separate from any scientific review of draft outputs.
5. **Adjudicate and evaluate.** A domain scientist inspects original evidence and independently prepared references in an evaluator process, masked to treatment identity where feasible. Keep machine checks, scientist decisions and the model's proposals distinguishable. Record a decision, rationale, evidence IDs, reviewer and date for every disputed relationship or acceptance decision. Lock draft scores before consulting any workflow review edits. Preserve draft and reviewed outcomes separately alongside human effort. For open-world tasks, send plausible novel findings to independent adjudication and report known-reference recall separately.

### Fixed-text observation diagnostic

Prepare one validated `StudyRunSpec` per task, arm and replicate. A and B include the same tool permission and call caps if using `search_corpus`. Set `comparison` to `practical` for mixed routes. Give approved C–F packages distinct `arm_id` values under `t3_learned_package` with `route: compiled`. Set `partition: holdout` and `evaluator_canary_digest` to the evaluator's SHA-256. Include a real, non-pilot `approval` with the reviewed workflow digest where required. Package approval and freeze are enforced within the compiled holdout worker. The operator verifies identical package digests across tasks.

Run the first command inside the restricted runtime. Run the scoring command from the evaluator's process, with the same absolute canary path and one capture flag per completed capture. The independent scorer keeps scheduled but missing cells visible when the evaluator has declared them.

```sh
python -m hikari.application.study capture \
  --spec "$SPEC" --output "$RUNTIME_RUNS" --evaluator-canary "$CANARY" --authorize-codex

python -m hikari.evaluation.study_scoring \
  --references "$REFERENCES" --capture "$CAPTURE_A" --capture "$CAPTURE_B" \
  --evaluator-canary "$CANARY" --output "$SCORES"
```

Optional compiled-run review uses `python -m hikari.application.study review --run-dir "$RUN_DIR" --plan "$REVIEW_PLAN"`. The plan records a human reviewer and observation-level decisions. Treat the live backend as separate authorization. The observation scorer matches unique row keys. Multiple periods or repeated fields for one entity can make the projection unscoreable. Preserve all underlying observations and predeclare any evaluator-side mapping before execution. Consult the [study worker contract](controlled_study_runner.md) and [paired scoring rules](clustered_study_scoring.md).

### Native artifact endpoint

Use the artifact runner when an eligible learned package compiles the actual product contract. Review and approve the compiled graph against a development task using the candidate package. Keep one lifecycle workspace per arm. Freeze the selected package with `PackageLifecycleRegistry.freeze_for_evaluation` before running independent tasks. Keep graph, digest and receipt with the study record. For this route, enforce the evaluator's canary boundary and apply the preregistered paired scoring rules to the artifact scores.

```sh
python -m hikari.cli artifacts preview --package "$PACKAGE" --task "$DEVELOPMENT_TASK"
python -m hikari.cli artifacts approve --workspace "$WORKSPACE" --package "$PACKAGE" \
  --task "$DEVELOPMENT_TASK" --graph-digest "$REVIEWED_GRAPH_DIGEST" \
  --actor "$SCIENTIST" --rationale "$APPROVAL_RATIONALE"
```

With the approved version in that workspace, the following lifecycle call records the freeze before task disclosure.

```sh
python - "$WORKSPACE" "$PACKAGE" "$SCIENTIST" "$FREEZE_RATIONALE" <<'PY'
import sys
from pathlib import Path
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package, package_digest

workspace, package, actor, rationale = sys.argv[1:]
registry = PackageLifecycleRegistry(Database(Path(workspace).resolve() / "lifecycle.sqlite3"))
digest = package_digest(load_project_package(Path(package)))
print(registry.freeze_for_evaluation(digest, actor=actor, rationale=rationale).model_dump_json())
PY
```

Inside the restricted runtime, supply one `--input "PORT=PATH"` per declared input and unique run IDs. Freeze acquisition corpus, reasoning and replay ceilings where those operations are needed. Confirm declared deliverables, content hashes, parent references and terminal state with `status`. Preserve draft bytes and full receipts in restricted custody before a scientist accepts or rejects the run. Use the scientist's actual decision with `artifacts review` and export only officially accepted deliverables using `artifacts export`. An evaluator can inspect restricted draft artifacts without using workflow acceptance as a scoring shortcut.

```sh
python -m hikari.cli artifacts run --workspace "$WORKSPACE" --run-id "$RUN_ID" \
  --package "$PACKAGE" --task "$TASK" --input "$AUTHORIZED_INPUT_BINDING" \
  --max-reasoning-calls "$REASONING_CAP" --timeout-seconds "$TIMEOUT"
python -m hikari.cli artifacts status --workspace "$WORKSPACE" --run-id "$RUN_ID"
```

Use `--replay-corpus` and declared acquisition ceilings for approved replay. Add `--authorize-external-transfer --model "$MODEL"` only if the package needs reasoning and the transfer is authorized. The [artifact operator runbook](operator_runbook.md#artifact-workflows) documents resume, review and export. For draft adjudication, use the `deliverables` entries from `status` and the approved evaluator copy of the run workspace. Read bytes through `ScientificArtifactStore.read(artifact_id, scope=ref)`, where `ref` is the validated `ArtifactRef` from the receipt. The store checks run scope and content integrity. Keep the copy and all extracted bytes under approved custody. This path captures draft outputs of already compiled graphs.

### Inspect related Parquet products

In the evaluator process, write a structural contract against the frozen output schema. Pick the actual product names and key columns. The sample uses a nullable population-to-geometry relation. A target's primary key can have multiple fields. Supply the source fields in matching order.

```json
{
  "products": {
    "geometry": {"format": "geoparquet", "primary_key": ["event_id", "entity_id"]},
    "population": {
      "format": "parquet",
      "primary_key": ["observation_id"],
      "relations": {
        "scope": {
          "fields": ["location_event_id", "location_entity_id"],
          "target": "geometry",
          "nullable": true
        }
      }
    }
  }
}
```

```sh
python -m hikari.evaluation.related_products --contract "$PRODUCT_CONTRACT" \
  --product "geometry=$GEOMETRY_PARQUET" --product "population=$POPULATION_PARQUET" \
  > "$STRUCTURAL_REPORT"
```

The inspector projects key columns, counts null and repeated primary keys, verifies WKB column and GeoParquet 1.0/1.1 metadata declarations, and checks relation keys against the named target. A permitted all-null tuple is unresolved. A partially null tuple, a forbidden null or a populated key absent from the target is an integrity failure. The JSON includes counts and up to ten one-based example row numbers for each unresolved or invalid relation status. Exit status 0 indicates structural validity, 1 a failed structural check and 2 a command or contract error. Each artifact is limited to 8 MiB on disk, 32 MiB declared expanded size and 100,000 rows. Use the independent checks below to adjudicate the geometry, linked entities and population observations against reference evidence.

## Evaluator rubric and results

Before execution, privately record each case's stable IDs, family, reference hashes, accepted alternatives, relevant reference dates and tolerance values, applicability and critical failures. Use a checklist for each output record, edge or expected abstention. Each scored cell needs an evidence locator, disposition and reason. Use `correct`, `incorrect`, `missing`, `unscoreable` or `not applicable` as appropriate and preserve the denominator. These endpoint checks require scientific adjudication.

| Dimension | Evaluation |
| --- | --- |
| Scientific correctness | Verify that each output answers the stated scientific question, with its actual definition, scope and source. Test direct and derived observations against the registered methodology. |
| Spatial correctness | Verify entity identity, geometry type and validity, CRS, precision, provenance and geodetic location. Validate declared geospatial Parquet metadata and schema before scientific checks. Predeclare point distance and polygon overlap criteria appropriate to each case. |
| Population measurement | Verify count, population definition, entity/group scope, reference date, direct or derived status and method. Check that duplicated or allocated group totals are absent. |
| Relationships | Match stable entity and group IDs and allowed relationship status. There must be evidence for asserted links. Preserve sound group-level and unlinked observations when individual attribution is unresolved. |
| Evidence integrity | Resolve each citation to retained source bytes or passage, match its content hash and assess whether it supports that geometry, count, date or link. Count unsupported or contradicted claims separately from novel findings. |
| Temporal compatibility | Validate observation date or interval separately from publication date. Verify time compatibility for links and distinguish revisions, closures and relocations where relevant. |
| Appropriate abstention and completeness | Score correct, missed and incorrect abstentions by applicable field or relationship. Report supported-reference coverage for each artifact and relationship type, and distinguish disclosure-driven suppression, evidence absence and technical failure. |
| Execution failure and consistency | Report status for every scheduled attempt and reproduce failures. For repeated runs, compare scientific verdicts, links, abstentions and artifact presence on the same task, alongside hashes and format checks. |
| Adaptation and marginal execution cost | Record up-front demonstrations, clarification, model calls, review and engineering effort separately from per-task runtime, calls, tool use, tokens when reported, acquisition, review and cost with units. Track preparation and intervention time even for failures. |
| Human intervention | Report who intervened, when, why, minutes, decision and whether output or review status changed. Identify data preparation, scientific review, approval and manual rescue separately. |

Predeclare a minimum attainment rule per task, including applicable product and relationship coverage, acceptable abstention, required provenance and critical scientific failures such as unsupported allocation. Report attainment across all scheduled cells and quality conditional on scoreable executions. Show task-level numerators, denominators, operational failures and missingness. For comparisons, pair matched tasks and replicates, aggregate replicates within each task and weight independent clusters equally. Treat small studies descriptively. Report cumulative cost at the observed task counts and any break-even estimate with its measured assumptions. Scientific attainment and human intervention should accompany every cost comparison.

An adjudicated frozen run can support within-project generalization over the sampled displacement conditions. Across-project adaptability requires evidence that the same learning mechanism independently produces separately configured OASIS and displacement workflows. Cross-project knowledge transfer requires a separate controlled experiment. Evidence from these two information acquisition projects supports conclusions within that problem class. Track experimental status as proposed, implemented, synthetically verified, verified using actual model reasoning, independently scientifically evaluated or blocked. Preserve the evidence status of every development replay, pilot and prepared protocol. Developer-authored fixtures are integration evidence.
