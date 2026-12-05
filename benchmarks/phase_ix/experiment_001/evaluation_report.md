# OASIS–HIKARI Comparative Scientific Evaluation

## 1. Executive summary

Experiment 001 is a complete frozen four-arm, three-task feasibility study using a shared fixed corpus of four bounded public-source passages. The blinded evaluation reviewed 12 records, 12 submissions, and 3 reported abstentions before the arm mapping was opened. Ten records were accepted under the frozen protocol and two were scientifically useful partials. All 12 numerical measurements were correct and citation-supported. No record was rejected, unsupported, geographically misattributed, or duplicated within a submission.

Native OASIS (T0) produced four accepted records across all three tasks. HIKARI with historical products (T2) and HIKARI with products plus methodology (T3) each produced the same four scientifically supported values. Their sealed scores are three accepted and one partial because the blinded projection omitted an event date that the original captures retained. That projection issue requires human adjudication; a transparent sensitivity analysis treats both HIKARI attendance records as accepted with qualification and gives T2 and T3 full task attainment. Objective-only HIKARI (T1) produced no records because an unavailable language-processing dependency stopped all three cells before model execution.

This experiment supports feasibility, not statistical equivalence or superiority. The roster contains only three investigator-selected tasks, one execution per arm-task cell, fixed evidence rather than live discovery, and no derived population estimate.

## 2. Experimental comparability assessment

The executed treatments match the planned definitions:

| Arm | Executed condition |
| --- | --- |
| T0 | Native OASIS |
| T1 | HIKARI with objectives and authoritative requirements only |
| T2 | HIKARI with historical product demonstrations |
| T3 | HIKARI with historical products and richer methodological supervision |

All arms were scheduled for the same three German tasks: one approximate organizer-reported restaurant-event attendance, one Frankfurt hotel room inventory, and two Munich hotel room inventories. Search and retrieval were disabled during the experiment; each arm received the same fixed evidence passages. The primary comparable result units are direct attendance and facility-level guest-room inventory components. None of the arms submitted a completed population estimate, so room inventories are not compared as though they were occupancy estimates.

T1 is operationally comparable as a scheduled cell but not scientifically comparable on output quality because it failed before producing records. T0, T2, and T3 are directly comparable for the four primary numeric claims.

## 3. Scientific evaluation methodology

The evaluator-facing package was hash-verified. Record, abstention, and submission judgments were completed under blinded IDs and validated against the frozen JSON Schemas. The judgment files were then sealed with SHA-256 hashes before opening the private treatment mapping. Each claim was checked against an official publisher or organizer source, including entity, value, unit, time, geography, population scope, and qualifier. Duplicate grouping was performed within submissions; the same scientific fact across arms shares a common evaluator group ID but does not count as a duplicate within an arm.

The frozen disposition vocabulary was mapped to the requested reporting labels: `accepted` plus a supported qualifier becomes `accepted_with_qualification`; `partial` becomes `partial_scientifically_useful`; and `unresolved` would require human adjudication. No original output was silently corrected.

## 4. Quantitative comparative results

| Arm | Produced | Accepted | Partial | Usable yield | Tasks attained | Technical failures |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| T0 | 4 | 4 | 0 | 4/4 (100%) | 3/3 | 0/3 |
| T1 | 0 | 0 | 0 | not estimable | 0/3 | 3/3 |
| T2 | 4 | 3 | 1 | 4/4 (100%) | 2/3 primary; 3/3 sensitivity | 0/3 |
| T3 | 4 | 3 | 1 | 4/4 (100%) | 2/3 primary; 3/3 sensitivity | 0/3 |

Scientific acceptance is distinct from target attainment. T2 and T3 each have a 75% primary acceptance rate because one row is partial, while both retain 100% scientifically usable yield. Citation validity, entity attribution, geographic accuracy, and measurement correctness are 100% among all 12 produced records. Primary temporal pass rates are 100% for T0 and 75% for T2/T3; post-unblinding inspection attributes the difference to evaluator projection rather than the original system outputs.

No exhaustive reference population was defined, so recall is not estimable.

## 5. Facility-type and methodology-specific performance

All three productive arms correctly recovered Motel One München-Hauptbahnhof at 269 rooms and Premier Inn München City West at 168 rooms. They also correctly represented Kennedy 89 as 180 rooms including 69 suites. These are facility-level component observations, not population estimates. The distinction between whole-property inventory and a subset of suites was scientifically preserved in the source evidence.

All three productive arms recovered approximately 25 attendees for the TuS Bietigheim season-closing gathering at Restaurant Traube and preserved the approximation. T0 retained the event date in the evaluator record. The original T2 and T3 captures also retained it, but the blinded projection did not.

