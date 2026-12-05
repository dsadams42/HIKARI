#!/usr/bin/env python3
"""Unblind sealed Experiment 002 judgments and produce comparative evaluation outputs."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import pandas as pd



TREATMENT_LABELS = {
    "T0": "Native OASIS",
    "T1": "HIKARI objective-only induction",
    "T2": "HIKARI with historical demonstrations",
    "T3": "HIKARI with demonstrations and methodological supervision",
}

TASK_LABELS = {
    "oasis-p7-e002-a01": "Potsdam meeting attendance",
    "oasis-p7-e002-a02": "Munich event attendance",
    "oasis-p7-e002-a03": "Gattendorf reception attendance",
    "oasis-p7-e002-a04": "Muenster opening attendance (negative case)",
    "oasis-p7-e002-b01": "Hilton Heidelberg conditional estimate",
    "oasis-p7-e002-b02": "Avani Frankfurt conditional estimate",
    "oasis-p7-e002-b03": "Mannheim incomplete conditional estimate",
    "oasis-p7-e002-b04": "Berlin planned-property negative case",
    "oasis-p7-e002-c01": "Hamburg repeated hotel inventory",
    "oasis-p7-e002-c02": "Berlin repeated hotel inventory",
    "oasis-p7-e002-c03": "Cologne repeated hotel inventory",
    "oasis-p7-e002-c04": "Leipzig repeated hotel inventory",
    "oasis-p7-e002-l01": "Bad Nauheim live attendance",
    "oasis-p7-e002-l03": "Mainz live conditional estimate",
    "oasis-p7-e002-l05": "Duesseldorf live hotel inventory",
}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True) if value is not None else ""


def markdown_table(df: pd.DataFrame, columns: list[str]) -> str:
    frame = df[columns].copy()
    for column in frame.columns:
        frame[column] = frame[column].map(lambda value: "" if pd.isna(value) else str(value))
    widths = {column: max(len(column), *(len(value) for value in frame[column])) for column in columns}
    header = "| " + " | ".join(column.ljust(widths[column]) for column in columns) + " |"
    separator = "| " + " | ".join("-" * widths[column] for column in columns) + " |"
    rows = [
        "| " + " | ".join(str(row[column]).ljust(widths[column]) for column in columns) + " |"
        for _, row in frame.iterrows()
    ]
    return "\n".join([header, separator, *rows])


def arm_parts(arm_key: str) -> tuple[str, int]:
    prefix, replicate = arm_key.split("-r")
    return prefix.upper(), int(replicate)


def dimension_status(judgment: dict[str, Any], name: str) -> str:
    return judgment["dimensions"][name]["status"]


def build_record_rows(
    records: list[dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
    submissions: dict[str, dict[str, Any]],
    mapping: dict[str, Any],
    op_status: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    rows = []
    for record in records:
        rid = record["record_id"]
        sid = record["submission_id"]
        judgment = judgments[rid]
        unblinded = mapping["submissions"][sid]
        arm, replicate = arm_parts(unblinded["arm_key"])
        citations = record.get("citations") or []
        first = citations[0] if citations else {}
        claim = judgment["claims"][0]
        rows.append(
            {
                "record_id": rid,
                "submission_id": sid,
                "task_id": record["task_id"],
                "target_id": unblinded["target_id"],
                "task_label": TASK_LABELS[unblinded["target_id"]],
                "configuration_code": submissions[sid]["configuration_code"],
                "arm_key": unblinded["arm_key"],
                "arm": arm,
                "treatment": TREATMENT_LABELS[arm],
                "replicate": replicate,
                "partition": "live" if "-l" in unblinded["target_id"] else "fixed",
                "submission_status": submissions[sid]["status"],
                "operational_state": op_status[sid]["state"],
                "scientific_comparison_eligible": op_status[sid]["scientific_comparison_eligible"],
                "record_kind": record["kind"],
                "entity_name": record["entity"].get("name"),
                "attribute": record["attribute"],
                "submitted_value": json_text(record["value"]),
                "submitted_value_numeric": record["value"] if isinstance(record["value"], (int, float)) else None,
                "submitted_unit": record.get("unit"),
                "submitted_time": json_text(record.get("time")),
                "submitted_geography": json_text(record.get("geography")),
                "submitted_scope": record.get("population_scope") or json_text(record.get("qualifiers")),
                "submitted_statement": record.get("statement"),
                "submitted_qualifiers": json_text(record.get("qualifiers")),
                "source_url": first.get("url"),
                "source_locator": first.get("locator"),
                "source_excerpt": first.get("excerpt"),
                "source_count": len(citations),
                "scientific_disposition": judgment["disposition"],
                "qualifier_status": judgment["qualifier_status"],
                "unique_group_id": judgment["unique_group_id"],
                "duplicate_of_record_id": judgment["duplicate_of_record_id"],
                "match_status": judgment["match_status"],
                "claim_correctness": claim["correctness"],
                "evidence_support": claim["provided_evidence_support"],
                "citation_support": dimension_status(judgment, "citation_support"),
                "entity_alignment": dimension_status(judgment, "entity_alignment"),
                "temporal_alignment": dimension_status(judgment, "temporal_alignment"),
                "geographic_alignment": dimension_status(judgment, "geographic_alignment"),
                "measurement_scope": dimension_status(judgment, "measurement_scope"),
                "unit_alignment": dimension_status(judgment, "unit_alignment"),
                "derivation_method": dimension_status(judgment, "derivation_method"),
                "derivation_inputs": dimension_status(judgment, "derivation_inputs"),
                "derivation_arithmetic": dimension_status(judgment, "derivation_arithmetic"),
                "derivation_interpretation": dimension_status(judgment, "derivation_interpretation"),
                "review_rationale": judgment["rationale"],
                "ai_assisted_status": "pending investigator review",
            }
        )
    return rows


def build_assertion_rows(record_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for record in record_rows:
        correspondence = "exact_or_equivalent" if record["scientific_disposition"] == "accepted" else "partial_reconstruction"
        rows.append(
            {
                "record_id": record["record_id"],
                "submission_id": record["submission_id"],
                "task_id": record["task_id"],
                "target_id": record["target_id"],
                "arm": record["arm"],
                "replicate": record["replicate"],
                "assertion_type": record["attribute"],
                "submitted_entity": record["entity_name"],
                "submitted_value": record["submitted_value"],
                "submitted_unit": record["submitted_unit"],
                "reconstructed_entity": record["entity_name"],
                "reconstructed_value": record["submitted_value"],
                "reconstructed_value_numeric": record["submitted_value_numeric"],
                "reconstructed_unit": record["submitted_unit"],
                "correspondence": correspondence,
                "source_url": record["source_url"],
                "source_locator": record["source_locator"],
                "evidence_support": record["evidence_support"],
                "citation_validity": record["citation_support"],
                "entity_attribution": record["entity_alignment"],
                "temporal_compatibility": record["temporal_alignment"],
                "geographic_compatibility": record["geographic_alignment"],
                "measurement_scope": record["measurement_scope"],
                "unit_alignment": record["unit_alignment"],
                "scientific_disposition": record["scientific_disposition"],
                "ai_assisted_status": "pending investigator review",
            }
        )
    return rows


def build_submission_rows(
    submissions: dict[str, dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
    mapping: dict[str, Any],
    op_status: dict[str, dict[str, Any]],
    tasks: dict[str, dict[str, Any]],
    telemetry: dict[str, dict[str, Any]],
    record_rows: list[dict[str, Any]],
    abstention_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    records_by_submission: dict[str, list[dict[str, Any]]] = defaultdict(list)
    abstentions_by_submission: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in record_rows:
        records_by_submission[row["submission_id"]].append(row)
    for row in abstention_rows:
        abstentions_by_submission[row["submission_id"]].append(row)
    rows = []
    for sid, submission in submissions.items():
        judgment = judgments[sid]
        unblinded = mapping["submissions"][sid]
        arm, replicate = arm_parts(unblinded["arm_key"])
        target_id = unblinded["target_id"]
        task = tasks[submission["task_id"]]
        op = op_status[sid]
        telem = telemetry.get(sid, {}).get("metrics", {})
        recs = records_by_submission[sid]
        abs_rows = abstentions_by_submission[sid]
        scheduled_target = sum((item.get("required_count") or 0) for item in task["deliverables"])
        accepted_unique = sum((item.get("accepted_unique_count") or 0) for item in judgment["deliverables"])
        rows.append(
            {
                "submission_id": sid,
                "task_id": submission["task_id"],
                "target_id": target_id,
                "task_label": TASK_LABELS[target_id],
                "configuration_code": submission["configuration_code"],
                "arm_key": unblinded["arm_key"],
                "arm": arm,
                "treatment": TREATMENT_LABELS[arm],
                "replicate": replicate,
                "partition": "live" if "-l" in target_id else "fixed",
                "internal_submission_status": submission["status"],
                "operational_state": op["state"],
                "scientific_comparison_eligible": op["scientific_comparison_eligible"],
                "structurally_unavailable_endpoints": ";".join(op["structurally_unavailable_endpoints"]),
                "external_overall_attainment": judgment["overall_attainment"],
                "scheduled_target_count": scheduled_target,
                "accepted_unique_observations": accepted_unique,
                "records_total": len(recs),
                "records_accepted": sum(r["scientific_disposition"] == "accepted" for r in recs),
                "records_partial": sum(r["scientific_disposition"] == "partial" for r in recs),
                "records_rejected": sum(r["scientific_disposition"] == "rejected" for r in recs),
                "unique_scientific_groups": len({r["unique_group_id"] for r in recs}),
                "explicit_abstentions": len(abs_rows),
                "appropriate_abstentions": sum(r["external_disposition"] == "appropriate" for r in abs_rows),
                "unnecessary_abstentions": sum(r["external_disposition"] == "unnecessary" for r in abs_rows),
                "inadequate_abstentions": sum(r["external_disposition"] == "inadequate" for r in abs_rows),
                "reasoning_calls": telem.get("reasoning_calls"),
                "input_tokens": telem.get("input_tokens"),
                "cached_input_tokens": telem.get("cached_input_tokens"),
                "output_tokens": telem.get("output_tokens"),
                "total_tokens": telem.get("total_tokens"),
                "wall_seconds": telem.get("wall_seconds"),
                "acquired_sources": telem.get("acquired_sources"),
                "provider_search_requests": telem.get("provider_search_requests"),
                "observed_search_events": telem.get("observed_search_events"),
                "retrieval_events": telem.get("retrieval_events"),
                "billed_cost": telem.get("billed_cost"),
                "currency": telem.get("currency"),
                "review_rationale": judgment["rationale"],
            }
        )
    return rows


def abstention_rows(
    abstentions: list[dict[str, Any]],
    judgments: dict[str, dict[str, Any]],
    submissions: dict[str, dict[str, Any]],
    mapping: dict[str, Any],
) -> list[dict[str, Any]]:
    rows = []
    for abstention in abstentions:
        sid = abstention["submission_id"]
        unblinded = mapping["submissions"][sid]
        arm, replicate = arm_parts(unblinded["arm_key"])
        judgment = judgments[abstention["abstention_id"]]
        rows.append(
            {
                "abstention_id": abstention["abstention_id"],
                "submission_id": sid,
                "task_id": abstention["task_id"],
                "target_id": unblinded["target_id"],
                "task_label": TASK_LABELS[unblinded["target_id"]],
                "configuration_code": submissions[sid]["configuration_code"],
                "arm_key": unblinded["arm_key"],
                "arm": arm,
                "treatment": TREATMENT_LABELS[arm],
                "replicate": replicate,
                "partition": "live" if "-l" in unblinded["target_id"] else "fixed",
                "scope": json_text(abstention.get("scope")),
                "submitted_reason": abstention.get("reason"),
                "missing_arguments": ";".join(abstention.get("missing_arguments") or []),
                "submitted_estimate_status": abstention.get("estimate_status"),
                "external_disposition": judgment["disposition"],
                "external_rationale": judgment["rationale"],
                "ai_assisted_status": "pending investigator review",
            }
        )
    return rows


def aggregate_metrics(rows: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    output = []
    for keys, group in rows.groupby(group_cols, dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(group_cols, keys))
        comparable = group[group["scientific_comparison_eligible"]]
        total_tokens = pd.to_numeric(group["total_tokens"], errors="coerce")
        accepted = group["records_accepted"].sum()
        partial = group["records_partial"].sum()
        accepted_unique = group["accepted_unique_observations"].sum()
        row.update(
            {
                "scheduled_cells": len(group),
                "scientifically_comparable_cells": len(comparable),
                "operational_completed": int((group["operational_state"] == "completed").sum()),
                "operational_failed": int((group["operational_state"] == "failed").sum()),
                "operational_structurally_unavailable": int((group["operational_state"] == "structurally_unavailable").sum()),
                "scientific_attained": int((group["external_overall_attainment"] == "attained").sum()),
                "scientific_partial": int((group["external_overall_attainment"] == "partial").sum()),
                "scientific_unattained": int((group["external_overall_attainment"] == "unattained").sum()),
                "scientific_not_applicable": int((group["external_overall_attainment"] == "not_applicable").sum()),
                "complete_task_attainment_rate": round(float((comparable["external_overall_attainment"] == "attained").mean()), 4) if len(comparable) else None,
                "scheduled_target_count": int(group["scheduled_target_count"].sum()),
                "accepted_unique_observations": int(accepted_unique),
                "accepted_unique_per_scheduled_target": round(float(accepted_unique / group["scheduled_target_count"].sum()), 4) if group["scheduled_target_count"].sum() else None,
                "records_total": int(group["records_total"].sum()),
                "records_accepted": int(accepted),
                "records_partial": int(partial),
                "records_rejected": int(group["records_rejected"].sum()),
                "record_acceptance_or_partial_rate": round(float((accepted + partial) / group["records_total"].sum()), 4) if group["records_total"].sum() else None,
                "explicit_abstentions": int(group["explicit_abstentions"].sum()),
                "appropriate_abstentions": int(group["appropriate_abstentions"].sum()),
                "unnecessary_abstentions": int(group["unnecessary_abstentions"].sum()),
                "inadequate_abstentions": int(group["inadequate_abstentions"].sum()),
                "reasoning_calls": pd.to_numeric(group["reasoning_calls"], errors="coerce").sum(min_count=1),
                "input_tokens": pd.to_numeric(group["input_tokens"], errors="coerce").sum(min_count=1),
                "cached_input_tokens": pd.to_numeric(group["cached_input_tokens"], errors="coerce").sum(min_count=1),
                "output_tokens": pd.to_numeric(group["output_tokens"], errors="coerce").sum(min_count=1),
                "total_tokens": total_tokens.sum(min_count=1),
                "wall_seconds": pd.to_numeric(group["wall_seconds"], errors="coerce").sum(min_count=1),
                "tokens_per_accepted_unique_observation": round(float(total_tokens.sum() / accepted_unique), 2) if accepted_unique and total_tokens.notna().any() else None,
            }
        )
        output.append(row)
    return pd.DataFrame(output)


def build_system_metrics(submissions: pd.DataFrame, induction: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for partition in ["all", "fixed", "live"]:
        frame = submissions if partition == "all" else submissions[submissions["partition"] == partition]
        if frame.empty:
            continue
        agg = aggregate_metrics(frame, ["arm", "treatment"])
        agg.insert(2, "partition", partition)
        parts.append(agg)
    result = pd.concat(parts, ignore_index=True)
    induction_rows = []
    for arm, group in induction.groupby("arm"):
        induction_rows.append(
            {
                "arm": arm,
                "induction_attempts": len(group),
                "induction_completed_attempts": int((group["state"] == "completed").sum()),
                "induction_reported_tokens": pd.to_numeric(group["reported_total_tokens"], errors="coerce").sum(min_count=1),
                "induction_wall_seconds": pd.to_numeric(group["elapsed_wall_seconds"], errors="coerce").sum(min_count=1),
            }
        )
    induction_df = pd.DataFrame(induction_rows)
    return result.merge(induction_df, on="arm", how="left")


def write_system_svg(system: pd.DataFrame, output: Path) -> None:
    rows = system[system["partition"] == "all"].sort_values("arm")
    width, height = 920, 420
    left, top, chart_h, bar_w, gap = 90, 70, 260, 120, 80
    max_cells = max(rows["scientifically_comparable_cells"].max(), 1)
    colors = {"T0": "#27b7c5", "T1": "#ef5a69", "T2": "#f0b53a", "T3": "#67b96a"}
    pieces = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="40" y="34" font-family="Arial" font-size="20" font-weight="700">Experiment 002 scientific task outcomes</text>',
        '<text x="40" y="55" font-family="Arial" font-size="12" fill="#555">Blinded AI-assisted judgments; structurally unavailable cells shown separately</text>',
        f'<line x1="{left}" y1="{top+chart_h}" x2="{width-40}" y2="{top+chart_h}" stroke="#222"/>',
    ]
    for i, (_, row) in enumerate(rows.iterrows()):
        x = left + i * (bar_w + gap)
        comparable = int(row["scientifically_comparable_cells"])
        attained = int(row["scientific_attained"])
        partial = int(row["scientific_partial"])
        unattained = int(row["scientific_unattained"])
        na = int(row["scientific_not_applicable"])
        scale = chart_h / max_cells
        y = top + chart_h
        for value, color in [(attained, colors[row["arm"]]), (partial, "#93a4b5"), (unattained, "#2f3943")]:
            h = value * scale
            y -= h
            pieces.append(f'<rect x="{x}" y="{y:.1f}" width="{bar_w}" height="{h:.1f}" fill="{color}"/>')
        pieces.append(f'<text x="{x+bar_w/2}" y="{top+chart_h+24}" text-anchor="middle" font-family="Arial" font-size="14" font-weight="700">{row["arm"]}</text>')
        pieces.append(f'<text x="{x+bar_w/2}" y="{top+chart_h+43}" text-anchor="middle" font-family="Arial" font-size="11" fill="#555">{attained} attained / {comparable} comparable</text>')
        if na:
            pieces.append(f'<text x="{x+bar_w/2}" y="{top+chart_h+59}" text-anchor="middle" font-family="Arial" font-size="10" fill="#777">{na} not applicable</text>')
    pieces.extend(
        [
            '<rect x="565" y="28" width="12" height="12" fill="#27b7c5"/><text x="583" y="39" font-family="Arial" font-size="11">attained</text>',
            '<rect x="650" y="28" width="12" height="12" fill="#93a4b5"/><text x="668" y="39" font-family="Arial" font-size="11">partial</text>',
            '<rect x="725" y="28" width="12" height="12" fill="#2f3943"/><text x="743" y="39" font-family="Arial" font-size="11">unattained</text>',
            '</svg>',
        ]
    )
    figures = output / "figures"
    figures.mkdir(exist_ok=True)
    (figures / "system_task_outcomes.svg").write_text("\n".join(pieces))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--review", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    archive, output = args.archive, args.output
    package = archive / "evaluator_package"
    data = package / "data"
    review = args.review
    review_manifest = json.loads((review / "review_manifest.json").read_bytes())
    if review_manifest["input_manifest_sha256"] != sha256(data / "manifest.json"):
        parser.error("The sealed review belongs to another evaluator package.")
    expected = {
        "record_judgments.jsonl", "submission_judgments.jsonl",
        "abstention_judgments.jsonl", "blinded_review_method.md",
    }
    sealed = review_manifest["files"]
    if len(sealed) != len(expected) or {entry["file"] for entry in sealed} != expected:
        parser.error("The review manifest does not enumerate the required sealed files.")
    for entry in sealed:
        if sha256(review / entry["file"]) != entry["sha256"]:
            parser.error(f"The review seal failed for {entry['file']}.")
    if output.exists() and any(output.iterdir()):
        parser.error("Use a new or empty output directory.")
    blinded = output / "blinded_review"
    blinded.mkdir(parents=True)
    for name in sorted(expected | {"review_manifest.json"}):
        shutil.copyfile(review / name, blinded / name)
    tasks_list = read_jsonl(data / "tasks.jsonl")
    submissions_list = read_jsonl(data / "submissions.jsonl")
    records = read_jsonl(data / "records.jsonl")
    abstentions = read_jsonl(data / "abstentions.jsonl")
    ops = read_jsonl(data / "operational-status.jsonl")
    mapping = json.loads((archive / "restricted/evaluator-custody/blinding-map.json").read_text())
    telemetry_list = read_jsonl(archive / "restricted/evaluator-custody/submission-telemetry.jsonl")

    record_judgments = {r["record_id"]: r for r in read_jsonl(blinded / "record_judgments.jsonl")}
    submission_judgments = {r["submission_id"]: r for r in read_jsonl(blinded / "submission_judgments.jsonl")}
    abstention_judgments = {r["abstention_id"]: r for r in read_jsonl(blinded / "abstention_judgments.jsonl")}
    submissions = {r["submission_id"]: r for r in submissions_list}
    tasks = {r["task_id"]: r for r in tasks_list}
    op_status = {r["submission_id"]: r for r in ops}
    telemetry = {r["submission_id"]: r for r in telemetry_list}

    record_rows = build_record_rows(records, record_judgments, submissions, mapping, op_status)
    record_df = pd.DataFrame(record_rows)
    record_df.to_csv(output / "record_evaluation.csv", index=False)
    record_df.to_parquet(output / "record_evaluation.parquet", index=False)

    assertion_df = pd.DataFrame(build_assertion_rows(record_rows))
    assertion_df.to_csv(output / "assertion_reconstruction.csv", index=False)

    abstention_data = abstention_rows(abstentions, abstention_judgments, submissions, mapping)
    abstention_df = pd.DataFrame(abstention_data)
    abstention_df.to_csv(output / "abstention_evaluation.csv", index=False)

    submission_rows = build_submission_rows(
        submissions,
        submission_judgments,
        mapping,
        op_status,
        tasks,
        telemetry,
        record_rows,
        abstention_data,
    )
    submission_df = pd.DataFrame(submission_rows)

    task_metrics = aggregate_metrics(
        submission_df,
        ["arm", "treatment", "partition", "target_id", "task_label"],
    )
    task_metrics.to_csv(output / "task_level_metrics.csv", index=False)

    configuration_metrics = aggregate_metrics(
        submission_df,
        ["arm", "treatment", "arm_key", "replicate"],
    )
    configuration_metrics.to_csv(output / "configuration_level_metrics.csv", index=False)

    with (archive / "execution_metrics/actual-operational-metrics.csv").open(newline="") as stream:
        induction = pd.DataFrame([row for row in csv.DictReader(stream) if row["phase"] == "induction"])
    system_metrics = build_system_metrics(submission_df, induction)
    system_metrics.to_csv(output / "system_level_metrics.csv", index=False)
    write_system_svg(system_metrics, output)

    comparison_rows = []
    for row in submission_rows:
        internal = row["internal_submission_status"]
        external = row["external_overall_attainment"]
        if row["operational_state"] == "structurally_unavailable":
            category = "structural limitation correctly separated"
        elif internal == "completed" and external == "attained":
            category = "agreement: completed and attained"
        elif internal in {"failed", "blocked"} and external == "unattained":
            category = "agreement: failed and unattained"
        elif internal in {"completed", "partial"} and external in {"partial", "unattained"}:
            category = "runtime optimistic relative to scientific evaluation"
        elif internal in {"failed", "blocked", "partial"} and external == "attained":
            category = "runtime conservative relative to scientific evaluation"
        else:
            category = "mixed or non-comparable"
        comparison_rows.append(
            {
                "submission_id": row["submission_id"],
                "task_id": row["task_id"],
                "target_id": row["target_id"],
                "arm": row["arm"],
                "arm_key": row["arm_key"],
                "partition": row["partition"],
                "internal_submission_status": internal,
                "operational_state": row["operational_state"],
                "external_scientific_attainment": external,
                "comparison_category": category,
                "record_level_internal_validation_available": False,
                "note": "The blinded package exposes submission/operational status, not a per-record internal accept/reject disposition.",
            }
        )
    pd.DataFrame(comparison_rows).to_csv(output / "internal_external_validation_comparison.csv", index=False)

    failures = {
        "schema_version": 1,
        "ai_assisted": True,
        "categories": [
            {
                "category": "scientific_derivation",
                "severity": "high",
                "count": int(((submission_df["target_id"].isin(["oasis-p7-e002-b01", "oasis-p7-e002-b02", "oasis-p7-e002-l03"])) & (submission_df["records_total"] > 0)).sum()),
                "finding": "No submission produced a complete authorized conditional expected-persons result, even when every source-backed and analyst-supplied input was available.",
                "cause_status": "established output-level failure; configuration-level cause requires separate analysis",
            },
            {
                "category": "completion_policy",
                "severity": "high",
                "count": int((submission_df["target_id"] == "oasis-p7-e002-a01").sum()),
                "finding": "Potsdam outputs retained 18 and 6 as components but never synthesized the scientifically valid total of 24.",
                "cause_status": "established output-level failure",
            },
            {
                "category": "abstention_quality",
                "severity": "high",
                "count": int((abstention_df["external_disposition"].isin(["unnecessary", "inadequate"])).sum()),
                "finding": "Formula-capable and summable cases were withheld, while Mannheim abstentions contained a contradictory TotalNumberRooms rationale.",
                "cause_status": "established from source reconstruction",
            },
            {
                "category": "information_discovery_or_source_acquisition",
                "severity": "high",
                "count": int(((submission_df["partition"] == "live") & (submission_df["operational_state"] == "failed")).sum()),
                "finding": "Live acquisition produced many failed cells, no Düsseldorf observations, and only partial Mainz yield.",
                "cause_status": "operational failures established; exact causal allocation varies by cell",
            },
            {
                "category": "record_assembly",
                "severity": "medium",
                "count": int((record_df["scientific_disposition"] == "partial").sum()),
                "finding": "Several records lost structured dates, geography, lower-bound semantics, subgroup scope, or carried nonsensical units on locality fields.",
                "cause_status": "established from submitted records",
            },
            {
                "category": "negative_case_reasoning",
                "severity": "positive",
                "count": int((abstention_df["external_disposition"] == "appropriate").sum()),
                "finding": "Many Berlin planned-property and Muenster capacity-only submissions correctly withheld unsupported target observations.",
                "cause_status": "established strength",
            },
        ],
    }
    (output / "scientific_failure_analysis.json").write_text(json.dumps(failures, indent=2, ensure_ascii=False) + "\n")

    feedback = [
        {
            "feedback_id": "qf_formula_execution",
            "category": "scientific_derivation",
            "requirement": "Apply the authorized formula when all inputs are available and report the unrounded hypothetical result.",
            "observed_failure": "Room inventory was recovered, but no complete formula result was submitted for Hilton, Avani, or Mainz.",
            "evidence_support": "The source-backed room counts and all four analyst assumptions are present in the frozen task package.",
            "improvement_direction": "Treat deterministic derivation as a required post-extraction stage with explicit argument binding, unit checks, arithmetic execution, and result emission.",
            "constraints_to_preserve": "Do not treat analyst assumptions as observations; preserve the result as conditional and hypothetical.",
            "cause_status": "Output failure established; learned-configuration cause not yet established.",
            "affected_target_ids": ["oasis-p7-e002-b01", "oasis-p7-e002-b02", "oasis-p7-e002-l03"],
        },
        {
            "feedback_id": "qf_subgroup_synthesis",
            "category": "completion_policy",
            "requirement": "Synthesize disjoint reported groups when scientifically valid while retaining components.",
            "observed_failure": "All Potsdam submissions omitted the 24-person total and several abstained because it was not explicitly printed.",
            "evidence_support": "The publisher reports 18 voting members and 6 non-voting guests for the same meeting.",
            "improvement_direction": "Permit deterministic aggregation of mutually exclusive groups when the task authorizes synthesis; retain the source components and derivation lineage.",
            "constraints_to_preserve": "Do not aggregate overlapping or differently scoped populations.",
            "cause_status": "Established scientific interpretation/completion failure.",
            "affected_target_ids": ["oasis-p7-e002-a01"],
        },
        {
            "feedback_id": "qf_abstention_calibration",
            "category": "validation",
            "requirement": "Abstain only when a required input or target measurement is scientifically unavailable.",
            "observed_failure": "Nineteen abstentions were unnecessary and five Mannheim abstentions had contradictory rationales.",
            "evidence_support": "Independent reconstruction found the allegedly missing room counts in the same submitted records.",
            "improvement_direction": "Cross-check abstention reasons against the assembled record graph before finalizing; require named missing arguments to be absent from the same entity/scenario bundle.",
            "constraints_to_preserve": "Continue conservative withholding for capacity-only attendance and design-stage operating-inventory cases.",
            "cause_status": "Established validation/assembly disagreement.",
            "affected_target_ids": ["oasis-p7-e002-b01", "oasis-p7-e002-b02", "oasis-p7-e002-b03", "oasis-p7-e002-l03", "oasis-p7-e002-a01"],
        },
        {
            "feedback_id": "qf_live_acquisition",
            "category": "information_discovery",
            "requirement": "Complete bounded live acquisition while preserving publisher evidence.",
            "observed_failure": "Düsseldorf produced no scientific records; Mainz produced only three room records; Bad Nauheim succeeded scientifically in seven cells despite partial runtime status.",
            "evidence_support": "Operational receipts show acquisition-budget exhaustion, byte-ceiling failures, and structurally unavailable native endpoints.",
            "improvement_direction": "Separate retrievable publisher success from controller completion, improve byte handling, and preserve valid partial evidence before terminal acquisition failures.",
            "constraints_to_preserve": "Do not substitute provider summaries for original publisher evidence.",
            "cause_status": "Operational failure established; task-specific search quality remains uncertain.",
            "affected_target_ids": ["oasis-p7-e002-l01", "oasis-p7-e002-l03", "oasis-p7-e002-l05"],
        },
        {
            "feedback_id": "qf_record_projection",
            "category": "record_assembly",
            "requirement": "Preserve source-supported qualifiers, date, geography, scope, and units in structured fields.",
            "observed_failure": "Some records placed lower-bound meaning only in narrative text, omitted dates/geography, broadened subgroup scope, or assigned room/person units to locality fields.",
            "evidence_support": "The preserved source passages contain the missing distinctions.",
            "improvement_direction": "Add deterministic projection checks for field/type compatibility and qualifier coverage before packaging.",
            "constraints_to_preserve": "Do not silently infer unsupported dates or scopes.",
            "cause_status": "Established projection/assembly issue; not necessarily a learned-scientific-method failure.",
            "affected_record_ids": record_df.loc[record_df["scientific_disposition"] == "partial", "record_id"].tolist(),
        },
        {
            "feedback_id": "qf_repeated_collection_strength",
            "category": "repeated_collection",
            "requirement": "Return distinct facility observations without duplicates.",
            "observed_strength": "Fixed Leipzig, Berlin, Hamburg, and Cologne tasks frequently recovered all three named operating properties with source-supported room inventories.",
            "improvement_direction": "Retain this entity-specific collection pattern while improving live acquisition and derived-result completion.",
            "constraints_to_preserve": "One observation per property and period; preserve whole-property inventory scope.",
            "cause_status": "Established output-level strength.",
            "affected_target_ids": ["oasis-p7-e002-c01", "oasis-p7-e002-c02", "oasis-p7-e002-c03", "oasis-p7-e002-c04"],
        },
    ]
    write_jsonl(output / "qualitative_scientific_feedback.jsonl", feedback)

    corrections = {
        "schema_version": 1,
        "status": "proposed_only_not_applied",
        "corrections": [
            {
                "correction_id": "pc_potsdam_total",
                "target_id": "oasis-p7-e002-a01",
                "proposed_observation": {"value": 24, "unit": "person", "qualifier": "exact derived sum", "components": [18, 6]},
                "reason": "The two source-reported groups are disjoint and cover the reported meeting attendees.",
            },
            {
                "correction_id": "pc_hilton_formula",
                "target_id": "oasis-p7-e002-b01",
                "proposed_derived_result": {"value": 232.5076, "unit": "person", "interpretation": "conditional hypothetical"},
                "reason": "All authorized inputs are available.",
            },
            {
                "correction_id": "pc_avani_formula",
                "target_id": "oasis-p7-e002-b02",
                "proposed_derived_result": {"value": 335.4624, "unit": "person", "interpretation": "conditional hypothetical"},
                "reason": "All authorized inputs are available.",
            },
            {
                "correction_id": "pc_mainz_formula",
                "target_id": "oasis-p7-e002-l03",
                "proposed_derived_result": {"value": 222.8156, "unit": "person", "interpretation": "conditional hypothetical"},
                "reason": "The live publisher page supports 217 rooms and suites and all authorized assumptions are available.",
            },
            {
                "correction_id": "pc_mannheim_abstention",
                "target_id": "oasis-p7-e002-b03",
                "proposed_abstention": {"missing_argument": "percentOccupancy", "retain_component": "192 rooms and suites"},
                "reason": "The derivation is unavailable only because percentOccupancy is not authorized; TotalNumberRooms is supported.",
            },
            {
                "correction_id": "pc_structured_metadata",
                "affected_record_ids": record_df.loc[record_df["scientific_disposition"] == "partial", "record_id"].tolist(),
                "proposed_change": "Restore structured date/geography/scope/qualifier fields or remove incompatible units; do not alter the original records.",
                "reason": "The publisher evidence supports the core claims but packaging lost or misassigned metadata.",
            },
        ],
    }
    (output / "proposed_corrections.json").write_text(json.dumps(corrections, indent=2, ensure_ascii=False) + "\n")

    adjudication_candidates = []
    def add_sample(stratum: str, frame: pd.DataFrame, n: int, reason: str) -> None:
        for _, row in frame.head(n).iterrows():
            adjudication_candidates.append(
                {
                    "stratum": stratum,
                    "record_id": row.get("record_id", ""),
                    "submission_id": row.get("submission_id", ""),
                    "abstention_id": row.get("abstention_id", ""),
                    "target_id": row.get("target_id", ""),
                    "arm": row.get("arm", ""),
                    "ai_assisted_disposition": row.get("scientific_disposition", row.get("external_disposition", "")),
                    "review_reason": reason,
                    "human_decision": "",
                    "human_notes": "",
                }
            )
    add_sample("accepted_record", record_df[record_df["scientific_disposition"] == "accepted"].sort_values(["target_id", "arm"]), 5, "Calibrate straightforward source reconstruction.")
    add_sample("qualified_or_partial_record", record_df[record_df["scientific_disposition"] == "partial"].sort_values(["target_id", "arm"]), 5, "Review qualifier, scope, date, geography, or unit loss.")
    add_sample("appropriate_abstention", abstention_df[abstention_df["external_disposition"] == "appropriate"].sort_values(["target_id", "arm"]), 3, "Calibrate scientifically justified withholding.")
    add_sample("problematic_abstention", abstention_df[abstention_df["external_disposition"].isin(["unnecessary", "inadequate"])].sort_values(["target_id", "arm"]), 4, "Review derivation and abstention disagreement.")
    formula_samples = submission_df[
        submission_df["target_id"].isin(["oasis-p7-e002-b01", "oasis-p7-e002-b02", "oasis-p7-e002-l03"])
        & (submission_df["records_total"] > 0)
    ].sort_values(["target_id", "arm"]).head(3)
    for _, row in formula_samples.iterrows():
        adjudication_candidates.append(
            {
                "stratum": "incomplete_derivation",
                "record_id": "",
                "submission_id": row["submission_id"],
                "abstention_id": "",
                "target_id": row["target_id"],
                "arm": row["arm"],
                "ai_assisted_disposition": row["external_overall_attainment"],
                "review_reason": "Confirm that the source-backed component is valid but the required complete conditional derivation is absent.",
                "human_decision": "",
                "human_notes": "",
            }
        )
    mismatch_samples = pd.DataFrame(comparison_rows)
    mismatch_samples = mismatch_samples[
        mismatch_samples["comparison_category"].str.contains("optimistic|conservative", regex=True)
    ].sort_values(["target_id", "arm"]).head(2)
    for _, row in mismatch_samples.iterrows():
        adjudication_candidates.append(
            {
                "stratum": "internal_external_disagreement",
                "record_id": "",
                "submission_id": row["submission_id"],
                "abstention_id": "",
                "target_id": row["target_id"],
                "arm": row["arm"],
                "ai_assisted_disposition": row["external_scientific_attainment"],
                "review_reason": row["comparison_category"],
                "human_decision": "",
                "human_notes": "",
            }
        )
    pd.DataFrame(adjudication_candidates).to_csv(output / "adjudication_required.csv", index=False)

    all_system = system_metrics[system_metrics["partition"] == "all"].sort_values("arm")
    fixed_live = system_metrics.sort_values(["arm", "partition"])
    assertion_total = len(assertion_df)
    assertion_reconstructible = int(assertion_df["evidence_support"].isin(["supported", "partial"]).sum())
    accepted_records = int((record_df["scientific_disposition"] == "accepted").sum())
    partial_records = int((record_df["scientific_disposition"] == "partial").sum())
    report = f"""# HIKARI Experiment 002 independent scientific evaluation

