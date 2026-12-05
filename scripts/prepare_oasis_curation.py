"""Prepare a local scientist review package from the legacy OASIS demonstrations."""

import argparse
import csv
import hashlib
import html
import io
import json
import re
from datetime import date
from pathlib import Path

CONTEXT = Path("project_context.md")
PATHWAYS = Path("formula-variable-pathways.csv")
EXPECTED_MEASURE = {
    "stadiums": "Confirm event-specific attendance and how it represents people present. Check whether the operator counted admissions, tickets, or another measure.",
    "restaurant": "Check facility attribution, event or incident scope, and whether reported subgroups can be added without double-counting.",
    "light_manufacturing": "Distinguish site headcount from regional or headquarters totals, FTE, and attendance during an actual shift.",
    "hotel_motel": "Confirm total property room inventory, including whether non-smoking room labels describe a subset.",
    "school_d_12": "Distinguish actual and projected enrollment, reconcile school years and campus moves, and verify subgroup boundaries and pathway eligibility.",
    "hospital_clinic_with_beds": "Verify common facility, period and populations across sources. Distinguish daily patients from annual cases, headcount from FTE, and site totals from affiliate totals.",
}
ACTIONS = ("accept", "reject", "correct", "defer")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def json_bytes(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False,
                       allow_nan=False) + "\n").encode()


def index_by(records, key):
    indexed = {}
    for record in records:
        value = record[key]
        require(value not in indexed, f"duplicate {key}: {value}")
        indexed[value] = record
    return indexed


class Archive:
    def __init__(self, root):
        self.root = root.resolve()
        self.digests = {}

    def text(self, path):
        resolved = (self.root / path).resolve()
        require(resolved.is_relative_to(self.root), f"archive path escaped the collection: {path}")
        content = resolved.read_bytes()
        digest = sha256(content)
        key = path.as_posix()
        require(self.digests.get(key, digest) == digest, f"source changed during reading: {path}")
        self.digests[key] = digest
        return content.decode("utf-8-sig")

    def json(self, path):
        return json.loads(self.text(path))

    def rows(self, path):
        rows = csv.DictReader(io.StringIO(self.text(path), newline=""), strict=True)
        require(rows.fieldnames and len(rows.fieldnames) == len(set(rows.fieldnames)),
                f"invalid CSV header: {path}")
        records = list(rows)
        require(all(None not in record and None not in record.values() for record in records),
                f"ragged CSV records: {path}")
        return records


def stadium_associations(rows, csv_rows, claims, sources, harvest, qa):
    leads = harvest["occupancy_leads"]
    reviews = index_by(qa["reviews"], "lead_index")
    kept, excluded = {}, []
    for row_id, row in rows.items():
        index = row["lead_index"]
        message = f"stadium event provenance conflict: {row_id}"
        require(isinstance(index, int) and 0 <= index < len(leads) and index in reviews, message)
        lead, review, csv_row = leads[index], reviews[index], csv_rows[row_id]
        day = date.fromisoformat(row["incident_date"])
        quote = lead["evidence_quote"]
        quote_date = re.search(r"\d{1,2}\.\d{2}\.", quote)
        qa_checks = review["count_checks"]
        require(len(lead["occupancy_data"]) == len(qa_checks) == 1, message)
        measurement, check = lead["occupancy_data"][0], qa_checks[0]
        field = "count_" + measurement["group_type"].replace(" ", "_")
        value = measurement["count"]
        require(
            quote_date is not None
            and quote_date[0] == day.strftime("%d.%m.")
            and " ".join(quote.replace("|", " ").split()) == check["supporting_quote"]
            and row["incident_date"] == csv_row["incident_date"] == lead["incident_date"]
            and row["facility_name"] == lead["location"]["facility_name"]
            and row["source_url"] == csv_row["source_url"] == lead["source_url"] == review["source_url"]
            and row["count_values"] == {field: value}
            and str(row["count"]) == csv_row["count"] == str(value)
            and check["count"] == value and check["group_type"] == measurement["group_type"]
            and check["quote_found"] is True and check["reported_count_found"] is True
            and review["recommended_action"] == "keep" and review["verification_status"] == "verified"
            and review["facility_match"] is True and review["location_match"] is True,
            message,
        )
        candidates = [claim for claim in claims.values() if claim["observation_id"] == row_id]
        matches = [
            claim for claim in candidates
            if claim["field_name"].replace(" ", "_") == field and claim["reported_value"] == value
            and claim["supporting_quote"] == quote
            and sources[claim["source_id"]]["cited_uri"] == lead["source_url"]
        ]
        require(len(matches) == 1, f"{message}: expected exactly one archived claim for this lead")
        claim_id = matches[0]["claim_id"]
        kept[claim_id] = {
            "lead_index": index,
            "incident_date": row["incident_date"],
            "harvest_quote": quote,
            "historical_qa_excerpt": check["supporting_quote"],
            "historical_measurement_label": lead.get("count_semantics"),
        }
        for claim in candidates:
            if claim["claim_id"] != claim_id:
                excluded.append({
                    **claim,
                    "reason": "does_not_match_the_row_specific_harvest_and_qa_excerpt",
                    "matches_row_value": claim["reported_value"] == value,
                })
    return kept, excluded


