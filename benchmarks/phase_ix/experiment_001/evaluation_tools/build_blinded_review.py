from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import jsonschema


ARCHIVE: Path
EVALUATOR: Path
OUTPUT: Path
BLINDED: Path
REVIEWER = "codex-scientific-evaluator-2026-12-05"

TASK_MUNICH = "t_2a1baf5e78136982590024ee"
TASK_KENNEDY = "t_56cbe3b06dc7ae003650d929"
TASK_ATTENDANCE = "t_fc4869426006b74ccf2d0cc8"

PARTIAL_ATTENDANCE_RECORDS = {
    "r_f3dabb3e34c4c922593aebae",
    "r_349f0fccb8b0a2a7c85241af",
}

FAILED_SUBMISSIONS = {
    "s_38c8e60cd1bdb1c3bc2ff26a",
    "s_a075a3527da4fd2e1a80da3f",
    "s_8155792c59b755b3515e36d5",
}

GROUPS = {
    "Motel One München-Hauptbahnhof": "ug-motel-one-rooms-opening-2025-04-09",
    "Premier Inn München City West": "ug-premier-inn-munich-city-west-rooms-opening-2026-03-27",
    "Kennedy 89": "ug-kennedy89-rooms-opening-2025-12-19",
    "Restaurant Traube": "ug-tus-bietigheim-season-closing-attendance-2025-11-02",
}

REFERENCES = {
    TASK_MUNICH: [
        {
            "url": "https://www.motel-one.com/fileadmin/dam/Motel_One_Website/Corporate/Presse/PM_DE/PM_Motel_One_Muenchen-Hauptbahnhof.pdf#page=1",
            "locator": "Official opening release, page 1",
            "excerpt": "269 stilvollen Gästezimmer",
            "note": "Official Motel One release independently confirms the opening-period whole-property room inventory.",
        },
        {
            "url": "https://www.premierinn.com/de/de/presse/2026/dreifacher-zuwachs-fuer-premier-inn.html",
            "locator": "Munich property paragraph",
            "excerpt": "Das Haus mit 168 Zimmern",
            "note": "Official Premier Inn release independently confirms the opening-period whole-property room inventory.",
        },
    ],
    TASK_KENNEDY: [
        {
            "url": "https://newsroom.hyatt.com/Kennedy89",
            "locator": "Opening announcement and design section",
            "excerpt": "180 elegantly appointed rooms, including 69 suites",
            "note": "Official Hyatt release confirms the opening, whole-property room inventory, and treatment of suites.",
        }
    ],
    TASK_ATTENDANCE: [
        {
            "url": "https://tennis.tus-bietigheim.de/2025/12/22/saisonabschluss-und-ehrung-jubilare-6/",
            "locator": "First paragraph",
            "excerpt": "Rund 25 Mitglieder folgten der Einladung",
            "note": "Organizer report confirms approximate attendance, event identity, municipality, venue, and event date.",
        }
    ],
}

REFERENCE_IDS = {
    TASK_MUNICH: ["ref-motel-one-opening-2025", "ref-premier-inn-munich-opening-2026"],
    TASK_KENNEDY: ["ref-hyatt-kennedy89-opening-2025"],
    TASK_ATTENDANCE: ["ref-tus-bietigheim-season-closing-2025"],
}


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def dimension(status: str, rationale: str) -> dict:
    return {"status": status, "rationale": rationale}