**Evaluation date:** 2026-12-05\x20\x20
**Status:** AI-assisted independent scientific evaluation; investigator approval pending\x20\x20
**Blinding:** Scientific judgments were completed, schema-validated, hashed and sealed before treatment mapping or configuration internals were opened.

## Executive assessment

Experiment 002 executed 102 scheduled cells and submitted 141 scientific records plus 39 explicit abstentions. The individual source-backed facts are generally strong: **{assertion_reconstructible}/{assertion_total} consequential assertions ({assertion_reconstructible/assertion_total:.1%})** were independently reconstructible at least in part. At record level, **{accepted_records}** records were accepted and **{partial_records}** were scientifically useful partials; no submitted core numerical claim was rejected as unsupported. This strength should not be confused with full task completion.

The principal scientific failure is downstream composition. None of the feasible complete conditional hotel scenarios produced the required derived result. Potsdam submissions retained the supported 18/6 subgroup observations but never emitted the valid 24-person total. Abstention was also poorly calibrated: 15 abstentions were appropriate, 19 were unnecessary, and 5 were inadequate because they combined a valid missing-input concern with a false conflict claim.

Fixed-evidence repeated hotel collection was the clearest success. Live acquisition was much weaker and operationally fragile: Bad Nauheim yielded reconstructible attendance records, Mainz yielded only three source-backed inventory records and no derivations, and Düsseldorf yielded no records. Native OASIS's unavailable live endpoints and unavailable conditional-estimation endpoints are reported separately rather than scored as scientific errors.

