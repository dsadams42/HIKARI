"""Treatment-neutral record matching for scientific evaluation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MatchingModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class MatchingConfig(MatchingModel):
    key_fields: tuple[str, ...] = Field(min_length=1)
    evaluated_fields: tuple[str, ...] = Field(min_length=1)
    numerical_tolerances: dict[str, float] = Field(default_factory=dict)
    ignored_fields: tuple[str, ...] = ()


class FieldMatch(MatchingModel):
    field: str
    reference_value: Any
    predicted_value: Any
    correct: bool
    absolute_error: float | None = None


class RecordMatch(MatchingModel):
    key: tuple[Any, ...]
    prediction_index: int
    reference_index: int
    fields: tuple[FieldMatch, ...]
    record_correct: bool


class MatchingResult(MatchingModel):
    matches: tuple[RecordMatch, ...]
    unmatched_prediction_indices: tuple[int, ...]
    unmatched_reference_indices: tuple[int, ...]


def match_records(
    predictions: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    references: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    config: MatchingConfig,
) -> MatchingResult:
    prediction_index = _index_records(predictions, config.key_fields, "prediction")
    reference_index = _index_records(references, config.key_fields, "reference")
    common = sorted(set(prediction_index) & set(reference_index), key=repr)
    matches: list[RecordMatch] = []
    for key in common:
        predicted_position = prediction_index[key]
        reference_position = reference_index[key]
        predicted = predictions[predicted_position]
        reference = references[reference_position]
        field_matches = compare_record_fields(predicted, reference, config)
        matches.append(
            RecordMatch(
                key=key,
                prediction_index=predicted_position,
                reference_index=reference_position,
                fields=field_matches,
                record_correct=bool(field_matches)
                and all(field.correct for field in field_matches),
            )
        )
    unmatched_predictions = tuple(
        sorted(index for key, index in prediction_index.items() if key not in reference_index)
    )
    unmatched_references = tuple(
        sorted(index for key, index in reference_index.items() if key not in prediction_index)
    )
    return MatchingResult(
        matches=tuple(matches),
        unmatched_prediction_indices=unmatched_predictions,
        unmatched_reference_indices=unmatched_references,
    )


def compare_record_fields(
    predicted: dict[str, Any], reference: dict[str, Any], config: MatchingConfig,
) -> tuple[FieldMatch, ...]:
    return tuple(
        _compare_field(field, predicted.get(field), reference.get(field), config.numerical_tolerances.get(field))
        for field in config.evaluated_fields
        if field not in config.ignored_fields
    )


def _index_records(
    records: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    key_fields: tuple[str, ...],
    kind: str,
) -> dict[tuple[Any, ...], int]:
    result: dict[tuple[Any, ...], int] = {}
    for index, record in enumerate(records):
        try:
            key = tuple(record[field] for field in key_fields)
        except KeyError as exc:
            raise ValueError(f"{kind} record {index} lacks matching key field {exc.args[0]}") from exc
        if key in result:
            raise ValueError(f"duplicate matching key in {kind} records: {key!r}")
        result[key] = index
    return result


def _compare_field(
    field: str,
    predicted: Any,
    reference: Any,
    tolerance: float | None,
) -> FieldMatch:
    absolute_error: float | None = None
    if (
        tolerance is not None
        and isinstance(predicted, (int, float))
        and not isinstance(predicted, bool)
        and isinstance(reference, (int, float))
        and not isinstance(reference, bool)
    ):
        absolute_error = abs(float(predicted) - float(reference))
        correct = absolute_error <= tolerance
    else:
        correct = isinstance(predicted, bool) == isinstance(reference, bool) and predicted == reference
    return FieldMatch(
        field=field,
        reference_value=reference,
        predicted_value=predicted,
        correct=correct,
        absolute_error=absolute_error,
    )


__all__ = [
    "FieldMatch",
    "MatchingConfig",
    "MatchingResult",
    "RecordMatch",
    "compare_record_fields",
    "match_records",
]
