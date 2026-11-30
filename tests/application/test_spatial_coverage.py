from __future__ import annotations

from pathlib import Path

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import CoverageObjective, SpatialCoveragePolicy
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, Polygon
from hikari.validation.models import ScientificValidationPolicy


def _package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.1.0",
        project_id="spatial-monitoring",
        name="Spatial monitoring",
        objective="Collect supported measurements across a study area.",
        required_capabilities=(
            "evidence_extraction",
            "scientific_validation",
            "spatial_coverage_planning",
            "coverage_assessment",
        ),
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "temperature": {"type": "number"},
            },
            "required": ["entity_id", "temperature"],
            "additionalProperties": False,
        },
        agents=(
            AgentDefinition(
                agent_id="spatial-extractor",
                purpose="Extract cited monitoring observations.",
                instructions="Use only supplied evidence.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return cited observations or abstain.",),
            ),
        ),
        workflow={
            "steps": [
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
        coverage_objective=CoverageObjective(
            spatial_policy=SpatialCoveragePolicy(
                policy_id="regional-grid",
                version="1.0.0",
                study_area=Polygon(
                    polygon_id="study-area",
                    vertices=(
                        Coordinate(latitude=0, longitude=0),
                        Coordinate(latitude=0, longitude=1.7),
                        Coordinate(latitude=1.7, longitude=1.7),
                        Coordinate(latitude=1.7, longitude=0),
                    ),
                ),
                analysis_crs="EPSG:3857",
                cell_size_m=100_000,
            )
        ),
    )


def test_application_coverage_uses_persisted_observation_coordinates(
    tmp_path: Path,
) -> None:
    backend = MockReasoningBackend(
        {
            "observations": [
                {
                    "observation_id": "station-temperature",
                    "entity_id": "station-1",
                    "entity_type": "station",
                    "entity_label": "Station 1",
                    "attribute_id": "temperature",
                    "value_json": "12.5",
                    "unit": "degree_Celsius",
                    "evidence_fragment_ids": ["temperature-fragment"],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": (
                        '{"latitude": 0.4, "longitude": 0.4}'
                    ),
                },
                {
                    "observation_id": "uncertain-temperature",
                    "entity_id": "station-uncertain",
                    "entity_type": "station",
                    "entity_label": "Uncertain station",
                    "attribute_id": "temperature",
                    "value_json": "13.0",
                    "unit": "degree_Celsius",
                    "evidence_fragment_ids": ["temperature-fragment"],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": (
                        '{"latitude": 0.4, "longitude": 0.895, '
                        '"uncertainty_radius_m": 2000}'
                    ),
                },
            ]
        }
    )
    app = ResearchApplication(
        tmp_path,
        extraction_backend=backend,
        allow_unregistered_experimental=True,
    )

    result = app.execute_local(
        _package(),
        ScientificTask(
            task_id="unseen-spatial-task",
            objective="Assess regional monitoring coverage.",
            parameters={},
        ),
        (
            EvidenceInput(
                source_uri="synthetic://monitoring/station-1",
                media_type="text/plain",
                content=b"Station 1 reported 12.5 degrees Celsius.",
                fragment_id_overrides={0: "temperature-fragment"},
            ),
        ),
        run_id="spatial-coverage-run",
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    output = result.workflow.operations["coverage-assessment"].output
    planning_output = result.workflow.operations["spatial-coverage-planning"].output
    assert planning_output is not None
    assert planning_output["spatial_coverage_report"] is not None
    assert output is not None
    report = output["coverage_report"]["spatial_report"]
    assert report is not None
    assert sum(cell["supported_observation_count"] for cell in report["cells"]) == 1
    assert len(report["gaps"]) == 3
    assert report["excluded_observation_ids"] == []
    uncertain = next(
        item for item in app.observations()
        if item.extensions["model_local_observation_id"] == "uncertain-temperature"
    )
    assert any(
        uncertain.observation_id in cell["provisional_observation_ids"]
        for cell in report["cells"]
    )
    assert report == planning_output["spatial_coverage_report"]