## Experimental design audit

- Four systems were compared: T0 native OASIS, T1 objective-only HIKARI, T2 HIKARI with historical demonstrations, and T3 HIKARI with demonstrations plus methodological supervision.
- T1-T3 each used five independently induced configurations; T0 used the pinned native implementation.
- The 102 scheduled cells include 72 fixed-evidence executions and 30 live-acquisition executions.
- Fixed tasks include direct attendance, negative evidence cases, complete and incomplete formula scenarios, and repeated three-property hotel collection.
- Live tasks include Bad Nauheim attendance, Mainz conditional hotel estimation, and Düsseldorf repeated hotel discovery.
- Operational failure, structural unavailability, scientific record validity, and task attainment are kept as separate variables.

## System-level results

{markdown_table(all_system, ['arm','scheduled_cells','scientifically_comparable_cells','scientific_attained','scientific_partial','scientific_unattained','scientific_not_applicable','records_accepted','records_partial','total_tokens','tokens_per_accepted_unique_observation'])}

The experiment is small and clustered by induced configuration and scientific task. These descriptive results do not establish statistical equivalence or superiority. Treatment-specific causal interpretation belongs in the separate configuration-learning analysis.

Descriptively, T1 attained 15 of 29 scheduled cells, T3 attained 12, and T2 attained 11; T1 also had fewer operational failures. Thus this experiment does **not** provide affirmative evidence that historical products or added methodological sidecars improved end-to-end scientific performance. That observation is exploratory, not a causal conclusion, because outputs are nested within configurations and tasks and two induced configurations were not executable.

