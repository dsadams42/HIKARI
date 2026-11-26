"""Disaggregated multilingual evidence-processing evaluation metrics."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.multilingual.models import LanguageTag


class TranslationEvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TranslationVerificationKind(str, Enum):
    DETERMINISTIC_MOCK = "deterministic_mock"
    REAL_LOCAL_MODEL = "real_local_model"


class TranslationEvaluationCase(TranslationEvaluationModel):
    case_id: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_language: LanguageTag
    target_language: LanguageTag
    verification_kind: TranslationVerificationKind
    route_verified: bool
    identification_correct: bool | None = None
    preservation_passed: bool
    extraction_correct: bool | None = None
    evidence_supported: bool | None = None
    abstained: bool
    abstention_expected: bool
    ambiguity_identified: bool
    ambiguity_expected: bool
    review_required: bool
    runtime_ms: float = Field(ge=0)

    @model_validator(mode="after")
    def real_routes_only(self) -> TranslationEvaluationCase:
        if (
            self.route_verified
            and self.verification_kind
            is not TranslationVerificationKind.REAL_LOCAL_MODEL
        ):
            raise ValueError(
                "route verification requires real local-model execution evidence"
            )
        return self


class TranslationRouteMetrics(TranslationEvaluationModel):
    provider_id: str
    model_id: str
    model_digest: str
    route: tuple[LanguageTag, LanguageTag]
    verification_kind: TranslationVerificationKind
    route_verified: bool
    case_count: int = Field(gt=0)
    identification_accuracy: float | None = Field(default=None, ge=0, le=1)
    preservation_rate: float = Field(ge=0, le=1)
    extraction_correctness: float | None = Field(default=None, ge=0, le=1)
    evidence_support_rate: float | None = Field(default=None, ge=0, le=1)
    appropriate_abstention_rate: float = Field(ge=0, le=1)
    ambiguity_identification_rate: float = Field(ge=0, le=1)
    review_rate: float = Field(ge=0, le=1)
    average_runtime_ms: float = Field(ge=0)


def _optional_rate(values: list[bool | None]) -> float | None:
    known = [value for value in values if value is not None]
    return sum(known) / len(known) if known else None


def aggregate_translation_metrics(
    cases: tuple[TranslationEvaluationCase, ...],
) -> tuple[TranslationRouteMetrics, ...]:
    """Aggregate by provider/model/route without collapsing scientific dimensions."""

    groups: dict[
        tuple[str, str, str, str, str, TranslationVerificationKind],
        list[TranslationEvaluationCase],
    ] = defaultdict(list)
    for case in cases:
        key = (
            case.provider_id,
            case.model_id,
            case.model_digest,
            case.source_language,
            case.target_language,
            case.verification_kind,
        )
        groups[key].append(case)
    output = []
    for key in sorted(groups, key=lambda item: tuple(str(part) for part in item)):
        items = groups[key]
        provider, model, digest, source, target, verification = key
        count = len(items)
        output.append(
            TranslationRouteMetrics(
                provider_id=provider,
                model_id=model,
                model_digest=digest,
                route=(source, target),
                verification_kind=verification,
                route_verified=all(item.route_verified for item in items),
                case_count=count,
                identification_accuracy=_optional_rate(
                    [item.identification_correct for item in items]
                ),
                preservation_rate=sum(item.preservation_passed for item in items)
                / count,
                extraction_correctness=_optional_rate(
                    [item.extraction_correct for item in items]
                ),
                evidence_support_rate=_optional_rate(
                    [item.evidence_supported for item in items]
                ),
                appropriate_abstention_rate=sum(
                    item.abstained == item.abstention_expected for item in items
                )
                / count,
                ambiguity_identification_rate=sum(
                    item.ambiguity_identified == item.ambiguity_expected
                    for item in items
                )
                / count,
                review_rate=sum(item.review_required for item in items) / count,
                average_runtime_ms=sum(item.runtime_ms for item in items) / count,
            )
        )
    return tuple(output)


__all__ = [
    "TranslationEvaluationCase",
    "TranslationRouteMetrics",
    "TranslationVerificationKind",
    "aggregate_translation_metrics",
]
