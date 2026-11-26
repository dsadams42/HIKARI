"""Immutable contracts for multilingual scientific evidence processing."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN


LanguageTag = Annotated[
    str,
    StringConstraints(pattern=r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"),
]


class MultilingualModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LanguageCandidate(MultilingualModel):
    language: LanguageTag
    score: float = Field(ge=0)
    score_description: str = Field(min_length=1)


class LanguageSpan(MultilingualModel):
    language: LanguageTag
    character_start: int = Field(ge=0)
    character_end: int = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self) -> LanguageSpan:
        if self.character_end <= self.character_start:
            raise ValueError("language span end must follow its start")
        return self


class LanguageIdentification(MultilingualModel):
    identification_id: str = Field(pattern=IDENTIFIER_PATTERN)
    fragment_id: str = Field(min_length=1)
    detected_language: LanguageTag | None = None
    candidates: tuple[LanguageCandidate, ...] = ()
    spans: tuple[LanguageSpan, ...] = ()
    detector_id: str = Field(min_length=1)
    detector_version: str = Field(min_length=1)
    model_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    score_description: str | None = None
    indeterminate_reason: str | None = None
    warnings: tuple[str, ...] = ()
    review_required: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def identified_or_explained(self) -> LanguageIdentification:
        if self.detected_language is None and not self.indeterminate_reason:
            raise ValueError("indeterminate language requires a reason")
        if self.detected_language is not None and self.indeterminate_reason:
            raise ValueError("identified language cannot have an indeterminate reason")
        return self


class PreservationCheck(MultilingualModel):
    check_type: str = Field(pattern=IDENTIFIER_PATTERN)
    passed: bool
    source_values: tuple[str, ...] = ()
    translated_values: tuple[str, ...] = ()
    details: str | None = None


class TranslationDisposition(str, Enum):
    SUPPORTED = "supported"
    AMBIGUOUS = "ambiguous"
    INVARIANT_FAILURE = "invariant_failure"
    UNSUPPORTED_LANGUAGE = "unsupported_language"
    MISSING_MODEL = "missing_model"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"


class TranslationRequest(MultilingualModel):
    request_id: str = Field(pattern=IDENTIFIER_PATTERN)
    fragment_id: str = Field(min_length=1)
    source_text: str = Field(min_length=1)
    source_language: LanguageTag
    target_language: LanguageTag
    glossary: dict[str, str] = Field(default_factory=dict)
    max_output_characters: int = Field(default=100_000, gt=0)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TranslationResult(MultilingualModel):
    translated_text: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    provider_version: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    route: tuple[LanguageTag, ...] = Field(min_length=2)
    runtime_ms: float = Field(default=0, ge=0)
    warnings: tuple[str, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)


class TranslationRecord(MultilingualModel):
    translation_id: str = Field(pattern=IDENTIFIER_PATTERN)
    fragment_id: str = Field(min_length=1)
    language_identification_id: str = Field(pattern=IDENTIFIER_PATTERN)
    request_id: str = Field(default="legacy-translation-request", pattern=IDENTIFIER_PATTERN)
    policy_digest: str = Field(default="0" * 64, pattern=r"^[0-9a-f]{64}$")
    source_language: LanguageTag
    target_language: LanguageTag
    original_content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    literal_text: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    provider_version: str = "unknown"
    model_id: str = Field(min_length=1)
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    route: tuple[LanguageTag, ...] = Field(min_length=2)
    runtime_ms: float = Field(default=0, ge=0)
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    glossary_id: str | None = None
    glossary_version: str | None = None
    preservation_checks: tuple[PreservationCheck, ...] = ()
    disposition: TranslationDisposition = TranslationDisposition.SUPPORTED
    warnings: tuple[str, ...] = ()
    ambiguities: tuple[str, ...] = ()
    review_required: bool = False
    supersedes_translation_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class TranslationInterpretation(MultilingualModel):
    interpretation_id: str = Field(pattern=IDENTIFIER_PATTERN)
    translation_id: str = Field(pattern=IDENTIFIER_PATTERN)
    interpreted_text: str = Field(min_length=1)
    backend_id: str = Field(min_length=1)
    model_id: str | None = None
    glossary_refs: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    preservation_checks: tuple[PreservationCheck, ...] = ()
    review_required: bool = False
    supersedes_interpretation_id: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


__all__ = [
    "LanguageCandidate",
    "LanguageIdentification",
    "LanguageSpan",
    "LanguageTag",
    "PreservationCheck",
    "TranslationDisposition",
    "TranslationInterpretation",
    "TranslationRecord",
    "TranslationRequest",
    "TranslationResult",
]