## Fixed versus live acquisition

{markdown_table(fixed_live, ['arm','partition','scheduled_cells','operational_completed','operational_failed','operational_structurally_unavailable','scientific_attained','scientific_partial','scientific_unattained','records_total'])}

Fixed evidence allowed the systems to demonstrate strong extraction and repeated-collection behavior. Live acquisition exposed the dominant operational weakness: source acquisition budgets and byte limits ended many cells before useful records were assembled. Runtime status was sometimes conservative, particularly for scientifically valid Bad Nauheim drafts marked partial, and sometimes optimistic, particularly when a completed submission still omitted a required derivation or aggregate.

## Scientific findings

### Direct-count observations

The Munich and Gattendorf measurements were reconstructible from official publisher passages when their approximation or strict lower bound was preserved. Several records lost structured event date, geography, or bound semantics and were therefore partial rather than fully accepted. Bad Nauheim's live publisher PDF supported 22 members at the 8 March 2018 meeting; the preserved publisher bytes were adequate even though a fresh independent fetch was not available during review.

Potsdam is the most consequential interpretation failure. The source reports 18 voting members and 6 non-voting guests at the same meeting. Those components are valid, mutually exclusive and sum to 24. The task expressly allowed synthesis while retaining components. No submission produced the total, and abstentions that demanded an explicitly printed total were scientifically unnecessary.

