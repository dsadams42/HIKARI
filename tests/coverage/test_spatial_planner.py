from __future__ import annotations

import pytest

from hikari.coverage.models import (
    CoverageRecord,
    SpatialCellStatus,
    SpatialCoveragePolicy,
    SpatialPriorityZone,
)
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.resolution.models import Coordinate, Polygon, SpatialStatus


def _polygon(
    identifier: str = "study-area",
    *,
    west: float = 0.0,
    south: float = 0.0,
    east: float = 1.7,
    north: float = 1.7,
) -> Polygon:
    return Polygon(
        polygon_id=identifier,
        vertices=(
            Coordinate(latitude=south, longitude=west),
            Coordinate(latitude=south, longitude=east),
            Coordinate(latitude=north, longitude=east),
            Coordinate(latitude=north, longitude=west),
        ),
    )


def _policy(**updates: object) -> SpatialCoveragePolicy:
    values: dict[str, object] = {
        "policy_id": "grid-policy",
        "version": "1.0.0",
        "study_area": _polygon(),
        "analysis_crs": "EPSG:3857",
        "cell_size_m": 100_000,
        "max_cells": 10,
        "minimum_supported_observations_per_cell": 1,
    }
    values.update(updates)
    return SpatialCoveragePolicy.model_validate(values)


def _record(
    identifier: str,
    latitude: float | None,
    longitude: float | None,
    *,
    supported: bool = True,
    review_status: str = "draft",
    uncertainty_radius_m: float | None = None,
    spatial_status: SpatialStatus | None = None,
) -> CoverageRecord:
    coordinate = None
    if latitude is not None and longitude is not None:
        coordinate = Coordinate(
            latitude=latitude,
            longitude=longitude,
            uncertainty_radius_m=uncertainty_radius_m,
        )
    return CoverageRecord(
        observation_id=identifier,
        entity_id=f"entity-{identifier}",
        attribute_id="measurement",
        coordinate=coordinate,
        supported=supported,
        review_status=review_status,
        spatial_resolution_status=spatial_status,
    )


def test_grid_is_stable_clipped_and_independent_of_record_order() -> None:
    policy = _policy()
    records = (
        _record("west", 0.4, 0.4),
        _record("east", 0.4, 1.3),
    )

    first = SpatialCoveragePlanner().assess(policy, records)
    second = SpatialCoveragePlanner().assess(policy, tuple(reversed(records)))

    assert len(first.cells) == 4
    assert first.model_dump_json() == second.model_dump_json()
    assert first.policy_digest == second.policy_digest
    assert first.report_digest == second.report_digest
    assert {cell.cell_id for cell in first.cells} == {
        cell.cell_id for cell in second.cells
    }
    assert all(cell.bounds_wgs84[0] >= 0 for cell in first.cells)
    assert all(cell.bounds_wgs84[2] <= 1.7 + 1e-6 for cell in first.cells)


def test_grid_budget_fails_before_generating_excessive_cells() -> None:
    policy = _policy(cell_size_m=1_000, max_cells=100)

    with pytest.raises(ValueError, match="max_cells"):
        SpatialCoveragePlanner().assess(policy, ())


def test_assignment_is_conservative_for_boundary_uncertainty_and_scientific_state() -> None:
    policy = _policy()
    report = SpatialCoveragePlanner().assess(
        policy,
        (
            _record("confirmed", 0.4, 0.4),
            _record("boundary", 0.4, 0.8983152841195214),
            _record("uncertain", 0.4, 0.89, uncertainty_radius_m=2_000),
            _record("outside", 2.0, 2.0),
            _record("unsupported", 0.5, 0.5, supported=False),
            _record("ambiguous", 0.5, 0.5, spatial_status=SpatialStatus.AMBIGUOUS),
            _record("missing", None, None),
        ),
    )

    assigned = next(
        cell for cell in report.cells if "confirmed" in cell.supported_observation_ids
    )
    assert assigned.supported_observation_ids == ("confirmed",)
    assert set(assigned.provisional_observation_ids) == {"boundary", "uncertain"}
    assert set(report.excluded_observation_ids) == {
        "ambiguous",
        "missing",
        "outside",
        "unsupported",
    }
    assert report.provisional_cell_count >= 1
    assert report.warnings


