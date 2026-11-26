from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from hikari.evidence.models import (
    ArtifactType,
    Claim,
    ClaimType,
    Derivation,
    Entity,
    EvidenceFragment,
    EvidenceLocation,
    Observation,
    ReviewDecision,
    ReviewState,
    SourceArtifact,
)
from hikari.evidence.store import ArtifactStore
from hikari.persistence.database import Database
from hikari.persistence.models import (
    CorrectionRecord,
    PackageRecord,
    RecordOrigin,
    ResolutionRecord,
    ScientificRecordContext,
    ScientificTaskRecord,
)
from hikari.persistence.repository import (
    IdempotencyConflictError,
    ScientificRepository,
)


def _artifact(identifier: str, uri: str) -> SourceArtifact:
    content = f"synthetic source {identifier}".encode()
    return SourceArtifact(
        artifact_id=identifier,
        source_uri=uri,
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(content).hexdigest(),
        media_type="text/plain",
        local_path=f"objects/{identifier}.txt",
        metadata={"synthetic": True},
    )


def _context(*, operation_id: str, origin: RecordOrigin) -> ScientificRecordContext:
    return ScientificRecordContext(
        task_id="task-001",
        project_id="project-001",
        package_version="0.2.0",
        package_digest="b" * 64,
        workflow_run_id="run-001",
        operation_id=operation_id,
        origin=origin,
    )


def test_entity_registration_is_idempotent_but_rejects_conflicting_identity(
    tmp_path: Path,
) -> None:
    repository = ScientificRepository(Database(tmp_path / "hikari.sqlite3"))
    entity = Entity(
        entity_id="station-1",
        semantic_type="monitoring-station",
        labels=("Station 1",),
    )

    assert repository.add_entity(entity) == "station-1"
    assert repository.add_entity(entity) == "station-1"

    with pytest.raises(IdempotencyConflictError, match="already represents"):
        repository.add_entity(
            entity.model_copy(update={"semantic_type": "different-type"})
        )


def _repository(tmp_path: Path) -> ScientificRepository:
    repository = ScientificRepository(Database(tmp_path / "scientific.sqlite3"))
    repository.register_package(
        PackageRecord(
            package_digest="b" * 64,
            project_id="project-001",
            package_version="0.2.0",
            content={"objective": "Synthetic scientific persistence test."},
        )
    )
    repository.register_task(
        ScientificTaskRecord(
            task_id="task-001",
            project_id="project-001",
            package_digest="b" * 64,
            configuration={"region": "north"},
        )
    )
    return repository