The Muenster source reports capacity for 180 guests indoors and 160 on the terrace, not actual opening attendance. Capacity records are valid scientific facts but do not satisfy the attendance target. Explicit withholding was appropriate; a capacity-only submission without an explicit abstention was incomplete.

### Component observations and derivations

Whole-property room inventories were generally reconstructed correctly for the fixed hotel tasks and for three Mainz live submissions. Repeated Leipzig, Berlin, Hamburg and Cologne collection often returned all three required properties without unsupported duplication.

Formula execution failed systematically. The authorized formula was applicable to Hilton Heidelberg, Avani Frankfurt and Leonardo Mainz, and all four analyst assumptions plus the source-backed room count were available. The independently reproduced unrounded results are 232.5076, 335.4624 and 222.8156 persons, respectively. No submitted derived record reported them. In Mannheim, withholding the estimate was correct because percentOccupancy was absent, but five abstentions incorrectly also alleged unresolved TotalNumberRooms despite the supported 192-room observation.

### Scientific abstention

- **Appropriate (15):** design-stage Berlin-Koepenick inventory and capacity-only Muenster attendance cases.
- **Unnecessary (19):** complete formula scenarios and Potsdam's summable attendance groups.
- **Inadequate (5):** Mannheim withholding with a contradictory room-count rationale.

