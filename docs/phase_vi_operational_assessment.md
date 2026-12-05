# HIKARI Phase VI operational adaptation

Phase VI starts from published checkpoint `e0cef8a7a14ac83e360034c72d80cd47220624a6`. OASIS and displacement use separate prepared corpora with the same `SinglePassAdapter`, capability registry, compiler, and application runtime. Preparation reuses ingestion, episode manifests, product profiling, controlled exposure, curation, and review. The software changes address scientific record assembly and the transition from persistent observation collection to a typed artifact workflow.

## Operational gap assessment

| Gap | Category | Phase VI evidence |
| --- | --- | --- |
| A set of independent attribute observations cannot be reshaped safely by entity alone. | Missing record representation and computation | `scientific_record_assembly` consumes materialized observations. It binds declared scientific keys and exact reference dates, checks units and scope, preserves conflicts and partial records, and emits row-level field lineage and a reconciliation report. |
| An existing collection stopped before it could run a typed artifact tail. | Integration and workflow grammar | The collection retains observations across rounds and runs one deterministic artifact tail from its persisted final state. The artifact run records scope, coverage, shortfalls, stop reason, and source rounds. Resume continues the final stage without reacquiring ended rounds. |
| Learned search policies could use placeholders that the application cannot bind. | Model contract | A live displacement call returned brace-delimited task variable names and failed validation. The shared search policy now exposes the four allowed placeholders in the learner schema. A second actual call produced a valid policy. |
| The model proposed a person count, which the unit registry lacked. | Scientific validation capability | Person, room, and site counts now have distinct dimensions in rule induction, deterministic validation, and transformations. Replaying the exact real model response closed the unit capability gap without another observation-learning call. |
| A value of 18,055 failed exact-quote validation for its comma formatting. | Numeric quote validation | The quote checker now recognizes grouped numbers when the cited source declares English. Exact quote bytes and decimal ambiguity safeguards stay in force. |
| A public report identifies a population group but supplies no reliable group-to-map association. | Missing evidence and scientific supervision | The original narrow development evidence permits preserving the reported group and date. Release eligibility, the map roster and field resolution require separate review. |
| The OASIS training archive contains draft results and later evidence rechecks. | Scientific authority and evaluation material | The six historical episodes and 50 records are preserved. Corrected archival associations remain separate from scientific adjudication. The original and derivative share the same source groups and are unsuitable as independent references. |
| The two full operational systems expose different acquisition controls. | Experimental integration | The same-source development case tests interpretation under frozen evidence. A separate native-system comparison requires agreed acquisition, review and budget conditions and evaluator custody. |

For automatic composition, the compiler requires one typed port contract for each named observation view. Collection rounds run the existing discovery, validation and completion logic. The finalization operation consumes the persisted scoped evidence, then runs the existing deterministic graph. A supervisor can inspect partial artifacts if coverage is short. Release depends on the reviewed task and workflow, current collection coverage, individual source-observation decisions and configured readback checks. A declared zero-row artifact shows that no qualifying input rows were supplied. It carries no claim that the real-world population or geography is empty. [Capability contracts](capability_expansion.md) · [Machine-readable registry](capability_inventory.json)

## Existing preparation applied to actual material

### OASIS

The existing preparation separates six historical tasks, 50 draft rows and 73 retained archival claim associations. The same six task and output pairs are in the later derivative. For the exploratory learned treatment, the operator screened the archive and prepared a minimal projection of six civilian restaurant summaries and eight lodging room-count components. The actual learner saw 12 representative rows across two historical tabular profiles. The curation file, identity map, exact citations, QA artifacts and full learned package are retained privately. No scientist adjudication entered the treatment. [Preparation and authority](phase_vi_oasis_preparation.md) · [Sanitized live adaptation receipt](../benchmarks/phase_vi/oasis/receipts/learned-candidate.json)

### Displacement

