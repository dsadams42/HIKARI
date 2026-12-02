from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from hikari.evidence.models import (
    ArtifactType,
    Entity,
    EvidenceFragment,
    EvidenceLocation,
    Observation,
    SourceArtifact,
)
from hikari.persistence.database import Database
from hikari.persistence.models import (
    PackageRecord,
    RecordOrigin,
    ScientificRecordContext,
    ScientificTaskRecord,
    ValidationRecord,
)
from hikari.persistence.repository import ScientificRepository
from hikari.review.export import ScientificExporter
from hikari.review.models import InvalidReviewTransition, ReviewAction, ReviewStatus
from hikari.review.service import ReviewService


PACKAGE_DIGEST = "c" * 64


def _repository(tmp_path: Path) -> tuple[ScientificRepository, Observation]:
    repository = ScientificRepository(Database(tmp_path / "scientific.sqlite3"))
    repository.register_package(
        PackageRecord(
            package_digest=PACKAGE_DIGEST,
            project_id="project-review",
            package_version="0.3.0",
            content={"objective": "Synthetic scientific review."},
        )
    )
    repository.register_task(
        ScientificTaskRecord(
            task_id="task-review",
            project_id="project-review",
            package_digest=PACKAGE_DIGEST,
            configuration={"region": "synthetic-north"},
        )
    )
    source_bytes = b"Synthetic station S-1 reports 8.0 mg/L."
    artifact = SourceArtifact(
        artifact_id="artifact-review",
        source_uri="file:///synthetic/review.txt",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(source_bytes).hexdigest(),
        media_type="text/plain",
        local_path="objects/review.txt",
        metadata={"synthetic": True},
    )
    fragment = EvidenceFragment(
        fragment_id="fragment-review",
        artifact_id=artifact.artifact_id,
        content=source_bytes.decode(),
        location=EvidenceLocation(section="reported-measurement"),
        extraction_method="synthetic",
    )
    entity = Entity(
        entity_id="station-s-1",
        semantic_type="monitoring_station",
        labels=("Station S-1",),
    )
    observation = Observation(
        observation_id="observation-review",
        entity_id=entity.entity_id,
        attribute_id="concentration",
        value=8.0,
        unit="mg/L",
        evidence_fragment_ids=(fragment.fragment_id,),
    )
    context = ScientificRecordContext(
        task_id="task-review",
        project_id="project-review",
        package_version="0.3.0",
        package_digest=PACKAGE_DIGEST,
        workflow_run_id="run-review",
        operation_id="extract-review",
        origin=RecordOrigin.EXTRACTED,
    )
    with repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
        transaction.add_entity(entity)
        transaction.add_observation(
            observation, context, idempotency_key="review-observation-effect"
        )
    return repository, observation


def test_review_transitions_preserve_identity_rationale_and_timestamp(tmp_path: Path) -> None:
    repository, observation = _repository(tmp_path)
    service = ReviewService(repository)
    decided_at = datetime(2026, 11, 25, 15, 30, tzinfo=timezone.utc)

    deferred = service.defer(
        observation.observation_id,
        reviewer_id="scientist-01",
        rationale="Awaiting a second-source check.",
        decided_at=decided_at,
    )
    accepted = service.accept(
        observation.observation_id,
        reviewer_id="scientist-02",
        rationale="The source and unit are confirmed.",
    )

    assert deferred.action is ReviewAction.DEFER
    assert deferred.reviewer_id == "scientist-01"
    assert deferred.decided_at == decided_at
    assert accepted.previous_status is ReviewStatus.DEFERRED
    assert service.status(observation.observation_id) is ReviewStatus.ACCEPTED

    with pytest.raises(InvalidReviewTransition, match="accepted"):
        service.reject(
            observation.observation_id,
            reviewer_id="scientist-03",
            rationale="A terminal decision cannot be overwritten.",
        )


def test_reject_is_terminal_and_requires_a_human_rationale(tmp_path: Path) -> None:
    repository, observation = _repository(tmp_path)
    service = ReviewService(repository)

    with pytest.raises(ValueError):
        service.reject(
            observation.observation_id,
            reviewer_id="scientist-01",
            rationale="",
        )

    rejected = service.reject(
        observation.observation_id,
        reviewer_id="scientist-01",
        rationale="The reported value describes another station.",
    )

    assert rejected.action is ReviewAction.REJECT
    assert service.status(observation.observation_id) is ReviewStatus.REJECTED
    assert service.history(observation.observation_id) == (rejected,)