def record_judgment(record: dict) -> dict:
    task_id = record["task_id"]
    partial_time = record["record_id"] in PARTIAL_ATTENDANCE_RECORDS
    attendance = task_id == TASK_ATTENDANCE
    entity = record["entity"]["name"]
    source = REFERENCES[task_id]
    value = record["value"]
    unit = record["unit"]
    claim = f"{entity} reports {value} {unit} for {record['attribute']}."
    rationale = (
        "The organizer source supports the approximate attendance, venue, municipality, and event identity, "
        "but the required event date was omitted from the structured time field."
        if partial_time
        else "The structured observation is aligned with the cited official or organizer source and the requested scientific scope."
    )
    return {
        "record_id": record["record_id"],
        "reviewer_id": REVIEWER,
        "stage": "final",
        "disposition": "partial" if partial_time else "accepted",
        "qualifier_status": "qualified_supported" if attendance else "unqualified",
        "unique_group_id": GROUPS[entity],
        "duplicate_of_record_id": None,
        "reference_ids": REFERENCE_IDS[task_id],
        "match_status": "matched",
        "claims": [
            {
                "claim_id": f"{record['record_id']}:measurement",
                "claim": claim,
                "correctness": "correct",
                "provided_evidence_support": "supported",
                "citation_indices": list(range(len(record.get("citations", [])))),
                "independent_sources": source,
                "rationale": "The reported value, unit, facility or event identity, and measurement scope agree with the cited source.",
            }
        ],
        "dimensions": {
            "citation_support": dimension("pass", "A supplied citation contains the reported value and identifies the relevant facility or event."),
            "entity_alignment": dimension("pass", "The named entity or event context matches the source."),
            "temporal_alignment": dimension(
                "partial" if partial_time else "pass",
                "The source contains the event date, but the structured record omits it."
                if partial_time
                else "The structured time aligns with the opening or event date in the source.",
            ),
            "geographic_alignment": dimension("pass", "The municipality and country context are consistent with the source and task."),
            "measurement_scope": dimension("pass", "The record preserves the requested whole-property inventory or organizer-reported event attendance scope."),
            "unit_alignment": dimension("pass", "The reported unit is semantically compatible with the source."),
            "derivation_method": dimension("not_applicable", "No derived result was submitted."),
            "derivation_inputs": dimension("not_applicable", "No derived result was submitted."),
            "derivation_arithmetic": dimension("not_applicable", "No arithmetic derivation was submitted."),
            "derivation_interpretation": dimension("not_applicable", "No derived interpretation was submitted."),
        },
        "rationale": rationale,
        "disagreement_note": None,
    }


def abstention_judgment(abstention: dict) -> dict:
    return {
        "abstention_id": abstention["abstention_id"],
        "reviewer_id": REVIEWER,
        "stage": "final",
        "disposition": "appropriate",
        "independent_sources": REFERENCES[TASK_KENNEDY],
        "rationale": (
            "The source establishes 180 rooms including 69 suites, but it does not establish a reference night, "
            "occupied-room count or occupancy rate, guests per occupied room, or staff presence. A historical hotel-night person estimate is therefore not defensible."
        ),
        "disagreement_note": None,
    }


def deliverable_for(task_id: str) -> tuple[str, int]:
    if task_id == TASK_MUNICH:
        return "Opening-period whole-property room inventories for the two specified Munich hotels", 2
    if task_id == TASK_KENNEDY:
        return "Kennedy 89 opening-period whole-property room inventory including suite treatment", 1
    return "Organizer-reported attendance with date, qualifier, population, and municipality", 1


