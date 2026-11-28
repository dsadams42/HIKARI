"""Scientific, evidence, abstention, and operational evaluation metrics."""

from __future__ import annotations

from collections.abc import Mapping, Set
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from hikari.evaluation.matching import MatchingResult


class EvaluationMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    record_correctness: float = Field(ge=0, le=1)
    field_correctness: float = Field(ge=0, le=1)
    reference_coverage: float = Field(ge=0, le=1)
    correct_coverage: float = Field(ge=0, le=1)
    provenance_completeness: float = Field(ge=0, le=1)
    unsupported_observation_rate: float = Field(ge=0, le=1)
    support_unassessed_records: int | None = Field(default=None, ge=0)
    appropriate_abstention: float | None = Field(default=None, ge=0, le=1)
    matched_records: int = Field(ge=0)
    reference_records: int = Field(ge=0)
    predicted_records: int = Field(ge=0)
    reasoning_calls: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    runtime_seconds: float = Field(ge=0)


def calculate_metrics(
    matching: MatchingResult,
    *,
    predictions: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    reference_count: int,
    exposed_fragment_ids: Set[str] = frozenset(),
    reference_evidence: Mapping[int, Set[str]] | None = None,
    expected_abstention_keys: set[tuple[Any, ...]] | None = None,
    actual_abstention_keys: set[tuple[Any, ...]] | None = None,
    reasoning_calls: int = 0,
    tool_calls: int = 0,
    runtime_seconds: float = 0,
) -> EvaluationMetrics:
    matched = len(matching.matches)
    correct_records = sum(match.record_correct for match in matching.matches)
    fields = [field for match in matching.matches for field in match.fields]
    correct_fields = sum(field.correct for field in fields)
    prediction_count = len(predictions)
    with_provenance = unsupported = support_unassessed = 0
    reference_evidence = reference_evidence or {}
    matches_by_prediction = {match.prediction_index: match for match in matching.matches}
    for index, prediction in enumerate(predictions):
        citations = citation_fragment_ids(prediction.get("evidence_fragment_ids"))
        if not citations or not citations <= exposed_fragment_ids:
            unsupported += 1
            continue
        with_provenance += 1
        match = matches_by_prediction.get(index)
        if match is None or (expected := reference_evidence.get(match.reference_index)) is None:
            support_unassessed += 1
        elif not match.record_correct or not expected <= citations:
            unsupported += 1
    abstention = _abstention_score(
        expected_abstention_keys, actual_abstention_keys
    )
    return EvaluationMetrics(
        record_correctness=correct_records / matched if matched else 0,
        field_correctness=correct_fields / len(fields) if fields else 0,
        reference_coverage=matched / reference_count if reference_count else 0,
        correct_coverage=correct_records / reference_count if reference_count else 0,
        provenance_completeness=with_provenance / prediction_count if prediction_count else 0,
        unsupported_observation_rate=unsupported / prediction_count if prediction_count else 0,
        support_unassessed_records=support_unassessed,
        appropriate_abstention=abstention,
        matched_records=matched,
        reference_records=reference_count,
        predicted_records=prediction_count,
        reasoning_calls=reasoning_calls,
        tool_calls=tool_calls,
        runtime_seconds=runtime_seconds,
    )


def citation_fragment_ids(value: object) -> frozenset[str]:
    """Read a complete citation array or return an empty set for invalid input."""
    if not isinstance(value, (list, tuple)) or not all(
        isinstance(identifier, str) and identifier.strip() for identifier in value
    ):
        return frozenset()
    return frozenset(value)


def _abstention_score(
    expected: set[tuple[Any, ...]] | None,
    actual: set[tuple[Any, ...]] | None,
) -> float | None:
    if expected is None:
        return None
    actual = actual or set()
    union = expected | actual
    return len(expected & actual) / len(union) if union else 1.0


__all__ = ["EvaluationMetrics", "calculate_metrics", "citation_fragment_ids"]
