# Phase VI OASIS comparison protocol

Experiment 001 compares the usable scientific yield of a frozen, learned HIKARI configuration with expert-engineered OASIS on unseen civilian facility evidence tasks. The comparison requires newly acquired scientific evidence and independently adjudicated outputs from both systems. The six historical episodes, their derivatives, and all developer-inspected examples are assigned to adaptation or development. The evaluator must still supply the independent roster, references, numerical criteria and custody record.

## Reference system and execution entry points

Use OASIS 0.2.0 at `e61322723c5ce0c4908b8c39a851db93d07aa6e5`. It is the clean inspected main checkout and matches the revision reported by the six original tasks. A second local checkout, `ab2afbfaf38a5e52743c1cbd23ca9f8c793e4e09`, is an older detached benchmark. The designated baseline uses the pinned revision's formula priorities, profile definitions, code and role-level model configuration. The catalog identifier reported by the historical tasks is `pdt-formula-priorities-2026-09-02`. The pinned defaults specify `gpt-6.1-sol` with different reasoning effort by role. At execution, record the actual Codex CLI and model identifiers, profile and formula hashes, geocoding configuration, and any deviations from the documented defaults.

OASIS dispatches profile-specific strategies and local terminology research, followed by lead harvest. Direct counts require facility-level evidence of people present during a bounded event or period. The component branch gathers arguments for approved catalog pathways, reconciles source and facility scope, and uses bounded follow-up for missing arguments. A component bundle may remain partial even if evidence supports parts of it. OASIS applies evidence QA, address enrichment, conservative geocoding and human curation. The full pipeline pauses for human curation before coverage research or further acquisition. The application exports QA-gated CSV, JSON and footprint GeoJSON. The initial comparison uses historical civilian dining or event observations and ordinary lodging room components. It compares room counts as components and reserves conversion to estimates, regional allocation, and highly precise spatial products for separately approved study aims.

From the OASIS checkout with its Python environment active, the following commands prepare both prompts without external retrieval.

```sh
python -m pdt_observer harvest prepare --country Germany --profiles retail_service \
  --profile restaurant --target 1 --count-method direct_count --output "$PRIVATE/direct.md"
python -m pdt_observer harvest prepare --country Germany --profiles retail_service \
  --profile hotel_motel --target 1 --count-method population_subcomponent \
  --output "$PRIVATE/component.md"
python -m pdt_observer demo
```

Both prompt renders succeeded. The bundled demo returned an accepted synthetic result. For an authorized operational run, start `python -m pdt_observer app --workspace "$OASIS_RUN_DIR" --no-open` and submit the frozen task through **Run Full Pipeline**. Capture the candidate set, review gate and disposition trail before follow-up or export. The native `harvest run` CLI accepts the same method, profile, scope and target flags as prompt preparation, plus `--workspace` and `--run-id`. It performs live Codex search and supplies harvest-stage drafts. The native CLI has no frozen-source, reference-period, or hard acquisition-budget flag for this path. A legacy batch can accept source hints. They allow other sources. The downstream validator expects an already proposed candidate, and the optional API investigation CLI defaults to mock source and geocoder services. These surfaces support stage checks. A same-corpus operational comparison needs both systems to expose only that corpus through a verifiable route. Report each live-system arm with the evidence and budgets it actually used.

## Fixed-source development result

The pinned native harvest controller can run with the bounded runner in
`scripts/run_phase_vi_oasis_fixed_harvest.py`. The runner disables native tools
and supplies the same excerpt available to the HIKARI development run. The
restaurant case returned one OASIS draft reporting 22 event participants. The
HIKARI run recovered the same source value. This comparison covers the harvest
and observation interpretation components on one developer-seen example.
Source discovery, spatial treatment, final export, and independent judgment
remain separate. The initial adapter check emitted native tool events and was
excluded. The strict rerun recorded zero. [Native OASIS receipt](../benchmarks/phase_vi/oasis/receipts/oasis-restaurant.json) ·
[HIKARI draft receipt](../benchmarks/phase_vi/oasis/receipts/hikari-restaurant.json)

