from __future__ import annotations

from hikari.coverage.models import (
    CollectionLoopBudget,
    CoverageGapKind,
    CoverageObjective,
    CoverageRecord,
    CollectionStopReason,
    SpatialCoveragePolicy,
)
from hikari.coverage.service import CoverageService, GapDrivenCollectionLoop
from hikari.resolution.models import Coordinate, Polygon


def _record(
    identifier: str,
    entity: str,
    attribute: str,
    *,
    evidence: tuple[str, ...] = ("fragment-1",),
    sources: tuple[str, ...] = ("source-1",),
    families: tuple[str, ...] = ("official",),
    hashes: tuple[str, ...] = ("hash-1",),
    geography: str | None = "north",
    period: str | None = "2026",
    review_status: str = "draft",
    supported: bool = True,
    conflicting: bool = False,
    derivation_inputs: tuple[str, ...] = (),
) -> CoverageRecord:
    return CoverageRecord(
        observation_id=identifier,
        entity_id=entity,
        attribute_id=attribute,
        evidence_fragment_ids=evidence,
        source_ids=sources,
        source_family_ids=families,
        source_content_hashes=hashes,
        geographic_unit=geography,
        temporal_period=period,
        review_status=review_status,
        supported=supported,
        conflicting=conflicting,
        derivation_input_attributes=derivation_inputs,
    )


def test_coverage_assesses_entity_attribute_evidence_source_space_time_and_derivation() -> None:
    objective = CoverageObjective(
        required_entities=("station-1", "station-2"),
        required_attributes=("nitrogen", "temperature", "index"),
        minimum_evidence_fragments=1,
        minimum_source_families_per_attribute=2,
        required_geographic_units=("north", "south"),
        required_temporal_periods=("2025", "2026"),
        derivation_components={"index": ("nitrogen", "temperature")},
        minimum_supported_observations=6,
    )
    records = (
        _record(
            "obs-nitrogen-1",
            "station-1",
            "nitrogen",
            sources=("source-a", "source-copy"),
            families=("official", "official"),
            hashes=("same-content", "same-content"),
            review_status="accepted",
        ),
        _record(
            "obs-temperature-1",
            "station-1",
            "temperature",
            evidence=(),
            review_status="draft",
        ),
        _record(
            "obs-index-1",
            "station-1",
            "index",
            conflicting=True,
            derivation_inputs=("nitrogen",),
            review_status="draft",
        ),
    )

    report = CoverageService().assess(objective, records)
    kinds = {gap.kind for gap in report.gaps}

    assert CoverageGapKind.MISSING_ENTITY_ATTRIBUTE in kinds
    assert CoverageGapKind.INSUFFICIENT_EVIDENCE in kinds
    assert CoverageGapKind.INSUFFICIENT_SOURCE_DIVERSITY in kinds
    assert CoverageGapKind.MISSING_GEOGRAPHY in kinds
    assert CoverageGapKind.MISSING_TIME_PERIOD in kinds
    assert CoverageGapKind.MISSING_DERIVATION_COMPONENT in kinds
    assert CoverageGapKind.INSUFFICIENT_SUPPORTED_OBSERVATIONS in kinds
    assert CoverageGapKind.CONFLICTING_EVIDENCE in kinds
    assert report.redundant_source_count == 1
    assert report.draft_supported_observations == 3
    assert report.reviewed_supported_observations == 1
    assert report.satisfied is False


def test_gap_driven_loop_targets_missing_components_and_resolves_follow_up() -> None:
    objective = CoverageObjective(
        required_entities=("installation-1",),
        required_attributes=("capacity", "capacity_factor", "generation"),
        derivation_components={
            "generation": ("capacity", "capacity_factor")
        },
        minimum_supported_observations=3,
    )
    initial = (
        _record("capacity", "installation-1", "capacity"),
    )
    calls: list[tuple[CoverageGapKind, ...]] = []

    def follow_up(gaps):  # type: ignore[no-untyped-def]
        calls.append(tuple(gap.kind for gap in gaps))
        return (
            _record("factor", "installation-1", "capacity_factor", sources=("source-2",), hashes=("hash-2",)),
            _record(
                "generation",
                "installation-1",
                "generation",
                sources=("source-1", "source-2"),
                hashes=("hash-1", "hash-2"),
                derivation_inputs=("capacity", "capacity_factor"),
            ),
        )

    result = GapDrivenCollectionLoop(CoverageService()).run(
        objective,
        initial,
        acquire_follow_up=follow_up,
        budget=CollectionLoopBudget(max_iterations=2, max_follow_up_tasks=5),
    )

    assert calls
    assert CoverageGapKind.MISSING_DERIVATION_COMPONENT in calls[0]
    assert result.final_report.satisfied is True
    assert result.stop_reason is CollectionStopReason.OBJECTIVE_SATISFIED
    assert result.iterations_completed == 1
    assert len(result.records) == 3


def test_gap_loop_stops_when_follow_up_produces_no_new_information() -> None:
    objective = CoverageObjective(
        required_entities=("station-1",),
        required_attributes=("nitrogen", "temperature"),
    )
    initial = (_record("nitrogen", "station-1", "nitrogen"),)

    result = GapDrivenCollectionLoop(CoverageService()).run(
        objective,
        initial,
        acquire_follow_up=lambda gaps: initial,
        budget=CollectionLoopBudget(max_iterations=3, max_follow_up_tasks=10),
    )

    assert result.final_report.satisfied is False
    assert result.stop_reason is CollectionStopReason.NO_NEW_INFORMATION
    assert result.iterations_completed == 1


def test_gap_loop_reports_budget_exhaustion_without_calling_acquisition() -> None:
    objective = CoverageObjective(
        required_entities=("station-1",),
        required_attributes=("nitrogen",),
    )
    called = False

    def follow_up(gaps):  # type: ignore[no-untyped-def]
        nonlocal called
        called = True
        return ()

    result = GapDrivenCollectionLoop(CoverageService()).run(
        objective,
        (),
        acquire_follow_up=follow_up,
        budget=CollectionLoopBudget(max_iterations=0, max_follow_up_tasks=0),
    )

    assert called is False
    assert result.stop_reason is CollectionStopReason.BUDGET_EXHAUSTED
    assert result.final_report.gaps


def test_spatial_policy_contributes_typed_gaps_to_aggregate_coverage() -> None:
    spatial_policy = SpatialCoveragePolicy(
        policy_id="station-grid",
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
        max_cells=10,
    )
    objective = CoverageObjective(
        required_entities=("station-1",),
        required_attributes=("temperature",),
        spatial_policy=spatial_policy,
    )
    record = _record(
        "temperature",
        "station-1",
        "temperature",
        review_status="accepted",
    ).model_copy(
        update={"coordinate": Coordinate(latitude=0.4, longitude=0.4)}
    )

    report = CoverageService().assess(objective, (record,))

    assert report.spatial_report is not None
    assert report.spatial_report.gap_cell_count == 3
    assert report.satisfied is False
    spatial_gaps = [
        gap for gap in report.gaps if gap.kind is CoverageGapKind.SPATIAL_COVERAGE
    ]
    assert len(spatial_gaps) == 3
    assert all(gap.spatial_target is not None for gap in spatial_gaps)
    assert all(gap.spatial_target.cell_id == gap.target for gap in spatial_gaps if gap.spatial_target)


def test_non_spatial_coverage_remains_without_spatial_report() -> None:
    report = CoverageService().assess(
        CoverageObjective(),
        (),
    )

    assert report.satisfied is True
    assert report.spatial_report is None
