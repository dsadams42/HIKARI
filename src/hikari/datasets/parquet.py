"""Deterministic publication of bounded scientific tables and vector layers."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

import pyarrow as pa
from pydantic import Field
from pyarrow import parquet
from shapely import to_wkb
from shapely.errors import GEOSException
from shapely.geometry import shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.geojson import MAX_COORDINATES as _MAX_COORDINATES
from hikari.datasets.geojson import validate_crs84_geometry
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
_SCALAR_TYPES = {str: pa.string(), int: pa.int64(), float: pa.float64(), bool: pa.bool_()}
ScalarType = Literal["string", "integer", "number", "boolean"]
_DECLARED_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool}
_FieldName = Annotated[str, Field(min_length=1, max_length=128)]


class ParquetExportPolicy(OperatorConfig):
    """Serialize without modifying scientific values or deriving relationships."""

    field_types: dict[_FieldName, ScalarType] = Field(default_factory=dict, max_length=128)


def _scalar_array(values: list, field: str, declared: ScalarType | None = None) -> pa.Array:
    kinds = {type(value) for value in values if value is not None}
    if declared is not None:
        expected = _DECLARED_TYPES[declared]
        allowed = {int, float} if declared == "number" else {expected}
        if kinds - allowed:
            raise ValueError(f"Field {field!r} disagrees with its declared scalar type {declared}.")
        if declared == "number" and any(type(value) is int and abs(value) > 2**53 for value in values):
            raise ValueError(f"Field {field!r} contains an integer outside the lossless floating-point range.")
        data_type = _SCALAR_TYPES[expected]
    elif len(kinds) > 1 or kinds - _SCALAR_TYPES.keys():
        raise ValueError(f"Field {field!r} needs one consistent supported scalar type before Parquet export.")
    else:
        data_type = _SCALAR_TYPES[next(iter(kinds))] if kinds else pa.null()
    try:
        return pa.array(values, type=data_type, safe=True)
    except (OverflowError, pa.ArrowException) as exc:
        raise ValueError(f"Field {field!r} does not fit its Parquet type.") from exc


def _columns(dataset: DatasetRead, declarations: Mapping[str, ScalarType]) -> dict[str, pa.Array]:
    fields = (*dataset.metadata.field_names, *sorted(declarations.keys() - set(dataset.metadata.field_names)))
    return {name: _scalar_array([row.get(name) for row in dataset.records], name, declarations.get(name))
            for name in fields}


def empty_scalar_dataset(declarations: Mapping[str, ScalarType | None]) -> ArtifactPayload:
    """Preserve columns in an empty dataset, using null types for undeclared fields."""
    return _publish(pa.table({name: _scalar_array([], name, kind) for name, kind in declarations.items()}))


def _publish(table: pa.Table) -> ArtifactPayload:
    if not table.num_columns:
        raise ValueError("A publishable Parquet table needs at least one column.")
    sink = pa.BufferOutputStream()
    parquet.write_table(table, sink, compression="zstd")
    content = sink.getvalue()
    if content.size > MAX_INPUT_BYTES:
        raise ValueError("Published output exceeds the bounded artifact size.")
    return ArtifactPayload(content.to_pybytes(), _MEDIA_TYPE)


def _export_table(
    config: ParquetExportPolicy, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    path = inputs["dataset"]
    dataset = read_dataset(path)
    if dataset.metadata.format == "geojson":
        raise ValueError("Use GeoParquet export to preserve geographic geometry.")
    if dataset.metadata.format == "parquet":
        content, _ = read_document(path)
        if not config.field_types:
            # The existing reader validates ordinary Parquet. Preserve its native types and metadata.
            return {"dataset": ArtifactPayload(content, _MEDIA_TYPE)}
        table = parquet.read_table(pa.BufferReader(content), use_threads=False)
        for name, kind in sorted(config.field_types.items()):
            if name in table.column_names:
                index = table.schema.get_field_index(name)
                if table[name].type == _SCALAR_TYPES[_DECLARED_TYPES[kind]]:
                    continue
                values = _scalar_array(table[name].to_pylist(), name, kind)
                table = table.set_column(index, name, values)
            else:
                table = table.append_column(name, _scalar_array([None] * table.num_rows, name, kind))
        return {"dataset": _publish(table)}
    return {"dataset": _publish(pa.table(_columns(dataset, config.field_types)))}


def _geometry_columns(dataset: DatasetRead) -> tuple[pa.Array, list[str]]:
    geometries = []
    types: set[str] = set()
    coordinates = 0
    for index, value in enumerate(dataset.geometries, start=1):
        if value is None:
            geometries.append(None)
            continue
        try:
            coordinates += validate_crs84_geometry(value)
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
    if _GEOMETRY in names or _GEOMETRY in config.field_types or (has_ids and _FEATURE_ID in names):
        raise ValueError("An input property collides with a GeoParquet output column.")
    declarations = {key: value for key, value in config.field_types.items() if key != _FEATURE_ID or not has_ids}
    columns = _columns(dataset, declarations)
    if has_ids:
        columns[_FEATURE_ID] = _scalar_array(list(dataset.feature_ids), _FEATURE_ID, config.field_types.get(_FEATURE_ID))
    columns[_GEOMETRY], types = _geometry_columns(dataset)
    # GeoParquet 1.1 defines absent CRS metadata as OGC:CRS84.
    metadata = {"version": "1.1.0", "primary_column": _GEOMETRY,
                "columns": {_GEOMETRY: {"encoding": "WKB", "geometry_types": types}}}
    table = pa.table(columns).replace_schema_metadata({b"geo": json.dumps(metadata, sort_keys=True).encode()})
    return {"dataset": _publish(table)}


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
