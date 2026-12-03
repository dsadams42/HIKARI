"""Coverage objectives, observations, gaps, and bounded loop results."""

from __future__ import annotations

from enum import Enum
import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pyproj import CRS

from hikari.resolution.models import Coordinate, Polygon, SpatialStatus


class CoverageModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SpatialPolicyStatus(str, Enum):
    EXPLICITLY_PROVIDED = "explicitly_provided"
    HUMAN_CONFIRMED = "human_confirmed"
    SUPPORTED_BY_DEMONSTRATIONS = "supported_by_demonstrations"
    TENTATIVELY_INFERRED = "tentatively_inferred"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    EXPERIMENTALLY_SUPPORTED = "experimentally_supported"
    CONTRADICTED = "contradicted"
    UNRESOLVED = "unresolved"


class SpatialPriorityZone(CoverageModel):
    zone_id: str = Field(min_length=1)
    polygon: Polygon
    weight: float = Field(ge=0, le=10)


class SpatialPolygonProposal(CoverageModel):
    """Closed reasoning-facing polygon without runtime metadata extensions."""

    polygon_id: str = Field(min_length=1)
    vertices: tuple[Coordinate, ...] = Field(min_length=3)
    crs: Literal["EPSG:4326"] = "EPSG:4326"

    @model_validator(mode="after")
    def nondegenerate(self) -> SpatialPolygonProposal:
        positions = {(point.latitude, point.longitude) for point in self.vertices}
        if len(positions) < 3:
            raise ValueError("polygon requires at least three distinct vertices")
        return self

    def to_polygon(self) -> Polygon:
        return Polygon(
            polygon_id=self.polygon_id,
            vertices=self.vertices,
            crs=self.crs,
        )


class SpatialPriorityZoneProposal(CoverageModel):
    zone_id: str = Field(min_length=1)
    polygon: SpatialPolygonProposal
    weight: float = Field(ge=0, le=10)

    def to_priority_zone(self) -> SpatialPriorityZone:
        return SpatialPriorityZone(
            zone_id=self.zone_id,
            polygon=self.polygon.to_polygon(),
            weight=self.weight,
        )


class SpatialCoveragePolicyProposal(CoverageModel):
    """Closed provider-neutral policy proposal accepted from reasoning backends."""

    policy_id: str = Field(min_length=1)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    study_area: SpatialPolygonProposal
    analysis_crs: str = "EPSG:6933"
    cell_size_m: float = Field(gt=0, le=40_000_000)
    max_cells: int = Field(default=10_000, ge=1, le=100_000)
    minimum_supported_observations_per_cell: int = Field(
        default=1, ge=0, le=1_000_000
    )
    maximum_distance_to_supported_observation_m: float | None = Field(
        default=None, gt=0, le=40_000_000
    )
    priority_zones: tuple[SpatialPriorityZoneProposal, ...] = ()
    count_reviewed_only: bool = False


class SpatialCoveragePolicy(CoverageModel):
    policy_id: str = Field(min_length=1)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    study_area: Polygon
    analysis_crs: str = "EPSG:6933"
    cell_size_m: float = Field(gt=0, le=40_000_000)
    max_cells: int = Field(default=10_000, ge=1, le=100_000)
    minimum_supported_observations_per_cell: int = Field(
        default=1, ge=0, le=1_000_000
    )
    maximum_distance_to_supported_observation_m: float | None = Field(
        default=None, gt=0, le=40_000_000
    )
    priority_zones: tuple[SpatialPriorityZone, ...] = ()
    count_reviewed_only: bool = False
    knowledge_status: SpatialPolicyStatus = SpatialPolicyStatus.EXPLICITLY_PROVIDED

    @model_validator(mode="after")
    def valid_projected_crs_and_zones(self) -> SpatialCoveragePolicy:
        if re.fullmatch(r"EPSG:\d+", self.analysis_crs) is None:
            raise ValueError("analysis_crs must be a bounded EPSG identifier")
        try:
            crs = CRS.from_user_input(self.analysis_crs)
        except Exception as exc:
            raise ValueError("analysis_crs must be a valid CRS") from exc
        if not crs.is_projected:
            raise ValueError("analysis_crs must be projected")
        horizontal_axes = crs.axis_info[:2]
        if len(horizontal_axes) != 2 or any(
            not math.isclose(axis.unit_conversion_factor, 1.0)
            for axis in horizontal_axes
        ):
            raise ValueError("analysis_crs must use metre-based horizontal axes")
        area = crs.area_of_use
        if area is not None:
            longitudes = [point.longitude for point in self.study_area.vertices]
            latitudes = [point.latitude for point in self.study_area.vertices]
            if any(abs(latitude) > 86 for latitude in latitudes):
                raise ValueError("study area contains unsupported polar geometry")
            longitude_inside = (
                min(longitudes) >= area.west and max(longitudes) <= area.east
                if area.west <= area.east
                else all(
                    longitude >= area.west or longitude <= area.east
                    for longitude in longitudes
                )
            )
            if (
                not longitude_inside
                or min(latitudes) < area.south
                or max(latitudes) > area.north
            ):
                raise ValueError("study area is outside the analysis_crs area of use")
        identifiers = [zone.zone_id for zone in self.priority_zones]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("priority zone identifiers must be unique")
        return self


