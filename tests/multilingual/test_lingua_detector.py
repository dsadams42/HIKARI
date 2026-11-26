from __future__ import annotations

import pytest

from hikari.multilingual.lingua_detector import LinguaLanguageDetector


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The monitoring station reported a new measurement yesterday.", "en"),
        ("La estación de monitoreo informó una nueva medición ayer.", "es"),
        ("Станция мониторинга сообщила о новом измерении вчера.", "ru"),
        ("أبلغت محطة المراقبة عن قياس جديد أمس.", "ar"),
        ("监测站昨天报告了一项新的测量结果。", "zh"),
    ],
)
def test_lingua_detects_multiple_language_families(text: str, expected: str) -> None:
    result = LinguaLanguageDetector().identify(text)

    assert result.detected_language == expected
    assert result.detector_id == "lingua"
    assert result.detector_version
    assert result.candidates


def test_lingua_respects_candidate_languages() -> None:
    result = LinguaLanguageDetector().identify(
        "La estación informó una medición.", candidate_languages=("es", "pt")
    )
    assert result.detected_language == "es"
    assert {item.language for item in result.candidates} <= {"es", "pt"}


def test_lingua_accepts_one_expected_language_without_crashing() -> None:
    result = LinguaLanguageDetector().identify(
        "La estación informó una medición.", candidate_languages=("es",)
    )
    assert result.detected_language == "es"


@pytest.mark.parametrize("text", ["12.5", "-73.2, 41.0", "x"])
def test_lingua_marks_insufficient_text_indeterminate(text: str) -> None:
    result = LinguaLanguageDetector().identify(text)
    assert result.detected_language is None
    assert result.indeterminate_reason
    assert result.review_required


def test_lingua_marks_mixed_language_text_for_review() -> None:
    result = LinguaLanguageDetector().identify(
        "The station is active. Станция находится в северном районе."
    )
    assert result.detected_language is not None
    assert result.review_required
    assert len({span.language for span in result.spans}) >= 2

