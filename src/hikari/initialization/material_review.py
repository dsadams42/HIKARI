"""Deterministic local preflight for the material used in guided onboarding."""

from __future__ import annotations

import json
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from hikari.adaptation.single_pass import _redact, _redact_text, _safe_categorical_fields, _safe_table_profile
from hikari.demonstrations.profiling import is_source_column
from hikari.demonstrations.coverage import categorical_fields, coverage_axes
from hikari.demonstrations.ingestion import (
    DemonstrationIngestionError,
    validate_historical_input,
    validate_historical_output,
)
from hikari.demonstrations.tabular_products import PRODUCT_SUFFIXES
from hikari.initialization.elicitation_models import HISTORICAL_ROLES, ISOLATED_ROLES, ResourceRecord

if TYPE_CHECKING:
    from hikari.initialization.elicitation import Elicitation
    from hikari.initialization.elicitation_models import IntakeSession


@dataclass(frozen=True)
class HistoricalPair:
    name: str
    task_input: ResourceRecord
    task_output: ResourceRecord
    output_records: int
    representative_records: int
    input_fields: dict[str, str]
    output_fields: tuple[str, ...]
    source_fields: tuple[str, ...]
    review_labels: dict[str, dict[str, int]]


@dataclass(frozen=True)
class _FormatSummary:
    output_records: int = 0
    representative_records: int = 0
    problems: tuple[tuple[str, str], ...] = ()
    input_fields: dict[str, str] = field(default_factory=dict)
    output_fields: tuple[str, ...] = ()
    source_fields: tuple[str, ...] = ()
    review_labels: dict[str, dict[str, int]] = field(default_factory=dict)


_FormatKey = tuple[Path, str, str, str, int, int, int, int]
_FORMAT_CACHE_LIMIT = 2048
_format_cache: OrderedDict[_FormatKey, _FormatSummary] = OrderedDict()
_format_cache_lock = Lock()


def _format_summary(
    engine: Elicitation, record: ResourceRecord, role: str, *, verify_bytes: bool,
) -> _FormatSummary:
    details = engine._artifact_path(record).stat()
    key = (
        engine.root, role, Path(record.resource.name).suffix.lower(), record.sha256,
        details.st_size, details.st_mtime_ns, details.st_ctime_ns, details.st_ino,
    )
    with _format_cache_lock:
        cached = _format_cache.get(key)
        if cached is not None:
            _format_cache.move_to_end(key)
    if cached is not None and not verify_bytes:
        return cached

    content = engine.approved_content(record)
    if cached is not None:
        return cached
    path = _location(record)
    try:
        if role == "historical_input":
            parsed, _ = validate_historical_input(path, content)
            summary = _FormatSummary(input_fields=_safe_categorical_fields(parsed))
        else:
            profile = validate_historical_output(path, content)
            source_fields = []
            review_labels = {}
            for column in profile.columns:
                parts = set(column.name.lower().replace("-", "_").split("_"))
                if column.missing_count < profile.record_count and (
                    is_source_column(column)
                ):
                    source_fields.append(column.name)
                if parts & {"review", "approval", "disposition", "validation", "qa", "qc", "qaqc"} and parts & {
                    "status", "decision", "disposition",
                }:
                    labels = {
                        value: count for value, count in column.categorical_values.items()
                        if categorical_fields({"label": value}) and _redact_text(value) == value
                        and _redact(value, parent_key=column.name) == value
                    }
                    if labels:
                        review_labels[column.name] = labels
            summary = _FormatSummary(
                profile.record_count, len(profile.representative_records),
                output_fields=tuple(column.name for column in profile.columns),
                source_fields=tuple(source_fields), review_labels=review_labels,
            )
    except DemonstrationIngestionError as exc:
        summary = _FormatSummary(problems=tuple(
            (issue.code, issue.message.removesuffix(f": {path}")) for issue in exc.issues
        ))
    with _format_cache_lock:
        _format_cache[key] = summary
        _format_cache.move_to_end(key)
        if len(_format_cache) > _FORMAT_CACHE_LIMIT:
            _format_cache.popitem(last=False)
    return summary


def _source(record: ResourceRecord) -> dict[str, str]:
    return {
        "resource_id": record.resource_id,
        "name": record.resource.name,
        "source_path": record.resource.source_path,
    }


def _location(record: ResourceRecord) -> str:
    return record.resource.source_path or record.resource.name


def _issue(
    code: str, message: str, pair: str, records: list[ResourceRecord], *, severity: str = "error",
) -> dict[str, Any]:
    return {
        "code": code, "severity": severity, "message": message, "pair": pair or None,
        "resources": [_source(record) for record in records],
    }


