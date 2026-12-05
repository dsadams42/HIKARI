# Phase IX development evidence and study readiness

Experiment 001 subsequently ran the four frozen OASIS/HIKARI arms and received a
separate AI-assisted review. Its primary judgments and projection-correction
sensitivity are recorded together. Human adjudication remains open.
[Experiment 001 review](../benchmarks/phase_ix/experiment_001/README.md)

The preserved Phase VII and VIII receipts support a six-case development audit. An independent comparative study still requires evaluator custody, prespecified treatment pairs, and scientific decisions on the draft records. The audit links each projected field or proposal to its receipt and marks causal interpretations separately from observed outcomes. [Failure accounting](../benchmarks/phase_ix/failure-accounting.json)

| Case | Preserved outcome | Evidence needed for adjudication |
| --- | --- | --- |
| Ismaning, December 2024 | Phase VII live retrieval lacked the count. Phase VIII live retrieval surfaced 50 twice with technical rejection. The fixed German excerpt produced a 50-person draft with unresolved interpretation. | Confirm the named event and venue, date, and combined members-and-partners scope. Score the literal source-reported count separately from any claim about the tally method or attribution. |
| Conrad Hamburg, complete scenario | The fixed English treatment used the 283-room opening inventory and four explicit scenario parameters to draft 350.92 conditional expected persons. | Check the room count, effective date and whole-property coverage against the publisher. Review arithmetic, applicability, units and caller authority separately. The native counterpart provides only the room component. |
| Conrad Hamburg, withheld input | The same fixed-evidence replay retained 283 rooms and explicitly abstained from the formula when `guestsPerRoom` was withheld. | Adjudicate missing authority separately from missing source evidence. Keep the complete and withheld cases in one source cluster. |
| Hamburg, repeated inventory | Phase VII retry retained 94 and 204 rooms with one complete row out of two. Phase VIII HIKARI retained 94 and an explicit Zleep abstention. Native received three fixed excerpts and returned both component drafts. | Check aliases, distinct facilities, original sources, whole-property scope, relaunch or release dates, and complete-row fields. Use a separate endpoint for each arm's completion rules. |
| Census Household Pulse Survey, Cycle 09 | The replay verified 22 observation IDs and dispositions. Four Colorado fields entered assembly, 16 observations were held for review, and two geography observations abstained. Output was one partial record and zero scientific geographic links. | Check the weighted adult survey estimands, standard errors, recall period, survey dates and reporting-area support per state. Review the proposed links with a dated reference. The separate supplied-table control verifies structural linkage. |
| Houston, August 2017 | Exact-page retry resolved the civic venue label and supported the 10,000-person report and its briefing date. The attributed count omitted the available speaker citation and stayed outside handoff. One partial record and zero populated products remained. | Assess the statement, speaker, venue, scope and reporting date. Establish counting interval only if supported. Qualify historical geography independently of the modern location candidate and review any disclosure conditions. |

The case list uses the repository's existing developer-selected records, public source locators, and archived treatment versions. The Phase VII Sindelfingen shortfall remains a related, separate diagnostic. Detailed displacement field dispositions are available for reviewer preparation. [OASIS comparison inputs](../benchmarks/phase_viii/oasis/comparison-review-inputs.json) · [Phase VII case roster](../benchmarks/phase_vii/oasis/development/cases.json) · [Census observations](../benchmarks/phase_vii/displacement/receipts/observations-for-review.json) · [Houston questions](../benchmarks/phase_viii/displacement/historical/review-packet.json) · [Displacement review](phase_ix_displacement_review.md)

The Phase VII full OASIS candidate failed compilation across its original four cases. The Phase VIII revision used operator assistance and remains a draft. The narrowed Conrad fixed-evidence configuration tests a hypothetical scenario with caller-supplied authority. The historical observation and composition candidates ran as development drafts with publication review pending. These treatment boundaries need to stay visible when selecting a configuration and deciding which outcomes a reviewer can pair. [Original failure reproduction](../benchmarks/phase_viii/oasis/phase-vii-failure-reproduction.json) · [Assisted compilation](../benchmarks/phase_viii/oasis/operator-assisted-compilation.json) · [Historical continuity](../benchmarks/phase_viii/displacement/historical/harvey-continuity-summary.json)

