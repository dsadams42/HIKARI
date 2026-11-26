from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from hikari.evidence.models import (
    ArtifactType,
    Entity,
    EvidenceFragment,
    Observation,
    SourceArtifact,
)
from hikari.multilingual.models import (
    LanguageCandidate,
    LanguageIdentification,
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
from hikari.persistence.repository import IdempotencyConflictError, ScientificRepository
from hikari.review.export import ScientificExporter
from hikari.review.service import ReviewService


def _repository(path: Path) -> ScientificRepository:
    repository = ScientificRepository(Database(path))
    repository.register_package(
        PackageRecord(
            package_digest="b" * 64,
            project_id="project-001",
            package_version="0.2.0",
            content={"objective": "multilingual persistence"},
        )
    )
    repository.register_task(
        ScientificTaskRecord(
            task_id="task-001",
            project_id="project-001",
            package_digest="b" * 64,
            configuration={},
        )
    )
    return repository


def _source_records() -> tuple[SourceArtifact, EvidenceFragment]:
    content = "Значение равно 12 мг/л."
    artifact = SourceArtifact(
        artifact_id="artifact-ru",
        source_uri="file:///synthetic/ru.txt",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(content.encode()).hexdigest(),
        local_path="objects/ru.txt",
        language="ru",
    )
    return artifact, EvidenceFragment(
        fragment_id="fragment-ru",
        artifact_id=artifact.artifact_id,
        content=content,
        extraction_method="synthetic",
    )


def _multilingual_records() -> tuple[
    LanguageIdentification, TranslationRecord, TranslationInterpretation
]:
    identification = LanguageIdentification(
        identification_id="language-fragment-ru",
        fragment_id="fragment-ru",
        detected_language="ru",
        candidates=(
            LanguageCandidate(
                language="ru", score=0.99, score_description="relative score"
            ),
        ),
        detector_id="fixture-detector",
        detector_version="1.0",
    )
    translation = TranslationRecord(
        translation_id="translation-fragment-ru-en",
        fragment_id="fragment-ru",
        language_identification_id=identification.identification_id,
        source_language="ru",
        target_language="en",
        original_content_hash="a" * 64,
        literal_text="The value is 12 mg/L.",
        provider_id="fixture-provider",
        model_id="fixture-ru-en",
        model_digest="c" * 64,
        route=("ru", "en"),
    )
    interpretation = TranslationInterpretation(
        interpretation_id="interpretation-fragment-ru",
        translation_id=translation.translation_id,
        interpreted_text="A concentration of 12 mg/L was reported.",
        backend_id="mock",
    )
    return identification, translation, interpretation


def test_multilingual_records_persist_across_restart_and_extend_lineage(
    tmp_path: Path,
) -> None:
    path = tmp_path / "scientific.sqlite3"
    repository = _repository(path)
    artifact, fragment = _source_records()
    identification, translation, interpretation = _multilingual_records()
    context = ScientificRecordContext(
        task_id="task-001",
        project_id="project-001",
        package_version="0.2.0",
        package_digest="b" * 64,
        workflow_run_id="run-001",
        operation_id="extract",
        origin=RecordOrigin.MODEL_INFERRED,
    )
    observation = Observation(
        observation_id="observation-001",
        entity_id="entity-001",
        attribute_id="concentration",
        value=12,
        unit="mg/L",
        evidence_fragment_ids=(fragment.fragment_id,),
        translation_record_ids=(translation.translation_id,),
        translation_interpretation_ids=(interpretation.interpretation_id,),
    )

    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
        transaction.add_language_identification(identification)
        transaction.add_translation(translation)
        transaction.add_translation_interpretation(interpretation)
        transaction.add_entity(Entity(entity_id="entity-001", semantic_type="station"))
        transaction.add_observation(observation, context, idempotency_key="obs-001")

    restarted = ScientificRepository(Database(path))
    assert restarted.get_translation(translation.translation_id) == translation
    assert restarted.get_translation_interpretation(interpretation.interpretation_id) == interpretation
    lineage = restarted.reconstruct_lineage(observation.observation_id)
    assert lineage.translation_ids == (translation.translation_id,)
    assert lineage.translation_interpretation_ids == (interpretation.interpretation_id,)
    assert lineage.evidence_fragment_ids == (fragment.fragment_id,)
    assert lineage.artifact_ids == (artifact.artifact_id,)

    ScientificExporter(restarted, ReviewService(restarted)).export(
        tmp_path / "export",
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "concentration": {"type": "number"},
            },
            "required": ["entity_id"],
            "additionalProperties": False,
        },
        workflow_run_id="run-001",
    )
    provenance = json.loads((tmp_path / "export" / "provenance.json").read_text())
    assert provenance["translations"][translation.translation_id]["literal_text"] == translation.literal_text
    assert provenance["translation_interpretations"][interpretation.interpretation_id]["review_required"] is False


def test_multilingual_record_idempotency_rejects_conflicting_content(tmp_path: Path) -> None:
    repository = _repository(tmp_path / "scientific.sqlite3")
    artifact, fragment = _source_records()
    identification, _, _ = _multilingual_records()
    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
        assert transaction.add_language_identification(identification) == identification.identification_id
        assert transaction.add_language_identification(identification) == identification.identification_id
        with pytest.raises(IdempotencyConflictError):
            transaction.add_language_identification(
                identification.model_copy(update={"detector_version": "2.0"})
            )


def test_translation_rejects_an_unknown_fragment(tmp_path: Path) -> None:
    repository = _repository(tmp_path / "scientific.sqlite3")
    identification, translation, _ = _multilingual_records()
    with pytest.raises(sqlite3.IntegrityError):
        with repository.atomic() as transaction:
            transaction.add_language_identification(identification)
            transaction.add_translation(translation)