def test_repository_persists_many_to_many_evidence_and_complete_derived_lineage(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path)
    artifact_a = _artifact("artifact-a", "file:///synthetic/a.txt")
    artifact_b = _artifact("artifact-b", "file:///synthetic/b.txt")
    fragment_a = EvidenceFragment(
        fragment_id="fragment-a",
        artifact_id=artifact_a.artifact_id,
        content="Reported component A is 3 kW.",
        location=EvidenceLocation(section="component-a"),
        extraction_method="synthetic",
    )
    fragment_b = EvidenceFragment(
        fragment_id="fragment-b",
        artifact_id=artifact_b.artifact_id,
        content="Reported component B is 4 kW.",
        location=EvidenceLocation(page=2),
        extraction_method="synthetic",
    )
    entity = Entity(
        entity_id="entity-001", semantic_type="synthetic_asset", labels=("Asset A",)
    )
    claim = Claim(
        claim_id="claim-001",
        subject_entity_id=entity.entity_id,
        predicate="has_components",
        object_value=["component-a", "component-b"],
        claim_type=ClaimType.DIRECT,
        evidence_fragment_ids=(fragment_a.fragment_id, fragment_b.fragment_id),
    )
    observation_a = Observation(
        observation_id="observation-a",
        entity_id=entity.entity_id,
        attribute_id="component-a",
        value=3.0,
        unit="kW",
        evidence_fragment_ids=(fragment_a.fragment_id,),
    )
    observation_b = Observation(
        observation_id="observation-b",
        entity_id=entity.entity_id,
        attribute_id="component-b",
        value=4.0,
        unit="kW",
        evidence_fragment_ids=(fragment_b.fragment_id,),
    )
    total = Observation(
        observation_id="observation-total",
        entity_id=entity.entity_id,
        attribute_id="total-capacity",
        value=7.0,
        unit="kW",
    )
    derivation = Derivation(
        derivation_id="derivation-total",
        input_observation_ids=(observation_a.observation_id, observation_b.observation_id),
        output_observation_id=total.observation_id,
        rule_id="sum-components",
        computation="addition",
        evidence_fragment_ids=(fragment_a.fragment_id, fragment_b.fragment_id),
    )

    with repository.atomic() as transaction:
        transaction.add_artifact(artifact_a)
        transaction.add_artifact(artifact_b)
        transaction.add_fragment(fragment_a)
        transaction.add_fragment(fragment_b)
        transaction.add_entity(entity)
        transaction.add_claim(claim, _context(operation_id="extract", origin=RecordOrigin.EXTRACTED))
        transaction.add_observation(
            observation_a,
            _context(operation_id="extract-a", origin=RecordOrigin.EXTRACTED),
            idempotency_key="observation-a-key",
        )
        transaction.add_observation(
            observation_b,
            _context(operation_id="extract-b", origin=RecordOrigin.EXTRACTED),
            idempotency_key="observation-b-key",
        )
        transaction.add_observation(
            total,
            _context(operation_id="derive", origin=RecordOrigin.COMPUTED),
            idempotency_key="observation-total-key",
        )
        transaction.add_derivation(derivation, _context(operation_id="derive", origin=RecordOrigin.COMPUTED))

    restarted = ScientificRepository(Database(tmp_path / "scientific.sqlite3"))
    lineage = restarted.reconstruct_lineage("observation-total")

    assert lineage.observation_ids == (
        "observation-a",
        "observation-b",
        "observation-total",
    )
    assert lineage.derivation_ids == ("derivation-total",)
    assert lineage.evidence_fragment_ids == ("fragment-a", "fragment-b")
    assert lineage.artifact_ids == ("artifact-a", "artifact-b")
    assert lineage.package_digests == ("b" * 64,)
    assert lineage.workflow_run_ids == ("run-001",)
    assert lineage.rule_ids == ("sum-components",)
    assert restarted.get_claim("claim-001").evidence_fragment_ids == (
        "fragment-a",
        "fragment-b",
    )


