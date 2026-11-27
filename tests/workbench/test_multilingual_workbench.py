from __future__ import annotations

import hashlib
import json
from pathlib import Path

from hikari.evidence.models import (
    ArtifactType,
    Entity,
    EvidenceFragment,
    Observation,
    SourceArtifact,
)
from hikari.multilingual.catalog import ModelCatalog, ModelCatalogEntry
from hikari.multilingual.models import (
    LanguageIdentification,
    PreservationCheck,
    TranslationInterpretation,
    TranslationRecord,
)
from hikari.persistence.database import Database
from hikari.persistence.models import (
    PackageRecord,
    RecordOrigin,
    ScientificRecordContext,
    ScientificTaskRecord,
)
from hikari.persistence.repository import ScientificRepository
from hikari.workbench.viewmodels import multilingual_diagnostics, multilingual_observation


def _repository(tmp_path: Path) -> ScientificRepository:
    repository = ScientificRepository(Database(tmp_path / "hikari.sqlite3"))
    repository.register_package(
        PackageRecord(
            package_digest="b" * 64,
            project_id="multilingual-project",
            package_version="0.1.0",
            content={},
        )
    )
    repository.register_task(
        ScientificTaskRecord(
            task_id="task-1",
            project_id="multilingual-project",
            package_digest="b" * 64,
            configuration={},
        )
    )
    source = "Значение STATION-12 равно -12 mg/L."
    artifact = SourceArtifact(
        artifact_id="artifact-ru",
        source_uri="synthetic://ru/source",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(source.encode()).hexdigest(),
        local_path="objects/source.txt",
    )
    fragment = EvidenceFragment(
        fragment_id="fragment-ru",
        artifact_id=artifact.artifact_id,
        content=source,
        extraction_method="synthetic",
    )
    identification = LanguageIdentification(
        identification_id="language-ru",
        fragment_id=fragment.fragment_id,
        detected_language="ru",
        detector_id="fixture",
        detector_version="1.0",
    )
    translation = TranslationRecord(
        translation_id="translation-ru-en",
        fragment_id=fragment.fragment_id,
        language_identification_id=identification.identification_id,
        source_language="ru",
        target_language="en",
        original_content_hash=hashlib.sha256(source.encode()).hexdigest(),
        literal_text="The STATION-12 value is 12 mg/L.",
        provider_id="ctranslate2",
        provider_version="4",
        model_id="fixture/ru-en",
        model_digest="c" * 64,
        route=("ru", "en"),
        preservation_checks=(
            PreservationCheck(
                check_type="numbers",
                passed=False,
                source_values=("-12",),
                translated_values=("12",),
                details="negative sign was lost",
            ),
        ),
        review_required=True,
    )
    interpretation = TranslationInterpretation(
        interpretation_id="interpretation-ru-en",
        translation_id=translation.translation_id,
        interpreted_text="The reported concentration may be negative 12 mg/L.",
        backend_id="mock",
        alternatives=("The sign may have been lost in translation.",),
        warnings=("Requires source-language review.",),
        review_required=True,
    )
    observation = Observation(
        observation_id="observation-1",
        entity_id="station-12",
        attribute_id="concentration",
        value=12,
        unit="mg/L",
        evidence_fragment_ids=(fragment.fragment_id,),
        translation_record_ids=(translation.translation_id,),
        translation_interpretation_ids=(interpretation.interpretation_id,),
    )
    context = ScientificRecordContext(
        task_id="task-1",
        project_id="multilingual-project",
        package_version="0.1.0",
        package_digest="b" * 64,
        workflow_run_id="run-1",
        operation_id="evidence-extraction",
        origin=RecordOrigin.EXTRACTED,
    )
    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
        transaction.add_language_identification(identification)
        transaction.add_translation(translation)
        transaction.add_translation_interpretation(interpretation)
        transaction.add_entity(Entity(entity_id="station-12", semantic_type="station"))
        transaction.add_observation(observation, context, idempotency_key="observation-1")
    return repository


def test_multilingual_observation_keeps_original_and_derived_records_distinct(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    catalog = ModelCatalog(
        (
            ModelCatalogEntry(
                entry_id="fixture-ru-en",
                provider="ctranslate2",
                model_id="fixture/ru-en",
                upstream_revision="fixture",
                source_language="ru",
                target_language="en",
                license="CC-BY-4.0",
                artifact_url="https://example.test/ru-en.zip",
                archive_sha256="a" * 64,
                model_digest="c" * 64,
                size_bytes=1,
                required_files=("model.bin", "source.model", "target.model"),
                source_tokenizer="source.model",
                target_tokenizer="target.model",
            ),
        )
    )

    detail = multilingual_observation(repository, "observation-1", catalog=catalog)

    assert detail["fragments"][0]["original_text"].startswith("Значение")
    assert detail["translations"][0]["literal_text"].startswith("The STATION")
    assert detail["translations"][0]["derived"] is True
    assert detail["translations"][0]["license"] == "CC-BY-4.0"
    assert detail["translations"][0]["failed_checks"][0]["check_type"] == "numbers"
    assert detail["interpretations"][0]["alternatives"]
    assert detail["requires_review"] is True
    assert "local_path" not in json.dumps(detail)


def test_multilingual_diagnostics_omits_paths_and_handles_empty_catalog(tmp_path: Path) -> None:
    catalog_path = tmp_path / "catalog.json"
    catalog_path.write_text('{"entries": []}', encoding="utf-8")

    status = multilingual_diagnostics(
        tmp_path,
        catalog_path=catalog_path,
        model_store=tmp_path / "private-model-store",
    )

    assert status["catalog_entries"] == 0
    assert status["installed_models"] == []
    assert "private-model-store" not in json.dumps(status)
    assert "lingua_available" in status
    assert "ctranslate2_available" in status


def test_multilingual_diagnostics_describes_general_model_without_exposing_path(
    tmp_path: Path,
) -> None:
    catalog_path = (
        Path(__file__).parents[2] / "src" / "hikari" / "multilingual" / "catalog.json"
    )

    status = multilingual_diagnostics(
        tmp_path,
        catalog_path=catalog_path,
        model_store=tmp_path / "translation-models",
    )

    assert status["catalog_entries"] == 1
    assert status["available_models"][0]["strategy"] == "transformers_m2m100"
    assert len(status["available_models"][0]["supported_languages"]) == 100
    assert "translation-models" not in json.dumps(status)
    assert "transformers_available" in status


def test_diagnostics_page_offers_guided_model_installation() -> None:
    page = (
        Path(__file__).parents[2]
        / "src"
        / "hikari"
        / "workbench"
        / "app_pages"
        / "diagnostics.py"
    ).read_text(encoding="utf-8")

    assert "models plan-install" in page
    assert "models install" in page
    assert "No model is downloaded during routine startup" in page


def test_evidence_review_page_labels_translation_as_derived() -> None:
    page = (
        Path(__file__).parents[2]
        / "src"
        / "hikari"
        / "workbench"
        / "app_pages"
        / "evidence_review.py"
    )
    source = page.read_text(encoding="utf-8")

    assert "Original source evidence (authoritative)" in source
    assert "Literal translation (derived aid)" in source
    assert "Preservation failure" in source
    assert "Terminology interpretation" in source
