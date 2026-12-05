"""Deterministic publication of bounded scientific tables and vector layers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pyarrow as pa
from pyarrow import parquet
from shapely import to_wkb
from shapely.errors import GEOSException
from shapely.geometry import shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import DatasetRead, read_dataset
from hikari.inventory.tables import MAX_INPUT_BYTES, read_document
from hikari.inventory.workflow_adapters import (
    ArtifactPayload,
    OperatorConfig,
    OperatorDefinition,
)

_MEDIA_TYPE = "application/vnd.apache.parquet"
_GEOMETRY = "geometry"
_FEATURE_ID = "feature_id"
_MAX_COORDINATES = 150_000
_COORDINATE_DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}
_SCALAR_TYPES = {str: pa.string(), int: pa.int64(), float: pa.float64(), bool: pa.bool_()}


class ParquetExportPolicy(OperatorConfig):
    """Serialize without modifying scientific values or deriving relationships."""


def _scalar_array(values: list, field: str) -> pa.Array:
    kinds = {type(value) for value in values if value is not None}
    if len(kinds) > 1 or kinds - _SCALAR_TYPES.keys():
        raise ValueError(f"Field {field!r} needs one consistent supported scalar type before Parquet export.")
    data_type = _SCALAR_TYPES[next(iter(kinds))] if kinds else pa.null()
    try:
        return pa.array(values, type=data_type, safe=True)
    except (OverflowError, pa.ArrowException) as exc:
        raise ValueError(f"Field {field!r} does not fit its Parquet type.") from exc


def _columns(dataset: DatasetRead) -> dict[str, pa.Array]:
    return {name: _scalar_array([row.get(name) for row in dataset.records], name)
            for name in dataset.metadata.field_names}


def _publish(table: pa.Table) -> dict[str, bytes | ArtifactPayload]:
    if not table.num_columns:
        raise ValueError("A publishable Parquet table needs at least one column.")
    sink = pa.BufferOutputStream()
    parquet.write_table(table, sink, compression="zstd")
    content = sink.getvalue()
    if content.size > MAX_INPUT_BYTES:
        raise ValueError("Published output exceeds the bounded artifact size.")
    return {"dataset": ArtifactPayload(content.to_pybytes(), _MEDIA_TYPE)}


def _export_table(
    config: ParquetExportPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    path = inputs["dataset"]
    dataset = read_dataset(path)
    if dataset.metadata.format == "geojson":
        raise ValueError("Use GeoParquet export to preserve geographic geometry.")
    if dataset.metadata.format == "parquet":
        # The existing reader validates ordinary Parquet. Preserve its native types and metadata.
        return {"dataset": ArtifactPayload(read_document(path)[0], _MEDIA_TYPE)}
    return _publish(pa.table(_columns(dataset)))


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


def _validate_source_geometry(value: object, depth: int = 0) -> int:
    if depth > 16 or not isinstance(value, dict) or not isinstance(kind := value.get("type"), str):
        raise ValueError("Use bounded typed GeoJSON geometries.")
    if kind == "GeometryCollection":
        geometries = value.get("geometries")
        if not isinstance(geometries, list) or not geometries:
            raise ValueError("Use nonempty GeoJSON geometry collections.")
        return sum(_validate_source_geometry(member, depth + 1) for member in geometries)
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


def _geometry_columns(dataset: DatasetRead) -> tuple[pa.Array, list[str]]:
    geometries = []
    types: set[str] = set()
    coordinates = 0
    for index, value in enumerate(dataset.geometries, start=1):
        if value is None:
            geometries.append(None)
            continue
        try:
            coordinates += _validate_source_geometry(value)
            if coordinates > _MAX_COORDINATES:
                raise ValueError("The layer exceeds the bounded geometry processing limit.")
            geometry = shape(value)
            if geometry.is_empty or not geometry.is_valid or geometry.has_z or geometry.has_m:
                raise ValueError("Expected a valid, nonempty two-dimensional geometry.")
        except (AttributeError, IndexError, TypeError, ValueError, GEOSException) as exc:
            raise ValueError(f"Unable to publish geometry at feature {index}. {exc}") from exc
        geometries.append(to_wkb(geometry, byte_order=1, output_dimension=2))
        types.add(geometry.geom_type)
    return pa.array(geometries, type=pa.binary()), sorted(types)


def _export_geography(
    config: ParquetExportPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    dataset = read_dataset(inputs["dataset"])
    if dataset.metadata.format != "geojson" or dataset.metadata.crs != "OGC:CRS84":
        raise ValueError("GeoParquet export requires an OGC:CRS84 GeoJSON FeatureCollection.")
    names = set(dataset.metadata.field_names)
    has_ids = any(value is not None for value in dataset.feature_ids)
    if _GEOMETRY in names or (has_ids and _FEATURE_ID in names):
        raise ValueError("An input property collides with a GeoParquet output column.")
    columns = _columns(dataset)
    if has_ids:
        columns[_FEATURE_ID] = _scalar_array(list(dataset.feature_ids), _FEATURE_ID)
    columns[_GEOMETRY], types = _geometry_columns(dataset)
    # GeoParquet 1.1 defines absent CRS metadata as OGC:CRS84.
    metadata = {"version": "1.1.0", "primary_column": _GEOMETRY,
                "columns": {_GEOMETRY: {"encoding": "WKB", "geometry_types": types}}}
    return _publish(pa.table(columns).replace_schema_metadata({b"geo": json.dumps(metadata, sort_keys=True).encode()}))


PARQUET_OPERATORS = {
    "parquet_export": OperatorDefinition(
        "parquet_export", "1.0.0", ParquetExportPolicy,
        {"dataset": ("scientific_dataset",)}, {"dataset": "parquet_table"}, _export_table,
    ),
    "geoparquet_export": OperatorDefinition(
        "geoparquet_export", "1.0.0", ParquetExportPolicy,
        {"dataset": ("geographic_dataset",)}, {"dataset": "geoparquet_dataset"}, _export_geography,
    ),
}
