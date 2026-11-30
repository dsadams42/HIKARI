from __future__ import annotations

import json
from pathlib import Path

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capabilities import IMPLEMENTED_CAPABILITIES
from hikari.core.contracts import AgentDefinition, ReasoningRequest
from hikari.coverage.models import (
    CoverageObjective,
    CoverageRecord,
    SpatialCoveragePolicy,
)
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.discovery.service import DiscoveryObjective, spatial_bounds_label
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, Polygon
from hikari.validation.models import ScientificValidationPolicy


def _policy() -> SpatialCoveragePolicy:
    return SpatialCoveragePolicy(
        policy_id="two-cell-grid",
        version="1.0.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=1.7),
                Coordinate(latitude=0.8, longitude=1.7),
                Coordinate(latitude=0.8, longitude=0),
            ),
        ),
        analysis_crs="EPSG:3857",
        cell_size_m=100_000,
    )


def _package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.1.0",
        project_id="spatial-monitoring",
        name="Spatial monitoring",
        objective="Collect one supported temperature per grid cell.",
        required_capabilities=(
            "information_discovery",
            "information_acquisition",
            "evidence_extraction",
            "scientific_validation",
            "spatial_coverage_planning",
            "coverage_assessment",
        ),
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {"temperature": {"type": "number"}},
            "required": ["temperature"],
        },
        agents=(
            AgentDefinition(
                agent_id="extractor",
                purpose="Extract supported temperatures.",
                instructions="Use acquired evidence only.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return cited draft observations.",),
            ),
        ),
        workflow={
            "steps": [
                "information_discovery",
                "information_acquisition",
                "evidence_extraction",
                "scientific_validation",
                "spatial_coverage_planning",
                "coverage_assessment",
                "human_review",
            ]
        },
        validation_policy=ScientificValidationPolicy(
            policy_id="spatial-monitoring-validation",
            version="1.0.0",
            semantic_validation_required=False,
        ),
        coverage_objective=CoverageObjective(spatial_policy=_policy()),
    )


def _backend(request: ReasoningRequest) -> dict[str, object]:
    fragments = request.context["evidence_fragments"]
    assert isinstance(fragments, list)
    observations: list[dict[str, object]] = []
    for fragment in fragments:
        content = str(fragment["content"])
        if "West Station" in content:
            identifier, longitude, value = "west-temperature", 0.4, "10.0"
        elif "East Station" in content:
            identifier, longitude, value = "east-temperature", 1.3, "11.0"
        else:
            continue
        observations.append(
            {
                "observation_id": identifier,
                "entity_id": identifier.split("-", 1)[0] + "-station",
                "entity_type": "station",
                "entity_label": "",
                "attribute_id": "temperature",
                "value_json": value,
                "unit": "degree_Celsius",
                "evidence_fragment_ids": [str(fragment["fragment_id"])],
                "missing_reason": "",
                "conflict_group": "",
                "geographic_context_json": json.dumps(
                    {"latitude": 0.4, "longitude": longitude}
                ),
            }
        )
    return {"observations": observations}


def _expected_gap() -> tuple[str, str]:
    report = SpatialCoveragePlanner().assess(
        _policy(),
        (
            CoverageRecord(
                observation_id="west-temperature",
                entity_id="west-station",
                attribute_id="temperature",
                evidence_fragment_ids=("fragment",),
                coordinate=Coordinate(latitude=0.4, longitude=0.4),
            ),
        ),
    )
    assert len(report.gaps) == 1
    return report.gaps[0].gap_id, report.gaps[0].cell_id


