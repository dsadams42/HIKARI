"""Deterministic multilingual providers for infrastructure tests."""

from __future__ import annotations

import hashlib

from hikari.multilingual.models import (
    LanguageCandidate,
    LanguageIdentification,
    TranslationRequest,
    TranslationResult,
)


class FakeLanguageDetector:
    detector_id = "fake-detector"

    def __init__(self, *, default_language: str) -> None:
        self.default_language = default_language
        self.calls: list[str] = []

    def identify(
        self, text: str, *, candidate_languages: tuple[str, ...] = ()
    ) -> LanguageIdentification:
        del candidate_languages
        self.calls.append(text)
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return LanguageIdentification(
            identification_id=f"language-{digest}",
            fragment_id=f"fragment-{digest}",
            detected_language=self.default_language,
            candidates=(
                LanguageCandidate(
                    language=self.default_language,
                    score=1.0,
                    score_description="deterministic test score",
                ),
            ),
            detector_id=self.detector_id,
            detector_version="1.0",
        )


class FakeTranslationProvider:
    provider_id = "fake-translator"

    def __init__(self, translations: dict[tuple[str, str], str]) -> None:
        self.translations = translations
        self.calls: list[TranslationRequest] = []

    def supports(self, source_language: str, target_language: str) -> bool:
        return (source_language, target_language) in self.translations

    def translate(self, request: TranslationRequest) -> TranslationResult:
        self.calls.append(request)
        route = (request.source_language, request.target_language)
        try:
            translated = self.translations[route]
        except KeyError as exc:
            raise ValueError(f"unsupported translation route: {route}") from exc
        return TranslationResult(
            translated_text=translated,
            provider_id=self.provider_id,
            provider_version="1.0",
            model_id=f"fixture-{request.source_language}-{request.target_language}",
            model_digest=hashlib.sha256("/".join(route).encode("utf-8")).hexdigest(),
            route=route,
        )


__all__ = ["FakeLanguageDetector", "FakeTranslationProvider"]
