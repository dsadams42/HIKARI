"""Bounded single-band ESRI ASCII-grid metadata and exact-cell sampling."""

from __future__ import annotations

import io
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path
from types import MappingProxyType

from pydantic import Field, model_validator
from pyproj import CRS
from pyproj.exceptions import CRSError

from hikari.acquisition.base import AcquisitionProvider
from hikari.inventory.tables import read_document
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


RASTER_MEDIA_SUFFIX = {"text/x-esri-ascii-grid": ".asc"}
_MAX_CELLS = 250_000
_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
_COMMON_FIELDS = {"ncols", "nrows", "cellsize", "nodata_value"}
_ORIGINS = {"corner": {"xllcorner", "yllcorner"}, "center": {"xllcenter", "yllcenter"}}


class RasterSamplePoint(OperatorConfig):
    point_id: str = Field(min_length=1, max_length=100)
    x: Decimal = Field(max_digits=24, decimal_places=12, ge=-10**12, le=10**12, allow_inf_nan=False)
    y: Decimal = Field(max_digits=24, decimal_places=12, ge=-10**12, le=10**12, allow_inf_nan=False)


class RasterSpatialConfig(OperatorConfig):
    grid_crs: str = Field(pattern=r"^EPSG:[0-9]{4,6}$")
    sample_points: tuple[RasterSamplePoint, ...] = Field(default=(), max_length=200)

    @model_validator(mode="after")
    def unique_points(self) -> RasterSpatialConfig:
        if len({point.point_id for point in self.sample_points}) != len(self.sample_points):
            raise ValueError("Point identifiers must be distinct.")
        return self