def _inspect_pair(
    engine: Elicitation,
    records: list[ResourceRecord],
    seen: dict[tuple[str, str], HistoricalPair],
    *,
    verify_bytes: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]], HistoricalPair | None]:
    name = records[0].resource.pair
    eligible = [record for record in records if record.eligible_for_reasoning]
    issues = []
    eligible_halves: dict[str, list[ResourceRecord]] = defaultdict(list)
    for record in eligible:
        roles = HISTORICAL_ROLES.intersection(record.resource.roles)
        if len(roles) == 1:
            eligible_halves[next(iter(roles))].append(record)
        else:
            issues.append(_issue(
                "ambiguous_pair_role", f"Assign one historical role to {_location(record)}.", name, [record],
            ))

    pair: dict[str, Any] = {
        "pair": name, "resource_ids": [record.resource_id for record in records],
        "input_resource_id": None, "output_resource_id": None, "duplicate_of": None,
    }
    status = "excluded" if not eligible else "invalid" if issues else "complete"
    input_summary = output_summary = _FormatSummary()
    for role, label, extensions, key in (
        ("historical_input", "JSON input", (".json",), "input_resource_id"),
        ("historical_output", "output table", PRODUCT_SUFFIXES, "output_resource_id"),
    ):
        halves = eligible_halves[role]
        if not halves and eligible and not any(issue["code"] == "ambiguous_pair_role" for issue in issues):
            blocked = [record for record in records if not record.eligible_for_reasoning and role in record.resource.roles]
            paths = ", ".join(_location(record) for record in (*eligible, *blocked))
            if blocked:
                issues.append(_issue(
                    "blocked_pair_half", f"Allow the historical {label} for {name} or exclude the pair ({paths}).",
                    name, [*eligible, *blocked],
                ))
                if status != "invalid":
                    status = "blocked"
            else:
                issues.append(_issue(
                    "missing_pair_half", f"Attach an eligible historical {label} for {name} or exclude the pair ({paths}).",
                    name, eligible,
                ))
                if status == "complete":
                    status = "incomplete"
        elif len(halves) > 1:
            paths = ", ".join(_location(record) for record in halves)
            issues.append(_issue(
                "duplicate_pair_role", f"Choose one eligible historical {label} for {name} ({paths}).", name, halves,
            ))
            status = "invalid"

        if len(halves) == 1:
            pair[key] = halves[0].resource_id
        for record in halves:
            path = _location(record)
            if Path(record.resource.name).suffix.lower() not in extensions:
                issues.append(_issue(
                    "invalid_pair_file_type", f"Historical {label} expects {', '.join(extensions)}: {path}", name, [record],
                ))
                status = "invalid"
                continue
            try:
                summary = _format_summary(engine, record, role, verify_bytes=verify_bytes)
            except (OSError, ValueError):
                issues.append(_issue(
                    "unreadable_historical_file", f"Reattach the historical file to verify its stored content: {path}",
                    name, [record],
                ))
                status = "invalid"
            else:
                if summary.problems:
                    issues.extend(_issue(code, f"{message}: {path}", name, [record]) for code, message in summary.problems)
                    status = "invalid"
                elif role == "historical_output":
                    output_summary = summary
                else:
                    input_summary = summary

    validated = None
    if status == "complete":
        task_input, = eligible_halves["historical_input"]
        task_output, = eligible_halves["historical_output"]
        fingerprint = (task_input.sha256, task_output.sha256)
        original = seen.get(fingerprint)
        if original is None:
            validated = HistoricalPair(
                name, task_input, task_output, output_summary.output_records, output_summary.representative_records,
                input_summary.input_fields, output_summary.output_fields,
                output_summary.source_fields, output_summary.review_labels,
            )
            seen[fingerprint] = validated
        else:
            pair["duplicate_of"] = original.name
            status = "duplicate"
            issues.append(_issue(
                "duplicate_demonstration",
                f"The files in {name} duplicate the historical pair {original.name}.",
                name, [task_input, task_output], severity="warning",
            ))
    pair["status"] = status
    return pair, issues, validated


