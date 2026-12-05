"""Evaluator-owned scientific and operational measurements for candidate replay."""

from __future__ import annotations

from statistics import mean
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field


class _EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class DevelopmentEvaluationContract(_EvaluationModel):
    execution_replicates: int = Field(default=1, ge=1, le=3)
    minimum_completion_rate: float = Field(default=0.0, ge=0, le=1)


IntegrityFailure = Literal[
    "missing_workflow_field", "expected_abstention", "value_or_unit_mismatch", "conflicting_observations",
    "citation_mismatch", "not_supported_by_validation", "unexpected_observation", "unsupported_unlisted_observation",
]
INTEGRITY_FAILURES = frozenset(get_args(IntegrityFailure))


class ReplayCosts(_EvaluationModel):
    provider_requests: int
    reasoning_calls: int
    runtime_seconds: float
    input_tokens: int | None
    output_tokens: int | None


class DevelopmentReplicateScore(_EvaluationModel):
    replicate: int
    status: Literal["completed", "incomplete", "technical_failure"]
    correct_coverage: float | None
    appropriate_abstention: float | None
    incorrect_abstention: float | None
    integrity_failures: tuple[IntegrityFailure, ...]
    cost: ReplayCosts


class DevelopmentCaseScore(_EvaluationModel):
    case: int
    replicates: tuple[DevelopmentReplicateScore, ...]
    correct_coverage: float | None
    appropriate_abstention: float | None
    incorrect_abstention: float | None
    completion_rate: float
    technical_failure_rate: float
    integrity_failure_rate: float
    unstable: bool


class DevelopmentScientificEvaluation(_EvaluationModel):
    execution_replicates: int
    minimum_completion_rate: float
    integrity_admissible: bool
    supports_selection: bool
    correct_coverage: float | None
    appropriate_abstention: float | None
    incorrect_abstention: float | None
    completion_rate: float
    technical_failure_rate: float
    integrity_failure_rate: float
    unstable_cases: tuple[int, ...]
    cost: ReplayCosts
    cases: tuple[DevelopmentCaseScore, ...]


def pareto_dominates(
    left: tuple[float | int | None, ...], right: tuple[float | int | None, ...],
) -> bool:
    """Check lower-is-better coordinates without crediting missing measurements."""
    pairs = []
    for before, after in zip(left, right, strict=True):
        if before is None or after is None:
            if before != after:
                return False
        else:
            pairs.append((before, after))
    return all(before <= after for before, after in pairs) and any(before < after for before, after in pairs)


def observed_mean(values: tuple[float | int | None, ...]) -> float | None:
    observed = [value for value in values if value is not None]
    return mean(observed) if observed else None


def score_case(case: int, replicates: tuple[DevelopmentReplicateScore, ...], *, unstable: bool) -> DevelopmentCaseScore:
    return DevelopmentCaseScore(
        case=case, replicates=replicates,
        correct_coverage=observed_mean(tuple(item.correct_coverage for item in replicates)),
        appropriate_abstention=observed_mean(tuple(item.appropriate_abstention for item in replicates)),
        incorrect_abstention=observed_mean(tuple(item.incorrect_abstention for item in replicates)),
        completion_rate=mean(item.status == "completed" for item in replicates),
        technical_failure_rate=mean(item.status == "technical_failure" for item in replicates),
        integrity_failure_rate=mean(bool(item.integrity_failures) for item in replicates),
        unstable=unstable,
    )


def score_suite(
    contract: DevelopmentEvaluationContract, cases: tuple[DevelopmentCaseScore, ...],
) -> DevelopmentScientificEvaluation:
    costs = tuple(item.cost for case in cases for item in case.replicates)
    inputs = tuple(item.input_tokens for item in costs)
    outputs = tuple(item.output_tokens for item in costs)
    integrity_failure_rate = mean(case.integrity_failure_rate for case in cases)
    completion_rate = mean(case.completion_rate for case in cases)
    return DevelopmentScientificEvaluation(
        execution_replicates=contract.execution_replicates, minimum_completion_rate=contract.minimum_completion_rate,
        integrity_admissible=integrity_failure_rate == 0,
        supports_selection=(integrity_failure_rate == 0 and completion_rate >= contract.minimum_completion_rate
                            and all(case.completion_rate > 0 for case in cases)),
        correct_coverage=observed_mean(tuple(case.correct_coverage for case in cases)),
        appropriate_abstention=observed_mean(tuple(case.appropriate_abstention for case in cases)),
        incorrect_abstention=observed_mean(tuple(case.incorrect_abstention for case in cases)),
        completion_rate=completion_rate,
        technical_failure_rate=mean(case.technical_failure_rate for case in cases),
        integrity_failure_rate=integrity_failure_rate,
        unstable_cases=tuple(case.case for case in cases if case.unstable),
        cost=ReplayCosts(
            provider_requests=sum(item.provider_requests for item in costs),
            reasoning_calls=sum(item.reasoning_calls for item in costs),
            runtime_seconds=sum(item.runtime_seconds for item in costs),
            input_tokens=sum(value for value in inputs if value is not None) if None not in inputs else None,
            output_tokens=sum(value for value in outputs if value is not None) if None not in outputs else None,
        ),
        cases=cases,
    )
