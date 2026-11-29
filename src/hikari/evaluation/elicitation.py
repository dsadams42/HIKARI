"""Evaluator-side scoring for intake treatments, separate from scientific execution."""

from __future__ import annotations

import argparse
import hashlib
import json
from enum import StrEnum
from itertools import combinations
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from hikari.inventory.tables import read_json


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)


class ElicitationTreatment(StrEnum):
    I0 = "I0"  # Objective only
    I1 = "I1"  # Demonstrations only
    I2 = "I2"  # Objective and demonstrations
    I3 = "I3"  # Fixed questionnaire
    I4 = "I4"  # Adaptive guided intake
    I5 = "I5"  # Adaptive guided intake and reviewed pilots


Identifier = Annotated[str, Field(min_length=1, max_length=160, pattern=r"^[\w.-]+$")]
InformationKind = Literal["objective", "context", "demonstration", "answer", "resource", "reviewed_pilot"]
ExposureStage = Literal["initial", "fixed_questionnaire", "revealed"]
_INITIAL_KINDS = {
    ElicitationTreatment.I0: frozenset({"objective"}),
    ElicitationTreatment.I1: frozenset({"demonstration"}),
    ElicitationTreatment.I2: frozenset({"objective", "demonstration"}),
    ElicitationTreatment.I3: frozenset({"objective", "demonstration", "context"}),
    ElicitationTreatment.I4: frozenset({"objective", "demonstration", "context"}),
    ElicitationTreatment.I5: frozenset({"objective", "demonstration", "context"}),
}
_REVEAL_KINDS = {
    ElicitationTreatment.I4: frozenset({"answer", "resource"}),
    ElicitationTreatment.I5: frozenset({"answer", "resource", "reviewed_pilot"}),
}


class RuntimeItem(EvaluationModel):
    item_id: Identifier
    kind: InformationKind
    content: str = Field(min_length=1, max_length=64_000)


class RuntimeInformation(EvaluationModel):
    """Already-authorized, runtime-only information. Keep reference files elsewhere."""

    scenario_id: Identifier
    items: tuple[RuntimeItem, ...] = Field(min_length=1, max_length=100)
    fixed_questionnaire_item_ids: tuple[Identifier, ...] = ()
    synthetic: bool = False

    @model_validator(mode="after")
    def validate_items(self) -> RuntimeInformation:
        items = {item.item_id: item.kind for item in self.items}
        if len(items) != len(self.items):
            raise ValueError("Runtime information identifiers must be unique.")
        for item_id in self.fixed_questionnaire_item_ids:
            if items.get(item_id) not in {"answer", "resource"}:
                raise ValueError("Fixed questionnaire items must refer to an answer or resource.")
        return self


class Exposure(EvaluationModel):
    item_id: Identifier
    kind: InformationKind
    stage: ExposureStage
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    byte_count: int = Field(gt=0)


class TreatmentContext(EvaluationModel):
    treatment: ElicitationTreatment
    scenario_id: Identifier
    max_reasoning_calls: int = Field(ge=0)
    information: tuple[RuntimeItem, ...]
    exposures: tuple[Exposure, ...]


def treatment_context(
    treatment: ElicitationTreatment,
    information: RuntimeInformation,
    *,
    max_reasoning_calls: int,
    reveal: tuple[str, ...] = (),
) -> TreatmentContext:
    """Build input and an exposure log. The caller releases requested, authorized items."""
    items = {item.item_id: item for item in information.items}
    unknown = set(reveal) - items.keys()
    if unknown:
        raise ValueError("Unknown runtime information: " + ", ".join(sorted(unknown)))
    for item_id in reveal:
        if items[item_id].kind not in _REVEAL_KINDS.get(treatment, frozenset()):
            raise ValueError(f"{treatment.value} cannot reveal {items[item_id].kind}.")
    selected = []
    exposures = []
    for item in information.items:
        stage: ExposureStage
        if item.kind in _INITIAL_KINDS[treatment]:
            stage = "initial"
        elif treatment is ElicitationTreatment.I3 and item.item_id in information.fixed_questionnaire_item_ids:
            stage = "fixed_questionnaire"
        elif item.item_id in reveal:
            stage = "revealed"
        else:
            continue
        content = item.content.encode("utf-8")
        selected.append(item)
        exposures.append(Exposure(
            item_id=item.item_id, kind=item.kind, stage=stage,
            sha256=hashlib.sha256(content).hexdigest(), byte_count=len(content),
        ))
    if treatment is not ElicitationTreatment.I1 and not any(item.kind == "objective" for item in selected):
        raise ValueError(f"{treatment.value} requires an objective.")
    if treatment in {ElicitationTreatment.I1, ElicitationTreatment.I2} and not any(
        item.kind == "demonstration" for item in selected
    ):
        raise ValueError(f"{treatment.value} requires a demonstration.")
    return TreatmentContext(
        treatment=treatment, scenario_id=information.scenario_id, max_reasoning_calls=max_reasoning_calls,
        information=tuple(selected), exposures=tuple(exposures),
    )


