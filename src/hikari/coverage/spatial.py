"""Deterministic vector spatial coverage planning."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from typing import Any

from pyproj import Transformer
from shapely import transform
from shapely.geometry import Point, Polygon as ShapelyPolygon, box, mapping
from shapely.geometry.base import BaseGeometry

from hikari.coverage.models import (
    CoverageRecord,
    SpatialCellStatus,
    SpatialCoverageCell,
    SpatialCoverageGap,
    SpatialCoveragePolicy,
    SpatialCoverageReport,
)
from hikari.resolution.models import Coordinate, Polygon, SpatialStatus


_MAX_SUPPORTED_LATITUDE = 86.0


def _digest(value: Any) -> str:
    payload = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _identifier(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{digest}"


def _source_polygon(value: Polygon, *, label: str) -> ShapelyPolygon:
    longitudes = [point.longitude for point in value.vertices]
    latitudes = [point.latitude for point in value.vertices]
    if max(longitudes) - min(longitudes) > 180:
        raise ValueError(f"{label} crosses the antimeridian, which is unsupported")
    if any(abs(latitude) > _MAX_SUPPORTED_LATITUDE for latitude in latitudes):
        raise ValueError(f"{label} contains unsupported polar geometry")
    polygon = ShapelyPolygon(
        [(point.longitude, point.latitude) for point in value.vertices]
    )
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 0:
        raise ValueError(f"{label} is invalid")
    return polygon


@dataclass
class _CellWork:
    cell_id: str
    geometry: BaseGeometry
    centroid: Coordinate
    bounds_wgs84: tuple[float, float, float, float]
    geometry_geojson: dict[str, Any]
    priority_weight: float
    supported: list[str] = field(default_factory=list)
    provisional: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)


class SpatialCoveragePlanner:
    """Generate stable coverage units and rank spatial collection gaps."""

    def assess(
        self,
        policy: SpatialCoveragePolicy,
        records: tuple[CoverageRecord, ...],
    ) -> SpatialCoverageReport:
        policy_value = policy.model_dump(mode="json")
        policy_digest = _digest(policy_value)
        source_area = _source_polygon(policy.study_area, label="study area")
        forward = Transformer.from_crs(
            "EPSG:4326", policy.analysis_crs, always_xy=True
        )
        inverse = Transformer.from_crs(
            policy.analysis_crs, "EPSG:4326", always_xy=True
        )
        projected_area = transform(source_area, forward.transform, interleaved=False)
        if projected_area.is_empty or not projected_area.is_valid:
            raise ValueError("study area could not be transformed into valid geometry")

        priority_areas = tuple(
            (
                zone.weight,
                transform(
                    _source_polygon(zone.polygon, label=f"priority zone {zone.zone_id}"),
                    forward.transform,
                    interleaved=False,
                ),
            )
            for zone in policy.priority_zones
        )
        cells = self._cells(
            policy,
            policy_digest,
            projected_area,
            inverse,
            priority_areas,
        )
        excluded: list[str] = []
        warning_reasons: set[str] = set()
        supported_points: list[Point] = []

        for record in sorted(records, key=lambda item: item.observation_id):
            reason = self._exclusion_reason(policy, record)
            if record.coordinate is None:
                excluded.append(record.observation_id)
                warning_reasons.add(reason or "missing coordinate")
                continue
            point = Point(
                *forward.transform(
                    record.coordinate.longitude, record.coordinate.latitude
                )
            )
            if not projected_area.contains(point):
                excluded.append(record.observation_id)
                warning_reasons.add("outside study area")
                continue
            containing = [cell for cell in cells if cell.geometry.contains(point)]
            touching = [cell for cell in cells if cell.geometry.covers(point)]
            if reason is not None:
                excluded.append(record.observation_id)
                for cell in touching:
                    cell.excluded.append(record.observation_id)
                warning_reasons.add(reason)
                continue
            if len(containing) != 1:
                for cell in touching:
                    cell.provisional.append(record.observation_id)
                warning_reasons.add("cell-boundary observation")
                continue
            cell = containing[0]
            uncertainty = record.coordinate.uncertainty_radius_m
            if uncertainty and not cell.geometry.contains(point.buffer(uncertainty)):
                cell.provisional.append(record.observation_id)
                warning_reasons.add("uncertainty crosses cell boundary")
                continue
            cell.supported.append(record.observation_id)
            supported_points.append(point)

        completed_cells: list[SpatialCoverageCell] = []
        gaps: list[SpatialCoverageGap] = []
        for cell in cells:
            nearest = (
                min(cell.geometry.centroid.distance(point) for point in supported_points)
                if supported_points
                else None
            )
            deficit = max(
                0,
                policy.minimum_supported_observations_per_cell
                - len(cell.supported),
            )
            distance_gap = bool(
                policy.maximum_distance_to_supported_observation_m is not None
                and (
                    nearest is None
                    or nearest > policy.maximum_distance_to_supported_observation_m
                )
            )
            if deficit:
                status = SpatialCellStatus.UNDERSAMPLED
            elif distance_gap:
                status = SpatialCellStatus.DISTANCE_GAP
            else:
                status = SpatialCellStatus.COVERED
            completed = SpatialCoverageCell(
                cell_id=cell.cell_id,
                geometry_geojson=cell.geometry_geojson,
                centroid=cell.centroid,
                bounds_wgs84=cell.bounds_wgs84,
                status=status,
                supported_observation_ids=tuple(sorted(cell.supported)),
                provisional_observation_ids=tuple(sorted(cell.provisional)),
                excluded_observation_ids=tuple(sorted(cell.excluded)),
                supported_observation_count=len(cell.supported),
                required_observation_count=(
                    policy.minimum_supported_observations_per_cell
                ),
                nearest_observation_distance_m=nearest,
                maximum_distance_m=(
                    policy.maximum_distance_to_supported_observation_m
                ),
                priority_weight=cell.priority_weight,
            )
            completed_cells.append(completed)
            if status is not SpatialCellStatus.COVERED:
                gaps.append(self._gap(completed, deficit))

        gaps.sort(key=lambda item: (-item.priority_score, item.gap_id))
        warnings = tuple(
            f"Spatial observations excluded or provisional: {reason}."
            for reason in sorted(warning_reasons)
        )
        report_without_digest = {
            "policy_id": policy.policy_id,
            "policy_version": policy.version,
            "policy_digest": policy_digest,
            "analysis_crs": policy.analysis_crs,
            "cells": [item.model_dump(mode="json") for item in completed_cells],
            "gaps": [item.model_dump(mode="json") for item in gaps],
            "satisfied": not gaps,
            "covered_cell_count": sum(
                item.status is SpatialCellStatus.COVERED for item in completed_cells
            ),
            "provisional_cell_count": sum(
                bool(item.provisional_observation_ids) for item in completed_cells
            ),
            "gap_cell_count": len(gaps),
            "excluded_observation_ids": sorted(excluded),
            "warnings": warnings,
        }
        return SpatialCoverageReport(
            **report_without_digest,
            report_digest=_digest(report_without_digest),
        )

    @staticmethod
    def _exclusion_reason(
        policy: SpatialCoveragePolicy, record: CoverageRecord
    ) -> str | None:
        if not record.supported or record.conflicting:
            return "scientifically unsupported or conflicting observation"
        if policy.count_reviewed_only and record.review_status not in {
            "accepted",
            "corrected",
        }:
            return "observation has not completed required review"
        if record.coordinate is None:
            return "missing coordinate"
        if record.spatial_resolution_status in {
            SpatialStatus.AMBIGUOUS,
            SpatialStatus.BOUNDARY,
            SpatialStatus.OUTSIDE,
        }:
            return "unresolved spatial association"
        return None

    @staticmethod
    def _cells(
        policy: SpatialCoveragePolicy,
        policy_digest: str,
        study_area: BaseGeometry,
        inverse: Transformer,
        priority_areas: tuple[tuple[float, BaseGeometry], ...],
    ) -> list[_CellWork]:
        min_x, min_y, max_x, max_y = study_area.bounds
        size = policy.cell_size_m
        first_column = math.floor(min_x / size)
        last_column = math.ceil(max_x / size)
        first_row = math.floor(min_y / size)
        last_row = math.ceil(max_y / size)
        estimate = (last_column - first_column) * (last_row - first_row)
        if estimate > policy.max_cells:
            raise ValueError(
                f"spatial grid estimate {estimate} exceeds max_cells {policy.max_cells}"
            )
        cells: list[_CellWork] = []
        for row in range(first_row, last_row):
            for column in range(first_column, last_column):
                candidate = box(
                    column * size,
                    row * size,
                    (column + 1) * size,
                    (row + 1) * size,
                )
                clipped = candidate.intersection(study_area)
                if clipped.is_empty or clipped.area <= 0:
                    continue
                wgs84 = transform(clipped, inverse.transform, interleaved=False)
                centroid = transform(
                    clipped.centroid, inverse.transform, interleaved=False
                )
                west, south, east, north = wgs84.bounds
                priority_weight = max(
                    (
                        weight
                        for weight, zone in priority_areas
                        if clipped.intersection(zone).area > 0
                    ),
                    default=0.0,
                )
                cells.append(
                    _CellWork(
                        cell_id=_identifier(
                            "spatial-cell",
                            policy_digest,
                            str(row),
                            str(column),
                        ),
                        geometry=clipped,
                        centroid=Coordinate(
                            latitude=centroid.y,
                            longitude=centroid.x,
                        ),
                        bounds_wgs84=(
                            float(west),
                            float(south),
                            float(east),
                            float(north),
                        ),
                        geometry_geojson=dict(mapping(wgs84)),
                        priority_weight=priority_weight,
                    )
                )
        if not cells:
            raise ValueError("study area produced no spatial coverage cells")
        return cells

    @staticmethod
    def _gap(cell: SpatialCoverageCell, deficit: int) -> SpatialCoverageGap:
        distance = cell.nearest_observation_distance_m or 0.0
        score = (
            (1_000_000_000_000_000 if deficit else 0)
            + cell.priority_weight * 1_000_000_000_000
            + deficit * 1_000_000
            + distance
        )
        if deficit:
            reason = (
                f"Cell requires {deficit} additional supported observation"
                f"{'s' if deficit != 1 else ''}."
            )
        else:
            reason = (
                "Cell centroid exceeds the configured maximum distance to a "
                "supported observation."
            )
        return SpatialCoverageGap(
            gap_id=_identifier("spatial-gap", cell.cell_id, cell.status.value),
            cell_id=cell.cell_id,
            status=cell.status,
            centroid=cell.centroid,
            bounds_wgs84=cell.bounds_wgs84,
            geometry_geojson=cell.geometry_geojson,
            observation_deficit=deficit,
            nearest_observation_distance_m=cell.nearest_observation_distance_m,
            priority_weight=cell.priority_weight,
            priority_score=score,
            reason=reason,
            follow_up_objective=(
                f"Acquire supported scientific observations within spatial cell "
                f"{cell.cell_id} bounded by WGS84 {cell.bounds_wgs84}."
            ),
        )


__all__ = ["SpatialCoveragePlanner"]
