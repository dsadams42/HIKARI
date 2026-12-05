"""Grade executed development cases locally and disclose only failure categories."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    model_serializer,
    model_validator,
)

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import (
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    ValidationReport,
)
from hikari.evaluation.references import NumericInterval, ReferenceAuthority
from hikari.evidence.models import Observation
from hikari.initialization.design_replay import (
    MAX_DESIGN_REPLAY_REASONING_CALLS,
    DesignReplayCase,
    ReplayStopReason,
    execute_design_replay,
    replay_clears,
)
from hikari.persistence.repository import ScientificRepository
from hikari.projects.models import ProjectPackage

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=800)]
Scalar = str | bool | int | float
MAX_DEVELOPMENT_SUITE_BYTES = 65_536


class DevelopmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class ExpectedCitation(DevelopmentModel):
    source_uri: Text
    quote: Text


class AcceptableMeasurement(DevelopmentModel):
    value: Scalar
    unit: Text | None = None


class SetValuedExpectation(DevelopmentModel):
    kind: Literal["set_valued"]
    options: tuple[AcceptableMeasurement, ...] = Field(min_length=1, max_length=8)


class IntervalExpectation(NumericInterval):
    kind: Literal["constraint_based"]


ValueExpectation = Annotated[SetValuedExpectation | IntervalExpectation, Field(discriminator="kind")]


class ExpectedObservation(DevelopmentModel):
    entity_label: Text
    attribute_id: Identifier
    outcome: Literal["supported", "abstain"]
    value: Scalar | ValueExpectation | None = None
    unit: Text | None = None
    citations: tuple[ExpectedCitation, ...] = Field(default=(), max_length=4)

    @model_validator(mode="after")
    def require_development_labels(self) -> ExpectedObservation:
        if self.outcome == "supported" and (self.value is None or not self.citations):
            raise ValueError("A supported expectation needs a value and at least one exact source citation.")
        if self.outcome == "abstain" and (self.value is not None or self.unit is not None or not self.citations):
            raise ValueError("An abstention needs a source and quote to inspect, with no expected value or unit.")
        if isinstance(self.value, SetValuedExpectation) and self.unit is not None:
            raise ValueError("Declare the unit separately for each acceptable measurement.")
        return self


class DevelopmentCase(DevelopmentModel):
    task: DesignReplayCase
    reference_semantics: Literal["partial", "exact"] = "partial"
    expectations: tuple[ExpectedObservation, ...] = Field(min_length=1, max_length=8)
    accepted_stop_reasons: tuple[ReplayStopReason, ...] = Field(default=(), max_length=3)
    reference_authority: ReferenceAuthority | None = None

    @model_validator(mode="after")
    def validate_case(self) -> DevelopmentCase:
        if self.task.row_target > 3:
            raise ValueError("A development replay can target at most three rows.")
        if self.accepted_stop_reasons and self.task.expected_stop_reason:
            raise ValueError("Use one way to declare accepted stopping behavior.")
        keys = {(_label(item.entity_label), item.attribute_id) for item in self.expectations}
        if len(keys) != len(self.expectations):
            raise ValueError("Expectations must identify distinct entity and attribute pairs within a case.")
        if self.reference_authority is None and any(
            isinstance(item.value, (SetValuedExpectation, IntervalExpectation)) for item in self.expectations
        ):
            raise ValueError("Set-valued and constraint-based expectations require a reference authority.")
        return self

    @model_serializer(mode="wrap")
    def serialize_case(self, serialize: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = serialize(self)
        # Keep pinned development-suite digests stable for legacy cases.
        if self.reference_authority is None:
            data.pop("reference_authority", None)
        return data


class DevelopmentSuite(DevelopmentModel):
    partition: Literal["development"]
    cases: tuple[DevelopmentCase, ...] = Field(min_length=1, max_length=3)


class DevelopmentReasoning(ReasoningBackend):
    """Count actual backend attempts and track which fragments extraction received."""

    def __init__(self, backend: ReasoningBackend) -> None:
        self.backend = backend
        self.calls = 0
        self.inspected_fragments: set[str] = set()

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.calls >= MAX_DESIGN_REPLAY_REASONING_CALLS or request.available_tools:
            error = "Development replay has no remaining reasoning budget or requested a tool."
            return ReasoningResult(status=ReasoningStatus.BLOCKED, errors=(error,),
                                   validation=ValidationReport(valid=False, errors=(error,)))
        self.calls += 1
        result = self.backend.reason(request)
        if request.request_id.startswith("extract-") and result.status is ReasoningStatus.SUCCEEDED:
            self.inspected_fragments.update(item["fragment_id"] for item in request.context["evidence_fragments"])
        return result


def load_development_suite(path: Path) -> DevelopmentSuite:
    with path.open("rb") as stream:
        content = stream.read(MAX_DEVELOPMENT_SUITE_BYTES + 1)
    return parse_development_suite(content)


def parse_development_suite(content: bytes) -> DevelopmentSuite:
    if len(content) > MAX_DEVELOPMENT_SUITE_BYTES:
        raise ValueError("The development suite must be under 64 KiB.")
    return DevelopmentSuite.model_validate_json(content.decode("utf-8-sig"))


def _label(value: str) -> str:
    return " ".join(value.casefold().split())


def _same_value(value: Any, expected: Scalar | None) -> bool:
    same_type = type(value) is type(expected) or (
        type(value) in {int, float} and type(expected) in {int, float}
    )
    return same_type and value == expected


def _value_matches(observation: Observation, expected: ExpectedObservation) -> bool:
    criterion = expected.value
    value = observation.value
    if isinstance(criterion, SetValuedExpectation):
        return any(_same_value(value, option.value) and observation.unit == option.unit for option in criterion.options)
    if observation.unit != expected.unit:
        return False
    if isinstance(criterion, IntervalExpectation):
        return criterion.contains(value)
    return _same_value(value, criterion)


def _score_expectation(
    expected: ExpectedObservation, observations: tuple[Observation, ...], repository: ScientificRepository,
    inspected_fragments: dict[str, list[str]],
) -> dict[str, Any]:
    recorded = []
    matching_value = matching_citations = validation_failed = False
    contrary_value = False
    for observation in observations:
        if observation.attribute_id != expected.attribute_id or observation.value is None:
            continue
        labels = repository.get_entity(observation.entity_id).labels
        if _label(expected.entity_label) not in {_label(label) for label in labels}:
            continue
        if repository.entity_normalization_output_id(observation.observation_id) is not None:
            continue
        citations = []
        verified = set()
        for fragment_id in observation.evidence_fragment_ids:
            fragment = repository.get_fragment(fragment_id)
            source = repository.get_artifact(fragment.artifact_id)
            citations.append({"source_uri": source.source_uri, "fragment_id": fragment_id})
            verified.update(index for index, citation in enumerate(expected.citations)
                            if citation.source_uri == source.source_uri and citation.quote in fragment.content)
        validation = repository.validations_for(observation.observation_id)
        ready = bool(validation) and validation[-1].technical_valid and validation[-1].scientific_outcome == "supported_draft"
        recorded.append({"observation_id": observation.observation_id, "value": observation.value,
                         "unit": observation.unit, "citations": citations,
                         "validation": validation[-1].scientific_outcome if validation else None})
        if _value_matches(observation, expected):
            matching_value = True
            if len(verified) == len(expected.citations):
                matching_citations = True
                validation_failed |= not ready
        else:
            contrary_value = True

    if expected.outcome == "abstain" and recorded:
        code = "expected_abstention"
    elif not recorded:
        reached = all(any(citation.quote in text for text in inspected_fragments.get(citation.source_uri, ()))
                      for citation in expected.citations)
        code = ("missing_observation" if expected.outcome == "supported" else None) if reached else "unreached_evidence"
    elif not matching_value:
        code = "value_or_unit_mismatch"
    elif contrary_value:
        code = "conflicting_observations"
    elif not matching_citations:
        code = "citation_mismatch"
    elif validation_failed:
        code = "not_supported_by_validation"
    else:
        code = None
    return {"attribute": expected.attribute_id, "code": code, "observations": recorded}


def _unlisted_observation(
    repository: ScientificRepository, observation: Observation, expected_keys: set[tuple[str, str]],
) -> bool:
    if repository.entity_normalization_output_id(observation.observation_id) is not None:
        return False
    labels = repository.get_entity(observation.entity_id).labels
    return all((_label(label), observation.attribute_id) not in expected_keys for label in labels)


def evaluate_development_suite(
    package: ProjectPackage, suite: DevelopmentSuite, corpus: Path, *, output: Path, backend: ReasoningBackend,
) -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    fields = package.output_schema.get("properties", {})
    for number, case in enumerate(suite.cases, 1):
        case_output = output / f"case-{number}"
        reasoning = DevelopmentReasoning(backend)
        execution_task = case.task.model_copy(update={"expected_stop_reason": None})
        replay, app = execute_design_replay(package, execution_task, corpus, output=case_output, backend=reasoning)
        rounds = replay.get("rounds", [])
        inspected: dict[str, list[str]] = {}
        for fragment_id in sorted(reasoning.inspected_fragments):
            fragment = app.repository.get_fragment(fragment_id)
            source = app.repository.get_artifact(fragment.artifact_id)
            inspected.setdefault(source.source_uri, []).append(fragment.content)
        observations = app.observations()
        checks = [_score_expectation(expected, observations, app.repository, inspected) for expected in case.expectations]
        for check in checks:
            if check["attribute"] not in fields:
                check["code"] = "missing_workflow_field"
        failures = [{"code": check["code"], **({"attribute": check["attribute"]} if check["attribute"] in fields else {})}
                    for check in checks if check["code"]]
        expected_keys = {(_label(item.entity_label), item.attribute_id) for item in case.expectations}
        extras = [item.observation_id for item in observations
                  if item.value is not None and _unlisted_observation(app.repository, item, expected_keys)]
        unlisted = extras if case.reference_semantics == "exact" else []
        unassessed = extras if case.reference_semantics == "partial" else []
        if unlisted:
            failures.append({"code": "unexpected_observation"})
        stops = case.accepted_stop_reasons or ((case.task.expected_stop_reason,) if case.task.expected_stop_reason else ())
        clears = replay_clears(replay["state"], replay["stop_reason"], stops)
        if not clears:
            failure = "stop_mismatch" if rounds and stops and replay["stop_reason"] not in stops else "execution_unavailable"
            failures.append({"code": failure})
        # Persist the observed runtime receipt without the legacy replay gate or reference labels.
        receipt = {key: value for key, value in replay.items()
                   if key not in {"expected_stop_reason", "matches_expectation", "supports_clearance"}}
        case_evaluation = {
            "replay": receipt,
            "checks": checks,
            "reasoning_calls_attempted": reasoning.calls,
            "inspected_fragments": sorted(reasoning.inspected_fragments),
            "unlisted_observations": unlisted,
            "unassessed_observations": unassessed,
            "failures": failures,
            "passed": not failures,
        }
        if case.reference_authority is not None:
            case_evaluation["reference_authority"] = case.reference_authority.model_dump(mode="json", exclude_none=True)
        (case_output / "evaluation.json").write_text(json.dumps(case_evaluation, indent=2), encoding="utf-8")
        cases.append({"case": number, "reference_semantics": case.reference_semantics, "passed": not failures, "rounds": len(rounds),
                      "provider_requests": replay["provider_requests"], "reasoning_calls": reasoning.calls,
                      "failures": failures})
    passed = sum(case["passed"] for case in cases)
    return {"cases": cases, "passed_cases": passed, "supports_clearance": passed == len(cases)}


def record_development_inputs(suite: DevelopmentSuite, corpus: Path, output: Path) -> None:
    manifest = {"partition": "development", "cases": len(suite.cases),
                "suite_sha256": hashlib.sha256(suite.model_dump_json().encode("utf-8")).hexdigest(),
                "corpus_sha256": hashlib.sha256(corpus.read_bytes()).hexdigest()}
    (output / "development-inputs.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
