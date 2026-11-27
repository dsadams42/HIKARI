from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.coverage.models import (
    CoverageObjective,
    CoverageRecord,
    CoverageReport,
    SpatialCellStatus,
    SpatialCoverageCell,
    SpatialCoverageGap,
    SpatialCoveragePolicy,
    SpatialCoverageReport,
    SpatialPolicyStatus,
    SpatialPriorityZone,
)
from hikari.resolution.models import Coordinate, Polygon


def _polygon(identifier: str = "study-area") -> Polygon:
    return Polygon(
        polygon_id=identifier,
        vertices=(
            Coordinate(latitude=0.0, longitude=0.0),
            Coordinate(latitude=0.0, longitude=1.0),
            Coordinate(latitude=1.0, longitude=1.0),
            Coordinate(latitude=1.0, longitude=0.0),
        ),
    )


def test_spatial_policy_validates_projected_crs_thresholds_and_priority_zones() -> None:
    policy = SpatialCoveragePolicy(
        policy_id="regional-grid",
        version="1.0.0",
        study_area=_polygon(),
        analysis_crs="EPSG:6933",
        cell_size_m=25_000,
        max_cells=200,
        minimum_supported_observations_per_cell=2,
        maximum_distance_to_supported_observation_m=15_000,
        priority_zones=(
            SpatialPriorityZone(
                zone_id="priority-west",
                polygon=_polygon("priority-west-polygon"),
                weight=2.5,
            ),
        ),
        count_reviewed_only=True,
        knowledge_status=SpatialPolicyStatus.HUMAN_CONFIRMED,
    )

    assert policy.analysis_crs == "EPSG:6933"
    assert policy.priority_zones[0].weight == 2.5


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"analysis_crs": "EPSG:4326"}, "projected"),
        ({"analysis_crs": "EPSG:2263"}, "metre-based"),
        ({"analysis_crs": "EPSG:32618"}, "area of use"),
        ({"cell_size_m": 0}, "greater than 0"),
        ({"max_cells": 0}, "greater than or equal to 1"),
        ({"max_cells": 100_001}, "less than or equal"),
        (
            {"minimum_supported_observations_per_cell": 1_000_001},
            "less than or equal",
        ),
        ({"maximum_distance_to_supported_observation_m": 0}, "greater than 0"),
    ],
)
def test_spatial_policy_rejects_non_executable_values(
    updates: dict[str, object], message: str
) -> None:
    values: dict[str, object] = {
        "policy_id": "regional-grid",
        "version": "1.0.0",
        "study_area": _polygon(),
        "cell_size_m": 25_000,
    }
    values.update(updates)
    with pytest.raises(ValidationError, match=message):
        SpatialCoveragePolicy.model_validate(values)


def test_spatial_policy_rejects_duplicate_priority_zone_identifiers() -> None:
    zone = SpatialPriorityZone(
        zone_id="priority-west",
        polygon=_polygon("priority-west-polygon"),
        weight=2,
    )
    with pytest.raises(ValidationError, match="priority zone identifiers must be unique"):
        SpatialCoveragePolicy(
            policy_id="regional-grid",
            version="1.0.0",
            study_area=_polygon(),
            cell_size_m=25_000,
            priority_zones=(zone, zone),
        )


def test_spatial_report_round_trips_typed_metrics_and_geometry() -> None:
    cell = SpatialCoverageCell(
        cell_id="cell-a",
        geometry_geojson={
            "type": "Polygon",
            "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
        },
        centroid=Coordinate(latitude=0.5, longitude=0.5),
        bounds_wgs84=(0.0, 0.0, 1.0, 1.0),
        status=SpatialCellStatus.UNDERSAMPLED,
        supported_observation_ids=("observation-1",),
        provisional_observation_ids=("observation-2",),
        excluded_observation_ids=("observation-3",),
        supported_observation_count=1,
        required_observation_count=2,
        nearest_observation_distance_m=1_250,
        maximum_distance_m=1_000,
        priority_weight=2,
    )
    gap = SpatialCoverageGap(
        gap_id="spatial-gap-a",
        cell_id=cell.cell_id,
        status=SpatialCellStatus.UNDERSAMPLED,
        centroid=cell.centroid,
        bounds_wgs84=cell.bounds_wgs84,
        geometry_geojson=cell.geometry_geojson,
        observation_deficit=1,
        nearest_observation_distance_m=1_250,
        priority_weight=2,
        priority_score=302_250,
        reason="Cell requires one additional supported observation.",
        follow_up_objective="Find supported observations within cell-a.",
    )
    report = SpatialCoverageReport(
        policy_id="regional-grid",
        policy_version="1.0.0",
        policy_digest="a" * 64,
        report_digest="b" * 64,
        analysis_crs="EPSG:6933",
        cells=(cell,),
        gaps=(gap,),
        covered_cell_count=0,
        provisional_cell_count=1,
        gap_cell_count=1,
        excluded_observation_ids=("observation-3",),
        warnings=("One point was outside the approved study area.",),
    )

    restored = SpatialCoverageReport.model_validate_json(report.model_dump_json())
    assert restored == report
    assert restored.gaps[0].bounds_wgs84 == (0.0, 0.0, 1.0, 1.0)


def test_existing_coverage_contracts_remain_backward_compatible() -> None:
    objective = CoverageObjective.model_validate({"required_entities": ["station-1"]})
    record = CoverageRecord.model_validate(
        {
            "observation_id": "observation-1",
            "entity_id": "station-1",
            "attribute_id": "temperature",
        }
    )
    report = CoverageReport.model_validate(
        {
            "satisfied": True,
            "gaps": [],
            "required_entity_attribute_pairs": 0,
            "covered_entity_attribute_pairs": 0,
            "draft_supported_observations": 0,
            "reviewed_supported_observations": 0,
            "geographic_units_covered": [],
            "temporal_periods_covered": [],
            "source_families_covered": [],
            "redundant_source_count": 0,
        }
    )

    assert objective.spatial_policy is None
    assert record.coordinate is None
    assert record.spatial_resolution_status is None
    assert report.spatial_report is None