def test_atomic_write_rolls_back_every_scientific_record_on_failure(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    entity = Entity(entity_id="rolled-back", semantic_type="synthetic")
    bad_fragment = EvidenceFragment(
        fragment_id="orphan-fragment",
        artifact_id="missing-artifact",
        content="This fragment has no source artifact.",
        extraction_method="synthetic",
    )

    with pytest.raises(sqlite3.IntegrityError):
        with repository.atomic() as transaction:
            transaction.add_entity(entity)
            transaction.add_fragment(bad_fragment)

    with pytest.raises(KeyError):
        repository.get_entity(entity.entity_id)


def test_package_and_task_registration_are_idempotent_but_not_overwritable(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path)
    package = PackageRecord(
        package_digest="b" * 64,
        project_id="project-001",
        package_version="0.2.0",
        content={"objective": "Synthetic scientific persistence test."},
    )
    task = ScientificTaskRecord(
        task_id="task-001",
        project_id="project-001",
        package_digest="b" * 64,
        configuration={"region": "north"},
    )

    assert repository.register_package(package) == package.package_digest
    assert repository.register_task(task) == task.task_id
    with pytest.raises(IdempotencyConflictError, match="registered differently"):
        repository.register_task(
            task.model_copy(update={"configuration": {"region": "south"}})
        )


def test_observation_idempotency_replays_identical_write_and_rejects_conflict(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path)
    entity = Entity(entity_id="entity-001", semantic_type="synthetic")
    observation = Observation(
        observation_id="observation-001",
        entity_id=entity.entity_id,
        attribute_id="value",
        value=2,
    )
    repository.add_entity(entity)

    first = repository.add_observation(
        observation,
        _context(operation_id="extract", origin=RecordOrigin.EXTRACTED),
        idempotency_key="stable-effect-key",
    )
    replay = repository.add_observation(
        observation,
        _context(operation_id="extract", origin=RecordOrigin.EXTRACTED),
        idempotency_key="stable-effect-key",
    )

    assert first == replay == "observation-001"
    assert repository.observation_count() == 1

    conflicting = observation.model_copy(
        update={"observation_id": "observation-002", "value": 99}
    )
    with pytest.raises(IdempotencyConflictError):
        repository.add_observation(
            conflicting,
            _context(operation_id="extract", origin=RecordOrigin.EXTRACTED),
            idempotency_key="stable-effect-key",
        )


def test_resolution_replay_is_idempotent_and_conflicting_history_is_rejected(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path)
    resolution = ResolutionRecord(
        resolution_id="resolution-entity-001",
        resolution_type="entity",
        target_id="entity-001",
        decision={"status": "no_match"},
        context=_context(operation_id="entity-resolution", origin=RecordOrigin.NORMALIZED),
        requires_human_review=False,
    )

    assert repository.add_resolution(resolution) == resolution.resolution_id
    assert repository.add_resolution(resolution) == resolution.resolution_id
    assert repository.list_resolutions(workflow_run_id="run-001") == (resolution,)

    with pytest.raises(IdempotencyConflictError):
        repository.add_resolution(
            resolution.model_copy(update={"decision": {"status": "matched"}})
        )


def test_project_rule_with_resolution_prefix_is_not_system_normalization(
    tmp_path: Path,
) -> None:
    repository = _repository(tmp_path)
    entity = Entity(entity_id="entity-001", semantic_type="synthetic")
    source = Observation(
        observation_id="source-observation",
        entity_id=entity.entity_id,
        attribute_id="source",
        value=2,
    )
    output = Observation(
        observation_id="derived-observation",
        entity_id=entity.entity_id,
        attribute_id="derived",
        value=4,
    )
    context = _context(operation_id="transform", origin=RecordOrigin.COMPUTED)
    with repository.atomic() as transaction:
        transaction.add_entity(entity)
        transaction.add_observation(source, context, idempotency_key="source-effect")
        transaction.add_observation(output, context, idempotency_key="output-effect")
        transaction.add_derivation(
            Derivation(
                derivation_id="ordinary-prefixed-derivation",
                input_observation_ids=(source.observation_id,),
                output_observation_id=output.observation_id,
                rule_id="resolution-entity-project-rule",
            ),
            context,
        )

    assert repository.entity_normalization_input_ids(workflow_run_id="run-001") == ()
    assert repository.entity_normalization_output_id(source.observation_id) is None


def test_correction_is_append_only_and_preserves_original_observation(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    entity = Entity(entity_id="entity-001", semantic_type="synthetic")
    original = Observation(
        observation_id="observation-original",
        entity_id=entity.entity_id,
        attribute_id="value",
        value=8,
    )
    corrected = original.model_copy(
        update={"observation_id": "observation-corrected", "value": 9}
    )
    decision = ReviewDecision(
        decision_id="decision-001",
        target_id=original.observation_id,
        state=ReviewState.CORRECTED,
        rationale="The source reports nine, not eight.",
        reviewer_type="human",
    )
    repository.add_entity(entity)
    repository.add_observation(
        original,
        _context(operation_id="extract", origin=RecordOrigin.EXTRACTED),
        idempotency_key="original-key",
    )
    repository.add_observation(
        corrected,
        _context(operation_id="review", origin=RecordOrigin.HUMAN_CORRECTED),
        idempotency_key="corrected-key",
    )
    repository.add_review(decision)
    repository.add_correction(
        CorrectionRecord(
            correction_id="correction-001",
            original_observation_id=original.observation_id,
            corrected_observation_id=corrected.observation_id,
            review_decision_id=decision.decision_id,
            reason="Corrected transcription error.",
        )
    )

    assert repository.get_observation(original.observation_id).value == 8
    assert repository.get_observation(corrected.observation_id).value == 9
    assert repository.corrections_for(original.observation_id)[0].corrected_observation_id == "observation-corrected"


def test_artifact_store_detects_content_tampering_on_read(tmp_path: Path) -> None:
    store = ArtifactStore(tmp_path / "artifacts")
    artifact = store.put_bytes(
        b"trusted synthetic bytes",
        source_uri="file:///synthetic.txt",
        artifact_type=ArtifactType.DOCUMENT,
    )
    (store.root / artifact.local_path).write_bytes(b"tampered bytes")

    with pytest.raises(IOError, match="content hash mismatch"):
        store.read_bytes(artifact.artifact_id)