def _inspect(
    engine: Elicitation, session: IntakeSession, *, verify_bytes: bool = False,
) -> tuple[dict[str, Any], tuple[HistoricalPair, ...]]:
    grouped: dict[str, list[ResourceRecord]] = defaultdict(list)
    pairs = []
    valid_pairs = []
    issues = []
    pair_status = {}
    seen: dict[tuple[str, str], HistoricalPair] = {}
    for record in session.resources:
        if not HISTORICAL_ROLES.intersection(record.resource.roles):
            continue
        if record.resource.pair:
            grouped[record.resource.pair.casefold()].append(record)
        elif record.eligible_for_reasoning:
            issues.append(_issue(
                "missing_pair_name", f"Assign a pair name to {_location(record)}.", "", [record],
            ))
            pair_status[record.resource_id] = "invalid"

    workflow_ids = set()
    for records in grouped.values():
        pair, pair_issues, validated = _inspect_pair(engine, records, seen, verify_bytes=verify_bytes)
        pairs.append(pair)
        issues.extend(pair_issues)
        pair_status.update((record.resource_id, pair["status"]) for record in records)
        if validated:
            valid_pairs.append(validated)
            workflow_ids.update((validated.task_input.resource_id, validated.task_output.resource_id))

    issue_codes: dict[str, list[str]] = defaultdict(list)
    for issue in issues:
        for source in issue["resources"]:
            issue_codes[source["resource_id"]].append(issue["code"])
    pending = set(session.pending_resource_ids)
    reviews = {
        item.resource_id: item for item in session.assessment.resource_reviews if item.resource_id not in pending
    } if session.assessment else {}
    resources = []
    supporting_count = 0
    for record in session.resources:
        resource = record.resource
        resource_id = record.resource_id
        eligible = record.eligible_for_reasoning
        recommendation = reviews.get(resource_id) if eligible else None
        suggested_role = recommendation.suggested_role if recommendation and recommendation.usefulness in {
            "primary", "supporting",
        } else None
        if ISOLATED_ROLES.intersection(resource.roles):
            category = "isolated"
        elif not eligible:
            category = "blocked"
        elif HISTORICAL_ROLES.intersection(resource.roles):
            category = "historical"
        elif resource.roles or (suggested_role and suggested_role not in ISOLATED_ROLES | HISTORICAL_ROLES):
            category = "supporting"
            supporting_count += 1
            workflow_ids.add(resource_id)
        else:
            category = "discovery"
        resources.append({
            **_source(record), "roles": list(resource.roles), "pair": resource.pair or None,
            "category": category, "transfer_allowed": resource.transfer_allowed, "byte_count": record.byte_count,
            "pair_status": pair_status.get(resource_id), "issue_codes": issue_codes[resource_id],
            "preview": eligible, "recommended": recommendation is not None, "workflow_input": resource_id in workflow_ids,
        })

    eligible_count = sum(1 for resource in resources if resource["preview"])
    recommended_count = sum(1 for resource in resources if resource["recommended"])
    counts = {
        "attached_resources": len(resources), "eligible_resources": eligible_count,
        "preview_resources": eligible_count, "previewed_resources": eligible_count - len(pending),
        "pending_preview_resources": len(pending), "recommendation_resources": recommended_count,
        "workflow_resources": len(workflow_ids), "complete_pairs": len(valid_pairs),
        "duplicate_pairs": sum(pair["status"] == "duplicate" for pair in pairs),
        "blocked_pairs": sum(pair["status"] == "blocked" for pair in pairs),
        "incomplete_pairs": sum(pair["status"] == "incomplete" for pair in pairs),
        "invalid_pairs": sum(pair["status"] == "invalid" for pair in pairs),
        "excluded_pairs": sum(pair["status"] == "excluded" for pair in pairs),
    }
    stages = {
        "preview": {
            "resource_count": eligible_count, "pending_count": len(pending),
            "next_batch_count": len(engine._assessment_batch(session)),
            "description": "Intake assessment can send file names, roles and short redacted previews in batches.",
        },
        "recommendation": {
            "resource_count": recommended_count,
            "description": "Reasoning can suggest a role and assess how useful each previewed file is for learning the workflow.",
        },
        "workflow": {
            "resource_count": len(workflow_ids), "supporting_resource_count": supporting_count,
            "pair_count": len(valid_pairs),
            "historical_input_source_bytes": sum(pair.task_input.byte_count for pair in valid_pairs),
            "output_records_profiled": sum(pair.output_records for pair in valid_pairs),
            "representative_output_records": sum(pair.representative_records for pair in valid_pairs),
            "description": "Drafting uses the redacted input JSON, the table profile and representative output records for each complete pair, and excerpts or profiles from supporting resources.",
        },
    }
    engine.assert_current_transfer_scope(session)
    return {
        "revision": session.revision, "counts": counts, "resources": resources, "pairs": pairs,
        "issues": issues, "stages": stages,
        "example_coverage": example_coverage(session, tuple(valid_pairs)),
        "has_blockers": any(issue["severity"] == "error" for issue in issues),
    }, tuple(valid_pairs)


_REVIEW_ROLES = {"reviewed_example", "rejected_example", "correction"}
_SOURCE_ROLES = {"execution_evidence", "exploratory_evidence"}