class SpatialCellStatus(str, Enum):
    COVERED = "covered"
    UNDERSAMPLED = "undersampled"
    DISTANCE_GAP = "distance_gap"
    AMBIGUOUS = "ambiguous"
    OUTSIDE = "outside"


class SpatialCoverageCell(CoverageModel):
    cell_id: str = Field(min_length=1)
    geometry_geojson: dict[str, Any]
    centroid: Coordinate
    bounds_wgs84: tuple[float, float, float, float]
    status: SpatialCellStatus
    supported_observation_ids: tuple[str, ...] = ()
    provisional_observation_ids: tuple[str, ...] = ()
    excluded_observation_ids: tuple[str, ...] = ()
    supported_observation_count: int = Field(ge=0)
    required_observation_count: int = Field(ge=0)
    nearest_observation_distance_m: float | None = Field(default=None, ge=0)
    maximum_distance_m: float | None = Field(default=None, gt=0)
    priority_weight: float = Field(default=0, ge=0, le=10)


class SpatialCoverageGap(CoverageModel):
    gap_id: str = Field(min_length=1)
    cell_id: str = Field(min_length=1)
    status: SpatialCellStatus
    centroid: Coordinate
    bounds_wgs84: tuple[float, float, float, float]
    geometry_geojson: dict[str, Any]
    observation_deficit: int = Field(ge=0)
    nearest_observation_distance_m: float | None = Field(default=None, ge=0)
    priority_weight: float = Field(default=0, ge=0, le=10)
    priority_score: float = Field(ge=0)
    reason: str = Field(min_length=1)
    follow_up_objective: str = Field(min_length=1)


class SpatialCoverageReport(CoverageModel):
    policy_id: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    policy_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    report_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    analysis_crs: str = Field(min_length=1)
    cells: tuple[SpatialCoverageCell, ...]
    gaps: tuple[SpatialCoverageGap, ...]
    satisfied: bool = False
    covered_cell_count: int = Field(ge=0)
    provisional_cell_count: int = Field(ge=0)
    gap_cell_count: int = Field(ge=0)
    excluded_observation_ids: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class CoverageObjective(CoverageModel):
    required_entities: tuple[str, ...] = ()
    required_attributes: tuple[str, ...] = ()
    minimum_evidence_fragments: int = Field(default=1, ge=0)
    minimum_source_families_per_attribute: int = Field(default=1, ge=0)
    required_geographic_units: tuple[str, ...] = ()
    required_temporal_periods: tuple[str, ...] = ()
    derivation_components: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    minimum_supported_observations: int = Field(default=0, ge=0)
    spatial_policy: SpatialCoveragePolicy | None = None
    entity_evidence_alternatives: tuple[tuple[str, ...], ...] = ()

    @model_validator(mode="after")
    def valid_entity_evidence_alternatives(self) -> CoverageObjective:
        if any(
            not alternative
            or any(not attribute.strip() for attribute in alternative)
            or len(set(alternative)) != len(alternative)
            for alternative in self.entity_evidence_alternatives
        ):
            raise ValueError("entity evidence alternatives require distinct, nonempty attributes")
        return self