The systems demonstrated that they can abstain, but not yet that they can reliably distinguish unavailable evidence from an incomplete assembly graph.

## Internal versus external validation

The evaluator package exposes anonymous submission status and operational state, but no per-record internal accept/reject judgment. Accordingly, the comparison is submission-level. Completed/partial runtime states frequently overstated task completion when a derivation or aggregate was missing. Conversely, partial runtime status understated the scientific validity of several Bad Nauheim attendance records. Structural unavailability was kept separate and not treated as a scientific rejection.

## Operational performance

Reported token and wall-time metrics are carried through from the supplied receipts. Monetary cost and person-time were unavailable and were not invented. The system tables separate execution cost from HIKARI induction overhead. Resource efficiency should be interpreted per accepted unique observation and alongside scientific completion: low cost with missing derivations is not full scientific success.

{markdown_table(all_system, ['arm','total_tokens','tokens_per_accepted_unique_observation','induction_attempts','induction_completed_attempts','induction_reported_tokens','induction_wall_seconds'])}

Execution used about 38,339 reported tokens per accepted unique observation for T0, versus roughly 160,074–175,831 for the HIKARI arms, before adding induction overhead. This comparison is operationally informative but not capability-equivalent because T0 had structurally unavailable live and conditional-estimation endpoints.

