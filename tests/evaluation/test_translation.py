from __future__ import annotations

import pytest

from hikari.evaluation.translation import (
    TranslationEvaluationCase,
    TranslationVerificationKind,
    aggregate_translation_metrics,
)


def test_translation_metrics_are_separate_by_provider_model_route_and_verification() -> None:
    cases = (
        TranslationEvaluationCase(
            case_id="mock-es-1",
            provider_id="fixture",
            model_id="fixture-es-en",
            model_digest="a" * 64,
            source_language="es",
            target_language="en",
            verification_kind=TranslationVerificationKind.DETERMINISTIC_MOCK,
            route_verified=False,
            identification_correct=True,
            preservation_passed=True,
            extraction_correct=True,
            evidence_supported=True,
            abstained=False,
            abstention_expected=False,
            ambiguity_identified=False,
            ambiguity_expected=False,
            review_required=False,
            runtime_ms=2.0,
        ),
        TranslationEvaluationCase(
            case_id="mock-es-2",
            provider_id="fixture",
            model_id="fixture-es-en",
            model_digest="a" * 64,
            source_language="es",
            target_language="en",
            verification_kind=TranslationVerificationKind.DETERMINISTIC_MOCK,
            route_verified=False,
            identification_correct=False,
            preservation_passed=False,
            extraction_correct=False,
            evidence_supported=False,
            abstained=True,
            abstention_expected=True,
            ambiguity_identified=True,
            ambiguity_expected=True,
            review_required=True,
            runtime_ms=4.0,
        ),
        TranslationEvaluationCase(
            case_id="real-ru-1",
            provider_id="ctranslate2",
            model_id="approved-ru-en",
            model_digest="b" * 64,
            source_language="ru",
            target_language="en",
            verification_kind=TranslationVerificationKind.REAL_LOCAL_MODEL,
            route_verified=True,
            identification_correct=True,
            preservation_passed=True,
            extraction_correct=None,
            evidence_supported=None,
            abstained=False,
            abstention_expected=False,
            ambiguity_identified=False,
            ambiguity_expected=False,
            review_required=True,
            runtime_ms=10.0,
        ),
    )

    metrics = aggregate_translation_metrics(cases)

    assert len(metrics) == 2
    mock = next(item for item in metrics if item.provider_id == "fixture")
    assert mock.verification_kind is TranslationVerificationKind.DETERMINISTIC_MOCK
    assert mock.route_verified is False
    assert mock.identification_accuracy == pytest.approx(0.5)
    assert mock.preservation_rate == pytest.approx(0.5)
    assert mock.extraction_correctness == pytest.approx(0.5)
    assert mock.evidence_support_rate == pytest.approx(0.5)
    assert mock.appropriate_abstention_rate == 1.0
    assert mock.ambiguity_identification_rate == 1.0
    assert mock.review_rate == pytest.approx(0.5)
    assert mock.average_runtime_ms == 3.0
    assert "aggregate_score" not in type(mock).model_fields

    real = next(item for item in metrics if item.provider_id == "ctranslate2")
    assert real.route == ("ru", "en")
    assert real.route_verified is True
    assert real.extraction_correctness is None
    assert real.evidence_support_rate is None


def test_verified_route_requires_real_model_evidence() -> None:
    with pytest.raises(ValueError, match="real local-model"):
        TranslationEvaluationCase(
            case_id="invalid",
            provider_id="fixture",
            model_id="fixture",
            model_digest="a" * 64,
            source_language="es",
            target_language="en",
            verification_kind=TranslationVerificationKind.DETERMINISTIC_MOCK,
            route_verified=True,
            preservation_passed=True,
            abstained=False,
            abstention_expected=False,
            ambiguity_identified=False,
            ambiguity_expected=False,
            review_required=False,
            runtime_ms=0,
        )
