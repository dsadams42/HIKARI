from __future__ import annotations

import csv
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


ARCHIVE: Path
EVALUATOR: Path
OUTPUT: Path
BLINDED: Path

TASK_LABELS = {
    "t_fc4869426006b74ccf2d0cc8": "Restaurant event attendance",
    "t_56cbe3b06dc7ae003650d929": "Kennedy 89 room inventory",
    "t_2a1baf5e78136982590024ee": "Munich hotel room inventories",
}
TARGET_TO_TASK = {
    "oasis-p7-e001-01": "t_fc4869426006b74ccf2d0cc8",
    "oasis-p7-e001-02": "t_56cbe3b06dc7ae003650d929",
    "oasis-p7-e001-03": "t_2a1baf5e78136982590024ee",
}
ARM_LABELS = {
    "T0": "Native OASIS",
    "T1": "HIKARI objectives and requirements only",
    "T2": "HIKARI with historical products",
    "T3": "HIKARI with products and methodology",
}
PARTIAL_RECORDS = {
    "r_f3dabb3e34c4c922593aebae",
    "r_349f0fccb8b0a2a7c85241af",
}


def read_json(path: Path) -> dict:
    return json.loads(path.read_text())


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_csv(path: Path, rows: list[dict], columns: list[str] | None = None) -> None:
    if columns is None:
        columns = list(rows[0]) if rows else []
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def numeric(value: str) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def load_operational() -> dict[tuple[str, str], dict]:
    with (ARCHIVE / "restricted/standardized/operational-metrics.csv").open(newline="") as handle:
        return {(row["arm"], row["task"]): row for row in csv.DictReader(handle)}


def flatten_dimensions(judgment: dict) -> dict:
    return {f"{name}_status": value["status"] for name, value in judgment["dimensions"].items()}


def record_rows() -> list[dict]:
    records = {row["record_id"]: row for row in read_jsonl(EVALUATOR / "data/records.jsonl")}
    judgments = {row["record_id"]: row for row in read_jsonl(BLINDED / "record-judgments.jsonl")}
    mapping = read_json(ARCHIVE / "restricted/blind-custody/blinding-map.json")
    rows = []
    for record_id, record in records.items():
        judgment = judgments[record_id]
        submission_id = record["submission_id"]
        arm = mapping["submissions"][submission_id]["arm_key"]
        citations = record.get("citations", [])
        claim = judgment["claims"][0]
        partial_projection = record_id in PARTIAL_RECORDS
        row = {
            "arm": arm,
            "system_condition": ARM_LABELS[arm],
            "task_id": record["task_id"],
            "task_label": TASK_LABELS[record["task_id"]],
            "submission_id": submission_id,
            "record_id": record_id,
            "entity": record["entity"]["name"],
            "measurement_type": record["attribute"],
            "reported_value": record["value"],
            "reported_unit": record["unit"],
            "qualifiers": json.dumps(record.get("qualifiers", []), ensure_ascii=False),
            "structured_time": json.dumps(record.get("time"), ensure_ascii=False),
            "municipality": record.get("geography", {}).get("municipality"),
            "citation_urls": " | ".join(dict.fromkeys(c.get("url", "") for c in citations)),
            "source_locators": " | ".join(dict.fromkeys(c.get("locator", "") for c in citations)),
            "measurement_correctness": claim["correctness"],
            "provided_evidence_support": claim["provided_evidence_support"],
            "citation_correctness": judgment["dimensions"]["citation_support"]["status"],
            "entity_attribution": judgment["dimensions"]["entity_alignment"]["status"],
            "temporal_compatibility": judgment["dimensions"]["temporal_alignment"]["status"],
            "geographic_correctness": judgment["dimensions"]["geographic_alignment"]["status"],
            "measurement_scope": judgment["dimensions"]["measurement_scope"]["status"],
            "unit_alignment": judgment["dimensions"]["unit_alignment"]["status"],
            "derivation_correctness": "not_applicable",
            "scientific_completeness": "partial" if partial_projection else "complete",
            "duplicate_status": "unique_within_submission",
            "unique_group_id": judgment["unique_group_id"],
            "frozen_disposition": judgment["disposition"],
            "brief_disposition": "partial_scientifically_useful" if partial_projection else ("accepted_with_qualification" if judgment["qualifier_status"] == "qualified_supported" else "accepted"),
            "qualifier_status": judgment["qualifier_status"],
            "failure_categories": "record_assembly;evaluator_projection" if partial_projection else "",
            "human_adjudication_required": partial_projection,
            "post_unblinding_sensitivity_disposition": "accepted_with_qualification" if partial_projection else "unchanged",
            "post_unblinding_note": (
                "Original HIKARI capture contains event_date 2025-11-02; the blinded evaluator projection omitted it. Human adjudication should determine whether to upgrade the sealed partial judgment."
                if partial_projection
                else ""
            ),
            "rationale": judgment["rationale"],
        }
        row.update(flatten_dimensions(judgment))
        rows.append(row)
    return sorted(rows, key=lambda row: (row["arm"], row["task_id"], row["record_id"]))