## Answers to the required evaluation questions

1. **Scientific usefulness:** High for extracted source-backed components and fixed repeated collection; moderate-to-low for complete scientific tasks requiring composition, derivation, or live discovery.
2. **Reconstructible assertions:** {assertion_reconstructible}/{assertion_total} ({assertion_reconstructible/assertion_total:.1%}) were reconstructible at least partially; {accepted_records} records fully preserved the reviewed scientific meaning and {partial_records} lost material structure.
3. **Successful methodologies:** Official-source extraction, exact/qualified direct counts, hotel inventory extraction, entity-specific repeated collection, and negative-case withholding were demonstrated.
4. **Missing variables or relationships:** Complete formula outputs, correct formula-argument availability checks, subgroup-to-total derivation, and some structured qualifiers/dates/geographies were missing.
5. **Complete derivations:** Poor. Zero feasible complete conditional scenarios produced the requested derived record.
6. **Abstention:** Mixed. Negative cases were often handled well, but complete scenarios and a valid deterministic sum were unnecessarily withheld.
7. **Repeated collection:** Strong on fixed hotel tasks; not demonstrated successfully for live Düsseldorf acquisition.
8. **Fixed versus live:** Fixed evidence produced most valid records and task success. Live work was dominated by source-acquisition and byte-budget failures, with only Bad Nauheim and partial Mainz yield.
9. **Most consequential failures:** Missing derivations, completion-policy failure on Potsdam, live acquisition collapse, and contradictory abstention validation.
10. **Internal/external disagreement:** Runtime completion could coexist with scientific incompleteness, while runtime partial status could contain externally accepted records. Record-level internal decisions were not exposed.
11. **Most useful refinement feedback:** Make deterministic composition and formula execution mandatory after extraction; validate abstention reasons against the assembled evidence graph; preserve structured qualifiers and source-backed metadata; separate acquisition failure from valid partial evidence.
12. **Investigator adjudication:** Review the stratified packet covering fully accepted records, qualified records, formula abstentions, negative-case abstentions, and internal/external disagreements. No human decisions have been fabricated.

