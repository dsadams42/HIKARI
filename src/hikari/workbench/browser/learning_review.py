"""Read operator-facing summaries from one browser build directory."""

import json
from pathlib import Path
from typing import Any


def _artifact(directory: Path, name: str) -> str | None:
    path = directory / name
    return path.read_text(encoding="utf-8") if path.resolve() == path and path.is_file() else None


def _pick(source: dict[str, Any] | None, *keys: str) -> dict[str, Any]:
    return {key: source[key] for key in keys if source is not None and key in source}


def _fields(*names: str) -> dict[str, Any]:
    return dict.fromkeys(names)


_CONDITION = _fields("input_path", "operator", "value")
_COMPARISON_FIELDS = {
    ("G", "operations"): _fields("operation_id", "capability_id", "depends_on", "kind", "inputs", "outputs"),
    ("G", "application_steps"): _fields("capability_id", "inputs", "outputs"),
    ("G", "required_capabilities"): None,
    ("G", "evidence_mode"): None,
    ("R", "declarative_rules"): {
        **_fields("rule_id", "operator", "input_attribute_ids", "output_attribute_id", "output_unit"),
        "parameters": _fields("weights", "target_type", "output_format", "collapse_whitespace", "case", "separator"),
        "condition": {**_CONDITION, "all": _CONDITION, "any": _CONDITION},
        "applicability": _fields("matching_fields"),
    },
    ("R", "induced_scientific_rules"): _fields("rule_id", "consumer"),
    ("P", "collection_policy"): _fields("max_rounds", "max_requests"),
    ("V", "validation_policy"): {
        **_fields("require_evidence", "minimum_evidence_fragments", "minimum_independent_sources",
                  "semantic_validation_required"),
        "constraints": _fields("constraint_id", "attribute_id", "expected_type", "required_unit", "target_unit",
                               "minimum", "maximum", "allowed_values", "status"),
        "quote_requirements": _fields("attribute_id", "require_literal_value"),
        "applicability_requirements": _fields("attribute_id", "entity_task_path"),
    },
    ("V", "scientific_validation_enabled"): None,
    ("V", "coverage_objective"): _fields("required_attributes", "minimum_evidence_fragments",
                                        "minimum_source_families_per_attribute", "minimum_supported_observations",
                                        "entity_evidence_alternatives"),
    ("V", "completion_rules"): _fields("case_values", "required_fields", "any_of"),
}


def _comparison_value(value: Any, fields: dict[str, Any] | None, *, depth: int = 0) -> Any:
    if depth == 6 and isinstance(value, (list, dict)):
        return {"more_detail": True}
    if isinstance(value, list):
        shown = [_comparison_value(item, fields, depth=depth + 1) for item in value[:24]]
        return shown + [{"omitted_items": len(value) - 24}] if len(value) > 24 else shown
    if isinstance(value, dict):
        return {key: _comparison_value(value[key], children, depth=depth + 1)
                for key, children in (fields or {}).items() if key in value}
    if isinstance(value, str) and len(value) > 160:
        return value[:159] + "…"
    return value


def _comparison_change(component: str, change: dict[str, Any]) -> dict[str, Any]:
    view = _pick(change, "field", "classification")
    key = (component, change["field"])
    if key in _COMPARISON_FIELDS:
        for side in ("left", "right"):
            view[side] = _comparison_value(change.get(side), _COMPARISON_FIELDS[key])
    return view


def _attempt_view(attempt: dict[str, Any], earlier: set[str]) -> dict[str, Any]:
    entry = _pick(attempt, "candidate_id", "decision", "decision_reason", "compilation_status", "configuration_size",
                  "adaptation_cost", "execution_cost")
    if attempt.get("candidate_id") in earlier:
        entry["earlier_attempt_for_review"] = True
    if compiled := attempt.get("compiled"):
        entry["compilation_status"] = compiled.get("status")
    development = attempt.get("development") or attempt.get("development_evaluation")
    if development:
        entry["development"] = {
            **_pick(development, "passed_cases", "supports_clearance"),
            "case_count": len(development.get("cases", [])),
            "scientific_evaluation": _pick(
                development.get("scientific_evaluation"), "execution_replicates", "minimum_completion_rate",
                "correct_coverage", "appropriate_abstention", "incorrect_abstention", "completion_rate",
                "technical_failure_rate", "integrity_failure_rate", "integrity_admissible", "supports_selection", "cost",
            ),
        }
    return entry


def _candidate_view(archive: dict[str, Any]) -> dict[str, Any]:
    families: list[dict[str, Any]] | None = archive.get("families")
    if families is None:
        families = [{"id": "single-lineage", "attempts": archive.get("attempts", [])}]
    earlier = set(archive.get("earlier_attempts_for_review", ()))
    return {
        **_pick(archive, "status", "stop_reason", "hypothesis_strategy", "environment", "frontier",
                "revisions_per_family", "max_revisions", "population_size"),
        "earlier_attempts_for_review": sorted(earlier),
        "families": [
            {
                **_pick(family, "id", "status", "stop_reason", "learning_reasoning_calls", "replay_reasoning_calls",
                        "elapsed_seconds"),
                "hypothesis": _pick(family.get("hypothesis"), "id", "direction", "rationale", "components"),
                "attempts": [_attempt_view(attempt, earlier) for attempt in family.get("attempts", [])],
            }
            for family in families
        ],
        "questions": [
            {**_pick(question, "question_id", "dimension", "question", "rationale"),
             "probe": _pick(question.get("probe_intent"), "scenario", "reference_needed")}
            for question in archive.get("active_elicitation", {}).get("questions", [])
        ],
        "differences": [
            {"candidate_ids": pair["candidate_ids"],
             "components": {component: [_comparison_change(component, change) for change in changes]
                            for component, changes in pair.get("components", {}).items() if changes}}
            for pair in archive.get("configuration_comparison", {}).get("pairwise", [])
        ],
    }


def build_learning_review(directory: Path, job_state: str) -> dict[str, Any]:
    report = _artifact(directory, "episode-preparation-report.md")
    archive_text = _artifact(directory, "candidate-archive.json") or _artifact(directory, "induction-review.json")
    return {
        "job_state": job_state,
        "preparation_report": report,
        "candidate_review": _candidate_view(json.loads(archive_text)) if archive_text else None,
    }