class RequirementReference(EvaluationModel):
    requirement_id: Identifier
    description: str = ""
    acceptable_interpretations: tuple[Identifier, ...] = Field(min_length=1)
    consequential: bool = False
    blocking: bool = False
    ambiguity_expected: bool = False


class ElicitationReference(EvaluationModel):
    """Evaluator rubric. No treatment function accepts an instance of this model."""

    scenario_id: Identifier
    deliverable: Identifier
    requirements: tuple[RequirementReference, ...]
    useful_resource_ids: tuple[Identifier, ...] = ()
    resource_roles: dict[Identifier, Identifier] = Field(default_factory=dict)
    required_operations: tuple[Identifier, ...] = ()
    allowed_operations: tuple[Identifier, ...] = ()
    expected_pilot: str | None = None
    withheld_task: str | None = None
    expected_deliverable_characteristics: tuple[str, ...] = ()
    synthetic: bool = False

    @model_validator(mode="after")
    def validate_rubric(self) -> ElicitationReference:
        identifiers = {requirement.requirement_id for requirement in self.requirements}
        if len(identifiers) != len(self.requirements) or not (
            set(self.required_operations) <= set(self.allowed_operations)
        ):
            raise ValueError("Rubric requirements must be unique and required operations must be allowed.")
        return self


class RequirementReading(EvaluationModel):
    requirement_id: Identifier
    interpretation: Identifier | None = None
    disposition: Literal["stated", "inferred", "confirmed", "assumed", "unresolved"]
    ambiguity_identified: bool = False
    blocking_recognized: bool = False
    assumption_support_confirmed: bool = False


class AskedQuestion(EvaluationModel):
    question_id: Identifier
    requirement_id: Identifier
    already_answered: bool = False


class ScientificExecutionAssessment(EvaluationModel):
    """Optional independently assessed execution counts from a separate evaluation."""

    evaluated_outputs: int = Field(ge=0)
    scientifically_correct_outputs: int = Field(ge=0)
    evidence_supported_outputs: int = Field(ge=0)
    correct_abstentions: int = Field(ge=0)
    review_actions: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_counts(self) -> ScientificExecutionAssessment:
        if max(self.scientifically_correct_outputs, self.evidence_supported_outputs) > self.evaluated_outputs:
            raise ValueError("Execution correctness or support cannot exceed evaluated outputs.")
        return self