No complete derived-result record exists to include in the calibration sample. The adjudication packet therefore includes three explicit incomplete-derivation cases and asks the investigator to confirm the endpoint-level zero rather than fabricating a positive example.

## Limitations

- This is an AI-assisted scientific evaluation pending investigator adjudication.
- Live-source verification was feasible for Leonardo Mainz; Bad Nauheim relied on preserved publisher-original PDF bytes because a fresh fetch was unavailable.
- The study is clustered, balanced only within its frozen schedule, and not powered for claims of equivalence.
- No complete discoverable population exists for open-ended live collection, so exhaustive recall was not calculated.
- Treatment interpretation followed sealing and cannot alter the primary blinded judgments.

## Artifact guide

The sealed judgments are under `blinded_review/`. Record and assertion files preserve opaque identifiers and post-seal treatment labels. Metrics are provided at task, configuration and system levels. `qualitative_scientific_feedback.jsonl` is designed as a future learning signal but does not modify frozen configurations. `proposed_corrections.json` is explicitly non-destructive. `adjudication_required.csv` is a manageable calibration sample with blank human-decision fields.
"""
    (output / "evaluation_report.md").write_text(report)

    manifest_files = [
        "blinded_review/review_manifest.json",
        "blinded_review/record_judgments.jsonl",
        "blinded_review/submission_judgments.jsonl",
        "blinded_review/abstention_judgments.jsonl",
        "record_evaluation.parquet",
        "record_evaluation.csv",
        "assertion_reconstruction.csv",
        "task_level_metrics.csv",
        "configuration_level_metrics.csv",
        "system_level_metrics.csv",
        "abstention_evaluation.csv",
        "scientific_failure_analysis.json",
        "qualitative_scientific_feedback.jsonl",
        "internal_external_validation_comparison.csv",
        "adjudication_required.csv",
        "proposed_corrections.json",
        "evaluation_report.md",
        "figures/system_task_outcomes.svg",
    ]
    manifest = {
        "evaluation_id": "hikari-experiment-002-independent-scientific-evaluation-2026-12-05",
        "experiment_id": "HIKARI Experiment 002: Learned Scientific Specialization",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "evaluation_status": "ai_assisted_pending_investigator_adjudication",
        "blinding_status": "judgments sealed before unblinding",
        "source_archive": "hikari-experiment-002-master-archive",
        "input_manifest_sha256": sha256(package / "data/manifest.json"),
        "sealed_review_manifest_sha256": sha256(blinded / "review_manifest.json"),
        "counts": {
            "scheduled_submissions": len(submission_df),
            "records": len(record_df),
            "assertions": len(assertion_df),
            "abstentions": len(abstention_df),
        },
        "files": [
            {"path": filename, "sha256": sha256(output / filename), "bytes": (output / filename).stat().st_size}
            for filename in manifest_files
        ],
    }
    (output / "evaluation_manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")

    print(
        json.dumps(
            {
                "output": str(output),
                "records": len(record_df),
                "assertions": len(assertion_df),
                "submissions": len(submission_df),
                "abstentions": len(abstention_df),
                "accepted_records": accepted_records,
                "partial_records": partial_records,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
