from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.evidence.models import ArtifactType, EvidenceFragment, SourceArtifact
from hikari.multilingual.models import TranslationDisposition
from hikari.multilingual.service import (
    MultilingualBudgetError,
    MultilingualEvidenceService,
    TranslationUnavailableError,
)
from hikari.multilingual.testing import FakeLanguageDetector, FakeTranslationProvider
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository
from hikari.projects.models import LanguagePolicy, UnsupportedLanguageAction


def _repository(tmp_path: Path, text: str) -> tuple[ScientificRepository, EvidenceFragment]:
    repository = ScientificRepository(Database(tmp_path / "scientific.sqlite3"))
    artifact = SourceArtifact(
        artifact_id="artifact-source",
        source_uri="file:///synthetic/source.txt",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(text.encode()).hexdigest(),
        local_path="objects/source.txt",
    )
    fragment = EvidenceFragment(
        fragment_id="fragment-source",
        artifact_id=artifact.artifact_id,
        content=text,
        extraction_method="synthetic",
    )
    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
    return repository, fragment


def _count(repository: ScientificRepository, table: str) -> int:
    with repository.database.connect() as connection:
        return int(connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


def test_working_language_bypasses_translation_but_persists_identification(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "The value is 12 mg/L.")
    provider = FakeTranslationProvider({("es", "en"): "The value is 12 mg/L."})
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="en"),
        translation_provider=provider,
    )

    result = service.process_fragment(fragment, LanguagePolicy(working_language="en"))

    assert result.effective_text == fragment.content
    assert result.translation_id is None
    assert result.abstained is False
    assert provider.calls == []
    assert repository.get_language_identification(result.identification_id).fragment_id == fragment.fragment_id


def test_translation_is_literal_preserved_and_optionally_interpreted(tmp_path: Path) -> None:
    source = "La estación STATION-12 informó 12 mg/L el 2026-01-02."
    translated = "Station STATION-12 reported 12 mg/L on 2026-01-02."
    repository, fragment = _repository(tmp_path, source)
    interpretation = MockReasoningBackend(
        {
            "interpreted_text": "Station STATION-12 reported a concentration of 12 mg/L on 2026-01-02.",
            "alternatives": [],
            "warnings": ["Scientific term normalized with the project glossary."],
            "review_required": True,
        }
    )
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=FakeTranslationProvider({("es", "en"): translated}),
        interpretation_backend=interpretation,
    )
    policy = LanguagePolicy(
        working_language="en",
        expected_source_languages=("es",),
        allowed_routes=(("es", "en"),),
        glossary={"estación": "station"},
        protected_terms=("STATION-12",),
    )

    result = service.process_fragment(fragment, policy)

    record = repository.get_translation(result.translation_id or "")
    assert record.literal_text == translated
    assert record.original_content_hash == hashlib.sha256(source.encode()).hexdigest()
    assert record.disposition is TranslationDisposition.SUPPORTED
    assert all(check.passed for check in record.preservation_checks)
    assert result.interpretation_id is not None
    assert result.review_required is True


def test_preservation_failure_requires_review(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "Valor -12 mg/L en STATION-12.")
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=FakeTranslationProvider({("es", "en"): "Value 12 mg/L."}),
    )

    result = service.process_fragment(
        fragment,
        LanguagePolicy(
            working_language="en",
            expected_source_languages=("es",),
            allowed_routes=(("es", "en"),),
            protected_terms=("STATION-12",),
        ),
    )

    record = repository.get_translation(result.translation_id or "")
    assert record.disposition is TranslationDisposition.INVARIANT_FAILURE
    assert record.review_required is True
    assert result.review_required is True


def test_interpretation_cannot_silently_change_preserved_scientific_values(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "Valor 12 mg/L en STATION-12.")
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=FakeTranslationProvider(
            {("es", "en"): "Value 12 mg/L at STATION-12."}
        ),
        interpretation_backend=MockReasoningBackend(
            {
                "interpreted_text": "Value 21 mg/L at STATION-12.",
                "alternatives": [],
                "warnings": [],
                "review_required": False,
            }
        ),
    )
    result = service.process_fragment(
        fragment,
        LanguagePolicy(
            working_language="en",
            allowed_routes=(("es", "en"),),
            glossary={"Valor": "Value"},
            protected_terms=("STATION-12",),
        ),
    )

    interpretation = repository.get_translation_interpretation(
        result.interpretation_id or ""
    )
    assert interpretation.review_required is True
    assert any(not check.passed for check in interpretation.preservation_checks)
    assert result.effective_text == "Value 12 mg/L at STATION-12."


def test_unsupported_language_can_abstain_without_fabricating_translation(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "قيمة علمية")
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="ar"),
        translation_provider=FakeTranslationProvider({}),
    )

    result = service.process_fragment(
        fragment,
        LanguagePolicy(
            working_language="en",
            expected_source_languages=("ar",),
            unsupported_language_action=UnsupportedLanguageAction.ABSTAIN,
        ),
    )

    assert result.abstained is True
    assert result.translation_id is None
    assert result.disposition is TranslationDisposition.UNSUPPORTED_LANGUAGE
    assert _count(repository, "language_identifications") == 1
    assert _count(repository, "translations") == 0


