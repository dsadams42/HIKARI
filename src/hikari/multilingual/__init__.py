"""Explicit language detection, translation, and interpretation contracts."""

from hikari.multilingual.base import LanguageDetector, TranslationProvider
from hikari.multilingual.models import (
    LanguageCandidate,
    LanguageIdentification,
    LanguageSpan,
    PreservationCheck,
    TranslationDisposition,
    TranslationInterpretation,
    TranslationRecord,
    TranslationRequest,
    TranslationResult,
)

__all__ = [
    "LanguageCandidate",
    "LanguageDetector",
    "LanguageIdentification",
    "LanguageSpan",
    "PreservationCheck",
    "TranslationDisposition",
    "TranslationInterpretation",
    "TranslationProvider",
    "TranslationRecord",
    "TranslationRequest",
    "TranslationResult",
]
