from __future__ import annotations

import json
from pathlib import Path

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition, ReasoningRequest
from hikari.coverage.models import (
    CoverageObjective,
    CoverageRecord,
    SpatialCoveragePolicy,
)
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.discovery.service import DiscoveryObjective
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
            f"temperature {cell_id} official report": [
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