Three public IOM historical packets are prepared as provisional episodes. Each declares two populated tables and an explicitly empty geographic product. The two retained rows per episode describe one population assertion and its reporting scope. The record-level association joins those tables by the same scoped report record. The population-to-geographic relationship is unresolved in every episode. The original publisher statements, rather than a fabricated geometry or independent label, supply the transcribed counts. [Haiti April 2022](https://dtm.iom.int/sites/g/files/tmzbdl1461/files/reports/IOM%20Displacement%20Sites%20Update%20202204.pdf#page=1) · [Lombok Round 1](https://dtm.iom.int/sites/g/files/tmzbdl1461/files/reports/20180919_ENG_Narative%20Report%20Site%20Assessment.pdf#page=1) · [Nepal Round 5](https://dtm.iom.int/sites/g/files/tmzbdl1461/files/reports/NepalEQ_DTM05_Report_151125.pdf#page=1)

| Episode | Supported source-level assertion | Consequential review question |
| --- | --- | --- |
| Haiti earthquake, 22 April 2022 | 22,646 people in 80 reported earthquake-related gathering sites. | Confirm the earthquake-only denominator and which figures arose from registration versus estimates. |
| Lombok and Sumbawa, 12–16 September 2018 | 432,015 people recorded across 2,700 sites in Round 1. | Confirm the population and site universe before comparing with the later round. |
| Nepal earthquake, Round 5 | 40,706 people in 100 assessed active camp-like sites meeting a household threshold. | Decide which part of the round dates qualifies the count and preserve the narrower active-site survey window separately. |
| Ambae | A source lead for a co-published map and returns measurements. | Obtain an authorized spatial product and check whose return, when, and at what grain. |
| Venezuela | Development case from the existing source review. Reused only for the population-only pilot and kept out of the model's historical examples. | Review the count definition, release criteria, potential map correspondence and any group membership independently. |

It took three explicit product manifests and six provisional row transcriptions to prepare the three included public reports. Existing preparation generated fingerprints, schemas, bounded samples, and exposure receipts. It could carry explicit linked or unresolved declarations and propose reuse in the learner. It cannot determine scientific geography, date, or membership from heterogeneous publisher texts alone. The local OASIS archive required additional manual decisions about eligible subgroups, privacy, and origin, as described in its preparation report. Operator preparation hours and native historical engineering costs were not instrumented. Neither corpus contains adjudicated independent references. [Public preparation dataset and exact observation-stage exposure](../benchmarks/phase_vi/displacement/receipts/training-exposure.json)

## Actual learning and development execution

### OASIS component comparison

Using two prepared civilian product profiles, Codex generated a candidate with 10 knowledge assertions, two conditional requirements and explicit caller task variables for facility class and method. Three assertions identified observed patterns and scope. Search, source validation, entity resolution, and review were selected as reusable capabilities. The two measurement branches and preservation of source qualifiers were supported by the material. Prohibiting room-to-person conversion without a separate approved rule came from the supplied brief. The learner left source identity, subgroup overlap, the inventory's meaning, and the stopping policy unresolved. It added no authoritative formula or scientist decisions.

| Frozen public development excerpt | HIKARI result awaiting review | Evidence interpretation calls | Wall time |
| --- | --- | ---: | ---: |
| Historical restaurant gathering | Draft with 22 event participants. It also retained a separate missing-value observation for broader occupancy. | 6 | 53.36 s |
| Lodging opening announcement | Draft with 420 rooms as a component, with no person estimate. | 4 | 28.73 s |

Validators reported human-review or unresolved dispositions. Values and scope are observable in the draft results. The numbers are from developer-seen frozen excerpts and were never part of the actual OASIS learner input. [Restaurant organizer chronicle](https://www.htv-hbm.de/index.php/ueber-uns/chronik-heimat-und-traditionsverein-hallbergmoos) · [Hilton opening announcement](https://stories.hilton.com/releases/doubletree-by-hilton-to-make-berlin-debut-with-opening-next-month)

On the same public restaurant case, the strict OASIS harvest recorded one
draft lead with 22 participants on 13 May 2016, with two calls, 27,664 input
tokens and 955 output tokens in 25.36 seconds. Both arms used the same public
excerpt and requested model. Their stage structure and call ceilings differ.
The preceding adapter trial produced three native tool events and was excluded
from this tool-free comparison. The strict rerun recorded zero. It is a single
descriptive interpretation result, with no scientist acceptance decisions.
[OASIS draft receipt](../benchmarks/phase_vi/oasis/receipts/oasis-restaurant.json) ·
[HIKARI draft receipt](../benchmarks/phase_vi/oasis/receipts/hikari-restaurant.json)

On the hotel case the native OASIS source ledger also identified the 420-room
component. It recorded unresolved property identity and missing formula arguments.
The bounded run stopped after four calls and produced no final harvested result.
HIKARI staged the room component for review under the narrower component-only
objective. The two paths have different completion criteria. [OASIS ledger and
stop receipt](../benchmarks/phase_vi/oasis/receipts/oasis-hotel.json) ·
[HIKARI room draft](../benchmarks/phase_vi/oasis/receipts/hikari-hotel.json)

The controlled OASIS development harness uses the pinned native harvest controller with supplied short evidence, a call limit and disabled live search. It is narrower than native full discovery, geocoding, evidence reconciliation and curation. The independent roster, matching policy and scored paired reference commands are specified separately. [OASIS comparison protocol and scoring](phase_vi_oasis_comparison.md)

### Displacement formulation

The first actual observation call was blocked by a search-template contract mismatch. The corrected second call produced a historical-profile-informed observation configuration and selected observation capabilities. It inferred the importance of cohort/date-specific attribution and distinct assessment rounds, and asked for original report passages and a justified map relationship. The research brief explicitly required nonallocation of group totals, unresolved release status for unknown links, and a conservative disclosure policy. Scientific authority for these decisions remains outside the learner.

The initial full composition returned unresolved requirements on identity, date scope, product keys, and safe release. A second, explicitly narrower population-only formulation supplied the publication's cohort grain and reference date and allowed an empty geographic product. The actual backend proposed a scoped assembly, two product writers, and typed readback. The compiled candidate uses the original model-derived observation policy, an assembly-generated record ID and no invented populated geography key. The workflow records which statements came from the user objective, reviewed publisher excerpt, historical designs, and the engineered artifact graph contract. [Initial blocked proposal](../benchmarks/phase_vi/displacement/receipts/full-graph-blocked.json) · [Population-only compiled candidate](../benchmarks/phase_vi/displacement/receipts/population-pilot-candidate.json)

The first real execution against the bounded UNICEF excerpt extracted the
population count and camp count. Quote validation failed the comma-formatted
population count, and entity resolution left the cohort unbound. Both draft
tables had zero rows. Structural readback passed on their declared schemas.
The run exposed why schema validity alone cannot measure scientific yield.
[First execution receipt](../benchmarks/phase_vi/displacement/receipts/first-development-execution.json)

For the retry, the operator supplied one report-scoped, provisional cohort
identity from the source. The model-derived graph and measurement policy did
not change. The quote-format fix and explicit identity scope let the workflow
stage one group record of **18,055 people across 86 reported camps on
11 October 2026**. The record retains lineage for six fields and a null
geography linkage. Its GeoParquet contains zero features because the supplied
excerpt has no release-eligible geometry. Structural readback passed. The
workflow paused for human review, and the normal export interface withheld
release. The execution used seven actual reasoning calls, 107,967 reported
input tokens and 2,596 output tokens in 74.66 seconds. The case identity is an
explicit development intervention. It does not confirm the camp roster or
establish autonomous identity resolution across other sources.
[Development execution and product hashes](../benchmarks/phase_vi/displacement/receipts/development-execution.json) ·
[Draft review products](../benchmarks/phase_vi/displacement/receipts/development-drafts) ·
[UNICEF situation report, p. 2](https://www.unicef.org/media/185376/file/Venezuela-Situation-Report-No.10-%28Earthquake-Response%29%2C-8-September-19-October-2026.pdf#page=2)

## Reproducing the development runs

Run from an installed HIKARI checkout. The displacement observation replay uses
the exact captured model request and response without another learner call.
The second command reuses the stored composed candidate and intentionally
runs real reasoning against one public source excerpt. It archives drafts
with the original scientific review gate intact.

```sh
python scripts/run_phase_vi_adaptation.py \
  --scope benchmarks/phase_vi/displacement/scope.json --corpus benchmarks/phase_vi/displacement/episodes \
  --output "$PRIVATE/displacement-replay" observe \
  --replay-directory benchmarks/phase_vi/displacement/receipts/observation-response
python scripts/run_phase_vi_development.py \
  --candidate benchmarks/phase_vi/displacement/receipts/population-pilot-candidate.json \
  --case benchmarks/phase_vi/displacement/development/population-identity-pilot.json \
  --output "$PRIVATE/displacement-live-development" --max-calls 8 --authorize-public-excerpt-transfer
```

Use the [OASIS preparation instructions](phase_vi_oasis_preparation.md) and
the [scoped study requirements](../benchmarks/phase_vi/oasis/receipts/study-scope.json)
to reproduce OASIS's least-privilege input. The archived package and raw
reasoning request are retained in the private OASIS preparation workspace.
The [comparison protocol](phase_vi_oasis_comparison.md) provides the exact
development comparator command and the existing independent scoring entry.

For a multi-round composed package, preview and approve the collection graph
with `hikari artifacts preview --collection` and `hikari artifacts approve
--collection` using the same package, task, approval mode and
`--collection-evidence-route`. Start with `hikari run-collection`. The
terminal receipt supplies `artifact_run_id`. Inspect drafts and capacity
shortfalls with `hikari artifacts status`. A terminal
`hikari resume-collection` can complete deterministic finalization from the
original workspace when the acquisition source is offline. Use `hikari
review` for source observations and `hikari artifacts review` and
`hikari artifacts export` for deliverables. Collection release requires
satisfied current coverage even for source fields omitted from the artifact.

## Scientific review and operational limits

Use independent review for both systems' scientific records. Keep scope and date acceptance separate from reference agreement, and distinguish valid novel observations from disagreement with one program's output. Review the OASIS private curation queue before granting reference authority. For displacement, review whether the group definition and qualifier match the report, whether 11 October is the correct as-of date, whether the count and site denominator remain at their reported grain, whether missing geometry is preserved, and whether any spatial release could expose sensitive shelter locations. Assign `satisfactory`, `partially_satisfactory`, `unsatisfactory`, or `not_assessable` and attach a reason and source locator. A structural check and a developer reading check are separate from domain adjudication. [Displacement review rubric](phase_vi_displacement_review.md)

The OASIS learned configuration targets the demonstrated restaurant and lodging-component classes. It models facility scope and provenance without implementing the expert formula catalog, regional allocation, or a formal stopping policy. The displacement package models report-bound temporal and cohort relationships, separate geographic and population products, and structural readback. The two packages share the learner and registry. Capability engineering was generalized. The domain-specific work was curating actual examples, declaring safe scientific scope, and constructing approved evidence packets and reviewer tasks.

| Configuration part | OASIS-derived candidate | Displacement candidate |
| --- | --- | --- |
| Graph (G) | Bounded source observation, entity and evidence review. | Observation collection followed by named views, cohort record assembly, two artifact writers, and structural inspection. |
| Knowledge (K) | Demonstrated restaurant and lodging component distinctions with questions on population and site attribution. | Publication-specific displacement grain, qualifying survey dates, group counts, and unresolved spatial correspondence. |
| Rules (R) | Tentative value and label validation with no approved people estimate from rooms. | Tentative count/domain validation and deterministic scoped assembly. Nonallocation comes from the declared pilot requirements. |
| Policy (P) | Preserves attributable event or inventory scope. Follow-up stopping limits lack scientific adjudication. | Separate temporal compatibility and disclosure scope. Drafts may stage when the source excludes geography. |
| Validation and products (V) | Evidence-linked draft fields and human review. | Population Parquet, typed GeoParquet, readback report, source evidence review and human release decision. |

## Engineering verification

The Python regression suite passed 1,223 tests with 13 skips for opt-in
integrations and Windows-only launchers. All 43 browser Workbench unit tests
passed. The generated capability inventory matched the registered contracts.
Controlled replay covered two-round collection, recovery across terminal
interruptions, and release blocking for incomplete coverage or unreviewed
source observations. The actual model runs above used bounded frozen evidence.

## Answers to the Phase VI assessment

1. **Full OASIS workflow.** The learned candidate compiled and executed two bounded public development cases to human review. End-to-end equivalence to native multi-round OASIS, including its catalog, QA and final curation, remains unmeasured.
2. **Generalized additions.** Evidence-aware record assembly, collection-to-artifact finalization, a discoverable search-template contract, and distinct scientific counting units.
3. **Learned OASIS behavior.** The model separated the two demonstrated methods, conditioned definitions on the task, and identified evidence, attribution and review needs. Room-to-person rules were held outside the exploratory scope.
4. **Comparison with the engineered system.** The learned package uses a common compiler and observation workflow with narrower scientific policies. The pinned OASIS system has engineered profiles, formula thresholds, follow-up and dedicated QA and geocoding stages.
5. **Observed results.** HIKARI generated the reported event count and room component with pending dispositions. The OASIS component comparison is documented in the development receipts. The outputs retain scientific review requirements.
6. **Comparability.** There are no independent acceptance judgments or preregistered matched task results. The paired descriptive check is strictly limited to its frozen public case.
7. **Costs.** The OASIS adaptation used one Codex call with 37,511 input and 2,743 output tokens. Controlled execution reports wall time, reasoning calls and tokens per case. Native original development cost, scientific review time and cost per accepted observation remain unavailable.
8. **Displacement using the same learner.** Yes for the scoped population-first draft and compiled typed publication. The general full-scope proposal still requires scientific linkage and authorized geometry.
9. **Scientific products.** There is one draft population row with 18,055 people and 86 camps, plus a typed zero-row GeoParquet and structural readback. The report-scoped identity input was provided for this development case.
10. **Qualitative review.** The rubric identifies assessable group, date and evidence choices. Domain-expert decisions and assessment of linked geography remain pending.
11. **Architectural deficiencies exposed.** Attribute-to-record assembly, collection/runtime handoff, typed research-policy discovery placeholders and counting units were practical implementation gaps. Authority over evidence, release and record membership remains a scientist's responsibility.
12. **Unknowns.** Independent scientific yield, robustness in less constrained discovery, marginal review effort, performance beyond the masked OASIS types, and performance with real linked displacement geometry have yet to be measured.
