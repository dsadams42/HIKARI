"""Derive advisory scientist questions from typed decisions on the candidate frontier."""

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

Dimension = Literal["row_completion", "evidence_sufficiency", "evidence_quotation", "follow_up_policy", "acquisition_budget"]
ScientificImpact = Literal["scientific_completeness", "evidence_admissibility", "operational"]
ExpertEffort = Literal["policy_choice", "example_annotation"]
ProbeKind = Literal["incomplete_row", "sparse_evidence", "quotation_boundary", "missing_evidence", "stopping_boundary"]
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
    questions: list[ElicitationQuestion], project_id: str, collection: CandidatePackages,
) -> None:
    bindings: set[tuple[tuple[str, str], ...]] = set()
    for _, package in collection:
        if SCOPE_KEY in package.extensions:
            scope = DemonstrationScope.model_validate(package.extensions[SCOPE_KEY])
            bindings.update(tuple(sorted(zip(scope.fields, case.values, strict=True))) for case in scope.cases)
    for binding in sorted(bindings or {()}):
        parameters = dict(binding)
        decisions = [
            (candidate_id, _complete_field_sets(coverage))
            for candidate_id, package in collection
            if not scope_errors(package.extensions, parameters)
            and (coverage := package.coverage_for_task(parameters)) is not None
        ]
        _add_question(questions, "row_completion", QuestionScope(project_id=project_id, task_binding=parameters or None),
                      decisions)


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
    _completion_questions(questions, project_id, collection)
    _evidence_questions(questions, scope, candidates)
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
