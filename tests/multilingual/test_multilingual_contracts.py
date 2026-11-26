from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.evidence.models import Claim, ClaimType, Observation
from hikari.multilingual.models import (
    LanguageCandidate,
    LanguageIdentification,
    PreservationCheck,
    TranslationInterpretation,
    TranslationRecord,
    TranslationRequest,
)
from hikari.multilingual.testing import FakeLanguageDetector, FakeTranslationProvider


@pytest.mark.parametrize("tag", ["ru", "es-419", "zh-Hant"])
def test_language_contract_accepts_bcp47_style_tags(tag: str) -> None:
    candidate = LanguageCandidate(
        language=tag,
        score=0.9,
        score_description="provider-specific relative score",
    )
    assert candidate.language == tag


@pytest.mark.parametrize("tag", ["", "r", "english", "en_US", "x-@"])
def test_language_contract_rejects_malformed_tags(tag: str) -> None:
    with pytest.raises(ValidationError):
        LanguageCandidate(
            language=tag,
            score=0.9,
            score_description="provider-specific relative score",
        )


def test_translation_and_interpretation_remain_separate_immutable_records() -> None:
    identification = LanguageIdentification(
        identification_id="language-fragment-1",
        fragment_id="fragment-1",
        detected_language="ru",
        candidates=(
            LanguageCandidate(
                language="ru", score=0.99, score_description="relative score"
            ),
        ),
        detector_id="fake-detector",
        detector_version="1.0",
    )
    translation = TranslationRecord(
        translation_id="translation-fragment-1-en",
        fragment_id="fragment-1",
        language_identification_id=identification.identification_id,
        source_language="ru",
        target_language="en",
        original_content_hash="a" * 64,
        literal_text="The reported value is 12 mg/L.",
        provider_id="fake-translator",
        model_id="fixture-ru-en",
        model_digest="b" * 64,
        route=("ru", "en"),
        preservation_checks=(
            PreservationCheck(
                check_type="numbers",
                passed=True,
                source_values=("12",),
                translated_values=("12",),
            ),
        ),
    )
    interpretation = TranslationInterpretation(
        interpretation_id="interpretation-fragment-1",
        translation_id=translation.translation_id,
        interpreted_text="A concentration of 12 milligrams per litre was reported.",
        backend_id="mock",
        alternatives=("The source could refer to a detection threshold.",),
        review_required=True,
    )

    assert translation.literal_text != interpretation.interpreted_text
    with pytest.raises(ValidationError):
        translation.literal_text = "changed"  # type: ignore[invalid-assignment]


def test_claims_and_observations_retain_original_and_translation_references() -> None:
    claim = Claim(
        claim_id="claim-1",
        subject_entity_id="station-1",
        predicate="concentration",
        object_value=12,
        claim_type=ClaimType.INTERPRETED,
        evidence_fragment_ids=("fragment-1",),
        translation_record_ids=("translation-1",),
        translation_interpretation_ids=("interpretation-1",),
    )
    observation = Observation(
        observation_id="observation-1",
        entity_id="station-1",
        attribute_id="concentration",
        value=12,
        evidence_fragment_ids=("fragment-1",),
        translation_record_ids=("translation-1",),
        translation_interpretation_ids=("interpretation-1",),
    )

    assert claim.evidence_fragment_ids == observation.evidence_fragment_ids
    assert observation.translation_record_ids == ("translation-1",)


def test_fake_providers_record_calls_and_respect_routes() -> None:
    detector = FakeLanguageDetector(default_language="es")
    provider = FakeTranslationProvider({("es", "en"): "reported value 7"})
    identification = detector.identify("valor informado 7")
    request = TranslationRequest(
        request_id="translation-request-1",
        fragment_id="fragment-1",
        source_text="valor informado 7",
        source_language=identification.detected_language or "und",
        target_language="en",
    )
    result = provider.translate(request)

    assert detector.calls == ["valor informado 7"]
    assert provider.calls == [request]
    assert provider.supports("es", "en")
    assert not provider.supports("ru", "en")
    assert result.translated_text == "reported value 7"

