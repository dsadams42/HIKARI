"""Dependency-light, deterministic spatial operations for WGS84 fixtures."""

from __future__ import annotations

import math

from hikari.resolution.models import (
    Coordinate,
    Polygon,
    SpatialAssociation,
    SpatialStatus,
)


_EARTH_RADIUS_M = 6_371_008.8


def haversine_distance_m(left: Coordinate, right: Coordinate) -> float:
    latitude_1 = math.radians(left.latitude)
    latitude_2 = math.radians(right.latitude)
    delta_latitude = latitude_2 - latitude_1
    delta_longitude = math.radians(right.longitude - left.longitude)
    a = (
        math.sin(delta_latitude / 2) ** 2
        + math.cos(latitude_1)
        * math.cos(latitude_2)
        * math.sin(delta_longitude / 2) ** 2
    )
    return 2 * _EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def point_in_polygon(
    point: Coordinate, polygon: Polygon, *, tolerance_degrees: float = 1e-9
) -> SpatialStatus:
    vertices = polygon.vertices
    inside = False
    x = point.longitude
    y = point.latitude
    for index, first in enumerate(vertices):
        second = vertices[(index + 1) % len(vertices)]
        x1, y1 = first.longitude, first.latitude
        x2, y2 = second.longitude, second.latitude
        if _point_on_segment(x, y, x1, y1, x2, y2, tolerance_degrees):
            return SpatialStatus.BOUNDARY
        intersects = (y1 > y) != (y2 > y)
        if intersects:
            crossing_x = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < crossing_x:
                inside = not inside
    return SpatialStatus.INSIDE if inside else SpatialStatus.OUTSIDE


def associate_point(
    point: Coordinate, polygons: tuple[Polygon, ...]
) -> SpatialAssociation:
    boundaries: list[str] = []
    inside: list[str] = []
    for polygon in polygons:
        status = point_in_polygon(point, polygon)
        if status is SpatialStatus.BOUNDARY:
            boundaries.append(polygon.polygon_id)
        elif status is SpatialStatus.INSIDE:
            inside.append(polygon.polygon_id)
    if boundaries:
        return SpatialAssociation(
            status=SpatialStatus.BOUNDARY,
            region_ids=tuple(sorted(boundaries)),
            requires_human_review=True,
            uncertainty={"reason": "point lies on a polygon boundary"},
        )
    if len(inside) > 1:
        return SpatialAssociation(
            status=SpatialStatus.AMBIGUOUS,
            region_ids=tuple(sorted(inside)),
            requires_human_review=True,
            uncertainty={"reason": "overlapping candidate regions"},
        )
    if inside:
        return SpatialAssociation(
            status=SpatialStatus.INSIDE,
            region_ids=(inside[0],),
            requires_human_review=False,
        )
    return SpatialAssociation(
        status=SpatialStatus.OUTSIDE,
        requires_human_review=False,
    )


def _point_on_segment(
    x: float,
    y: float,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    tolerance: float,
) -> bool:
    cross = (x - x1) * (y2 - y1) - (y - y1) * (x2 - x1)
    scale = max(1.0, abs(x2 - x1), abs(y2 - y1))
    if abs(cross) > tolerance * scale:
        return False
    return (
        min(x1, x2) - tolerance <= x <= max(x1, x2) + tolerance
        and min(y1, y2) - tolerance <= y <= max(y1, y2) + tolerance
    )


__all__ = ["associate_point", "haversine_distance_m", "point_in_polygon"]