```sh
"$OASIS_ROOT/.venv/bin/python" scripts/run_phase_vi_oasis_fixed_harvest.py \
  --oasis-root "$OASIS_ROOT" --case benchmarks/phase_vi/oasis/development/restaurant.json \
  --output "$PRIVATE/oasis-restaurant" --max-calls 3 --authorize-public-excerpt-transfer
```

## Evaluator-owned tasks

Use the following roster slots to recruit independent tasks. The evaluator selects the exact places, allowable period, sources, dates, criteria and leak-free groups before execution. Put the final task definitions and evidence access instructions in a runner-facing manifest. Keep references, acceptance rationales and the overlap ledger in evaluator custody.

| Slot | Scope and permitted method | Draft task target | Boundary the evaluator should adjudicate |
| --- | --- | ---: | --- |
| D1 | One selected civilian dining locality and historical reporting period. Direct attested people-present count from facility-specific records. | 3 | Bounded presence and participant scope versus listed capacity or forecasts. |
| D2 | A different locality and period for public civilian events at ordinary venues. Direct count by event. | 3 | Period, event identity and potential overlap between reported groups. |
| C1 | One selected city and historical reporting period for civilian hotels. Whole-facility room component with first-party or equivalent evidence. | 3 | Total rooms versus subgroup, inventory across sites and effective date. |
| C2 | A different city and period for civilian lodging. Component collection across compatible facility sources. | 3 | Conflicting or insufficient evidence and partial-bundle retention. |
| A1 and A2 | Separate small direct and component cases with investigator-approved eligible material and deliberately insufficient support. | 1 each | An evidenced abstention or escalation and an explicit unresolved field. |

Each manifest entry records the task ID, method, facility type, locality, inclusive reference period, reporting date rule, target, accepted units and scope, eligibility and exclusions, evidence rules, search and fetch permissions, model and capability permissions, hard resource limits, scientific output schema and stop conditions. The scope excludes defense facilities and operationally sensitive sites. Use historical periods and keep precise locations and original evidence in the approved workspaces. The task-facing schema can require a municipality or in-scope indicator when site coordinates are unnecessary. The scientist and evaluator must sign off on the final limits, permitted methods and any role-specific model differences before execution. If the native tool cannot honor an agreed restriction, use a controlled source route or report the operational mismatch.

Group by the broader leakage unit when tasks share a site, parent organization, upstream publisher, near-duplicate reference, geographic cluster or task family. Assign whole groups before learner or execution access. A preliminary local check found no exact candidate-facility or publisher match for the two public development examples across the original six episode outputs and archive text. One file shared a broad geographic term. This limited check cannot establish independence. Exclude these examples and related groups from the evaluation. [Independent transfer protocol](independent_transfer_protocol.md) · [Reference contract](episode_reference_contract.md)

## Freeze and execution

1. The scientist approves one version of the scientific requirements and a constrained source policy. For the main learned treatment, use the generalized learner with approved historical product exposure and these shared requirements. Record any additional allowed evidence or procedural exposure as part of the treatment. Preserve the learner inputs and selections, inferred knowledge, proposed rules and policies, compilation results, approved decisions, trace IDs, adaptation costs and resulting package digest. Keep the expert OASIS workflow and holdout materials outside the learner context.
2. Rehearse with separate development cases. Record each material change and its reason before freezing the selected HIKARI package, capability inventory and runtime. Preserve the OASIS code, configuration, launch method and task roster manifests alongside the freeze. Take digests of task definitions, allowed evidence, code and configurations. Holdout access remains with the evaluator behind an enforced independent boundary.
3. Give both systems the same task-facing scientific requirements, targets and evidence conditions. Where feasible use the same model configuration, provider quotas, reasoning budgets, allowed queries or source corpus and stopping clock. Record actual observed settings and any differences. Treat native live OASIS and HIKARI as an operational-system comparison. For a controlled causal judgment about learning, use the same HIKARI runtime/model/tools across learning conditions with a separate prespecified design.
4. Preserve partial drafts, abstentions and execution failures. Record stage timings, actions, source versions and hashes where available, reasoning and acquisition attempts, failure details, review decisions, and raw export hashes. Seal both systems' outputs before scoring. Project both drafts to the frozen schema with versioned deterministic mappings and retain the original records and provenance. Resolve episode or period multiplicity in the mapping before execution.