def test_reviewed_only_policy_excludes_draft_observations() -> None:
    report = SpatialCoveragePlanner().assess(
        _policy(count_reviewed_only=True),
        (
            _record("draft", 0.4, 0.4, review_status="draft"),
            _record("accepted", 0.4, 1.3, review_status="accepted"),
        ),
    )

    assert "draft" in report.excluded_observation_ids
    assert any("accepted" in cell.supported_observation_ids for cell in report.cells)


def test_count_distance_and_priority_zone_drive_reproducible_gap_ranking() -> None:
    policy = _policy(
        minimum_supported_observations_per_cell=2,
        maximum_distance_to_supported_observation_m=40_000,
        priority_zones=(
            SpatialPriorityZone(
                zone_id="north-east-priority",
                polygon=_polygon(
                    "north-east-zone", west=0.9, south=0.9, east=1.7, north=1.7
                ),
                weight=5,
            ),
        ),
    )
    report = SpatialCoveragePlanner().assess(
        policy,
        (_record("south-west", 0.4, 0.4),),
    )

    assert report.satisfied is False
    assert report.gaps[0].priority_weight == 5
    assert report.gaps[0].status in {
        SpatialCellStatus.UNDERSAMPLED,
        SpatialCellStatus.DISTANCE_GAP,
    }
    assert any(gap.observation_deficit == 2 for gap in report.gaps)
    assert any(
        gap.nearest_observation_distance_m is not None
        and gap.nearest_observation_distance_m > 40_000
        for gap in report.gaps
    )


def test_observation_deficit_ranks_ahead_of_weighted_distance_only_gap() -> None:
    policy = _policy(
        minimum_supported_observations_per_cell=1,
        maximum_distance_to_supported_observation_m=1_000,
        priority_zones=(
            SpatialPriorityZone(
                zone_id="weighted-south-west",
                polygon=_polygon(
                    "weighted-south-west", west=0, south=0, east=0.8, north=0.8
                ),
                weight=10,
            ),
        ),
    )

    report = SpatialCoveragePlanner().assess(
        policy,
        (_record("south-west-corner", 0.05, 0.05),),
    )

    distance_only_index = next(
        index
        for index, gap in enumerate(report.gaps)
        if gap.status is SpatialCellStatus.DISTANCE_GAP
    )
    deficit_indexes = [
        index for index, gap in enumerate(report.gaps) if gap.observation_deficit > 0
    ]
    assert deficit_indexes
    assert max(deficit_indexes) < distance_only_index


def test_scientifically_excluded_points_remain_visible_in_their_cells() -> None:
    report = SpatialCoveragePlanner().assess(
        _policy(),
        (
            _record("unsupported-in-cell", 0.4, 0.4, supported=False),
            _record(
                "ambiguous-in-cell",
                0.4,
                1.3,
                spatial_status=SpatialStatus.AMBIGUOUS,
            ),
        ),
    )

    cell_exclusions = {
        identifier
        for cell in report.cells
        for identifier in cell.excluded_observation_ids
    }
    assert cell_exclusions == {"ambiguous-in-cell", "unsupported-in-cell"}


@pytest.mark.parametrize(
    ("study_area", "message"),
    [
        (
            Polygon(
                polygon_id="self-intersection",
                vertices=(
                    Coordinate(latitude=0, longitude=0),
                    Coordinate(latitude=1, longitude=1),
                    Coordinate(latitude=0, longitude=1),
                    Coordinate(latitude=1, longitude=0),
                ),
            ),
            "invalid",
        ),
        (_polygon(west=170, east=-170), "antimeridian"),
        (_polygon(south=87, north=89), "polar"),
    ],
)
def test_unsupported_study_geometry_is_rejected(
    study_area: Polygon, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        SpatialCoveragePlanner().assess(_policy(study_area=study_area), ())
