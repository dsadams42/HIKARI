"""Provider protocols for backend-independent multilingual processing."""

from __future__ import annotations

from typing import Protocol

from hikari.multilingual.models import (
    LanguageIdentification,
    TranslationRequest,
    TranslationResult,
)


class LanguageDetector(Protocol):
    detector_id: str

    def identify(
        self, text: str, *, candidate_languages: tuple[str, ...] = ()
    ) -> LanguageIdentification: ...


class TranslationProvider(Protocol):
    provider_id: str

    def supports(self, source_language: str, target_language: str) -> bool: ...

    def translate(self, request: TranslationRequest) -> TranslationResult: ...


__all__ = ["LanguageDetector", "TranslationProvider"]
