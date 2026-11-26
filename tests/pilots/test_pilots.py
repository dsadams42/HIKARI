from __future__ import annotations

import csv
from pathlib import Path

import pytest

from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import (
    CollectionBudget,
    CollectionRound,
    CollectionRun,
    CollectionRunState,
)
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.coverage.models import CoverageReport
from hikari.demonstrations.ingestion import ingest_collection
from hikari.discovery.service import DiscoveryObjective
from hikari.evidence.models import (
    ArtifactType,
    Entity,
    EvidenceFragment,
    EvidenceLocation,
    Observation,
)
from hikari.persistence.models import (
    PackageRecord,
    RecordOrigin,
    ScientificRecordContext,
    ScientificTaskRecord,
)
from hikari.pilots.service import PilotDemonstrationExporter
from hikari.review.models import ReviewStatus
from hikari.workflow.models import WorkflowState


PACKAGE_DIGEST = "a" * 64


def _application(tmp_path: Path) -> tuple[ResearchApplication, CollectionStore]:
    application = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend({"observations": []}),
        allow_unregistered_experimental=True,
    )
    artifact = application.artifacts.put_bytes(
        b"Synthetic Station 1 reported 8.0 mg/L.",
        source_uri="https://synthetic.example/report",
        artifact_type=ArtifactType.DOCUMENT,
        media_type="text/plain",
    )
    fragment = EvidenceFragment(
        fragment_id="fragment-pilot",
        artifact_id=artifact.artifact_id,
        content="Synthetic Station 1 reported 8.0 mg/L.",
        location=EvidenceLocation(character_start=0, character_end=44),
        extraction_method="deterministic-text",
    )
    observation = Observation(
        observation_id="observation-pilot",
        entity_id="station-1",
        attribute_id="concentration",
        value=8.0,
        unit="milligram/liter",
        evidence_fragment_ids=(fragment.fragment_id,),
    )
    context = ScientificRecordContext(
        task_id="pilot-task",
        project_id="pilot-project",
        package_version="0.1.0-provisional",
        package_digest=PACKAGE_DIGEST,
        workflow_run_id="pilot-workflow-round-1",
        operation_id="evidence-extraction",
        origin=RecordOrigin.EXTRACTED,
    )
    application.repository.register_package(
        PackageRecord(
            package_digest=PACKAGE_DIGEST,
            project_id="pilot-project",
            package_version="0.1.0-provisional",
            content={"package_version": "0.1.0-provisional"},
        )
    )
    application.repository.register_task(
        ScientificTaskRecord(
            task_id="pilot-task",
            project_id="pilot-project",
            package_digest=PACKAGE_DIGEST,
            configuration={"region": "synthetic-north"},
        )
    )
    with application.repository.atomic() as transaction:
        transaction.add_artifact(artifact)
        transaction.add_fragment(fragment)
        transaction.add_entity(
            Entity(
                entity_id="station-1",
                semantic_type="monitoring-station",
                labels=("Station 1",),
            )
        )
        transaction.add_observation(
            observation, context, idempotency_key="pilot-observation"
        )
    coverage = CoverageReport(
        satisfied=True,
        gaps=(),
        required_entity_attribute_pairs=1,
        covered_entity_attribute_pairs=1,
        draft_supported_observations=1,
        reviewed_supported_observations=0,
        geographic_units_covered=(),
        temporal_periods_covered=(),
        source_families_covered=("synthetic.example",),
        redundant_source_count=0,
    )
    run = CollectionRun(
        collection_id="pilot-collection",
        project_id="pilot-project",
        package_digest=PACKAGE_DIGEST,
        package_content={"package_version": "0.1.0-provisional"},
        task=ScientificTask(
            task_id="pilot-task",
            objective="Collect a pilot concentration.",
            parameters={"region": "synthetic-north"},
        ),
        discovery_objective=DiscoveryObjective(
            scientific_need="Find a pilot concentration.",
            terminology=("concentration",),
        ),
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=1,
            max_follow_up_objectives=0,
            max_reasoning_calls=1,
            max_tool_calls=0,
        ),
        state=CollectionRunState.COMPLETED,
        rounds=(
            CollectionRound(
                round_number=1,
                workflow_run_id="pilot-workflow-round-1",
                task_id="pilot-task-round-1",
                objective=DiscoveryObjective(
                    scientific_need="Find a pilot concentration.",
                    terminology=("concentration",),
                ),
                queries=("concentration official report",),
                acquired_source_uris=(artifact.source_uri,),
                artifact_ids=(artifact.artifact_id,),
                observation_ids=(observation.observation_id,),
                coverage_report=coverage,
                workflow_state=WorkflowState.REQUIRES_HUMAN_INPUT,
                reasoning_calls=1,
                tool_calls=0,
                acquisition_requests=2,
                acquisition_results=1,
                acquisition_bytes=44,
            ),
        ),
        stop_reason="objective_satisfied",
    )
    store = CollectionStore(application.database)
    store.create(run)
    return application, store


def test_unreviewed_pilot_cannot_become_demonstration(tmp_path: Path) -> None:
    application, store = _application(tmp_path)
    exporter = PilotDemonstrationExporter(application, store)

    with pytest.raises(ValueError, match="unreviewed"):
        exporter.export("pilot-collection", tmp_path / "demonstrations")


def test_reviewed_correction_exports_positive_row_history_and_evidence(
    tmp_path: Path,
) -> None:
    application, store = _application(tmp_path)
    original = application.repository.get_observation("observation-pilot")
    corrected = original.model_copy(
        update={"observation_id": "observation-pilot-corrected", "value": 8.5}
    )
    application.review.correct(
        original.observation_id,
        corrected_observation=corrected,
        reviewer_id="scientist-1",
        rationale="The preserved evidence reports 8.5 after table review.",
    )
    application.review.accept(
        corrected.observation_id,
        reviewer_id="scientist-2",
        rationale="Correction verified against the source fragment.",
    )

    result = PilotDemonstrationExporter(application, store).export(
        "pilot-collection", tmp_path / "demonstrations"
    )

    with result.output_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [
        {
            "entity_id": "station-1",
            "concentration": "8.5",
            "concentration_unit": "milligram/liter",
        }
    ]
    assert result.review_path.is_file()
    assert result.evidence_directory.is_dir()
    assert application.review.status(original.observation_id) is ReviewStatus.CORRECTED
    collection = ingest_collection(
        tmp_path / "demonstrations", tmp_path / "reingested", project_id="pilot-project"
    )
    assert len(collection.demonstrations) == 1
    assert collection.demonstrations[0].review_artifact_ids
    assert collection.demonstrations[0].evidence_artifact_ids