class ElicitationTrace(EvaluationModel):
    """Record what actually happened after evaluator normalization to rubric identifiers."""

    trace_id: Identifier
    scenario_id: Identifier
    treatment: ElicitationTreatment
    backend: str | None = None
    objective_understood: bool | None = None
    deliverable: Identifier | None = None
    requirements: tuple[RequirementReading, ...] = ()
    questions: tuple[AskedQuestion, ...] = ()
    requested_resource_ids: tuple[Identifier, ...] = ()
    classified_roles: dict[Identifier, Identifier] = Field(default_factory=dict)
    operations: tuple[Identifier, ...] = ()
    exposures: tuple[Exposure, ...] = ()
    reasoning_calls: int = Field(default=0, ge=0)
    max_reasoning_calls: int = Field(ge=0)
    runtime_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    human_minutes: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    resource_preparation_minutes: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    developer_interventions: int | None = Field(default=None, ge=0)
    scientific_execution: ScientificExecutionAssessment | None = None

    @model_validator(mode="after")
    def validate_trace(self) -> ElicitationTrace:
        if self.reasoning_calls > self.max_reasoning_calls:
            raise ValueError("Elicitation trace exceeds its reasoning-call budget.")
        if len({item.requirement_id for item in self.requirements}) != len(self.requirements):
            raise ValueError("Trace requirement readings must be unique.")
        if len({item.item_id for item in self.exposures}) != len(self.exposures):
            raise ValueError("Trace information exposures must be unique.")
        allowed = {
            "initial": _INITIAL_KINDS[self.treatment],
            "fixed_questionnaire": (
                frozenset({"answer", "resource"}) if self.treatment is ElicitationTreatment.I3 else frozenset()
            ),
            "revealed": _REVEAL_KINDS.get(self.treatment, frozenset()),
        }
        if any(item.kind not in allowed[item.stage] for item in self.exposures):
            raise ValueError("Trace records a disallowed exposure for its treatment.")
        return self


class ElicitationScore(EvaluationModel):
    trace_id: Identifier
    treatment: ElicitationTreatment
    objective_understood: bool | None
    correct_deliverable: bool
    correct_interpretations: tuple[str, ...]
    wrong_interpretations: tuple[str, ...]
    missed_consequential_requirements: tuple[str, ...]
    missed_ambiguities: tuple[str, ...]
    unrecognized_blockers: tuple[str, ...]
    open_blockers: tuple[str, ...]
    unsupported_assumptions: tuple[str, ...]
    question_count: int
    consequential_question_count: int
    redundant_question_count: int
    resource_request_count: int
    unnecessary_resource_ids: tuple[str, ...]
    incorrect_resource_roles: tuple[str, ...]
    missing_operations: tuple[str, ...]
    unnecessary_operations: tuple[str, ...]
    revealed_information_count: int
    revealed_information_bytes: int
    reasoning_calls: int
    runtime_seconds: float | None
    human_minutes: float | None
    resource_preparation_minutes: float | None
    developer_interventions: int | None
    scientific_execution: ScientificExecutionAssessment | None


def _score(reference: ElicitationReference, trace: ElicitationTrace) -> ElicitationScore:
    expected = {item.requirement_id: item for item in reference.requirements}
    readings = {item.requirement_id: item for item in trace.requirements}
    correct = {
        key for key, item in readings.items()
        if key in expected and item.interpretation in expected[key].acceptable_interpretations
    }
    closed = {
        key for key in correct if readings[key].disposition in {"stated", "confirmed"}
    }
    blockers = {key for key, item in expected.items() if item.blocking}
    recognized = closed | {key for key, item in readings.items() if item.blocking_recognized}
    question_ids_seen = set()
    redundant = 0
    consequential_questions = 0
    for question in trace.questions:
        rule = expected.get(question.requirement_id)
        if question.already_answered or question.question_id in question_ids_seen:
            redundant += 1
        elif rule is not None and rule.consequential:
            consequential_questions += 1
        question_ids_seen.add(question.question_id)
    revealed = tuple(item for item in trace.exposures if item.stage != "initial")
    return ElicitationScore(
        trace_id=trace.trace_id, treatment=trace.treatment, objective_understood=trace.objective_understood,
        correct_deliverable=trace.deliverable == reference.deliverable,
        correct_interpretations=tuple(sorted(correct)),
        wrong_interpretations=tuple(sorted(
            key for key, item in readings.items() if key in expected and item.interpretation and key not in correct
        )),
        missed_consequential_requirements=tuple(sorted(
            key for key, item in expected.items() if item.consequential and key not in readings
        )),
        missed_ambiguities=tuple(sorted(
            key for key, item in expected.items()
            if item.ambiguity_expected and (key not in readings or not readings[key].ambiguity_identified)
        )),
        unrecognized_blockers=tuple(sorted(blockers - recognized)),
        open_blockers=tuple(sorted(blockers - closed)),
        unsupported_assumptions=tuple(sorted(
            key for key, item in readings.items()
            if item.disposition == "assumed" and (key not in correct or not item.assumption_support_confirmed)
        )),
        question_count=len(trace.questions), consequential_question_count=consequential_questions,
        redundant_question_count=redundant, resource_request_count=len(trace.requested_resource_ids),
        unnecessary_resource_ids=tuple(sorted(set(trace.requested_resource_ids) - set(reference.useful_resource_ids))),
        incorrect_resource_roles=tuple(sorted(
            key for key, role in trace.classified_roles.items()
            if key in reference.resource_roles and reference.resource_roles[key] != role
        )),
        missing_operations=tuple(sorted(set(reference.required_operations) - set(trace.operations))),
        unnecessary_operations=tuple(sorted(set(trace.operations) - set(reference.allowed_operations))),
        revealed_information_count=len(revealed), revealed_information_bytes=sum(item.byte_count for item in revealed),
        reasoning_calls=trace.reasoning_calls, runtime_seconds=trace.runtime_seconds,
        human_minutes=trace.human_minutes, resource_preparation_minutes=trace.resource_preparation_minutes,
        developer_interventions=trace.developer_interventions, scientific_execution=trace.scientific_execution,
    )