def source_records(archive, episode_path, sources, rechecks, claims):
    quote_checks, source_details = {}, {}
    require(sources.keys() == rechecks.keys(), "source manifest and rechecks disagree")
    for source_id, source in sources.items():
        check = rechecks[source_id]
        require(source["cited_uri"] == check["uri"], f"recheck citation differs: {source_id}")
        location = source.get("snapshot_path")
        failed = check["status"] == "retrieval_failed"
        snapshot = None
        if failed:
            require(not location and not source.get("content_hash") and not check.get("content_hash"),
                    f"failed retrieval has conflicting extract metadata: {source_id}")
        else:
            require(location and source["fidelity"] == check["fidelity"] == "model_mediated_provisional"
                    and source["retrieved_at"] == check["reviewed_at"],
                    f"unsupported later extract provenance: {source_id}")
            path = episode_path / "evidence" / location
            require(not Path(location).is_absolute() and ".." not in Path(location).parts,
                    f"invalid snapshot path: {location}")
            snapshot = archive.text(path)
            require(source["content_hash"] == check["content_hash"] == archive.digests[path.as_posix()],
                    f"later extract hash mismatch: {source_id}")
        source_details[source_id] = {
            "historical_citation": source["cited_uri"],
            "original_source_snapshot": "unavailable_in_collection",
            "later_recheck": {key: value for key, value in check.items() if key != "quote_reviews"},
            "later_provisional_extract": snapshot,
            "later_extract_path": (episode_path / "evidence" / location).as_posix() if location else None,
        }
        for claim_id, quote_review in index_by(check["quote_reviews"], "claim_id").items():
            require(claim_id in claims and claims[claim_id]["source_id"] == source_id
                    and claim_id not in quote_checks, f"recheck has a mismatched claim: {claim_id}")
            quote = claims[claim_id].get("supporting_quote")
            passage = None
            if failed:
                require(quote_review["quote_located"] is None, f"unavailable quote check: {claim_id}")
                status = "retrieval_failed_quote_unresolved"
            elif snapshot is not None and quote and quote in snapshot:
                status = "exact_match_in_later_provisional_extract"
                start = snapshot.index(quote)
                passage = {"text": quote, "character_start": start, "character_end": start + len(quote)}
            elif quote_review["quote_located"] is True:
                status = "reported_located_literal_match_unconfirmed"
            else:
                status = "not_found_in_later_provisional_extract"
            quote_checks[claim_id] = {
                "later_quote_check": status,
                "archived_quote_review": quote_review,
                "exact_later_provisional_passage": passage,
            }
    require(quote_checks.keys() == claims.keys(), "recheck coverage differs from the original claim index")
    return source_details, quote_checks


def school_reconciliation(archive, episode, qa, exports):
    addresses = archive.json(episode / "evidence/address-results.json")
    geometry = archive.json(episode / "evidence/geometry-items.json")
    sample = archive.json(episode / "reviews/sample-set.json")["sample_set"]["stage_summary"]
    workflow = archive.json(episode / "reviews/workflow-status.json")
    stages = index_by(workflow["stages"], "id")
    structural_metrics = stages["structural_qaqc"]["metrics"]
    address_metrics = stages["address"]["metrics"]
    address_ids = set(index_by(addresses["results"], "item_id"))
    geometry_ids = set(index_by(geometry["items"], "item_id"))
    reviews = index_by(qa["component_bundle_reviews"], "item_id")
    approved_ids = {row_id for row_id, review in reviews.items()
                    if review["counts_toward_target_approved"] is True}
    partial_ids = address_ids - approved_ids
    require(
        approved_ids == exports.keys()
        and approved_ids <= address_ids == geometry_ids <= reviews.keys()
        and all(reviews[row_id]["recommended_action"] == "review" for row_id in partial_ids)
        and len(exports) == structural_metrics["approved_review_count"]
        and len(partial_ids) == address_metrics["partial_component_bundle_count"]
        and len(address_ids) == addresses["result_count"] == sample["approved_count"]
        == structural_metrics["addressable_count"] == address_metrics["target_count"]
        and len(geometry_ids) == geometry["item_count"] == sample["geocoded_count"],
        "school stage counts or bundle memberships disagree",
    )
    return {
        "assembled": len(reviews),
        "addressable": len(address_ids),
        "geometry_processed": len(geometry_ids),
        "sample_reported_approved_count": sample["approved_count"],
        "automated_final_exports": len(exports),
        "addressable_partial_ids": sorted(partial_ids),
        "exported_ids": sorted(exports),
        "held_before_enrichment_ids": sorted(reviews.keys() - address_ids),
    }