def _corpus(path: Path) -> Path:
    _, cell_id = _expected_gap()
    report = SpatialCoveragePlanner().assess(
        _policy(),
        (
            CoverageRecord(
                observation_id="west-temperature",
                entity_id="west-station",
                attribute_id="temperature",
                evidence_fragment_ids=("fragment",),
                coordinate=Coordinate(latitude=0.4, longitude=0.4),
            ),
        ),
    )
    label = spatial_bounds_label(report.gaps[0].bounds_wgs84)
    payload = {
        "searches": {
            "temperature official report": [
                {
                    "uri": "https://official.synthetic/west",
                    "title": "West temperature report",
                    "snippet": "West Station temperature 10 degrees Celsius.",
                    "source_category": "institutional_report",
                }
            ],
            f"temperature {label} official report": [
                {
                    "uri": "https://official.synthetic/east",
                    "title": "East temperature report",
                    "snippet": (
                        f"East Station temperature 11 degrees Celsius in {cell_id}."
                    ),
                    "source_category": "institutional_report",
                }
            ],
        },
        "documents": {
            "https://official.synthetic/west": {
                "media_type": "text/plain",
                "content": "West Station reported temperature 10 degrees Celsius.",
            },
            "https://official.synthetic/east": {
                "media_type": "text/plain",
                "content": "East Station reported temperature 11 degrees Celsius.",
            },
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _provider(corpus: Path, cache: Path) -> ReplayAcquisitionProvider:
    return ReplayAcquisitionProvider(
        corpus,
        cache_root=cache,
        budget=AcquisitionBudget(max_requests=10, max_results=10, max_bytes=100_000),
    )


def test_spatial_collection_targets_gap_and_resumes_with_stable_lineage(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    first = CollectionCoordinator(application).start(
        _package(),
        ScientificTask(
            task_id="new-spatial-task",
            objective="Collect temperatures across the approved region.",
            parameters={},
        ),
        provider=_provider(corpus, tmp_path / "cache"),
        objective=DiscoveryObjective(
            scientific_need="Collect regional temperature measurements.",
            terminology=("temperature",),
            preferred_source_categories=("institutional_report",),
            max_selected_sources=1,
        ),
        collection_id="spatial-collection",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=2,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
        max_rounds_per_call=1,
    )

    assert first.state is CollectionRunState.PARTIALLY_COMPLETED
    assert len(first.rounds) == 1
    first_report = first.rounds[0].coverage_report.spatial_report
    assert first_report is not None
    assert first_report.covered_cell_count == 1
    expected_gap_id, expected_cell_id = _expected_gap()
    assert first.next_gap_ids == (expected_gap_id,)

    restarted = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    completed = CollectionCoordinator(restarted).resume(
        "spatial-collection",
        provider=_provider(corpus, tmp_path / "cache"),
    )

    assert completed.state is CollectionRunState.COMPLETED
    assert len(completed.rounds) == 2
    target = completed.rounds[1].objective.spatial_target
    assert target is not None
    assert target.cell_id == expected_cell_id
    assert completed.rounds[1].targeted_gap_ids == (expected_gap_id,)
    final_report = completed.rounds[1].coverage_report.spatial_report
    assert final_report is not None
    assert final_report.satisfied is True
    assert {cell.cell_id for cell in first_report.cells} == {
        cell.cell_id for cell in final_report.cells
    }


def test_spatial_replay_cli_persists_target_observations_validation_and_lineage(
    tmp_path: Path,
    capsys,
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    package_path.write_text(_package().model_dump_json(indent=2), encoding="utf-8")
    task_path.write_text(
        ScientificTask(
            task_id="cli-spatial-task",
            objective="Collect temperatures across the approved region.",
            parameters={},
        ).model_dump_json(indent=2),
        encoding="utf-8",
    )
    lifecycle = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    descriptor = lifecycle.register(load_project_package(package_path))
    lifecycle.validate(
        descriptor.package_digest, actor="test", rationale="Validated spatial fixture."
    )
    lifecycle.mark_executable(
        descriptor.package_digest,
        available_capabilities=set(IMPLEMENTED_CAPABILITIES),
        actor="test",
        rationale="Spatial capabilities are implemented.",
    )
    lifecycle.approve(
        descriptor.package_digest,
        actor="test",
        rationale="Approved supervised spatial fixture.",
    )
    lifecycle.select_for_execution(descriptor.package_digest, actor="test")

    start_arguments = [
        "run-collection",
        "--workspace",
        str(workspace),
        "--package",
        str(package_path),
        "--task",
        str(task_path),
        "--replay-corpus",
        str(corpus),
        "--collection-id",
        "cli-spatial-collection",
        "--terminology",
        "temperature",
        "--preferred-category",
        "institutional_report",
        "--max-rounds",
        "3",
        "--max-follow-up-objectives",
        "2",
        "--max-rounds-per-call",
        "1",
    ]
    assert main(
        start_arguments, reasoning_backend=MockReasoningBackend(_backend)
    ) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["state"] == "partially_completed"

    assert main(
        [
            "collection-status",
            "--workspace",
            str(workspace),
            "--collection-id",
            "cli-spatial-collection",
        ]
    ) == 0
    status = json.loads(capsys.readouterr().out)
    selected_target = status["operator_summary"]["selected_spatial_target"]
    assert selected_target["cell_id"] == _expected_gap()[1]

    assert main(
        [
            "resume-collection",
            "--workspace",
            str(workspace),
            "--replay-corpus",
            str(corpus),
            "--collection-id",
            "cli-spatial-collection",
        ],
        reasoning_backend=MockReasoningBackend(_backend),
    ) == 0
    completed_payload = json.loads(capsys.readouterr().out)
    assert completed_payload["state"] == "completed"

    database = Database(workspace / "hikari.sqlite3")
    stored = CollectionStore(database).get("cli-spatial-collection")
    assert len(stored.rounds) == 2
    persisted_gap = stored.rounds[0].coverage_report.gaps[0].spatial_target
    persisted_target = stored.rounds[1].objective.spatial_target
    assert persisted_gap is not None
    assert persisted_target is not None
    assert persisted_target.cell_id == persisted_gap.cell_id
    assert persisted_target.centroid == persisted_gap.centroid
    assert persisted_target.bounds_wgs84 == persisted_gap.bounds_wgs84
    assert stored.rounds[1].coverage_report.spatial_report is not None
    assert stored.rounds[1].coverage_report.spatial_report.satisfied is True

    repository = ScientificRepository(database)
    observations = repository.list_observations(project_id="spatial-monitoring")
    assert {item.extensions["model_local_observation_id"] for item in observations} == {
        "east-temperature",
        "west-temperature",
    }
    for observation in observations:
        assert repository.validations_for(observation.observation_id)
        lineage = repository.reconstruct_lineage(observation.observation_id)
        assert lineage.evidence_fragment_ids
        assert lineage.artifact_ids
        assert lineage.workflow_run_ids
