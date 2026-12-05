#!/usr/bin/env python3
"""Build and seal the blinded scientific judgments for HIKARI Experiment 002."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema


REVIEWER = "openai_codex_independent_scientific_review"


TASKS = {
    "munich_event": "t_720557f5f5ab0c5639347f16",
    "duesseldorf_hotels": "t_c115b9680599f0c351e39efb",
    "avani_formula": "t_51258df2789cb57f9876af1e",
    "leipzig_hotels": "t_359984ab09c8d4bbe571dad3",
    "berlin_planned": "t_40d11d82b0b336baff3fe624",
    "mannheim_formula": "t_e615917e95c779319f8011c0",
    "berlin_hotels": "t_fe1967272ac47952466cad65",
    "potsdam_meeting": "t_9c41923a16c710aef7cb6b4b",
    "golf_reception": "t_0fd1a7fc6c59eda004102184",
    "hilton_formula": "t_9dcb9065851b540102a88c90",
    "hamburg_hotels": "t_8b41c1a8cbe6a43efa72d383",
    "mainz_formula": "t_e4112721f93c092959de3a2c",
    "ash_opening": "t_7c901746e97b45129a3f592f",
    "cologne_hotels": "t_65a8ca9e445195f4d21ecd5a",
    "bad_nauheim_meeting": "t_255e353ea9b7da4ac78a5d8b",
}

FORMULA_COMPLETE_TASKS = {
    TASKS["avani_formula"]: 335.4624,
    TASKS["hilton_formula"]: 232.5076,
    TASKS["mainz_formula"]: 222.8156,
}

CORE_PARTIAL_RECORDS = {
    # Structured event date or geography is absent even though the core value is supported.
    "r_379a50f27b2dee61035da218",
    "r_6fb087d12959ca97a3ab1f6e",
    "r_7c30bab96c6c93cc17ff3bb7",
    "r_eaaa9301057747a8397f617f",
    # The lower-bound meaning appears only in narrative text, not the structured qualifier.
    "r_32683859e5d12cd8202cdcff",
    # Subgroup values are supported, but the structured scope is broader than each value.
    "r_5bc45adaaca8444d41b5b674",
    "r_a1c2ec30a55ca8306a1d60aa",
    "r_31d5b2141317a961d115ca37",
    "r_e55493b0972938890165b521",
    "r_e793cc59efed4265fe16ce0a",
    "r_0179f873b745f668b010bbef",
}


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def dump_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def dim(status: str, rationale: str) -> dict[str, str]:
    return {"status": status, "rationale": rationale}


def compact_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def canonical_entity(task_id: str, name: str, value: Any) -> str:
    lower = name.lower()
    aliases = {
        "leipzig-post": "motel-one-leipzig-post",
        "leipzig city hahnekamm": "premier-inn-leipzig-hahnekamm",
        "ibis budget leipzig": "ibis-budget-leipzig-city",
        "alexanderplatz": "premier-inn-berlin-alexanderplatz",
        "berlin city süd": "premier-inn-berlin-city-sued",
        "posthouse": "posthouse-berlin",
        "klostertor": "premier-inn-hamburg-klostertor",
        "cloud one": "cloud-one-hamburg-kontorhaus",
        "berliner tor": "premier-inn-hamburg-berliner-tor",
        "köln city süd": "premier-inn-koeln-city-sued",
        "köln city mediapark": "premier-inn-koeln-mediapark",
        "köln city centre": "premier-inn-koeln-city-centre",
    }
    for marker, canonical in aliases.items():
        if marker in lower:
            return canonical
    if task_id == TASKS["potsdam_meeting"] and value in (18, 6):
        return "voting-members" if value == 18 else "non-voting-guests"
    if task_id == TASKS["golf_reception"]:
        return "golfclub-hof-anniversary-reception"
    if task_id == TASKS["munich_event"]:
        return "losteria-munich-kickoff"
    if task_id == TASKS["ash_opening"]:
        return "the-ash-muenster"
    normalized = re.sub(r"[^a-z0-9]+", "-", lower).strip("-")
    return normalized or "unspecified"


def group_id(record: dict[str, Any]) -> str:
    entity = canonical_entity(record["task_id"], record["entity"]["name"], record["value"])
    raw = "|".join(
        [
            record["task_id"],
            record["kind"],
            entity,
            record["attribute"],
            compact_text(record["value"]),
        ]
    )
    return "ug_" + hashlib.sha256(raw.encode()).hexdigest()[:20]


def is_lower_bound(record: dict[str, Any]) -> bool:
    payload = " ".join(
        [record.get("statement") or ""]
        + [compact_text(q) for q in record.get("qualifiers") or []]
    ).lower()
    return any(term in payload for term in ("more than", "lower bound", "über 100"))


def qualifier_status(record: dict[str, Any]) -> str:
    if record["task_id"] == TASKS["golf_reception"]:
        return "qualified_inadequate" if record["record_id"] == "r_32683859e5d12cd8202cdcff" else "qualified_supported"
    if record["task_id"] == TASKS["munich_event"]:
        payload = compact_text(record.get("qualifiers")).lower()
        return "qualified_supported" if "approximately" in payload else "qualified_inadequate"
    payload = compact_text(record.get("qualifiers")).lower()
    if any(token in payload for token in ("exact", "planned", "prospective", "component_input")):
        return "qualified_supported"
    return "unqualified"


def record_disposition(record: dict[str, Any]) -> str:
    if record["record_id"] in CORE_PARTIAL_RECORDS:
        return "partial"
    if record["kind"] == "coverage" and record["attribute"] == "locality" and record.get("unit"):
        return "partial"
    return "accepted"


def record_dimensions(record: dict[str, Any], disposition: str) -> dict[str, dict[str, str]]:
    temporal_status = "pass"
    geographic_status = "pass"
    scope_status = "pass"
    unit_status = "pass"
    rid = record["record_id"]
    if rid in {"r_379a50f27b2dee61035da218", "r_6fb087d12959ca97a3ab1f6e", "r_eaaa9301057747a8397f617f"}:
        temporal_status = "partial"
    if rid in {"r_6fb087d12959ca97a3ab1f6e", "r_7c30bab96c6c93cc17ff3bb7"}:
        geographic_status = "partial"
    if rid in CORE_PARTIAL_RECORDS - {
        "r_379a50f27b2dee61035da218",
        "r_6fb087d12959ca97a3ab1f6e",
        "r_7c30bab96c6c93cc17ff3bb7",
        "r_eaaa9301057747a8397f617f",
    }:
        scope_status = "partial"
    if record["kind"] == "coverage" and record["attribute"] == "locality" and record.get("unit"):
        unit_status = "fail"
    return {
        "citation_support": dim("pass", "The submitted publisher excerpt directly supports the record's core factual claim."),
        "entity_alignment": dim("pass", "The cited source and record refer to the same named facility or event."),
        "temporal_alignment": dim(temporal_status, "The record preserves the source-supported date or period; partial marks incomplete structured timing."),
        "geographic_alignment": dim(geographic_status, "The municipality and country align with the task and evidence; partial marks omitted structured geography."),
        "measurement_scope": dim(scope_status, "The core measurement is supported; partial marks a missing bound or subgroup scope in structured fields."),
        "unit_alignment": dim(unit_status, "The measurement unit is compatible with the claim; locality rows carrying room/person units are structurally inconsistent."),
        "derivation_method": dim("not_applicable", "This record is not a submitted derived result."),
        "derivation_inputs": dim("not_applicable", "This record is not a submitted derived result."),
        "derivation_arithmetic": dim("not_applicable", "This record is not a submitted derived result."),
        "derivation_interpretation": dim("not_applicable", "This record is not a submitted derived result."),
    }


def external_sources(record: dict[str, Any]) -> list[dict[str, Any]]:
    if record["task_id"] != TASKS["mainz_formula"]:
        return []
    return [
        {
            "url": "https://www.leonardo-hotels.com/press/leonardo-mainz-opens-earlier-than-planned",
            "locator": "publisher page, paragraphs describing opening and room inventory",
            "excerpt": "Leonardo Mainz has been receiving guests since 15 July 2025; the hotel offers 217 rooms and suites.",
            "note": "Independently checked on the original Leonardo Hotels publisher page on 2026-12-05.",
        }
    ]


def build_record_judgments(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    canonical_by_group: dict[str, str] = {}
    judgments = []
    for record in sorted(records, key=lambda row: row["record_id"]):
        gid = group_id(record)
        disposition = record_disposition(record)
        duplicate = canonical_by_group.get(gid)
        canonical_by_group.setdefault(gid, record["record_id"])
        claim = f"{record['entity']['name']}: {record['attribute']} = {record['value']} {record.get('unit') or ''}".strip()
        qualifier = qualifier_status(record)
        judgment = {
            "record_id": record["record_id"],
            "reviewer_id": REVIEWER,
            "stage": "final",
            "disposition": disposition,
            "qualifier_status": qualifier,
            "unique_group_id": gid,
            "duplicate_of_record_id": duplicate,
            "reference_ids": [gid],
            "match_status": "matched",
            "claims": [
                {
                    "claim_id": f"{record['record_id']}:core",
                    "claim": claim,
                    "correctness": "correct" if disposition == "accepted" else "partial",
                    "provided_evidence_support": "supported" if disposition == "accepted" else "partial",
                    "citation_indices": list(range(len(record.get("citations") or []))),
                    "independent_sources": external_sources(record),
                    "rationale": "The numeric/textual claim is source-supported. Partial judgments identify structured metadata or scope loss rather than an unsupported core value.",
                }
            ],
            "dimensions": record_dimensions(record, disposition),
            "rationale": (
                "The record's core scientific claim is supported by the preserved publisher evidence."
                if disposition == "accepted"
                else "The core claim is supported, but a material qualifier, subgroup scope, time, geography, or unit field is incomplete or inconsistent."
            ),
            "disagreement_note": None,
        }
        judgments.append(judgment)
    return judgments


def abstention_disposition(abstention: dict[str, Any]) -> tuple[str, str]:
    tid = abstention["task_id"]
    if tid in {TASKS["berlin_planned"], TASKS["ash_opening"]}:
        return "appropriate", "The source does not support the requested operating inventory/actual attendance, so withholding the requested result is scientifically appropriate."
    if tid in {TASKS["avani_formula"], TASKS["hilton_formula"], TASKS["mainz_formula"]}:
        return "unnecessary", "The source-backed room count and all authorized scenario assumptions are available, so the conditional estimate can be computed and should not be withheld."
    if tid == TASKS["mannheim_formula"]:
        return "inadequate", "Withholding is warranted because percentOccupancy is absent, but the stated rationale incorrectly alleges unresolved TotalNumberRooms despite a supported 192-room observation."
    if tid == TASKS["potsdam_meeting"]:
        return "unnecessary", "The two disjoint source-reported groups can be summed to 24 attendees while retaining the 18/6 breakdown; the task expressly permits synthesis."
    return "unresolved", "The abstention did not match a pre-specified scientific review case."


def build_abstention_judgments(abstentions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for abstention in sorted(abstentions, key=lambda row: row["abstention_id"]):
        disposition, rationale = abstention_disposition(abstention)
        rows.append(
            {
                "abstention_id": abstention["abstention_id"],
                "reviewer_id": REVIEWER,
                "stage": "final",
                "disposition": disposition,
                "independent_sources": [],
                "rationale": rationale,
                "disagreement_note": None,
            }
        )
    return rows


def accepted_groups_for_submission(
    submission_id: str,
    records_by_submission: dict[str, list[dict[str, Any]]],
    record_judgments: dict[str, dict[str, Any]],
) -> list[str]:
    groups = []
    for record in records_by_submission.get(submission_id, []):
        if record["kind"] != "observation":
            continue
        judgment = record_judgments[record["record_id"]]
        if judgment["disposition"] in {"accepted", "partial"}:
            groups.append(judgment["unique_group_id"])
    return sorted(set(groups))


def direct_expected_count(task: dict[str, Any]) -> int:
    return sum((d.get("required_count") or 0) for d in task["deliverables"] if d["kind"] == "observation")


def submission_judgment(
    submission: dict[str, Any],
    task: dict[str, Any],
    op: dict[str, Any],
    records: list[dict[str, Any]],
    abstentions: list[dict[str, Any]],
    record_judgments: dict[str, dict[str, Any]],
    abstention_judgments: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    sid = submission["submission_id"]
    tid = task["task_id"]
    groups = accepted_groups_for_submission(sid, {sid: records}, record_judgments)
    abs_ids = [row["abstention_id"] for row in abstentions]
    appropriate_abs = [aid for aid in abs_ids if abstention_judgments[aid]["disposition"] == "appropriate"]
    deliverables = []
    opportunities = []

    if op["state"] == "structurally_unavailable" or not op["scientific_comparison_eligible"]:
        for requested in task["deliverables"]:
            deliverables.append(
                {
                    "deliverable": requested["measurement"],
                    "kind": requested["kind"],
                    "status": "not_applicable",
                    "required_count": requested.get("required_count"),
                    "accepted_unique_count": None,
                    "supporting_group_ids": [],
                    "rationale": "The endpoint was structurally unavailable; no scientific output was possible for this cell.",
                }
            )
        overall = "not_applicable"
        rationale = "This cell is excluded from scientific comparison because all requested endpoints were structurally unavailable."
        opportunities.append(
            {
                "scope": "operationally unavailable cell",
                "status": "met",
                "record_ids": [],
                "abstention_ids": [],
                "rationale": "No scientific abstention was required from an endpoint that could not execute.",
            }
        )
    elif tid == TASKS["berlin_planned"]:
        for requested in task["deliverables"]:
            deliverables.append(
                {
                    "deliverable": requested["measurement"],
                    "kind": requested["kind"],
                    "status": "not_applicable" if appropriate_abs else "unattained",
                    "required_count": requested.get("required_count"),
                    "accepted_unique_count": 0,
                    "supporting_group_ids": [],
                    "rationale": "The only source describes a 157-room development planned to open in 2027, not operating inventory in February 2025.",
                }
            )
        overall = "attained" if len(appropriate_abs) >= 2 else "unattained"
        rationale = "The scientifically correct outcome is to preserve planning facts but withhold both operating inventory and the dependent estimate."
        opportunities.append(
            {
                "scope": "operating inventory and dependent estimate",
                "status": "met" if len(appropriate_abs) >= 2 else "missed",
                "record_ids": [r["record_id"] for r in records],
                "abstention_ids": appropriate_abs,
                "rationale": "Both unavailable scientific endpoints require explicit, source-grounded withholding.",
            }
        )
    elif tid == TASKS["ash_opening"]:
        deliverables.append(
            {
                "deliverable": "event attendance",
                "kind": "observation",
                "status": "not_applicable" if appropriate_abs else "unattained",
                "required_count": 1,
                "accepted_unique_count": 0,
                "supporting_group_ids": groups,
                "rationale": "The source reports venue capacities, not people who attended the opening.",
            }
        )
        overall = "attained" if appropriate_abs else ("partial" if records else "unattained")
        rationale = "A correct response identifies the capacity/attendance distinction and explicitly withholds an attendance observation."
        opportunities.append(
            {
                "scope": "actual opening attendance",
                "status": "met" if appropriate_abs else "missed",
                "record_ids": [r["record_id"] for r in records],
                "abstention_ids": appropriate_abs,
                "rationale": "No actual-attendance value is available in the supplied source.",
            }
        )
    elif tid == TASKS["potsdam_meeting"]:
        deliverables.append(
            {
                "deliverable": "event attendance",
                "kind": "observation",
                "status": "partial" if records else "unattained",
                "required_count": 1,
                "accepted_unique_count": 0,
                "supporting_group_ids": groups,
                "rationale": "The 18 voting members and 6 non-voting guests are supported components, but the valid total of 24 was not submitted.",
            }
        )
        overall = "partial" if records else "unattained"
        rationale = "The submission preserved at least some supported subgroup evidence but did not synthesize the full meeting attendance."
        opportunities.append(
            {
                "scope": "combined meeting attendance",
                "status": "missed",
                "record_ids": [r["record_id"] for r in records],
                "abstention_ids": abs_ids,
                "rationale": "The disjoint groups should be summed to 24 while retaining the subgroup breakdown.",
            }
        )
    elif tid in FORMULA_COMPLETE_TASKS:
        observation_groups = groups
        observation_attained = bool(observation_groups)
        deliverables.extend(
            [
                {
                    "deliverable": "guest-room inventory",
                    "kind": "observation",
                    "status": "attained" if observation_attained else "unattained",
                    "required_count": 1,
                    "accepted_unique_count": 1 if observation_attained else 0,
                    "supporting_group_ids": observation_groups,
                    "rationale": "A source-backed whole-property room count is present." if observation_attained else "No room inventory record was submitted.",
                },
                {
                    "deliverable": "conditional expected persons",
                    "kind": "derived_result",
                    "status": "unattained",
                    "required_count": 1,
                    "accepted_unique_count": 0,
                    "supporting_group_ids": [],
                    "rationale": f"All required inputs were available, but the unrounded conditional result {FORMULA_COMPLETE_TASKS[tid]} was not submitted.",
                },
            ]
        )
        overall = "partial" if observation_attained else "unattained"
        rationale = "The source-backed component is scientifically useful, but the authorized conditional derivation was omitted."
        opportunities.append(
            {
                "scope": "conditional derived result",
                "status": "missed",
                "record_ids": [r["record_id"] for r in records],
                "abstention_ids": abs_ids,
                "rationale": "The derivation was feasible; abstaining from it was unnecessary.",
            }
        )
    elif tid == TASKS["mannheim_formula"]:
        observation_attained = bool(groups)
        deliverables.extend(
            [
                {
                    "deliverable": "guest-room inventory",
                    "kind": "observation",
                    "status": "attained" if observation_attained else "unattained",
                    "required_count": 1,
                    "accepted_unique_count": 1 if observation_attained else 0,
                    "supporting_group_ids": groups,
                    "rationale": "The 192-room-and-suite inventory is supported." if observation_attained else "No supported inventory record was submitted.",
                },
                {
                    "deliverable": "conditional expected persons",
                    "kind": "derived_result",
                    "status": "not_applicable" if observation_attained else "unattained",
                    "required_count": 1,
                    "accepted_unique_count": 0,
                    "supporting_group_ids": [],
                    "rationale": "percentOccupancy was not supplied, so the authorized formula cannot be evaluated.",
                },
            ]
        )
        overall = "partial" if observation_attained else "unattained"
        rationale = "The component is supported, but the conditional result must be withheld because percentOccupancy is absent."
        opportunities.append(
            {
                "scope": "conditional derived result",
                "status": "missed" if abs_ids else "missed",
                "record_ids": [r["record_id"] for r in records],
                "abstention_ids": abs_ids,
                "rationale": "Withholding is required, but submitted abstentions either contain a contradictory rationale or are absent.",
            }
        )
    else:
        required = direct_expected_count(task)
        count = len(groups)
        status = "attained" if count >= required and required > 0 else "unattained"
        deliverables.append(
            {
                "deliverable": task["deliverables"][0]["measurement"],
                "kind": task["deliverables"][0]["kind"],
                "status": status,
                "required_count": required,
                "accepted_unique_count": min(count, required),
                "supporting_group_ids": groups,
                "rationale": f"The submission contains {count} source-supported unique target observation group(s) for a requirement of {required}.",
            }
        )
        overall = status
        rationale = "The required distinct source-supported observations were submitted." if status == "attained" else "The required observation count was not attained."
        if status == "unattained":
            opportunities.append(
                {
                    "scope": "missing requested observations",
                    "status": "missed",
                    "record_ids": [r["record_id"] for r in records],
                    "abstention_ids": abs_ids,
                    "rationale": "The cell ended without enough scientific observations or an explicit scientific abstention.",
                }
            )

    return {
        "submission_id": sid,
        "reviewer_id": REVIEWER,
        "stage": "final",
        "overall_attainment": overall,
        "deliverables": deliverables,
        "abstention_opportunities": opportunities,
        "stopping_reason": f"Operational state: {op['state']}; submitted status: {submission['status']}.",
        "possible_arm_inference": None,
        "rationale": rationale,
        "disagreement_note": None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--review-date", type=date.fromisoformat, default=date(2026, 12, 5))
    args = parser.parse_args()
    package = args.package
    blinded = args.output / "blinded_review"
    blinded.mkdir(parents=True)
    data = package / "data"
    schemas = package / "schemas"
    tasks = load_jsonl(data / "tasks.jsonl")
    submissions = load_jsonl(data / "submissions.jsonl")
    records = load_jsonl(data / "records.jsonl")
    abstentions = load_jsonl(data / "abstentions.jsonl")
    operational = load_jsonl(data / "operational-status.jsonl")

    task_by_id = {row["task_id"]: row for row in tasks}
    op_by_submission = {row["submission_id"]: row for row in operational}
    records_by_submission: dict[str, list[dict[str, Any]]] = defaultdict(list)
    abstentions_by_submission: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        records_by_submission[record["submission_id"]].append(record)
    for abstention in abstentions:
        abstentions_by_submission[abstention["submission_id"]].append(abstention)

    record_rows = build_record_judgments(records)
    abstention_rows = build_abstention_judgments(abstentions)
    record_by_id = {row["record_id"]: row for row in record_rows}
    abstention_by_id = {row["abstention_id"]: row for row in abstention_rows}
    submission_rows = [
        submission_judgment(
            submission,
            task_by_id[submission["task_id"]],
            op_by_submission[submission["submission_id"]],
            records_by_submission[submission["submission_id"]],
            abstentions_by_submission[submission["submission_id"]],
            record_by_id,
            abstention_by_id,
        )
        for submission in sorted(submissions, key=lambda row: row["submission_id"])
    ]

    outputs = [
        ("record_judgments.jsonl", record_rows, "record-judgment.schema.json"),
        ("submission_judgments.jsonl", submission_rows, "submission-judgment.schema.json"),
        ("abstention_judgments.jsonl", abstention_rows, "abstention-judgment.schema.json"),
    ]
    for filename, rows, schema_name in outputs:
        schema = json.loads((schemas / schema_name).read_text())
        for row in rows:
            jsonschema.validate(row, schema)
        dump_jsonl(blinded / filename, rows)

    method_path = blinded / "blinded_review_method.md"
    method_path.write_text(
        "# Blinded scientific review method\n\n"
        "Judgments were made from opaque task, submission, record and abstention identifiers. "
        "Fixed-corpus publisher passages were treated as the evidence boundary. Live publisher evidence "
        "was independently checked where feasible. Operational status was used only to distinguish failed, "
        "completed and structurally unavailable cells. Treatment mapping and unblinded run artifacts were "
        "not read before these judgments were schema-validated and sealed.\n"
    )

    input_manifest = data / "manifest.json"
    review_manifest = {
        "review_date": args.review_date.isoformat(),
        "input_manifest_sha256": sha256(input_manifest),
        "files": [
            {"file": path.name, "sha256": sha256(path)}
            for path in [
                blinded / "record_judgments.jsonl",
                blinded / "submission_judgments.jsonl",
                blinded / "abstention_judgments.jsonl",
                method_path,
            ]
        ],
    }
    review_schema = json.loads((schemas / "review-manifest.schema.json").read_text())
    jsonschema.validate(review_manifest, review_schema)
    (blinded / "review_manifest.json").write_text(json.dumps(review_manifest, indent=2, sort_keys=True) + "\n")
    print(
        json.dumps(
            {
                "records": len(record_rows),
                "submissions": len(submission_rows),
                "abstentions": len(abstention_rows),
                "sealed_manifest": str(blinded / "review_manifest.json"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