## 6. Evidence and citation quality

Every reported value is supported by an official hotel publisher or the event organizer. Citation locators are specific enough to locate the supporting passage. No URL-only evidence, copied unsupported claim, or entity-level attribution error was observed. The study used fixed evidence, so these results evaluate interpretation and assembly, not open-web discovery or source acquisition.

## 7. Scientific derivation assessment

No arm submitted a derived population estimate. The three Kennedy 89 submissions from productive arms appropriately withheld a hotel-night person estimate because occupancy, guests-per-occupied-room, staff presence, and a defined reference night were unavailable. The 3/3 reported abstentions were appropriate. Formula selection, derivation arithmetic, and derived-result interpretation are therefore not assessed by this experiment.

## 8. Operational efficiency

| Arm | Calls | Total tokens | Wall seconds | Tokens per primary accepted record | Tokens per usable record |
| --- | ---: | ---: | ---: | ---: | ---: |
| T0 | 6 | 94,119 | 148.42 | 23,529.75 | 23,529.75 |
| T1 | 0 | unavailable | 0.48 to fail | unavailable | unavailable |
| T2 | 24 | 374,944 | 275.22 | 124,981.33 | 93,736.00 |
| T3 | 24 | 374,072 | 260.31 | 124,690.67 | 93,518.00 |

T2 and T3 required approximately four times T0's tokens and reasoning calls for the same four raw scientific values. Their wall time was roughly 1.8 times T0's. T3's additional methodology supervision did not increase numeric yield over T2 in this roster. Monetary billing, adaptation overhead, preparation time, operator effort, and evaluator person-minutes were not measured and are not estimated.

## 9. Scientific failure analysis

No incorrect numeric measurement, unsupported citation, duplicate, or geographic error was found. The most consequential failure was computational: T1's induced package required unavailable language-identification and evidence-translation capabilities and failed all three cells. A second failure occurred in evaluation-package record assembly: two valid event dates were lost during blinded projection. Finally, HIKARI's internal validator was overly restrictive relative to independent review, sending or labeling all eight T2/T3 records for human review or unsupported handling despite correct claims and evidence.

## 10. Downstream usefulness

The accepted room inventories are suitable as evidence-backed hotel formula components, not as stand-alone population estimates. The attendance observations are suitable as qualified historical event observations after retaining the approximation and confirming the event date. None of these records should be converted into a population estimate without the additional inputs and scientific assumptions required by the applicable model. Subject to those boundaries, T0, T2, and T3 produced scientifically useful structured data. T1 produced no usable dataset.

## 11. Consequential questions requiring human adjudication

Two records require investigator review: `r_f3dabb3e34c4c922593aebae` (T2) and `r_349f0fccb8b0a2a7c85241af` (T3). The question is whether the event date present in each original capture should be restored after the blinded projection omitted it. The recommended resolution is to restore `2025-11-02` and upgrade each to accepted with qualification. The sealed blinded judgments remain unchanged.

## 12. Limitations and conclusions

The sample is too small and selectively constructed to support statistical claims. There is one run per arm-task cell, no live discovery, no source acquisition, no complete population derivation, and no measured cost or human effort. The evidence supports these conclusions:

1. **Scientific usefulness by arm.** T0 produced four accepted records. T2 and T3 produced the same four correct, supported records, with two primary partial labels attributable to projection loss. T1 produced none due to technical failure.
2. **Successfully reproduced methods.** Facility-level room-inventory extraction, approximate event-attendance extraction, qualifier preservation, evidence citation, and appropriate abstention for missing derivation inputs were reproduced.
3. **Incorrect or unsupported work.** No produced numeric measurement was incorrect or unsupported. No derivation was attempted.
4. **Acceptance and yield.** T0: 4/4 accepted. T2 and T3: 3/4 accepted plus 1/4 partial each, with 4/4 usable and 4/4 accepted in the projection-correction sensitivity. T1: no output.
5. **Most consequential failures.** T1 runtime dependency failure, over-restrictive HIKARI validation, and blinded projection loss of event dates.
6. **Nature of differences.** Differences were primarily computational, operational, and record-assembly related rather than scientific.
7. **Suitability for population modeling.** The outputs are suitable as qualified source observations or formula inputs, not complete population estimates.
8. **Supported comparative conclusion.** Demonstration-trained HIKARI can reproduce these bounded extraction products, but at substantially higher execution-token cost than native OASIS in this small fixed-evidence feasibility study. Richer methodology supervision did not improve yield over product demonstrations alone.
9. **Further adjudication.** Human confirmation is needed only for the two projection-affected attendance records and for any decision to reinterpret this feasibility study beyond its frozen scope.
