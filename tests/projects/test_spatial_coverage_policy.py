from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import (
    CoverageObjective,
    SpatialCoveragePolicy,
    SpatialPolicyStatus,
)
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, Polygon


def _policy(
    status: SpatialPolicyStatus = SpatialPolicyStatus.EXPLICITLY_PROVIDED,
) -> SpatialCoveragePolicy:
    return SpatialCoveragePolicy(
        policy_id="regional-grid",
        version="1.0.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=2),
                Coordinate(latitude=2, longitude=2),
                Coordinate(latitude=2, longitude=0),
            ),
        ),
        analysis_crs="EPSG:3857",
        cell_size_m=100_000,
        knowledge_status=status,
    )


def _package(*, capabilities: tuple[str, ...]) -> dict[str, object]:
    package = ProjectPackage(
        package_version="0.1.0",
        project_id="spatial-project",
        name="Spatial project",
        objective="Assess spatial coverage.",
        required_capabilities=("evidence_extraction",),
        ontology={"entity_types": ["station"], "attributes": ["value"]},
        output_schema={"type": "object", "properties": {}},
        agents=(
            AgentDefinition(
                agent_id="extractor",
                purpose="Extract supported values.",
                instructions="Use supplied evidence.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return cited observations.",),
            ),
        ),
    ).model_dump(mode="json")
    package["required_capabilities"] = list(capabilities)
    package["coverage_objective"] = CoverageObjective(
        spatial_policy=_policy()
    ).model_dump(mode="json")
    return package


@pytest.mark.parametrize(
    "capabilities",
    [
        ("evidence_extraction", "coverage_assessment"),
        ("evidence_extraction", "spatial_coverage_planning"),
    ],
)
def test_spatial_policy_requires_planning_and_aggregate_coverage_capabilities(
    capabilities: tuple[str, ...],
) -> None:
    with pytest.raises(ValidationError, match="spatial policy requires capabilities"):
        ProjectPackage.model_validate(_package(capabilities=capabilities))


def test_package_without_spatial_policy_remains_valid() -> None:
    payload = _package(
        capabilities=(
            "evidence_extraction",
            "spatial_coverage_planning",
            "coverage_assessment",
        )
    )
    payload["coverage_objective"] = CoverageObjective().model_dump(mode="json")

    package = ProjectPackage.model_validate(payload)

    assert package.coverage_objective is not None
    assert package.coverage_objective.spatial_policy is None


def test_tentative_spatial_policy_remains_visible_in_package() -> None:
    payload = _package(
        capabilities=(
            "evidence_extraction",
            "spatial_coverage_planning",
            "coverage_assessment",
        )
    )
    payload["coverage_objective"] = CoverageObjective(
        spatial_policy=_policy(SpatialPolicyStatus.TENTATIVELY_INFERRED)
    ).model_dump(mode="json")

    package = ProjectPackage.model_validate(payload)

    assert package.coverage_objective is not None
    assert package.coverage_objective.spatial_policy is not None
    assert (
        package.coverage_objective.spatial_policy.knowledge_status
        is SpatialPolicyStatus.TENTATIVELY_INFERRED
    )