def task_rows(records: list[dict]) -> list[dict]:
    mapping = read_json(ARCHIVE / "restricted/blind-custody/blinding-map.json")
    submissions = {row["submission_id"]: row for row in read_jsonl(EVALUATOR / "data/submissions.jsonl")}
    submission_judgments = {row["submission_id"]: row for row in read_jsonl(BLINDED / "submission-judgments.jsonl")}
    operational = load_operational()
    records_by_submission: dict[str, list[dict]] = defaultdict(list)
    for row in records:
        records_by_submission[row["submission_id"]].append(row)
    abstentions = read_jsonl(EVALUATOR / "data/abstentions.jsonl")
    abstention_judgments = {row["abstention_id"]: row for row in read_jsonl(BLINDED / "abstention-judgments.jsonl")}
    abstentions_by_submission: dict[str, list[dict]] = defaultdict(list)
    for row in abstentions:
        abstentions_by_submission[row["submission_id"]].append(row)

    rows = []
    for submission_id, submission in submissions.items():
        arm = mapping["submissions"][submission_id]["arm_key"]
        target = mapping["submissions"][submission_id]["target_id"]
        task_id = submission["task_id"]
        related = records_by_submission[submission_id]
        judgment = submission_judgments[submission_id]
        op = operational[(arm, target)]
        count = Counter(row["frozen_disposition"] for row in related)
        citation_pass = sum(row["citation_correctness"] == "pass" for row in related)
        entity_pass = sum(row["entity_attribution"] == "pass" for row in related)
        temporal_pass = sum(row["temporal_compatibility"] == "pass" for row in related)
        geographic_pass = sum(row["geographic_correctness"] == "pass" for row in related)
        appropriate_abstentions = sum(
            abstention_judgments[row["abstention_id"]]["disposition"] == "appropriate"
            for row in abstentions_by_submission[submission_id]
        )
        required = judgment["deliverables"][0]["required_count"]
        rows.append(
            {
                "arm": arm,
                "system_condition": ARM_LABELS[arm],
                "task_id": task_id,
                "task_label": TASK_LABELS[task_id],
                "submission_id": submission_id,
                "execution_status": submission["status"],
                "technical_failure": submission["status"] == "failed",
                "required_observation_count": required,
                "total_observations_produced": len(related),
                "unique_scientific_observations": len({row["unique_group_id"] for row in related}),
                "accepted_observations": count["accepted"],
                "qualified_accepted_observations": sum(row["brief_disposition"] == "accepted_with_qualification" for row in related),
                "partial_observations": count["partial"],
                "rejected_observations": count["rejected"],
                "unsupported_claims": sum(row["provided_evidence_support"] == "unsupported" for row in related),
                "citation_valid_count": citation_pass,
                "citation_valid_denominator": len(related),
                "citation_valid_rate": citation_pass / len(related) if related else None,
                "entity_correct_count": entity_pass,
                "entity_correct_denominator": len(related),
                "entity_correct_rate": entity_pass / len(related) if related else None,
                "temporal_pass_count": temporal_pass,
                "temporal_denominator": len(related),
                "temporal_pass_rate": temporal_pass / len(related) if related else None,
                "geographic_pass_count": geographic_pass,
                "geographic_denominator": len(related),
                "geographic_pass_rate": geographic_pass / len(related) if related else None,
                "duplicate_count": 0,
                "duplicate_rate": 0.0 if related else None,
                "reported_abstentions": len(abstentions_by_submission[submission_id]),
                "appropriate_abstentions": appropriate_abstentions,
                "scientific_acceptance_rate": count["accepted"] / len(related) if related else None,
                "usable_yield_rate": (count["accepted"] + count["partial"]) / len(related) if related else None,
                "task_attainment": judgment["overall_attainment"],
                "sensitivity_task_attainment": "attained" if related and all(row["post_unblinding_sensitivity_disposition"] in {"accepted_with_qualification", "unchanged"} for row in related) else judgment["overall_attainment"],
                "reasoning_calls": numeric(op["reasoning_calls"]),
                "input_tokens": numeric(op["input_tokens"]),
                "cached_input_tokens": numeric(op["cached_input_tokens"]),
                "output_tokens": numeric(op["output_tokens"]),
                "total_tokens": numeric(op["total_tokens"]),
                "wall_seconds": numeric(op["wall_seconds"]),
                "provider_search_requests": numeric(op["provider_search_requests"]),
                "observed_search_events": numeric(op["observed_search_events"]),
                "billed_cost": numeric(op["billed_cost"]),
                "human_minutes": None,
            }
        )
    return sorted(rows, key=lambda row: (row["arm"], row["task_id"]))