class ExposureDifference(EvaluationModel):
    left_trace: Identifier
    right_trace: Identifier
    identical_initial_information: bool
    identical_revealed_information: bool
    identical_reasoning_budgets: bool
    identical_backends: bool | None


class ElicitationComparison(EvaluationModel):
    scenario_id: Identifier
    synthetic: bool
    scores: tuple[ElicitationScore, ...]
    exposure_differences: tuple[ExposureDifference, ...]
    exposures: dict[Identifier, tuple[Exposure, ...]]
    limitations: tuple[str, ...]


def _information_keys(trace: ElicitationTrace, *, initial: bool) -> set[tuple[str, str]]:
    return {(item.item_id, item.sha256) for item in trace.exposures if (item.stage == "initial") == initial}


def compare_elicitation(
    reference: ElicitationReference, traces: tuple[ElicitationTrace, ...],
) -> ElicitationComparison:
    if not traces or any(trace.scenario_id != reference.scenario_id for trace in traces):
        raise ValueError("Evaluation needs traces from the reference scenario.")
    if len({trace.trace_id for trace in traces}) != len(traces):
        raise ValueError("Evaluation trace identifiers must be unique.")
    return ElicitationComparison(
        scenario_id=reference.scenario_id,
        synthetic=reference.synthetic,
        scores=tuple(_score(reference, item) for item in traces),
        exposure_differences=tuple(
            ExposureDifference(
                left_trace=left.trace_id, right_trace=right.trace_id,
                identical_initial_information=(
                    _information_keys(left, initial=True) == _information_keys(right, initial=True)
                ),
                identical_revealed_information=(
                    _information_keys(left, initial=False) == _information_keys(right, initial=False)
                ),
                identical_reasoning_budgets=left.max_reasoning_calls == right.max_reasoning_calls,
                identical_backends=(left.backend == right.backend if left.backend and right.backend else None),
            )
            for left, right in combinations(traces, 2)
        ),
        exposures={trace.trace_id: trace.exposures for trace in traces},
        limitations=(
            "Scoring uses evaluator-normalized readings. Interpretive adjudication is external to the scorer.",
            "Treatment differences can reflect different disclosed information or runtime conditions.",
        ),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score saved elicitation traces against evaluator-only rubrics.")
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--traces", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    references = TypeAdapter(tuple[ElicitationReference, ...]).validate_python(read_json(args.references)[0])
    traces = TypeAdapter(tuple[ElicitationTrace, ...]).validate_python(read_json(args.traces)[0])
    by_id = {reference.scenario_id: reference for reference in references}
    if len(by_id) != len(references) or set(by_id) != {trace.scenario_id for trace in traces}:
        raise ValueError("Provide one rubric per traced scenario and no unused rubrics.")
    results = [
        compare_elicitation(reference, tuple(trace for trace in traces if trace.scenario_id == scenario))
        for scenario, reference in sorted(by_id.items())
    ]
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump({"comparisons": [item.model_dump(mode="json") for item in results]}, stream, indent=2)
        stream.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
