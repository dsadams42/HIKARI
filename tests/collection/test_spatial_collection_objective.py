from __future__ import annotations

from hikari.collection.service import CollectionCoordinator
from hikari.coverage.models import (
    CoverageGap,
    CoverageGapKind,
    SpatialCellStatus,
    SpatialCoverageGap,
)
from hikari.discovery.service import DiscoveryObjective
from hikari.resolution.models import Coordinate


def _gap() -> CoverageGap:
    spatial = SpatialCoverageGap(
        gap_id="spatial-gap-cell-002",
        cell_id="cell-002",
        status=SpatialCellStatus.UNDERSAMPLED,
        centroid=Coordinate(latitude=1.25, longitude=2.5),
        bounds_wgs84=(2.0, 1.0, 3.0, 1.5),
        geometry_geojson={
            "type": "Polygon",
            "coordinates": [
                [[2.0, 1.0], [3.0, 1.0], [3.0, 1.5], [2.0, 1.5], [2.0, 1.0]]
            ],
        },
        observation_deficit=1,
        priority_score=10,
        reason="Cell has no supported observations.",
        follow_up_objective="Find supported measurements inside cell-002.",
    )
    return CoverageGap(
        gap_id=spatial.gap_id,
        kind=CoverageGapKind.SPATIAL_COVERAGE,
        priority=90,
        target=spatial.cell_id,
        description=spatial.reason,
        follow_up_objective=spatial.follow_up_objective,
        spatial_target=spatial,
    )


def test_round_objective_carries_exact_bounded_spatial_target() -> None:
    base = DiscoveryObjective(
        scientific_need="Collect regional measurements.",
        terminology=("temperature",),
        geographic_constraints=("approved-region",),
        required_attributes=("temperature", "humidity"),
    )

    objective = CollectionCoordinator._round_objective(base, (_gap(),))

    assert objective.spatial_target is not None
    assert objective.spatial_target.cell_id == "cell-002"
    assert objective.spatial_target.centroid == Coordinate(
        latitude=1.25, longitude=2.5
    )
    assert objective.spatial_target.bounds_wgs84 == (2.0, 1.0, 3.0, 1.5)
    assert objective.spatial_target.required_attributes == (
        "temperature",
        "humidity",
    )
    assert objective.spatial_target.geographic_label is not None
    assert objective.spatial_target.geographic_label.startswith("WGS84 bounds ")
    assert objective.geographic_constraints == (
        "approved-region",
        objective.spatial_target.geographic_label,
    )
    assert "cell-002" not in objective.geographic_constraints
    assert base.spatial_target is None


def test_non_spatial_follow_up_retains_existing_objective_behavior() -> None:
    base = DiscoveryObjective(
        scientific_need="Collect regional measurements.",
        terminology=("temperature",),
    )
    gap = CoverageGap(
        gap_id="missing-humidity",
        kind=CoverageGapKind.MISSING_ENTITY_ATTRIBUTE,
        priority=80,
        entity_id="station-1",
        attribute_id="humidity",
        target="station-1:humidity",
        description="Humidity is missing.",
        follow_up_objective="Find humidity for station-1.",
    )

    objective = CollectionCoordinator._round_objective(base, (gap,))

    assert objective.spatial_target is None
    assert objective.terminology == ("temperature", "humidity", "station-1")
    assert objective.required_attributes == ("humidity",)