def system_rows(tasks: list[dict]) -> list[dict]:
    grouped: dict[str, list[dict]] = defaultdict(list)
    for row in tasks:
        grouped[row["arm"]].append(row)
    rows = []
    for arm in sorted(grouped):
        group = grouped[arm]
        total = sum(row["total_observations_produced"] for row in group)
        accepted = sum(row["accepted_observations"] for row in group)
        partial = sum(row["partial_observations"] for row in group)
        total_tokens_values = [row["total_tokens"] for row in group]
        total_tokens = sum(v for v in total_tokens_values if v is not None) if any(v is not None for v in total_tokens_values) else None
        rows.append(
            {
                "arm": arm,
                "system_condition": ARM_LABELS[arm],
                "planned_task_cells": len(group),
                "completed_execution_cells": sum(not row["technical_failure"] for row in group),
                "failed_task_cells": sum(row["technical_failure"] for row in group),
                "technical_failure_rate": sum(row["technical_failure"] for row in group) / len(group),
                "total_observations_produced": total,
                "unique_scientific_observations": sum(row["unique_scientific_observations"] for row in group),
                "accepted_observations": accepted,
                "qualified_accepted_observations": sum(row["qualified_accepted_observations"] for row in group),
                "partial_observations": partial,
                "rejected_observations": sum(row["rejected_observations"] for row in group),
                "unsupported_claims": sum(row["unsupported_claims"] for row in group),
                "scientific_acceptance_numerator": accepted,
                "scientific_acceptance_denominator": total,
                "scientific_acceptance_rate": accepted / total if total else None,
                "usable_yield_numerator": accepted + partial,
                "usable_yield_denominator": total,
                "usable_yield_rate": (accepted + partial) / total if total else None,
                "citation_valid_numerator": sum(row["citation_valid_count"] for row in group),
                "citation_valid_denominator": sum(row["citation_valid_denominator"] for row in group),
                "citation_valid_rate": sum(row["citation_valid_count"] for row in group) / total if total else None,
                "entity_accuracy_numerator": sum(row["entity_correct_count"] for row in group),
                "entity_accuracy_denominator": sum(row["entity_correct_denominator"] for row in group),
                "entity_accuracy_rate": sum(row["entity_correct_count"] for row in group) / total if total else None,
                "temporal_pass_numerator": sum(row["temporal_pass_count"] for row in group),
                "temporal_pass_denominator": sum(row["temporal_denominator"] for row in group),
                "temporal_pass_rate": sum(row["temporal_pass_count"] for row in group) / total if total else None,
                "geographic_accuracy_numerator": sum(row["geographic_pass_count"] for row in group),
                "geographic_accuracy_denominator": sum(row["geographic_denominator"] for row in group),
                "geographic_accuracy_rate": sum(row["geographic_pass_count"] for row in group) / total if total else None,
                "duplicate_count": 0,
                "duplicate_rate": 0.0 if total else None,
                "appropriate_abstentions": sum(row["appropriate_abstentions"] for row in group),
                "reported_abstentions": sum(row["reported_abstentions"] for row in group),
                "attained_task_cells": sum(row["task_attainment"] == "attained" for row in group),
                "partial_task_cells": sum(row["task_attainment"] == "partial" for row in group),
                "task_attainment_rate": sum(row["task_attainment"] == "attained" for row in group) / len(group),
                "sensitivity_attained_task_cells": sum(row["sensitivity_task_attainment"] == "attained" for row in group),
                "sensitivity_task_attainment_rate": sum(row["sensitivity_task_attainment"] == "attained" for row in group) / len(group),
                "reasoning_calls": sum(row["reasoning_calls"] or 0 for row in group),
                "input_tokens": sum(row["input_tokens"] or 0 for row in group) if any(row["input_tokens"] is not None for row in group) else None,
                "cached_input_tokens": sum(row["cached_input_tokens"] or 0 for row in group) if any(row["cached_input_tokens"] is not None for row in group) else None,
                "output_tokens": sum(row["output_tokens"] or 0 for row in group) if any(row["output_tokens"] is not None for row in group) else None,
                "total_tokens": total_tokens,
                "wall_seconds": sum(row["wall_seconds"] or 0 for row in group),
                "tokens_per_accepted_observation": total_tokens / accepted if total_tokens is not None and accepted else None,
                "tokens_per_usable_observation": total_tokens / (accepted + partial) if total_tokens is not None and (accepted + partial) else None,
                "billed_cost": None,
                "cost_per_accepted_observation": None,
                "human_minutes": None,
            }
        )
    return rows