def test_failed_technical_validation_blocks_acceptance_and_legacy_export(tmp_path: Path) -> None:
    repository, observation = _repository(tmp_path)
    service = ReviewService(repository)
    repository.add_validation(ValidationRecord(
        validation_id="validation-review",
        target_id=observation.observation_id,
        technical_valid=False,
        scientific_outcome="rejected_technical",
    ))
    with pytest.raises(InvalidReviewTransition, match="technical validation"):
        service.accept(observation.observation_id, reviewer_id="scientist", rationale="Reviewed.")

    # Emulate a record accepted by a legacy client before technical review checks.
    repository.add_review_event(service._event(
        observation.observation_id, ReviewAction.ACCEPT, previous=ReviewStatus.DRAFT,
        reviewer_id="legacy-reviewer", rationale="Legacy acceptance.", decided_at=None,
    ))
    with pytest.raises(ValueError, match="technical validation"):
        ScientificExporter(repository, service).export(
            tmp_path / "blocked-export",
            output_schema={"type": "object", "properties": {"concentration": {"type": "number"}}},
            workflow_run_id="run-review",
        )


def test_correction_is_atomic_append_only_and_new_observation_stays_draft(
    tmp_path: Path,
) -> None:
    repository, original = _repository(tmp_path)
    service = ReviewService(repository)
    corrected = original.model_copy(
        update={"observation_id": "observation-corrected", "value": 8.5}
    )

    event = service.correct(
        original.observation_id,
        corrected_observation=corrected,
        reviewer_id="scientist-01",
        rationale="The table reports 8.5 mg/L; 8.0 was a transcription error.",
    )

    assert event.action is ReviewAction.CORRECT
    assert event.replacement_observation_id == corrected.observation_id
    assert service.status(original.observation_id) is ReviewStatus.CORRECTED
    assert service.status(corrected.observation_id) is ReviewStatus.DRAFT
    assert repository.get_observation(original.observation_id).value == 8.0
    assert repository.get_observation(corrected.observation_id).value == 8.5
    correction = repository.corrections_for(original.observation_id)[0]
    assert correction.corrected_observation_id == corrected.observation_id
    assert correction.review_decision_id == event.event_id

    service.accept(
        corrected.observation_id,
        reviewer_id="scientist-02",
        rationale="Correction verified against the preserved fragment.",
    )
    assert service.status(corrected.observation_id) is ReviewStatus.ACCEPTED


def test_export_separates_review_states_and_preserves_provenance(tmp_path: Path) -> None:
    repository, original = _repository(tmp_path)
    service = ReviewService(repository)
    corrected = original.model_copy(
        update={"observation_id": "observation-corrected", "value": 8.5}
    )
    service.correct(
        original.observation_id,
        corrected_observation=corrected,
        reviewer_id="scientist-01",
        rationale="Corrected from preserved evidence.",
    )
    service.accept(
        corrected.observation_id,
        reviewer_id="scientist-02",
        rationale="Verified correction.",
    )
    second = Observation(
        observation_id="observation-deferred",
        entity_id=original.entity_id,
        attribute_id="temperature",
        value=20.0,
        unit="degC",
        evidence_fragment_ids=original.evidence_fragment_ids,
    )
    repository.add_observation(
        second,
        repository.get_observation_context(original.observation_id).model_copy(
            update={"operation_id": "extract-temperature"}
        ),
        idempotency_key="deferred-observation-effect",
    )
    service.defer(
        second.observation_id,
        reviewer_id="scientist-01",
        rationale="Temporal qualifier needs review.",
    )
    output_schema = {
        "type": "object",
        "properties": {
            "entity_id": {"type": "string"},
            "concentration": {"type": "number"},
            "temperature": {"type": "number"},
        },
        "required": ["entity_id"],
        "additionalProperties": False,
    }

    manifest = ScientificExporter(repository, service).export(
        tmp_path / "export", output_schema=output_schema, workflow_run_id="run-review"
    )

    accepted = json.loads((tmp_path / "export" / "accepted.json").read_text())
    unresolved = json.loads((tmp_path / "export" / "unresolved.json").read_text())
    provenance = json.loads((tmp_path / "export" / "provenance.json").read_text())
    with (tmp_path / "export" / "accepted.csv").open(newline="", encoding="utf-8") as handle:
        accepted_csv = list(csv.DictReader(handle))

    assert manifest.counts["accepted"] == 1
    assert manifest.counts["unresolved"] == 1
    assert accepted == [{"entity_id": "station-s-1", "concentration": 8.5}]
    assert unresolved == [{"entity_id": "station-s-1", "temperature": 20.0}]
    assert accepted_csv[0]["concentration"] == "8.5"
    corrected_provenance = provenance["observations"]["observation-corrected"]
    assert corrected_provenance["artifact_ids"] == ["artifact-review"]
    assert corrected_provenance["evidence_fragment_ids"] == ["fragment-review"]
    assert corrected_provenance["package_digests"] == [PACKAGE_DIGEST]
    assert provenance["review_history"]["observation-review"][0]["action"] == "correct"
    assert provenance["corrections"][0]["original_observation_id"] == "observation-review"