def _companions(session: IntakeSession, pair: HistoricalPair) -> tuple[ResourceRecord, ...]:
    input_dir = Path(pair.task_input.resource.source_path).parent
    output_dir = Path(pair.task_output.resource.source_path).parent
    return tuple(
        record for record in session.resources
        if record.eligible_for_reasoning and (
            (record.resource.pair and record.resource.pair.casefold() == pair.name.casefold())
            or (not record.resource.pair and record.resource.source_path and input_dir == output_dir
                and input_dir != Path(".") and input_dir in Path(record.resource.source_path).parents)
        )
        and set(record.resource.roles) & (_REVIEW_ROLES | _SOURCE_ROLES)
    )


def example_coverage(session: IntakeSession, pairs: tuple[HistoricalPair, ...]) -> dict[str, Any]:
    fields, choices, missing = coverage_axes(tuple(pair.input_fields for pair in pairs), session.intent.example_scope_fields)
    examples = []
    for pair in pairs:
        companions = _companions(session, pair)
        examples.append({
            "name": pair.name, "input_resource_id": pair.task_input.resource_id,
            "output_resource_id": pair.task_output.resource_id,
            "fields": {name: pair.input_fields[name] for name in choices},
            "output_rows": pair.output_records, "output_fields": list(pair.output_fields),
            "source_fields": list(pair.source_fields), "review_labels": pair.review_labels,
            "source_file_count": sum(bool(set(record.resource.roles) & _SOURCE_ROLES) for record in companions),
            "review_file_count": sum(bool(set(record.resource.roles) & _REVIEW_ROLES) for record in companions),
        })
    return {
        "scope_fields": fields, "available_fields": choices, "missing_fields": missing,
        "automatic": session.intent.example_scope_fields is None, "examples": examples,
    }


def review_example(engine: Elicitation, session: IntakeSession, input_id: str) -> dict[str, Any]:
    """Return a bounded, redacted local preview for a currently eligible example."""
    _, pairs = _inspect(engine, session)
    for pair in pairs:
        if pair.task_input.resource_id == input_id:
            break
    else:
        raise KeyError("Eligible example not found.")
    parsed, _ = validate_historical_input(_location(pair.task_input), engine.approved_content(pair.task_input))
    table = validate_historical_output(_location(pair.task_output), engine.approved_content(pair.task_output))
    safe_table = _safe_table_profile(table)
    companion_ids = {record.resource_id for record in _companions(session, pair)}
    companions = engine.supporting_materials(session, resource_ids=companion_ids)
    engine.assert_current_transfer_scope(session)
    if engine.load(session.session_id).revision != session.revision:
        raise ValueError("The files changed. Reopen example coverage and try again.")
    return {
        "name": pair.name, "input_name": _location(pair.task_input), "output_name": _location(pair.task_output),
        "input_preview": _redact_text(json.dumps(_redact(parsed), ensure_ascii=False, indent=2))[:8000],
        "output_rows": table.record_count, "output_fields": pair.output_fields,
        "representative_rows": [
            {"row_number": record["row_number"], "values": {
                name: _redact_text(value)[:500] for name, value in record["values"].items() if isinstance(value, str) and value
            }}
            for record in safe_table["representative_records"][:3]
        ],
        "supporting_materials": [
            {"name": item["source_path"] or item["name"], "roles": item["roles"],
             "preview": item["excerpts"] or item["deterministic_profile"]}
            for item in companions
        ],
    }


def review_materials(engine: Elicitation, session: IntakeSession) -> dict[str, Any]:
    """Describe selected local materials without exporting any content or calling reasoning."""
    report, _ = _inspect(engine, session)
    return report


def _raise_for_blockers(report: dict[str, Any], session: IntakeSession, *, require_learning_source: bool) -> None:
    problems = [issue["message"] for issue in report["issues"] if issue["severity"] == "error"]
    if require_learning_source and report["example_coverage"]["missing_fields"]:
        raise ValueError("Update example coverage. The selected scope fields must appear in every complete example.")
    if problems:
        raise ValueError("Resolve the historical material issues before continuing. " + " ".join(problems))
    if require_learning_source and not (report["counts"]["complete_pairs"] or session.intent.objective):
        raise ValueError("Confirm at least one authorized historical pair or add a scientific objective.")


def validate_learning_materials(
    engine: Elicitation, session: IntakeSession, *, require_learning_source: bool = False,
) -> dict[str, Any]:
    """Require eligible historical materials to be usable before authorized reasoning."""
    report = review_materials(engine, session)
    _raise_for_blockers(report, session, require_learning_source=require_learning_source)
    return report


def validated_historical_pairs(engine: Elicitation, session: IntakeSession) -> tuple[HistoricalPair, ...]:
    """Return the effective historical pairs, validating the inputs for a candidate build."""
    report, pairs = _inspect(engine, session, verify_bytes=True)
    _raise_for_blockers(report, session, require_learning_source=True)
    return pairs