@dataclass(frozen=True)
class _Grid:
    rows: int
    columns: int
    west: Decimal
    south: Decimal
    cell_size: Decimal
    nodata_value: Decimal
    origin_reference: str

    @property
    def east(self) -> Decimal:
        return self.west + self.columns * self.cell_size

    @property
    def north(self) -> Decimal:
        return self.south + self.rows * self.cell_size

    def cell_at(self, point: RasterSamplePoint) -> tuple[int, int] | None:
        if not (self.west <= point.x < self.east and self.south <= point.y < self.north):
            return None
        row_from_south = int((point.y - self.south) // self.cell_size)
        column_from_west = int((point.x - self.west) // self.cell_size)
        return self.rows - row_from_south, column_from_west + 1


def _decimal(text: str, *, location: str) -> Decimal:
    if len(text) <= 48 and _NUMBER.fullmatch(text):
        try:
            value = Decimal(text)
            if len(value.as_tuple().digits) <= 30 and -100 <= value.as_tuple().exponent <= 100:
                return value
        except InvalidOperation:
            pass
    raise ValueError(f"Raster {location} requires a finite decimal within the supported precision.")


def _coordinate(text: str, *, field: str) -> Decimal:
    value = _decimal(text, location=field)
    if abs(value) > 10**12 or value.as_tuple().exponent < -12:
        raise ValueError(f"Raster {field} exceeds the supported coordinate range or precision.")
    return value


def _header(lines: io.StringIO) -> _Grid:
    fields = {}
    for _ in range(6):
        entry = lines.readline().split()
        if len(entry) != 2 or entry[0].lower() in fields:
            raise ValueError("Supply six distinct ASCII grid header fields before the cell rows.")
        fields[entry[0].lower()] = entry[1]
    origin = next((name for name, keys in _ORIGINS.items() if set(fields) == _COMMON_FIELDS | keys), None)
    if origin is None:
        raise ValueError("Supply explicit dimensions, cell size, NoData, and matching origin fields.")
    dimensions = (fields["nrows"], fields["ncols"])
    if any(not re.fullmatch(r"[1-9][0-9]{0,5}", value) for value in dimensions):
        raise ValueError("ASCII grid dimensions must be positive bounded integers.")
    rows, columns = (int(item) for item in dimensions)
    if rows * columns > _MAX_CELLS:
        raise ValueError("ASCII grid exceeds the supported cell limit of 250,000.")
    size = _coordinate(fields["cellsize"], field="cell size")
    if size <= 0:
        raise ValueError("The ASCII grid cell size must be positive.")
    offset = size / 2 if origin == "center" else Decimal(0)
    west = _coordinate(fields[f"xll{origin}"], field="x origin") - offset
    south = _coordinate(fields[f"yll{origin}"], field="y origin") - offset
    return _Grid(rows, columns, west, south, size, _decimal(fields["nodata_value"], location="NoData"), origin)


def _report(grid: _Grid, source: io.StringIO, config: RasterSpatialConfig, digest: str) -> dict:
    point_cells = tuple(grid.cell_at(point) for point in config.sample_points)
    requested_cells = {cell for cell in point_cells if cell is not None}
    sampled_values = {}
    minimum = maximum = None
    nodata_count = 0
    for row in range(1, grid.rows + 1):
        cells = source.readline().split()
        if len(cells) != grid.columns:
            raise ValueError(f"ASCII grid row {row} does not match the declared column count.")
        for column, text in enumerate(cells, 1):
            value = _decimal(text, location=f"row {row}, column {column}")
            if (row, column) in requested_cells:
                sampled_values[(row, column)] = value
            if value == grid.nodata_value:
                nodata_count += 1
                continue
            minimum = value if minimum is None else min(minimum, value)
            maximum = value if maximum is None else max(maximum, value)
    if any(line.strip() for line in source):
        raise ValueError("ASCII grid contains more rows than declared.")

    samples = []
    for point, cell in zip(config.sample_points, point_cells, strict=True):
        value = sampled_values[cell] if cell is not None else None
        status = "outside" if cell is None else "nodata" if value == grid.nodata_value else "value"
        samples.append({
            **point.model_dump(mode="json"), "status": status,
            "row": cell[0] if cell else None, "column": cell[1] if cell else None,
            "value": str(value) if status == "value" else None,
        })
    return {
        "source_sha256": digest, "format": "esri_ascii_grid", "numeric_representation": "decimal_text",
        "grid": {
            "grid_crs": config.grid_crs, "rows": grid.rows, "columns": grid.columns,
            "origin_reference": grid.origin_reference, "cell_size": str(grid.cell_size),
            "nodata_value": str(grid.nodata_value), "axis_order": "xy",
            "extent": {key: str(getattr(grid, key)) for key in ("west", "south", "east", "north")},
            "cell_index": {"origin": "northwest", "index_base": 1, "extent_edges": "west_south_inclusive_east_north_exclusive"},
        },
        "counts": {"cell_count": grid.rows * grid.columns, "nodata_count": nodata_count,
                   "valid_value_count": grid.rows * grid.columns - nodata_count},
        "range": {"minimum": str(minimum) if minimum is not None else None,
                  "maximum": str(maximum) if maximum is not None else None},
        "samples": samples, "requires_scientific_review": True,
        "limitations": ["Coordinates use the declared grid CRS. Sampling uses the containing cell without interpolation."],
    }


def _analyze(
    config: RasterSpatialConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    path = inputs["raster"]
    if path.suffix.lower() != ".asc":
        raise ValueError("Raster analysis currently requires a declared ASCII grid (.asc).")
    try:
        crs = CRS.from_user_input(config.grid_crs)
    except CRSError as exc:
        raise ValueError("Use a known EPSG coordinate reference system for the grid.") from exc
    if not (crs.is_projected or crs.is_geographic) or len(crs.axis_info) != 2:
        raise ValueError("The grid requires a two-dimensional horizontal coordinate reference system.")
    content, digest = read_document(path)
    try:
        source = io.StringIO(content.decode("ascii"), newline=None)
    except UnicodeDecodeError as exc:
        raise ValueError("The raster input must be valid ASCII text.") from exc
    with localcontext() as context:
        context.prec = 48
        report = _report(_header(source), source, config, digest)
    return {"report": json.dumps(report, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")}


RASTER_OPERATORS = MappingProxyType({
    "raster_spatial_analysis": OperatorDefinition(
        "raster_spatial_analysis", "1.0.0", RasterSpatialConfig,
        {"raster": ("raster_dataset",)}, {"report": "raster_analysis"}, _analyze,
    ),
})