class CoverageRecord(CoverageModel):
    observation_id: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    attribute_id: str = Field(min_length=1)
    evidence_fragment_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    source_family_ids: tuple[str, ...] = ()
    source_content_hashes: tuple[str, ...] = ()
    geographic_unit: str | None = None
    temporal_period: str | None = None
    review_status: str = "draft"
    supported: bool = True
    conflicting: bool = False
    derivation_input_attributes: tuple[str, ...] = ()
    coordinate: Coordinate | None = None
    spatial_resolution_status: SpatialStatus | None = None


class CoverageGapKind(str, Enum):
    INSUFFICIENT_COMPLETE_ROWS = "insufficient_complete_rows"
    MISSING_ENTITY_ATTRIBUTE = "missing_entity_attribute"
    MISSING_ENTITY_EVIDENCE = "missing_entity_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INSUFFICIENT_SOURCE_DIVERSITY = "insufficient_source_diversity"
    MISSING_GEOGRAPHY = "missing_geography"
    MISSING_TIME_PERIOD = "missing_time_period"
    MISSING_DERIVATION_COMPONENT = "missing_derivation_component"
    INSUFFICIENT_SUPPORTED_OBSERVATIONS = "insufficient_supported_observations"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    SPATIAL_COVERAGE = "spatial_coverage"


class CoverageGap(CoverageModel):
    gap_id: str = Field(min_length=1)
    kind: CoverageGapKind
    priority: int = Field(ge=1, le=100)
    entity_id: str | None = None
    attribute_id: str | None = None
    missing_attribute_ids: tuple[str, ...] = ()
    derived_attribute_id: str | None = None
    target: str
    description: str
    follow_up_objective: str
    spatial_target: SpatialCoverageGap | None = None


class CoverageReport(CoverageModel):
    satisfied: bool
    gaps: tuple[CoverageGap, ...]
    required_entity_attribute_pairs: int = Field(ge=0)
    covered_entity_attribute_pairs: int = Field(ge=0)
    draft_supported_observations: int = Field(ge=0)
    reviewed_supported_observations: int = Field(ge=0)
    geographic_units_covered: tuple[str, ...]
    temporal_periods_covered: tuple[str, ...]
    source_families_covered: tuple[str, ...]
    redundant_source_count: int = Field(ge=0)
    spatial_report: SpatialCoverageReport | None = None


class CollectionLoopBudget(CoverageModel):
    max_iterations: int = Field(ge=0)
    max_follow_up_tasks: int = Field(ge=0)


class CollectionStopReason(str, Enum):
    OBJECTIVE_SATISFIED = "objective_satisfied"
    NO_NEW_INFORMATION = "no_new_information"
    BUDGET_EXHAUSTED = "budget_exhausted"
    MAX_ITERATIONS = "maximum_iterations_reached"
    HUMAN_CLARIFICATION_REQUIRED = "human_clarification_required"


class CollectionIteration(CoverageModel):
    iteration: int = Field(gt=0)
    targeted_gap_ids: tuple[str, ...]
    new_observation_ids: tuple[str, ...]
    report: CoverageReport


class GapCollectionResult(CoverageModel):
    records: tuple[CoverageRecord, ...]
    initial_report: CoverageReport
    final_report: CoverageReport
    iterations: tuple[CollectionIteration, ...]
    iterations_completed: int = Field(ge=0)
    stop_reason: CollectionStopReason


__all__ = [
    "CollectionIteration",
    "CollectionLoopBudget",
    "CollectionStopReason",
    "CoverageGap",
    "CoverageGapKind",
    "CoverageObjective",
    "CoverageRecord",
    "CoverageReport",
    "GapCollectionResult",
    "SpatialCellStatus",
    "SpatialCoverageCell",
    "SpatialCoverageGap",
    "SpatialCoveragePolicy",
    "SpatialCoveragePolicyProposal",
    "SpatialCoverageReport",
    "SpatialPolicyStatus",
    "SpatialPriorityZone",
    "SpatialPriorityZoneProposal",
    "SpatialPolygonProposal",
]