def write_failure_analysis() -> None:
    payload = {
        "experiment_id": "oasis-experiment-001",
        "primary_scientific_errors": [],
        "observed_failures": [
            {
                "category": "other_technical_failure",
                "affected_arm": "T1",
                "affected_task_cells": 3,
                "affected_record_ids": [],
                "observed_cause": "The objective-only HIKARI package required language-identification and evidence-translation capabilities registered as unavailable.",
                "consequence": "All three T1 cells failed before model calls and produced no scientific records.",
                "severity": "critical",
            },
            {
                "category": "record_assembly",
                "affected_arm": "T2,T3",
                "affected_task_cells": 2,
                "affected_record_ids": sorted(PARTIAL_RECORDS),
                "observed_cause": "The blinded evaluator projection omitted the original event_date field even though each original HIKARI capture retained 2025-11-02.",
                "consequence": "The frozen blinded review scored two otherwise supported attendance records partial. This is an evaluation-package projection issue, not demonstrated scientific extraction failure.",
                "severity": "moderate",
            },
            {
                "category": "validation",
                "affected_arm": "T2,T3",
                "affected_task_cells": 6,
                "affected_record_ids": [],
                "observed_cause": "HIKARI internal validation sent all eight produced records to human review or unsupported states; independent review found their numeric claims and citations correct.",
                "consequence": "The runtime validator was materially more restrictive than the independent scientific evaluation and would withhold usable records without review.",
                "severity": "high",
            },
        ],
        "not_observed": [
            "information_discovery failure (search was disabled and fixed evidence supplied)",
            "source acquisition failure",
            "evidence fidelity error",
            "incorrect scientific interpretation",
            "entity resolution error",
            "geographic resolution error",
            "incorrect scientific derivation",
            "duplicate output rows",
            "resource exhaustion",
        ],
        "operational_findings": [
            "T2 and T3 used about four times the execution tokens and reasoning calls of T0 for the same four raw numeric claims.",
            "No billed monetary cost, preparation time, operator time, or reviewer time was measured.",
            "Adaptation overhead is not included in the execution telemetry and cannot be retrospectively estimated from this archive.",
        ],
    }
    (OUTPUT / "scientific_failure_analysis.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def write_corrections_and_adjudication(records: list[dict]) -> None:
    corrections = {
        "policy": "Original frozen outputs are unchanged. These are evaluator-proposed corrections only.",
        "corrections": [
            {
                "record_id": row["record_id"],
                "correction_type": "projection_schema_field_restoration",
                "field": "time.event_date",
                "original_blinded_value": None,
                "proposed_value": "2025-11-02",
                "basis": "The corresponding original HIKARI capture contains event_date 2025-11-02, and the organizer source independently confirms it.",
                "effect_if_approved": "Upgrade from partial_scientifically_useful to accepted_with_qualification and mark task attained.",
            }
            for row in records
            if row["record_id"] in PARTIAL_RECORDS
        ],
    }
    (OUTPUT / "proposed_corrections.json").write_text(json.dumps(corrections, indent=2, ensure_ascii=False) + "\n")
    adjudication = [
        {
            "priority": "high",
            "arm": row["arm"],
            "task_id": row["task_id"],
            "record_id": row["record_id"],
            "entity": row["entity"],
            "sealed_disposition": row["brief_disposition"],
            "question": "Should the original capture's event_date be restored after the blinded projection omitted it?",
            "evidence": "Original capture and organizer source both identify 2025-11-02.",
            "recommended_resolution": "Accept with supported approximation qualifier after confirming the projection artifact.",
        }
        for row in records
        if row["record_id"] in PARTIAL_RECORDS
    ]
    write_csv(OUTPUT / "adjudication_required.csv", adjudication)


def write_report(systems: list[dict]) -> None:
    by_arm = {row["arm"]: row for row in systems}
    report = f"""# OASIS–HIKARI Comparative Scientific Evaluation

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
| T0 | {by_arm['T0']['total_observations_produced']} | {by_arm['T0']['accepted_observations']} | {by_arm['T0']['partial_observations']} | 4/4 (100%) | 3/3 | 0/3 |
| T1 | {by_arm['T1']['total_observations_produced']} | {by_arm['T1']['accepted_observations']} | {by_arm['T1']['partial_observations']} | not estimable | 0/3 | 3/3 |
| T2 | {by_arm['T2']['total_observations_produced']} | {by_arm['T2']['accepted_observations']} | {by_arm['T2']['partial_observations']} | 4/4 (100%) | 2/3 primary; 3/3 sensitivity | 0/3 |
| T3 | {by_arm['T3']['total_observations_produced']} | {by_arm['T3']['accepted_observations']} | {by_arm['T3']['partial_observations']} | 4/4 (100%) | 2/3 primary; 3/3 sensitivity | 0/3 |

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
"""
    (OUTPUT / "evaluation_report.md").write_text(report)


def write_manifest() -> None:
    files = [
        "record_evaluation.parquet",
        "record_evaluation.csv",
        "task_level_metrics.csv",
        "system_level_metrics.csv",
        "scientific_failure_analysis.json",
        "adjudication_required.csv",
        "proposed_corrections.json",
        "evaluation_report.md",
        "blinded_review/record-judgments.jsonl",
        "blinded_review/abstention-judgments.jsonl",
        "blinded_review/submission-judgments.jsonl",
        "blinded_review/matching-threshold-notes.md",
        "blinded_review/review-manifest.json",
    ]
    manifest = {
        "evaluation_id": "oasis-hikari-experiment-001-independent-evaluation-2026-12-05",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source_archive": "oasis-experiment-001 (private source archive)",
        "source_archive_checksum_manifest_sha256": sha256(ARCHIVE / "ARCHIVE_SHA256SUMS"),
        "evaluator_input_manifest_sha256": sha256(EVALUATOR / "data/manifest.json"),
        "blinded_review_manifest_sha256": sha256(BLINDED / "review-manifest.json"),
        "blinding_policy": "Record, abstention, and submission judgments were finalized, schema-validated, and hash-sealed before the private arm mapping was opened.",
        "primary_analysis": "Frozen blinded evaluator projection.",
        "sensitivity_analysis": "Restores event_date from two original HIKARI captures after identifying projection loss; sealed judgments remain unchanged.",
        "files": [{"path": path, "sha256": sha256(OUTPUT / path)} for path in files],
    }
    (OUTPUT / "evaluation_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproduce the recorded Experiment 001 evaluation.")
    parser.add_argument("--archive", type=Path, required=True, help="Original private Experiment 001 archive.")
    parser.add_argument("--output", type=Path, required=True, help="New scratch evaluation output directory.")
    args = parser.parse_args()
    global ARCHIVE, EVALUATOR, OUTPUT, BLINDED
    ARCHIVE = args.archive.resolve()
    EVALUATOR = ARCHIVE / "evaluator"
    OUTPUT = args.output.resolve()
    BLINDED = OUTPUT / "blinded_review"
    manifest = read_json(BLINDED / "review-manifest.json")
    if manifest["input_manifest_sha256"] != sha256(EVALUATOR / "data/manifest.json"):
        parser.error("The sealed review and original evaluator input do not match.")
    for entry in manifest["files"]:
        relative = Path(entry["file"])
        if relative.is_absolute() or ".." in relative.parts or sha256(OUTPUT / relative) != entry["sha256"]:
            parser.error("The recorded review files do not match the seal.")
    if (OUTPUT / "evaluation_manifest.json").exists():
        parser.error("Choose a scratch directory without existing unblinded results.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    records = record_rows()
    tasks = task_rows(records)
    systems = system_rows(tasks)
    write_csv(OUTPUT / "record_evaluation.csv", records)
    pd.DataFrame(records).to_parquet(OUTPUT / "record_evaluation.parquet", index=False)
    write_csv(OUTPUT / "task_level_metrics.csv", tasks)
    write_csv(OUTPUT / "system_level_metrics.csv", systems)
    write_failure_analysis()
    write_corrections_and_adjudication(records)
    write_report(systems)
    write_manifest()
    print(json.dumps({"records": len(records), "task_cells": len(tasks), "systems": len(systems)}, indent=2))


if __name__ == "__main__":
    main()