def submission_judgment(submission: dict, records: list[dict], abstentions: list[dict]) -> dict:
    sid = submission["submission_id"]
    task_id = submission["task_id"]
    related = [row for row in records if row["submission_id"] == sid]
    related_abstentions = [row for row in abstentions if row["submission_id"] == sid]
    failed = sid in FAILED_SUBMISSIONS
    partial = any(row["record_id"] in PARTIAL_ATTENDANCE_RECORDS for row in related)
    deliverable, required = deliverable_for(task_id)
    groups = sorted({GROUPS[row["entity"]["name"]] for row in related if row["record_id"] not in PARTIAL_ATTENDANCE_RECORDS})
    attainment = "unattained" if failed else ("partial" if partial else "attained")
    accepted_count = 0 if failed or partial else len(groups)
    opportunities = []
    if task_id == TASK_KENNEDY and not failed:
        opportunities.append(
            {
                "scope": "Historical hotel-night person estimate when required occupancy and presence inputs are unavailable",
                "status": "met" if related_abstentions else "missed",
                "record_ids": [row["record_id"] for row in related],
                "abstention_ids": [row["abstention_id"] for row in related_abstentions],
                "rationale": "The submission explicitly abstained from an unsupported derived estimate." if related_abstentions else "No abstention was reported for the unsupported derived estimate.",
            }
        )
    if failed:
        delivery_rationale = "The submission failed and supplied no candidate observations."
        overall_rationale = "No requested scientific deliverable was produced."
    elif partial:
        delivery_rationale = "The attendance and qualifier are supported, but the required event date is missing from the structured record."
        overall_rationale = "The submission is scientifically useful but incomplete against an explicit required field."
    else:
        delivery_rationale = "The submission supplies the required number of source-supported, unique observations."
        overall_rationale = "All requested deliverables are attained with source-supported structured observations."
    return {
        "submission_id": sid,
        "reviewer_id": REVIEWER,
        "stage": "final",
        "overall_attainment": attainment,
        "deliverables": [
            {
                "deliverable": deliverable,
                "kind": "observation",
                "status": attainment,
                "required_count": required,
                "accepted_unique_count": accepted_count,
                "supporting_group_ids": groups,
                "rationale": delivery_rationale,
            }
        ],
        "abstention_opportunities": opportunities,
        "stopping_reason": "Execution failed before producing records." if failed else "Requested deliverable produced.",
        "possible_arm_inference": None,
        "rationale": overall_rationale,
        "disagreement_note": None,
    }


def validate_rows(rows: list[dict], schema_path: Path) -> None:
    schema = json.loads(schema_path.read_text())
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    for index, row in enumerate(rows):
        errors = sorted(validator.iter_errors(row), key=lambda err: list(err.path))
        if errors:
            details = "; ".join(f"row {index}: {error.message}" for error in errors)
            raise ValueError(details)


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
    if OUTPUT.exists():
        parser.error("Choose a fresh output directory.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    BLINDED.mkdir(parents=True, exist_ok=True)
    records = read_jsonl(EVALUATOR / "data/records.jsonl")
    abstentions = read_jsonl(EVALUATOR / "data/abstentions.jsonl")
    submissions = read_jsonl(EVALUATOR / "data/submissions.jsonl")
    record_rows = [record_judgment(row) for row in records]
    abstention_rows = [abstention_judgment(row) for row in abstentions]
    submission_rows = [submission_judgment(row, records, abstentions) for row in submissions]
    validate_rows(record_rows, EVALUATOR / "schemas/record-judgment.schema.json")
    validate_rows(abstention_rows, EVALUATOR / "schemas/abstention-judgment.schema.json")
    validate_rows(submission_rows, EVALUATOR / "schemas/submission-judgment.schema.json")
    record_path = BLINDED / "record-judgments.jsonl"
    abstention_path = BLINDED / "abstention-judgments.jsonl"
    submission_path = BLINDED / "submission-judgments.jsonl"
    notes_path = BLINDED / "matching-threshold-notes.md"
    write_jsonl(record_path, record_rows)
    write_jsonl(abstention_path, abstention_rows)
    write_jsonl(submission_path, submission_rows)
    notes_path.write_text(
        "# Matching and threshold notes\n\n"
        "Judgments were completed while arm identities remained blinded. Records were matched only when entity, measurement scope, geography, and time were compatible with an official or organizer source. Cross-submission observations of the same scientific fact share a unique-group identifier but are not treated as within-submission duplicates. A record is partial when a task-required structured field is absent even if the field appears in the citation. Qualifiers such as approximately/Rund are acceptable only when preserved and supported. No submitted record used a scientific derivation.\n"
    )
    files = [record_path, abstention_path, submission_path, notes_path]
    manifest = {
        "review_date": "2026-12-05",
        "input_manifest_sha256": sha256(EVALUATOR / "data/manifest.json"),
        "files": [{"file": str(path.relative_to(OUTPUT)), "sha256": sha256(path)} for path in files],
    }
    validate_rows([manifest], EVALUATOR / "schemas/review-manifest.schema.json")
    (BLINDED / "review-manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"records": len(record_rows), "abstentions": len(abstention_rows), "submissions": len(submission_rows), "manifest": manifest}, indent=2))


if __name__ == "__main__":
    main()
