"""Deterministic local preflight for the material used in guided onboarding."""

from __future__ import annotations

from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from hikari.demonstrations.ingestion import (
    DemonstrationIngestionError,
    validate_historical_input,
    validate_historical_output,
)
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


@dataclass(frozen=True)
class _FormatSummary:
    output_records: int = 0
    representative_records: int = 0
    problems: tuple[tuple[str, str], ...] = ()


_FormatKey = tuple[Path, str, str, int, int, int, int]
_FORMAT_CACHE_LIMIT = 2048
_format_cache: OrderedDict[_FormatKey, _FormatSummary] = OrderedDict()
_format_cache_lock = Lock()


def _format_summary(
    engine: Elicitation, record: ResourceRecord, role: str, *, verify_bytes: bool,
) -> _FormatSummary:
    details = engine._artifact_path(record).stat()
    key = (
        engine.root, role, record.sha256, details.st_size, details.st_mtime_ns, details.st_ctime_ns, details.st_ino,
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
            validate_historical_input(path, content)
            summary = _FormatSummary()
        else:
            profile = validate_historical_output(path, content)
            summary = _FormatSummary(profile.record_count, len(profile.representative_records))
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
    output_records = representative_records = 0
    for role, label, extension, key in (
        ("historical_input", "JSON input", ".json", "input_resource_id"),
        ("historical_output", "CSV output", ".csv", "output_resource_id"),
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
            if Path(record.resource.name).suffix.lower() != extension:
                issues.append(_issue(
                    "invalid_pair_file_type", f"Historical {label} requires a {extension} file: {path}", name, [record],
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
                    output_records = summary.output_records
                    representative_records = summary.representative_records

    validated = None
    if status == "complete":
        task_input, = eligible_halves["historical_input"]
        task_output, = eligible_halves["historical_output"]
        fingerprint = (task_input.sha256, task_output.sha256)
        original = seen.get(fingerprint)
        if original is None:
            validated = HistoricalPair(name, task_input, task_output, output_records, representative_records)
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
            "description": "Drafting uses the full redacted input JSON with its profile, the CSV profile and representative output records for each complete pair, and bounded excerpts or profiles from supporting resources.",
        },
    }
    engine.assert_current_transfer_scope(session)
    return {
        "revision": session.revision, "counts": counts, "resources": resources, "pairs": pairs,
        "issues": issues, "stages": stages,
        "has_blockers": any(issue["severity"] == "error" for issue in issues),
    }, tuple(valid_pairs)


def review_materials(engine: Elicitation, session: IntakeSession) -> dict[str, Any]:
    """Describe selected local materials without exporting any content or calling reasoning."""
    report, _ = _inspect(engine, session)
    return report


def _raise_for_blockers(report: dict[str, Any], session: IntakeSession, *, require_learning_source: bool) -> None:
    problems = [issue["message"] for issue in report["issues"] if issue["severity"] == "error"]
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
