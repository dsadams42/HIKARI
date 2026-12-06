"""Validate raw two-dimensional CRS84 geometry without repairing coordinates."""

from typing import Literal


GeometryType = Literal["Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon",
                       "GeometryCollection"]
MAX_COORDINATES = 150_000
ReferenceGeometryType = Literal["Point", "Polygon", "MultiPolygon"]
DEFAULT_REFERENCE_GEOMETRY_TYPES: tuple[ReferenceGeometryType, ...] = ("Polygon", "MultiPolygon")

_COORDINATE_DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}


def _count_positions(positions: object, depth: int) -> int:
    if not isinstance(positions, list) or not positions:
        raise ValueError("Use nonempty GeoJSON coordinate arrays.")
    if depth:
        return sum(_count_positions(item, depth - 1) for item in positions)
    if len(positions) != 2 or any(type(value) not in {int, float} for value in positions):
        raise ValueError("Use two-dimensional numeric positions.")
    longitude, latitude = positions
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise ValueError("Coordinates must be valid longitude and latitude.")
    return 1


def validate_crs84_geometry(value: object, depth: int = 0) -> int:
    if depth > 16 or not isinstance(value, dict) or not isinstance(kind := value.get("type"), str):
        raise ValueError("Use bounded typed GeoJSON geometries.")
    if "crs" in value:
        raise ValueError("A geometry cannot override the dataset with a nested CRS declaration.")
    if kind == "GeometryCollection":
        geometries = value.get("geometries")
        if not isinstance(geometries, list) or not geometries:
            raise ValueError("Use nonempty GeoJSON geometry collections.")
        return sum(validate_crs84_geometry(member, depth + 1) for member in geometries)
    if kind not in _COORDINATE_DEPTH:
        raise ValueError("Use a supported GeoJSON geometry type.")
    coordinates = value.get("coordinates")
    if not isinstance(coordinates, list):
        raise TypeError("Use GeoJSON coordinate arrays.")
    count = _count_positions(coordinates, _COORDINATE_DEPTH[kind])
    polygons = [coordinates] if kind == "Polygon" else coordinates if kind == "MultiPolygon" else []
    for polygon in polygons:
        for ring in polygon:
            if len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Polygon rings must be explicitly closed in the source.")
    return count