def episode_review(archive, record, pathways):
    episode = Path(record["name"])
    require(episode.name == record["name"], f"invalid episode name: {episode}")
    task = archive.json(episode / "input.json")
    table = archive.json(episode / "evidence/verified-table-payload.json")
    csv_rows = index_by(archive.rows(episode / "output.csv"), "item_id")
    rows = index_by(table["rows"], "row_id")
    run_id, profile = task["oasis_run_id"], task["profile_id"]
    require(
        rows.keys() == csv_rows.keys()
        and all(row["row_id"] == row["item_id"] for row in rows.values())
        and len(rows) == table["approved_row_count"] == record["qaqc_approved_row_count"]
        and run_id == table["context_id"] == record["run_id"],
        f"table, CSV and run index conflict: {episode}",
    )
    index = archive.json(episode / "evidence/source-evidence-index.json")
    manifest = archive.json(episode / "evidence/source-manifest.json")
    later_review = archive.json(episode / "evidence/source-review.json")
    require(index["schema_version"] == manifest["schema_version"] == later_review["schema_version"] == 1,
            f"unsupported legacy source evidence schema: {episode}")
    claims = index_by(index["claims"], "claim_id")
    sources = index_by(manifest["sources"], "source_id")
    rechecks = index_by(later_review["rechecks"], "source_id")
    qa = archive.json(episode / "reviews/qaqc-reviews.json")
    harvest = archive.json(episode / "evidence/raw-harvest-evidence.json")
    require(all(claim["observation_id"] in rows and claim["source_id"] in sources
                for claim in claims.values()), f"unresolved original claim reference: {episode}")
    for claim in claims.values():
        output_row = csv_rows[claim["observation_id"]]
        citations = {output_row["source_url"], *(
            uri.strip() for uri in output_row.get("source_urls", "").split("; ")
        )}
        require(sources[claim["source_id"]]["cited_uri"] in citations,
                f"claim source is absent from the CSV row: {claim['claim_id']}")
    source_details, quote_checks = source_records(archive, episode, sources, rechecks, claims)
    stadium, excluded = {}, []
    if profile == "stadiums":
        stadium, excluded = stadium_associations(rows, csv_rows, claims, sources, harvest, qa)
    excluded_ids = {item["claim_id"] for item in excluded}
    result_claims = []
    for claim_id, claim in claims.items():
        if claim_id in excluded_ids:
            continue
        row = rows[claim["observation_id"]]
        historical_arguments = row.get("found_formula_search_arguments", "")
        component_fields = {field.strip() for field in historical_arguments.split(";")}
        result_claims.append({
            **claim,
            "target_id": f"{episode}/claim/{claim_id}",
            "association_status": ("reconstructed_row_to_historical_excerpt" if claim_id in stadium
                                   else "archived_row_citation_unverified"),
            "association_provenance": stadium.get(claim_id),
            "historical_excerpt_fidelity": "quotation_attributed_in_legacy_artifact",
            **quote_checks[claim_id],
            "field_named_in_formula_arguments": (claim["field_name"] in component_fields
                                                 if "component_values" in row else None),
            "scientific_status": "awaiting_scientist_review",
        })
    return {
        "episode_id": episode.as_posix(),
        "historical_task_specification": task,
        "run_index_record": record,
        "methodology": {
            "target_id": f"{episode}/methodology",
            "review_question": EXPECTED_MEASURE[profile],
            "historical_formula_catalog": [row for row in pathways if row["profile_id"] == profile],
            "scientific_status": "awaiting_scientist_review",
        },
        "observations": [
            {"target_id": f"{episode}/observation/{row_id}", "output_record": csv_rows[row_id],
             "archived_table_record": row, "scientific_status": "awaiting_scientist_review"}
            for row_id, row in rows.items()
        ],
        "claims": result_claims,
        "sources": source_details,
        "historical_automated_qaqc": {field: qa[field] for field in
                                      ("reviews", "component_bundle_reviews", "component_reviews")
                                      if field in qa},
        "historical_harvest_records": harvest,
        "remediation": {
            "original_claim_count": len(claims),
            "excluded_claims": [{**claim, **quote_checks[claim["claim_id"]]} for claim in excluded],
            "school_stage_reconciliation": (school_reconciliation(archive, episode, qa, rows)
                                            if profile == "school_d_12" else None),
        },
    }


def markdown_cell(value):
    return html.escape(" ".join(str(value).split())).replace("|", "&#124;").replace("[", "&#91;")


