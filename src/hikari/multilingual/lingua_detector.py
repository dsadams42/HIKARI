"""Local Lingua adapter with explicit indeterminate and mixed-language states."""

from __future__ import annotations

import hashlib
from importlib.metadata import version
from typing import Any

from lingua import Language, LanguageDetector, LanguageDetectorBuilder

from hikari.multilingual.models import (
    LanguageCandidate,
    LanguageIdentification,
    LanguageSpan,
)


def _tag(language: Language) -> str:
    code = language.iso_code_639_1
    if code is None:
        raise ValueError(f"Lingua language lacks ISO 639-1 code: {language.name}")
    return code.name.lower()


_BY_TAG = {_tag(language): language for language in Language.all()}


class LinguaLanguageDetector:
    detector_id = "lingua"

    def __init__(self, languages: tuple[str, ...] = ()) -> None:
        self.languages = languages
        self.detector_version = version("lingua-language-detector")
        self._detectors: dict[tuple[str, ...], LanguageDetector] = {}

    def _detector(self, candidate_languages: tuple[str, ...]) -> LanguageDetector:
        selected = candidate_languages or self.languages
        normalized = tuple(sorted({item.split("-", 1)[0].lower() for item in selected}))
        if normalized not in self._detectors:
            if normalized:
                try:
                    languages = tuple(_BY_TAG[item] for item in normalized)
                except KeyError as exc:
                    raise ValueError(f"unsupported Lingua language tag: {exc.args[0]}") from exc
                builder = (
                    LanguageDetectorBuilder.from_languages(*languages)
                    if len(languages) >= 2
                    else LanguageDetectorBuilder.from_all_languages()
                )
            else:
                builder = LanguageDetectorBuilder.from_all_languages()
            self._detectors[normalized] = builder.build()
        return self._detectors[normalized]

    def identify(
        self, text: str, *, candidate_languages: tuple[str, ...] = ()
    ) -> LanguageIdentification:
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]
        base: dict[str, Any] = {
            "identification_id": f"language-{digest}",
            "fragment_id": f"fragment-{digest}",
            "detector_id": self.detector_id,
            "detector_version": self.detector_version,
            "score_description": "Lingua relative confidence value; not a calibrated probability.",
        }
        if sum(character.isalpha() for character in text) < 2:
            return LanguageIdentification(
                **base,
                detected_language=None,
                indeterminate_reason="Text contains insufficient linguistic content.",
                review_required=True,
            )
        detector = self._detector(candidate_languages)
        values = detector.compute_language_confidence_values(text)
        detected = detector.detect_language_of(text)
        if detected is None:
            return LanguageIdentification(
                **base,
                detected_language=None,
                indeterminate_reason="Lingua could not identify the text language.",
                review_required=True,
            )
        candidates = tuple(
            LanguageCandidate(
                language=_tag(item.language),
                score=item.value,
                score_description="Lingua relative confidence value; not calibrated.",
            )
            for item in values[:5]
        )
        raw_spans = detector.detect_multiple_languages_of(text)
        spans = tuple(
            LanguageSpan(
                language=_tag(item.language),
                character_start=item.start_index,
                character_end=item.end_index,
            )
            for item in raw_spans
            if item.end_index > item.start_index
        )
        mixed = len({item.language for item in spans}) > 1
        return LanguageIdentification(
            **base,
            detected_language=_tag(detected),
            candidates=candidates,
            spans=spans,
            warnings=("Mixed-language text detected.",) if mixed else (),
            review_required=mixed,
        )


__all__ = ["LinguaLanguageDetector"]
