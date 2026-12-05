"""Derive advisory scientist questions from typed decisions that candidates dispute."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from hikari.coverage.models import CoverageObjective
from hikari.demonstrations.coverage import SCOPE_KEY, DemonstrationScope, scope_errors
from hikari.projects.loader import package_content_digest
from hikari.projects.models import ProjectPackage
from hikari.validation.models import ScientificValidationPolicy

Dimension = Literal[
    "row_completion", "coverage_requirements", "evidence_sufficiency", "evidence_quotation",
    "observation_applicability", "value_constraints", "validation_mode", "derivation_rule",
    "conditional_requirements", "follow_up_policy", "acquisition_budget",
]
ScientificImpact = Literal["scientific_completeness", "evidence_admissibility", "operational"]
ExpertEffort = Literal["policy_choice", "example_annotation"]
ProbeKind = Literal[
    "incomplete_row", "coverage_boundary", "sparse_evidence", "quotation_boundary", "applicability_boundary",
    "value_boundary", "validation_boundary", "derivation_boundary", "task_condition", "missing_evidence",
    "stopping_boundary",
]
CandidatePackages = Sequence[tuple[str, ProjectPackage]]


class _ElicitationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class QuestionScope(_ElicitationModel):
    project_id: str
    task_binding: dict[str, str] | None = None
    attribute_id: str | None = None


class CandidateAlternative(_ElicitationModel):
    candidate_ids: tuple[str, ...]
    decision: dict[str, JsonValue]


class ProbeIntent(_ElicitationModel):
    kind: ProbeKind
    scenario: str
    reference_needed: str
    reference_status: Literal["required"] = "required"


class ElicitationQuestion(_ElicitationModel):
    question_id: str
    dimension: Dimension
    scope: QuestionScope
    question: str
    scientific_impact: ScientificImpact
    expert_effort: ExpertEffort
    rationale: str
    alternatives: tuple[CandidateAlternative, ...]
    probe_intent: ProbeIntent


class ActiveElicitation(_ElicitationModel):
    status: Literal["questions_available", "no_typed_disagreement", "no_comparable_alternatives"]
    questions: tuple[ElicitationQuestion, ...] = ()


@dataclass(frozen=True)
class _QuestionTemplate:
    question: str
    impact: ScientificImpact
    effort: ExpertEffort
    rationale: str
    probe: ProbeIntent


_QUESTIONS: dict[Dimension, _QuestionTemplate] = {
    "row_completion": _QuestionTemplate(
        question="Which combinations of supported fields should count as a complete record for this task?",
        impact="scientific_completeness",
        effort="policy_choice",
        rationale="The candidates count different records as complete and may pursue different missing fields.",
        probe=ProbeIntent(
            kind="incomplete_row",
            scenario="Use a record with a combination of supported fields accepted by only some candidate policies.",
            reference_needed="Identify the applicable requirement or adjudicate whether the record should count as complete.",
        ),
    ),
    "coverage_requirements": _QuestionTemplate(
        question="What scientific coverage should count as sufficient for this task?",
        impact="scientific_completeness",
        effort="example_annotation",
        rationale="The alternatives may judge different evidence collections to meet the task's coverage requirements.",
        probe=ProbeIntent(
            kind="coverage_boundary",
            scenario="Use a set of observations that satisfies only some of the proposed coverage criteria.",
            reference_needed="Supply the applicable coverage criteria or adjudicate the example.",
        ),
    ),
    "evidence_sufficiency": _QuestionTemplate(
        question="How many supporting fragments and independent sources should an observation need in this project?",
        impact="evidence_admissibility",
        effort="policy_choice",
        rationale="The thresholds can determine whether the same observation is treated as supported.",
        probe=ProbeIntent(
            kind="sparse_evidence",
            scenario="Use an observation with enough supporting evidence to meet some candidate thresholds.",
            reference_needed="Identify the applicable evidence standard or adjudicate whether to accept the observation.",
        ),
    ),
    "evidence_quotation": _QuestionTemplate(
        question="For this field, what supporting text must be present to report a value?",
        impact="evidence_admissibility",
        effort="example_annotation",
        rationale="The candidates require different levels of direct quotation for this field.",
        probe=ProbeIntent(
            kind="quotation_boundary",
            scenario="Use an observation whose source text meets some candidate quotation requirements.",
            reference_needed="Cite the applicable standard or have an expert mark the text and adjudicate support for the value.",
        ),
    ),
    "observation_applicability": _QuestionTemplate(
        question="Which parts of a source observation's context must match the task for this field?",
        impact="evidence_admissibility",
        effort="example_annotation",
        rationale="The alternatives can disagree about whether a source observation applies to this task.",
        probe=ProbeIntent(
            kind="applicability_boundary",
            scenario="Use the same observed value in sources with different task-relevant dates, entities or conditions.",
            reference_needed="Mark which observation applies and identify the context needed to support that decision.",
        ),
    ),
    "value_constraints": _QuestionTemplate(
        question="Which value, unit, or type limits apply to this field, and what should happen outside them?",
        impact="evidence_admissibility",
        effort="example_annotation",
        rationale="The alternatives use different technical constraints or assign them different authority.",
        probe=ProbeIntent(
            kind="value_boundary",
            scenario="Use an otherwise supported value that passes only some of the proposed type, unit, or range checks.",
            reference_needed="Supply the applicable standard or adjudicate whether to reject, review, or admit the value.",
        ),
    ),
    "validation_mode": _QuestionTemplate(
        question="Which observations need a separate check that the cited evidence actually supports the scientific claim?",
        impact="evidence_admissibility",
        effort="policy_choice",
        rationale="The alternatives use different checks before treating cited evidence as scientific support.",
        probe=ProbeIntent(
            kind="validation_boundary",
            scenario="Use an observation that passes technical checks but whose evidence does not clearly establish its value.",
            reference_needed="Identify the applicable validation requirement or adjudicate how to handle the observation.",
        ),
    ),
    "derivation_rule": _QuestionTemplate(
        question="How should this field be calculated, and under which conditions may the calculation be used?",
        impact="evidence_admissibility",
        effort="example_annotation",
        rationale="The alternatives can calculate a different value or disagree about when to calculate it.",
        probe=ProbeIntent(
            kind="derivation_boundary",
            scenario="Use input observations on which the candidate calculations give different values or applicability decisions.",
            reference_needed="Provide a worked calculation or adjudicate the inputs, conditions, expected value, and unit.",
        ),
    ),
    "conditional_requirements": _QuestionTemplate(
        question="Which scientific requirements apply when the task meets these conditions?",
        impact="scientific_completeness",
        effort="example_annotation",
        rationale="The candidates declare different requirements or different conditions under which they apply.",
        probe=ProbeIntent(
            kind="task_condition",
            scenario="Use a task near a condition boundary where the candidates disagree about the applicable requirement.",
            reference_needed="Supply a scoped scientific requirement or annotate the requirements for this task.",
        ),
    ),
    "follow_up_policy": _QuestionTemplate(
        question="When an initial search leaves a record incomplete, when should we search again for the missing fields?",
        impact="scientific_completeness",
        effort="example_annotation",
        rationale="A complete-row follow-up can recover missing evidence before an incomplete result is reported.",
        probe=ProbeIntent(
            kind="missing_evidence",
            scenario="Use a case where the first search finds partial evidence and a targeted second search can supply a missing field.",
            reference_needed="Identify the applicable collection requirement or adjudicate whether to perform the targeted follow-up.",
        ),
    ),
    "acquisition_budget": _QuestionTemplate(
        question="How many follow-up rounds and evidence requests should collection be allowed before it reports a shortfall?",
        impact="operational",
        effort="policy_choice",
        rationale="A lower stopping limit may leave a recoverable record incomplete. A higher limit may use more resources.",
        probe=ProbeIntent(
            kind="stopping_boundary",
            scenario="Use a replay where a needed source becomes available between the candidate stopping limits.",
            reference_needed="Supply an approved stopping rule or adjudicate whether to continue or report the shortfall.",
        ),
    ),
}
_DEFAULT_VALIDATION = ScientificValidationPolicy(policy_id="default-supervised-policy", version="1.0.0")
_COVERAGE_SET_FIELDS = (
    "required_entities", "required_geographic_units", "required_temporal_periods",
)


def _add_question(
    questions: list[ElicitationQuestion], dimension: Dimension, scope: QuestionScope,
    decisions: Iterable[tuple[str, dict[str, JsonValue]]],
) -> None:
    groups: dict[str, tuple[dict[str, JsonValue], list[str]]] = {}
    for candidate_id, decision in decisions:
        _, candidate_ids = groups.setdefault(package_content_digest(decision), (decision, []))
        candidate_ids.append(candidate_id)
    if len(groups) < 2:
        return
    template = _QUESTIONS[dimension]
    digest = package_content_digest({"dimension": dimension, "scope": scope.model_dump(), "decisions": sorted(groups)})
    questions.append(ElicitationQuestion(
        question_id=f"{dimension}-{digest[:12]}", dimension=dimension, scope=scope, question=template.question,
        scientific_impact=template.impact, expert_effort=template.effort, rationale=template.rationale,
        alternatives=tuple(CandidateAlternative(candidate_ids=tuple(candidate_ids), decision=decision)
                           for decision, candidate_ids in groups.values()),
        probe_intent=template.probe,
    ))


def _complete_field_sets(coverage: CoverageObjective) -> dict[str, JsonValue]:
    required = frozenset(coverage.required_attributes)
    field_sets = {required.union(fields) for fields in coverage.entity_evidence_alternatives or ((),)}
    minimal: list[JsonValue] = [
        [*sorted(fields)] for fields in sorted(field_sets, key=sorted) if not any(other < fields for other in field_sets)
    ]
    return {"sufficient_field_sets": minimal}


def _completion_questions(
    questions: list[ElicitationQuestion], project_id: str, candidates: CandidatePackages,
) -> None:
    bindings: set[tuple[tuple[str, str], ...]] = set()
    for _, package in candidates:
        if SCOPE_KEY in package.extensions:
            scope = DemonstrationScope.model_validate(package.extensions[SCOPE_KEY])
            bindings.update(tuple(sorted(zip(scope.fields, case.values, strict=True))) for case in scope.cases)
    for binding in sorted(bindings or {()}):
        parameters = dict(binding)
        scoped = [
            (candidate_id, package.coverage_for_task(parameters))
            for candidate_id, package in candidates if not scope_errors(package.extensions, parameters)
        ]
        scope = QuestionScope(project_id=project_id, task_binding=parameters or None)
        _add_question(questions, "row_completion", scope, (
            (candidate_id, _complete_field_sets(coverage)) for candidate_id, coverage in scoped if coverage is not None
        ))
        _add_question(questions, "coverage_requirements", scope, (
            (candidate_id, _coverage_decision(coverage)) for candidate_id, coverage in scoped if coverage is not None
        ))


def _coverage_decision(coverage: CoverageObjective) -> dict[str, JsonValue]:
    decision = coverage.model_dump(mode="json", exclude={"required_attributes", "entity_evidence_alternatives"})
    for field in _COVERAGE_SET_FIELDS:
        decision[field] = sorted(set(decision[field]))
    decision["derivation_components"] = {
        attribute: sorted(set(components)) for attribute, components in coverage.derivation_components.items()
    }
    if spatial := decision["spatial_policy"]:
        # Identity and compute limits have their own entries in the component comparison.
        for field in ("policy_id", "version", "knowledge_status", "max_cells"):
            spatial.pop(field)
    return decision


def _evidence_decision(policy: ScientificValidationPolicy) -> dict[str, JsonValue]:
    return {
        "minimum_evidence_fragments": policy.minimum_evidence_fragments if policy.require_evidence else 0,
        "minimum_independent_sources": policy.minimum_independent_sources,
    }


def _evidence_questions(questions: list[ElicitationQuestion], scope: QuestionScope, candidates: CandidatePackages) -> None:
    validation = [
        (candidate_id, package, package.validation_policy or _DEFAULT_VALIDATION)
        for candidate_id, package in candidates if "scientific_validation" in package.required_capabilities
    ]
    _add_question(questions, "evidence_sufficiency", scope, (
        (candidate_id, _evidence_decision(policy)) for candidate_id, _, policy in validation
    ))
    _add_question(questions, "validation_mode", scope, (
        (candidate_id, {
            "scientific_validation": "scientific_validation" in package.required_capabilities,
            "semantic_validation_required": (package.validation_policy or _DEFAULT_VALIDATION).semantic_validation_required
            if "scientific_validation" in package.required_capabilities else False,
        }) for candidate_id, package in candidates
    ))
    quotation = [
        (candidate_id, package.output_schema.get("properties", {}), {
            item.attribute_id: "literal_value" if item.require_literal_value else "supporting_quote"
            for item in policy.quote_requirements
        }) for candidate_id, package, policy in validation
    ]
    for attribute_id in sorted({attribute for _, _, requirements in quotation for attribute in requirements}):
        _add_question(questions, "evidence_quotation", QuestionScope(project_id=scope.project_id, attribute_id=attribute_id), (
            (candidate_id, {"quote_requirement": requirements.get(attribute_id, "none")})
            for candidate_id, fields, requirements in quotation if attribute_id in fields
        ))
    for dimension, field in (
        ("observation_applicability", "applicability_requirements"), ("value_constraints", "constraints"),
    ):
        attributes = {record.attribute_id for _, _, policy in validation for record in getattr(policy, field)}
        for attribute_id in sorted(attributes):
            _add_question(questions, dimension, QuestionScope(project_id=scope.project_id, attribute_id=attribute_id), (
                (candidate_id, {field: _policy_decisions(policy, field, attribute_id)})
                for candidate_id, package, policy in validation if attribute_id in package.output_schema.get("properties", {})
            ))


def _policy_decisions(policy: ScientificValidationPolicy, field: str, attribute_id: str) -> list[JsonValue]:
    records: list[dict[str, JsonValue]] = []
    for record in getattr(policy, field):
        if record.attribute_id != attribute_id:
            continue
        decision = record.model_dump(mode="json", exclude={"attribute_id", "constraint_id"}, exclude_none=True)
        if field == "constraints":
            decision["allowed_values"] = sorted(set(decision["allowed_values"]))
        elif entity_path := decision.pop("entity_task_path", None):
            decision["context_from_task"]["entity_id"] = entity_path
        records.append(decision)
    return [record for record in sorted(records, key=package_content_digest)]


def _method_questions(questions: list[ElicitationQuestion], scope: QuestionScope, candidates: CandidatePackages) -> None:
    outputs = {rule.output_attribute_id for _, package in candidates for rule in package.declarative_rules}
    for attribute_id in sorted(outputs):
        _add_question(questions, "derivation_rule", QuestionScope(project_id=scope.project_id, attribute_id=attribute_id), (
            (candidate_id, {"rules": [
                rule.model_dump(mode="json", exclude={"rule_id", "version", "output_attribute_id"})
                for rule in package.declarative_rules if rule.output_attribute_id == attribute_id
            ]}) for candidate_id, package in candidates if attribute_id in package.output_schema.get("properties", {})
        ))
    decisions: list[tuple[str, dict[str, JsonValue]]] = []
    for candidate_id, package in candidates:
        ordered = sorted(
            (item.model_dump(mode="json", include={"condition", "requirement"}) for item in package.conditional_requirements),
            key=package_content_digest,
        )
        requirements: list[JsonValue] = [item for item in ordered]
        decisions.append((candidate_id, {"requirements": requirements}))
    _add_question(questions, "conditional_requirements", scope, decisions)


def _question_priority(question: ElicitationQuestion) -> tuple[bool, bool, int, str, tuple[tuple[str, str], ...], str]:
    return (
        question.scientific_impact == "operational", question.expert_effort == "example_annotation",
        -len(question.alternatives), question.dimension, tuple(sorted((question.scope.task_binding or {}).items())),
        question.scope.attribute_id or "",
    )


def derive_active_elicitation(candidates: CandidatePackages) -> ActiveElicitation:
    """Compare supported typed decisions and leave unsupported disagreements for review."""
    if len(candidates) < 2:
        return ActiveElicitation(status="no_comparable_alternatives")
    project_id = candidates[0][1].project_id
    if any(package.project_id != project_id for _, package in candidates):
        raise ValueError("Active elicitation requires candidates for one project.")

    scope = QuestionScope(project_id=project_id)
    collection = [(candidate_id, package) for candidate_id, package in candidates if package.collection_policy]
    questions: list[ElicitationQuestion] = []
    _completion_questions(questions, project_id, candidates)
    _evidence_questions(questions, scope, candidates)
    _method_questions(questions, scope, candidates)
    _add_question(questions, "follow_up_policy", scope, (
        (candidate_id, {"complete_row_follow_up": package.collection_policy is not None})
        for candidate_id, package in candidates
    ))
    _add_question(questions, "acquisition_budget", scope, (
        (candidate_id, {"max_rounds": policy.max_rounds, "max_requests": policy.max_requests})
        for candidate_id, package in collection if (policy := package.collection_policy) is not None
    ))
    return ActiveElicitation(status="questions_available" if questions else "no_typed_disagreement",
                            questions=tuple(sorted(questions, key=_question_priority)))