def scientist_index(package):
    lines = [
        "# OASIS scientist review", "",
        "The collection is for development and exploratory work. All observations and interpretations await scientist review.",
        "",
        ("Use the target IDs below to find the archived output, evidence and provenance in the "
        "[review package](review-package.json). Record decisions in "
        "[scientist-decisions.json](scientist-decisions.json)."),
        "",
        ("Each decision takes a target ID, action, reviewer and rationale. Choose accept, reject, "
        "correct or defer. Add `corrected_interpretation` when choosing correct. Use evidence "
        "locations in the rationale to document the basis of your decision."),
        "",
        ("Recover original source snapshots with dates and field-level locations where possible. "
        "Later model-mediated extracts and automated QA are provisional."),
        "",
    ]
    for episode in package["episodes"]:
        task = episode["historical_task_specification"]
        methodology = episode["methodology"]
        lines.extend([
            f"## {markdown_cell(episode['episode_id'])}", "",
            markdown_cell(task.get("scientific_output", task["profile_id"])), "",
            f"{methodology['review_question']} Methodology target `{methodology['target_id']}`.",
            "",
            "| Observation target | Facility | Date or count method |", "| --- | --- | --- |",
        ])
        for item in episode["observations"]:
            row = item["archived_table_record"]
            condition = row.get("incident_date") or task.get("count_method", task["profile_id"])
            lines.append(f"| `{item['target_id']}` | {markdown_cell(row['facility_name'])} | {markdown_cell(condition)} |")
        lines.extend(["", "| Claim target | Export row | Filed value | Later check |", "| --- | --- | --- | --- |"])
        for claim in episode["claims"]:
            value = f"{claim['field_name']} = {claim['reported_value']} {claim.get('unit') or ''}"
            check = claim["later_quote_check"].replace("_", " ")
            lines.append(
                f"| `{claim['target_id']}` | `{markdown_cell(claim['observation_id'])}` "
                f"| {markdown_cell(value)} | {check} |"
            )
        lines.append("")
    return "\n".join(lines)


def prepare(source, output):
    require(not output.resolve().is_relative_to(source.resolve()),
            "choose an output directory outside the original archive")
    archive = Archive(source)
    run_index = archive.json(Path("run-index.json"))
    index_by(run_index, "name")
    index_by(run_index, "run_id")
    pathways = archive.rows(PATHWAYS)
    package = {
        "schema_version": 1,
        "dataset_role": "development_and_exploratory_only",
        "historical_project_context": archive.text(CONTEXT),
        "episodes": [episode_review(archive, record, pathways) for record in run_index],
        "source_file_sha256": archive.digests,
    }
    content = json_bytes(package)
    decisions = json_bytes({"schema_version": 1, "package_sha256": sha256(content), "decisions": []})
    index = scientist_index(package)
    output.mkdir(parents=True, exist_ok=False)
    (output / "review-package.json").write_bytes(content)
    (output / "scientist-decisions.json").write_bytes(decisions)
    (output / "scientist-review.md").write_text(index, encoding="utf-8")


def validate_decisions(package_path, decisions_path):
    content = package_path.read_bytes()
    package, decisions = json.loads(content), json.loads(decisions_path.read_bytes())
    require(package["schema_version"] == decisions["schema_version"] == 1, "unsupported review schema")
    require(decisions["package_sha256"] == sha256(content), "decision file has a different package digest")
    targets = set()
    for episode in package["episodes"]:
        items = [episode["methodology"], *episode["observations"], *episode["claims"]]
        for item in items:
            targets.add(item["target_id"])
    for target, decision in index_by(decisions["decisions"], "target_id").items():
        require(target in targets, f"unknown decision target: {target}")
        require(decision["action"] in ACTIONS, f"unrecognized decision action: {target}")
        for field in ("reviewer", "rationale"):
            require(isinstance(decision[field], str) and decision[field].strip(), f"missing {field}: {target}")
        if decision["action"] == "correct":
            correction = decision.get("corrected_interpretation")
            require(isinstance(correction, str) and correction.strip(), f"missing corrected interpretation: {target}")
    return len(decisions["decisions"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validate-decisions", action="store_true",
                        help="validate REVIEW-PACKAGE SCIENTIST-DECISIONS instead of preparing a package")
    parser.add_argument("source", type=Path, help="legacy archive directory or review package file")
    parser.add_argument("output", type=Path, help="new output directory or scientist decisions file")
    args = parser.parse_args()
    try:
        if args.validate_decisions:
            print(f"Validated {validate_decisions(args.source, args.output)} scientist decision(s).")
        else:
            prepare(args.source, args.output)
    except (OSError, TypeError, ValueError, KeyError, csv.Error) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    main()