def test_export_follows_project_schema_for_identifiers_and_evidence(
    tmp_path: Path,
) -> None:
    repository, observation = _repository(tmp_path)
    service = ReviewService(repository)
    service.accept(
        observation.observation_id,
        reviewer_id="scientist-01",
        rationale="Accepted for schema-driven export.",
    )
    output_schema = {
        "type": "object",
        "properties": {
            "concentration": {"type": "number"},
            "evidence_fragment_ids": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
            },
        },
        "required": ["concentration", "evidence_fragment_ids"],
        "additionalProperties": False,
    }

    ScientificExporter(repository, service).export(
        tmp_path / "schema-driven-export",
        output_schema=output_schema,
        workflow_run_id="run-review",
    )

    accepted = json.loads(
        (tmp_path / "schema-driven-export" / "accepted.json").read_text()
    )
    assert accepted == [
        {
            "concentration": 8.0,
            "evidence_fragment_ids": ["fragment-review"],
        }
    ]


def test_export_rejects_records_that_violate_the_project_output_schema(
    tmp_path: Path,
) -> None:
    repository, observation = _repository(tmp_path)
    service = ReviewService(repository)
    service.accept(
        observation.observation_id,
        reviewer_id="scientist-01",
        rationale="Accepted for schema validation test.",
    )

    with pytest.raises(ValueError, match="output schema"):
        ScientificExporter(repository, service).export(
            tmp_path / "invalid-export",
            output_schema={
                "type": "object",
                "properties": {"entity_id": {"type": "string"}},
                "required": ["entity_id", "missing_required_attribute"],
                "additionalProperties": False,
            },
            workflow_run_id="run-review",
        )


def test_export_accepts_entity_id_as_an_explicit_matching_output_attribute(
    tmp_path: Path,
) -> None:
    repository, observation = _repository(tmp_path)
    identifier_observation = observation.model_copy(
        update={
            "observation_id": "observation-entity-identifier",
            "attribute_id": "entity_id",
            "value": observation.entity_id,
            "unit": None,
        }
    )
    repository.add_observation(
        identifier_observation,
        repository.get_observation_context(observation.observation_id).model_copy(
            update={"operation_id": "extract-entity-identifier"}
        ),
        idempotency_key="entity-identifier-observation-effect",
    )

    manifest = ScientificExporter(
        repository, ReviewService(repository)
    ).export(
        tmp_path / "identifier-export",
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "concentration": {"type": "number"},
            },
            "required": ["entity_id"],
            "additionalProperties": False,
        },
        workflow_run_id="run-review",
    )

    draft = json.loads(
        (tmp_path / "identifier-export" / "draft.json").read_text(encoding="utf-8")
    )
    assert manifest.counts["draft"] == 1
    assert draft == [{"entity_id": "station-s-1", "concentration": 8.0}]


def test_export_is_scoped_to_one_workflow_run(tmp_path: Path) -> None:
    repository, observation = _repository(tmp_path)
    other = observation.model_copy(
        update={"observation_id": "observation-other-run", "value": 99.0}
    )
    repository.add_observation(
        other,
        repository.get_observation_context(observation.observation_id).model_copy(
            update={"workflow_run_id": "run-other"}
        ),
        idempotency_key="other-run-effect",
    )
    ScientificExporter(repository, ReviewService(repository)).export(
        tmp_path / "scoped-export",
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "concentration": {"type": "number"},
            },
            "required": ["entity_id"],
            "additionalProperties": False,
        },
        workflow_run_id="run-review",
    )
    exported = json.loads(
        (tmp_path / "scoped-export" / "draft.json").read_text(encoding="utf-8")
    )
    provenance = json.loads(
        (tmp_path / "scoped-export" / "provenance.json").read_text(encoding="utf-8")
    )
    assert exported == [{"entity_id": "station-s-1", "concentration": 8.0}]
    assert "observation-other-run" not in provenance["observations"]


def test_confirmed_output_columns_keep_sources_with_repeated_measurements(tmp_path: Path) -> None:
    from hikari.projects.output_design import OutputDesign

    repository, first = _repository(tmp_path)
    second = first.model_copy(update={"observation_id": "observation-second", "value": 9.1})
    repository.add_observation(second, repository.get_observation_context(first.observation_id),
                               idempotency_key="second-reading")
    design = OutputDesign.model_validate({
        "entity_id_column": "facility_id",
        "fields": [{"name": "concentration", "data_type": "number", "include_source": True}],
    })
    ScientificExporter(repository, ReviewService(repository)).export(
        tmp_path / "export", output_schema=design.measurement_schema(), output_design=design, workflow_run_id="run-review",
    )
    rows = json.loads((tmp_path / "export" / "draft.json").read_text())
    assert len(rows) == 2 and {row["concentration"] for row in rows} == {8.0, 9.1}
    assert {row["facility_id"] for row in rows} == {"station-s-1"}
    for row in rows:
        assert row["concentration_source"] == [{
            "source_uri": "file:///synthetic/review.txt", "fragment_id": "fragment-review",
            "locator": {"section": "reported-measurement"},
        }]
    with (tmp_path / "export" / "draft.csv").open(newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == ["facility_id", "concentration", "concentration_source"]
        assert json.loads(next(reader)["concentration_source"])[0]["fragment_id"] == "fragment-review"