def test_missing_model_leaves_no_partial_multilingual_records(tmp_path: Path) -> None:
    class MissingModelProvider(FakeTranslationProvider):
        def supports(self, source_language: str, target_language: str) -> bool:
            return True

        def translate(self, request):  # type: ignore[no-untyped-def]
            raise FileNotFoundError("approved model asset is absent")

    repository, fragment = _repository(tmp_path, "Значение 12 mg/L.")
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="ru"),
        translation_provider=MissingModelProvider({}),
    )

    with pytest.raises(TranslationUnavailableError, match="approved model asset"):
        service.process_fragment(
            fragment,
            LanguagePolicy(
                working_language="en",
                expected_source_languages=("ru",),
                allowed_routes=(("ru", "en"),),
            ),
        )

    assert _count(repository, "language_identifications") == 0
    assert _count(repository, "translations") == 0


def test_character_budget_is_enforced_before_provider_call(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "texto demasiado largo")
    provider = FakeTranslationProvider({("es", "en"): "long text"})
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=provider,
    )

    with pytest.raises(MultilingualBudgetError):
        service.process_fragment(
            fragment,
            LanguagePolicy(
                working_language="en",
                expected_source_languages=("es",),
                allowed_routes=(("es", "en"),),
                max_characters=5,
            ),
        )
    assert provider.calls == []
    assert _count(repository, "language_identifications") == 0


def test_batch_character_budget_is_aggregate_and_precedes_provider_calls(tmp_path: Path) -> None:
    repository, first = _repository(tmp_path, "1234")
    second = EvidenceFragment(
        fragment_id="fragment-second",
        artifact_id="artifact-source",
        content="5678",
        extraction_method="synthetic",
    )
    with repository.atomic() as transaction:
        transaction.add_fragment(second)
    provider = FakeTranslationProvider({("es", "en"): "value"})
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=provider,
    )

    with pytest.raises(MultilingualBudgetError, match="character count"):
        service.process_fragments(
            (first, second),
            LanguagePolicy(
                working_language="en",
                allowed_routes=(("es", "en"),),
                max_characters=6,
            ),
        )
    assert provider.calls == []


def test_reprocessing_reuses_persisted_translation_without_provider_call(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "Valor 12 mg/L.")
    provider = FakeTranslationProvider({("es", "en"): "Value 12 mg/L."})
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=provider,
    )
    policy = LanguagePolicy(working_language="en", allowed_routes=(("es", "en"),))

    first = service.process_fragment(fragment, policy)
    second = service.process_fragment(fragment, policy)

    assert second.translation_id == first.translation_id
    assert len(provider.calls) == 1
    assert _count(repository, "translations") == 1


def test_provider_provenance_is_persisted(tmp_path: Path) -> None:
    repository, fragment = _repository(tmp_path, "Valor 12 mg/L.")
    service = MultilingualEvidenceService(
        repository,
        detector=FakeLanguageDetector(default_language="es"),
        translation_provider=FakeTranslationProvider({("es", "en"): "Value 12 mg/L."}),
    )
    result = service.process_fragment(
        fragment,
        LanguagePolicy(working_language="en", allowed_routes=(("es", "en"),)),
    )
    record = repository.get_translation(result.translation_id or "")
    assert record.request_id.startswith("translation-request-")
    assert record.policy_digest != "0" * 64
    assert record.runtime_ms >= 0


def test_batch_failure_rolls_back_all_multilingual_records(tmp_path: Path) -> None:
    class FailingSecondProvider(FakeTranslationProvider):
        def supports(self, source_language: str, target_language: str) -> bool:
            return True

        def translate(self, request):  # type: ignore[no-untyped-def]
            if request.fragment_id == "fragment-second":
                raise FileNotFoundError("second route model missing")
            return super().translate(request)

    repository, first = _repository(tmp_path, "Valor 12 mg/L.")
    second = EvidenceFragment(
        fragment_id="fragment-second",
        artifact_id="artifact-second",
        content="Значение 14 mg/L.",
        extraction_method="synthetic",
    )
    artifact = SourceArtifact(
        artifact_id="artifact-second",
        source_uri="file:///synthetic/second.txt",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(second.content.encode()).hexdigest(),
        local_path="objects/second.txt",
    )
    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(second)
    detector = FakeLanguageDetector(default_language="es")
    service = MultilingualEvidenceService(
        repository,
        detector=detector,
        translation_provider=FailingSecondProvider(
            {("es", "en"): "Value 12 mg/L."}
        ),
    )
    policy = LanguagePolicy(
        working_language="en",
        expected_source_languages=("es", "ru"),
        allowed_routes=(("es", "en"), ("ru", "en")),
    )
    first_identification = service.identify_fragment(first, policy)
    second_identification = service.identify_fragment(second, policy).model_copy(
        update={"detected_language": "ru"}
    )

    with pytest.raises(TranslationUnavailableError, match="second route model missing"):
        service.process_fragments(
            (first, second),
            policy,
            identifications={
                first.fragment_id: first_identification,
                second.fragment_id: second_identification,
            },
        )

    assert _count(repository, "language_identifications") == 0
    assert _count(repository, "translations") == 0
