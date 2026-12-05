"""Construct bounded geographic datasets from declared coordinate fields."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator
from shapely import from_wkt
from shapely.errors import GEOSException
from shapely.geometry import mapping, shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.geojson import MAX_COORDINATES, GeometryType, validate_crs84_geometry
from hikari.datasets.profile import read_dataset
from hikari.inventory.tables import MAX_INPUT_BYTES, parse_json
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


FieldName = Annotated[str, Field(min_length=1, max_length=128)]
_WKT = re.compile(r"\s*[A-Za-z]+\s*(\(.*\))\s*", re.DOTALL)


class GeographicConstructionPolicy(OperatorConfig):
    crs: Literal["OGC:CRS84"]
    longitude_field: FieldName | None = None
    latitude_field: FieldName | None = None
    geometry_field: FieldName | None = None
    geometry_encoding: Literal["wkt", "geojson"] = "wkt"
    feature_id_field: FieldName | None = None
    geometry_types: tuple[GeometryType, ...] = Field(default=(), max_length=7)
    allow_null_geometry: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def validate_source_fields(self):
        coordinates = (self.longitude_field, self.latitude_field)
        if self.geometry_field is None:
            if None in coordinates or len(set(coordinates)) != 2 or self.geometry_encoding != "wkt":
                raise ValueError("Point construction needs distinct longitude and latitude fields.")
        elif any(coordinates):
            raise ValueError("Declare a single geometry field or a coordinate pair.")
        if self.feature_id_field in self.geometry_source_fields:
            raise ValueError("Use a separate feature ID field.")
        if len(set(self.geometry_types)) != len(self.geometry_types):
            raise ValueError("Declared geometry types must be distinct.")
        return self

    @property
    def geometry_source_fields(self) -> frozenset[str]:
        return frozenset(name for name in (self.longitude_field, self.latitude_field, self.geometry_field) if name)


def _strict_wkt(value: object, remaining_coordinates: int) -> dict:
    match = _WKT.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Expected one two-dimensional WKT geometry.")
    # GEOS may accept content after the first complete geometry. Inspect the
    # closing delimiter before passing a single value to its WKT reader.
    depth = 0
    coordinates = match.group(1)
    if coordinates.count(",") + 1 > remaining_coordinates:
        raise ValueError("The layer exceeds the bounded geometry processing limit.")
    for index, char in enumerate(coordinates):
        if char == "(":
            depth += 1
            if depth > 32:
                raise ValueError("WKT exceeds the bounded geometry nesting limit.")
        elif char == ")":
            depth -= 1
            if depth == 0 and index != len(coordinates) - 1:
                raise ValueError("Expected exactly one WKT geometry.")
    if depth:
        raise ValueError("The WKT geometry has unbalanced delimiters.")
    geometry = from_wkt(value, on_invalid="raise")
    if geometry.has_z or geometry.has_m:
        raise ValueError("Use two-dimensional WKT geometries.")
    # Normalize tuples from Shapely into JSON arrays before applying the same
    # source-coordinate checks used by GeoParquet publication.
    return json.loads(json.dumps(mapping(geometry)))


def _geojson_geometry(config: GeographicConstructionPolicy, row: Mapping, remaining_coordinates: int) -> object:
    if config.geometry_field is not None:
        value = row.get(config.geometry_field)
        if value is None:
            return None
        if config.geometry_encoding == "wkt":
            return _strict_wkt(value, remaining_coordinates)
        return parse_json(value.encode("utf-8")) if isinstance(value, str) else value
    assert config.longitude_field is not None and config.latitude_field is not None
    coordinates = [row.get(config.longitude_field), row.get(config.latitude_field)]
    return None if coordinates == [None, None] else {"type": "Point", "coordinates": coordinates}


def _construct(
    config: GeographicConstructionPolicy, inputs: Mapping[str, Path], *, workspace: Path,
    provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    source = read_dataset(inputs["dataset"])
    if source.metadata.format == "geojson":
        raise ValueError("Declare a tabular source for geographic construction.")
    required_fields = config.geometry_source_fields
    if config.feature_id_field is not None:
        required_fields = required_fields | {config.feature_id_field}
    if source.metadata.field_names and required_fields - set(source.metadata.field_names):
        raise ValueError("The source dataset lacks one or more declared geographic fields.")
    features, ids, null_rows = [], set(), []
    coordinate_count = 0
    for index, row in enumerate(source.records, 1):
        if missing := required_fields - row.keys():
            raise ValueError(f"Row {index} is missing declared geographic fields {sorted(missing)}.")
        try:
            value = _geojson_geometry(config, row, MAX_COORDINATES - coordinate_count)
            if value is None:
                if not config.allow_null_geometry:
                    raise ValueError("Null geometry needs explicit authorization.")
                null_rows.append(index)
            else:
                coordinate_count += validate_crs84_geometry(value)
                if coordinate_count > MAX_COORDINATES:
                    raise ValueError("The layer exceeds the bounded geometry processing limit.")
                geometry = shape(value)
                if geometry.is_empty or not geometry.is_valid or geometry.has_z or geometry.has_m:
                    raise ValueError("Expected a valid, nonempty two-dimensional geometry.")
                if config.geometry_types and geometry.geom_type not in config.geometry_types:
                    raise ValueError("The geometry disagrees with the declared geometry types.")
        except (AttributeError, IndexError, TypeError, ValueError, GEOSException) as exc:
            raise ValueError(f"Unable to construct geometry at source row {index}. {exc}") from exc
        feature = {"type": "Feature", "geometry": value,
                   "properties": {name: item for name, item in row.items() if name not in config.geometry_source_fields}}
        if config.feature_id_field is not None:
            identifier = row[config.feature_id_field]
            if type(identifier) not in {str, int} or (isinstance(identifier, str) and not identifier.strip()):
                raise ValueError(f"Use a nonempty string or integer feature ID at source row {index}.")
            if identifier in ids:
                raise ValueError(f"Found a duplicate feature ID at source row {index}.")
            ids.add(identifier)
            feature["id"] = identifier
        features.append(feature)
    layer = {"type": "FeatureCollection", "features": features}
    report = {
        "source_sha256": source.metadata.source_sha256, "crs": config.crs, "feature_count": len(features),
        "null_geometry_source_rows": null_rows, "source_fields": sorted(required_fields),
        "feature_to_source_row": "one-based identity", "verification_scope": "structural", "review_required": True,
    }
    outputs = {port: json.dumps(value, sort_keys=True, allow_nan=False).encode() for port, value in
               (("dataset", layer), ("report", report))}
    if any(len(content) > MAX_INPUT_BYTES for content in outputs.values()):
        raise ValueError("Geographic construction outputs exceed 8 MiB. Supply a bounded extract.")
    return outputs


GEOGRAPHIC_CONSTRUCTION_OPERATORS = {
    "geographic_dataset_construction": OperatorDefinition(
        "geographic_dataset_construction", "1.0.0", GeographicConstructionPolicy,
        {"dataset": ("scientific_dataset",)},
        {"dataset": "geographic_dataset", "report": "geographic_construction_report"}, _construct,
    ),
}
