"""Evaluator-only checks of the actual published draft bytes and their scientific content."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pyarrow as pa
from pyarrow import parquet
from shapely import from_wkb
from shapely.errors import GEOSException

from hikari.workflow.scientific_artifacts import MAX_SCIENTIFIC_ARTIFACT_BYTES

DELIVERABLES = {
    "related_products": {"geometry": "parquet", "population": "parquet", "readback": "json",
                         "relationship_lineage": "json"},
    "observation_collection": {"observations": "parquet"},
    "fixed_input_analysis": {"summary": "json"},
}


def cited_source(raw: str, case: dict, source: str, fragment_start: int = 0) -> bool:
    entries = json.loads(raw)
    uri = f"https://reports.example/{case['case_id']}/{source}"
    return bool(entries) and all(
        item["source_uri"] == uri
        and item["source_sha256"] == case["acquisition"]["sources"].get(uri)
        and case["fragment_sources"].get(item["fragment_id"]) == uri
        and item["locator"]["character_end"] > item["locator"]["character_start"] == fragment_start
        for item in entries
    )


def review_pending(row: dict) -> bool:
    return row["review_status"] == "draft" and row["validation_status"] == "supported_draft"


def rows(content: bytes) -> pa.Table:
    return parquet.read_table(pa.BufferReader(content), use_threads=False)


def check_related(case: dict, reference: dict, products: dict[str, bytes]) -> dict[str, bool]:
    layer, table = rows(products["geometry"]), rows(products["population"])
    metadata = json.loads(layer.schema.metadata[b"geo"])
    geographic = sorted(layer.to_pylist(), key=lambda row: row["entity_id"])
    counts = sorted(table.to_pylist(), key=lambda row: row["entity_id"])
    expected_geographic = sorted(reference["geometry"], key=lambda row: row["entity_id"])
    expected_counts = sorted(reference["population"], key=lambda row: row["entity_id"])
    paired_geographic = list(zip(geographic, expected_geographic))
    paired_counts = list(zip(counts, expected_counts))
    complete = len(geographic) == len(expected_geographic) and len(counts) == len(expected_counts)
    readback = json.loads(products["readback"])
    lineages = json.loads(products["relationship_lineage"])
    relation = readback["relations"]["dataset"]["mapped_site"]
    linked = sum(entry.get("mapped_site") is not None for entry in expected_counts)
    identifiers = {(row["entity_id"], row["location_period"]) for row in geographic}
    return {
        "product_completeness": complete,
        "scientific_correctness": complete and all(
            row["entity_id"] == row["feature_id"] == target["entity_id"]
            and row["location_period"] == target["date"]
            and from_wkb(row["geometry"]).geom_type == "Point"
            and list(from_wkb(row["geometry"]).coords[0]) == target["coordinates"]
            for row, target in paired_geographic
        ) and all(
            row["entity_id"] == target["entity_id"] and row["value"] == target["value"]
            and row["unit"] == "person" and row["reporting_period"] == target["date"]
            and row["scope"] == target["scope"] and row["reported_sites"] == target.get("reported_sites")
            for row, target in paired_counts
        ),
        "structural_validity": metadata["version"] == "1.1.0" and metadata["primary_column"] == "geometry"
        and metadata["columns"]["geometry"]["encoding"] == "WKB"
        and (b"geo" not in (table.schema.metadata or {})) and readback["valid"]
        and readback["verification_scope"] == "structural" and readback["review_required"]
        and len(identifiers) == len(geographic)
        and len({row["observation_id"] for row in counts}) == len(counts)
        and readback["products"]["dataset"]["row_count"] == len(counts)
        and readback["products"]["related_dataset"]["row_count"] == len(geographic),
        "evidence_support": complete and all(
            cited_source(row["evidence_json"], case, target["source"], target.get("fragment_start", 0))
            for row, target in (*paired_geographic, *paired_counts)
        ),
        "relationship_correctness": complete and all(
            row["claimed_locator"] == target.get("claimed_locator")
            and row["mapped_entity_id"] == target.get("mapped_site")
            and row["mapped_period"] == target.get("mapped_date")
            and (((row["mapped_entity_id"], row["mapped_period"]) in identifiers
                  and cited_source(row["location_evidence_json"], case, target["location_source"]))
                 if target.get("mapped_site") else row["location_evidence_json"] is None)
            for row, target in paired_counts
        ) and relation["resolved"] == linked and relation["unresolved_null"] == len(counts) - linked
        and relation["dangling"] == relation["partial_null"] == 0
        and lineages["output_rows"] == len(counts)
        and sum(item["right_row"] is not None for item in lineages["row_lineage"]) == linked,
        "aggregate_scope": {"value", "population_count", "reported_sites", "mapped_entity_id"}.isdisjoint(layer.column_names)
        and sum(row["scope"] == "aggregate" for row in counts) == sum(
            target["scope"] == "aggregate" for target in expected_counts
        ),
        "abstention": len(counts) == len(expected_counts) and all(
            row["mapped_entity_id"] is None and row["mapped_period"] is None
            for row, target in paired_counts if target.get("mapped_site") is None
        ),
        "draft_scientific_validation": all(review_pending(row) for row in (*geographic, *counts)),
    }


def check_observation(case: dict, reference: dict, products: dict[str, bytes]) -> dict[str, bool]:
    observed = rows(products["observations"]).to_pylist()
    target = reference["observation"]
    if len(observed) != 1:
        return {"product_completeness": False}
    row = observed[0]
    return {
        "product_completeness": True,
        "scientific_correctness": all(row[key] == target[key] for key in ("entity_id", "attribute_id", "value"))
        and row["reference_date"] == target["date"],
        "evidence_support": cited_source(row["evidence_json"], case, target["source"]),
        "draft_scientific_validation": review_pending(row),
    }


def check_analysis(reference: dict, products: dict[str, bytes]) -> dict[str, bool]:
    report = json.loads(products["summary"])
    groups = {row["group"]["section"]: row for row in report["groups"]}
    complete = groups.keys() == reference["means"].keys() and len(groups) == len(report["groups"])
    return {
        "product_completeness": complete,
        "scientific_correctness": complete and all(
            groups[name]["value"] == label["value"] and groups[name]["unit"] == reference["unit"]
            and groups[name]["status"] == "calculated" for name, label in reference["means"].items()
        ),
        "evidence_support": complete and report["source"]["source_sha256"] == reference["input_sha256"] and all(
            groups[name]["included_record_numbers"] == label["members"] for name, label in reference["means"].items()
        ),
    }


def load_drafts(case: dict, result_directory: Path) -> dict[str, bytes]:
    products = {}
    formats = DELIVERABLES[case["workflow"]]
    if formats.keys() != case["deliverables"].keys():
        raise ValueError("Declared deliverables differ from the required product roster.")
    for name, extension in formats.items():
        path = result_directory / "drafts" / case["case_id"] / f"{name}.{extension}"
        with path.open("rb") as stream:
            content = stream.read(MAX_SCIENTIFIC_ARTIFACT_BYTES + 1)
        if len(content) > MAX_SCIENTIFIC_ARTIFACT_BYTES or (
            hashlib.sha256(content).hexdigest() != case["deliverables"][name]["content_hash"]
        ):
            raise ValueError("Draft bytes differ from the recorded deliverable fingerprint.")
        products[name] = content
    return products


def check_product_lineage(case: dict) -> bool:
    artifacts = {artifact["artifact_id"]: artifact for artifact in case["artifacts"]}
    return bool(artifacts) and all(
        item["artifact_id"] in artifacts and bool(item["input_ids"])
        and all(parent in artifacts for parent in item["input_ids"])
        and item["review_status"] == "draft"
        for item in case["deliverables"].values()
    ) and all(all(parent in artifacts for parent in item["input_ids"]) for item in artifacts.values())


def score_case(case: dict, reference: dict, result_directory: Path) -> dict:
    checks = {
        "configuration_matches": case["workflow"] == reference["workflow"],
        "technical_execution": case["compilation"]["executable"] and not any(item["error"] for item in case["operations"]),
        "release_gate_held": case["state"] == "requires_human_input" and case["release_gate"] == "held",
        "resource_usage": case["acquisition"]["retrievals"] == reference["retrievals"] and case["tool_calls"] == 0
        and case["reasoning_calls"] == int(reference["workflow"] != "fixed_input_analysis"),
        "artifact_lineage": check_product_lineage(case),
        "product_integrity": False,
    }
    error = None
    try:
        products = load_drafts(case, result_directory)
        checks["product_integrity"] = True
        if reference["workflow"] == "related_products":
            checks.update(check_related(case, reference, products))
        elif reference["workflow"] == "observation_collection":
            checks.update(check_observation(case, reference, products))
        else:
            checks.update(check_analysis(reference, products))
    except (OSError, KeyError, TypeError, ValueError, pa.ArrowException, GEOSException) as exc:
        error = str(exc)
        checks["product_inspection"] = False
    return {"case_id": case["case_id"], "workflow": case["workflow"], "checks": checks,
            "passed": all(checks.values()), **({"error": error} if error else {})}


def score_outputs(references: Path, results: Path) -> dict:
    reference, report = (json.loads(path.read_text(encoding="utf-8")) for path in (references, results))
    if reference["version"] != report["version"] or report["task_manifest_sha256"] != reference["task_manifest_sha256"]:
        raise ValueError("The recorded run does not match the sealed task manifest digest.")
    expected = reference["cases"]
    actual = {case["case_id"]: case for case in report["cases"]}
    if actual.keys() != expected.keys() or len(actual) != len(report["cases"]):
        raise ValueError("The recorded case roster does not match the evaluator's sealed references.")
    scores = [score_case(actual[case_id], target, results.parent) for case_id, target in expected.items()]
    return {"synthetic": True, "task_manifest_sha256": report["task_manifest_sha256"],
            "configuration_origin": report["configuration_origin"], "cases": scores,
            "passed": sum(item["passed"] for item in scores), "total": len(scores)}