For a blinded practical comparison, pair the Ismaning event claim, Conrad inventory component and the two Hamburg inventory records by case, entity and effective period. Record source exposure and compare eligible scientific records under shared criteria. Keep the Conrad formula and abstention as within-episode diagnostic outcomes. The Census publisher-table control and the Houston excerpts answer separate questions about structural linkage and evidence fidelity. [Phase VII pairing manifest](../benchmarks/phase_vii/oasis/development/comparison-inputs.json) · [Phase VIII review inputs](../benchmarks/phase_viii/oasis/comparison-review-inputs.json)

## Resource denominators

| Treatment | Fresh reasoning calls | Archived responses replayed | Acquisition requests or native web events | Runtime tokens | Acquisition CLI tokens | Native CLI tokens | Wall seconds |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| Ismaning VII HIKARI live | 2 | — | 3 requests | 39,077 | — | — | 69.73 |
| Ismaning VII native live | 2 | — | 3 web events | — | — | 106,801 | 47.77 |
| Ismaning VIII HIKARI live | 2 | — | 3 requests | 42,979 | 107,444 | — | 118.38 |
| Ismaning VIII fixed publisher | 8 | — | — | 128,134 | — | — | 81.32 |
| Conrad VIII HIKARI live | 3 | — | 3 requests | 56,730 | 124,131 | — | 129.44 |
| Conrad VIII complete | 6 | — | — | 97,921 | — | — | 55.76 |
| Conrad VIII withheld | 0 | 6 | — | — | — | — | 0.69 |
| Hamburg VII HIKARI retry | 12 | — | 5 replay requests | 190,200 | — | — | 101.52 |
| Hamburg VIII HIKARI replay | 6 | — | 4 replay requests | 94,534 | — | — | 56.42 |
| Hamburg VIII native fixed | 2 | — | — | — | — | 30,751 | 67.31 |
| Census VIII reference acquisition | — | — | 1 direct request | — | — | — | — |
| Census VIII observation replay | 0 | 5 | — | — | — | — | — |
| Houston VIII initial excerpt | 6 | — | — | 92,744 | — | — | — |
| Houston VIII exact timeout | 1 | — | — | — | — | — | — |
| Houston VIII exact retry | 8 | — | — | 134,117 | — | — | — |

A dash denotes unavailable or inapplicable accounting. Counts apply to the listed attempt and its measured stages. Replay requests do not represent live web calls. Archived response replay and reasoning against replayed evidence are separate operations. Provider tokens represent reported input plus output and include cached input as reported. The acquisition CLI and native CLI represent different execution and exposure routes. Scientist preparation and review time, dollar cost, accepted yield and cost per accepted record remain unavailable. [Acquisition diagnostics](../benchmarks/phase_viii/acquisition/public-web-diagnostics.json) · [Reasoning accounting](../benchmarks/phase_viii/reasoning-accounting.json)

## Independent study checklist

- [ ] Assign an independent benchmark custodian and scientific reviewers. Record role, decision date, rationale and case-level conflict handling.
- [ ] Freeze task clusters, candidate packages, native version, model and tool access, source manifests, budgets, evaluator rules, replicate schedule and stopping endpoints. For an operational comparison, hold the task, evidence access policy and scoring endpoint fixed. For a fixed-evidence comparison, record which authorized passages each arm actually received. [Controlled runner](controlled_study_runner.md)
- [ ] Prespecify stable entities and aliases, eligible reporting or effective periods, measurement and scope, number and unit, original-source support, method and authority, duplicate policy, required fields, and acceptable alternatives. Declare when partial retention or abstention satisfies the task.
- [ ] Prepare evaluator-owned references and blank review assignments outside runtime workspaces. Verify the canary and storage boundary, record what each arm receives, and blind arm and pair IDs where possible while preserving enough provenance to inspect citations. [Independent transfer protocol](independent_transfer_protocol.md)
- [ ] For each scheduled attempt, retain technical failures, missing or unscoreable results, withdrawals, draft and reviewed records, and per-stage resource usage. Record actual scientist preparation, verification and adjudication time separately from machine wall time.
- [ ] Obtain independent dispositions for each eligible record and each abstention before reporting quality or comparative yield. Use declared task clusters for pairing and preserve technical or unavailable outcomes in scheduled attainment. [Clustered scoring](clustered_study_scoring.md)

The reviewer packet can be regenerated and checked locally from the repository root.

```sh
python scripts/report_phase_ix_diagnostics.py
python scripts/report_phase_ix_diagnostics.py --check
python -m pytest -q tests/integration/test_phase_ix_failure_accounting.py
```