## Independent review and scientific endpoints

Blind reviewers to system labels where feasible. Two reviewers independently assess the reference cases, unresolved claims and newly proposed observations, then reconcile disagreements with a written rationale. Review each draft with the corresponding time-stamped evidence, locator, selected passage, identity/scope check, period, unit, and derivation if applicable. Evaluate supported novel evidence for either system under the same rules. Keep newly assessed records distinguishable from the frozen reference set.

Use the canonical facility, scientific measurement, reference period and population or component scope as the match key. Predeclare aliases and date granularity. Agree the admissible raw value or interval for counts, unit conversion rules, how to handle qualified values, disjoint groups, admissible citations and derivation requirements. Set agreement for geographic scope and any permitted coordinate tolerance before execution. Use exact counts when a source unambiguously states an integer. Use open-world partial references where the evaluator cannot enumerate all valid observations.

Primary practical endpoints are independent accepted unique observations per task and the share of attempted tasks attaining the target without a severe scientific error. Record both systems' total candidate count, unique entities, duplicates, incorrect, unsupported and unresolved observations, correctness of values, temporal/measurement scope, source support, derivation and positional agreement, appropriate and missed abstention, coverage of frozen reference observations, and technical failures. Report support and correctness per assessed observation with denominators and unassessed counts. Report usable yield also as an absolute count, including zero for an attempted task with no accepted result. Coverage is relative to the known reference and collected outputs. The open-world design supplies no population denominator for exhaustive recall.

Report study-arm contrasts by task and independent cluster. Preserve failed and unscoreable cells and distinguish their contribution to attainment from conditional scientific scores. Use the scientist's frozen practical margins for accepted yield, scientific error, evidence support and task attainment. For a small first pilot, summarize results descriptively even when all tasks run as planned. Performance, comparability and noninferiority remain open pending the independent assessment and approved margins.

Measure preparation and annotation hours, adaptation requests, configuration and oversight hours, search and acquisition attempts, reasoning calls, input and output tokens when observable, marginal execution cost, wall time and human review minutes. For each cost-per-accepted result use total recorded task costs divided by unique accepted observations and show the component costs and denominator. Report zero denominators and missing telemetry as undefined or unavailable. Keep native historical engineering costs unavailable unless independently documented.

## Reproducible scoring

Use the existing controlled study worker for genuinely shared-corpus comparisons. Capture HIKARI as `t3_learned_package` with `compiled`. Capture documented OASIS outputs as `t0_external_reference` with `captured_external`, with the native run ID and export SHA-256, complete implementation version, exact task and genuinely shared corpus digest. The evaluator verifies the external manifest and provenance before import. The optional reviewed capture must come from human decisions. Use the actual captured evidence conditions for every arm. Where the live systems have different exposure, retain and report separate operational outcomes under the review rubric without declaring a matched corpus.

```sh
python -m hikari.application.study capture --spec "$RUNNER/oasis-spec.json" \
  --output "$RUNTIME" --evaluator-canary "$CANARY"
python -m hikari.application.study capture --spec "$RUNNER/hikari-spec.json" \
  --output "$RUNTIME" --evaluator-canary "$CANARY" --authorize-codex
python -m hikari.evaluation.study_scoring --references "$EVALUATOR/references.json" \
  --capture "$OASIS_CAPTURE" --capture "$HIKARI_CAPTURE" \
  --evaluator-canary "$CANARY" --output "$EVALUATOR/comparison.json"
```

The capture paths point to each run's `capture.json` beside its `request.json`. Repeat `--capture` for each arm, task and replicate. Use evaluator-only `StudyReferences` with `reference_semantics: "partial"` where open-world coverage applies, group IDs and preregistered paired comparisons. The existing scorer supplies draft and reviewed outcomes, matching and provenance diagnostics, abstention, incomplete or failed cells, and paired estimates. Use the separately retained adjudication dispositions and cost ledger for the independent acceptance yield, scientific error breakdown and complete cost accounting. An OS-enforced reference boundary with the evaluator-owned canary is required for holdout. [Controlled study runner](controlled_study_runner.md) · [Paired scoring contract](clustered_study_scoring.md)
