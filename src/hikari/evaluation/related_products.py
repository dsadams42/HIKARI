"""Inspect bounded related Parquet products in an evaluator-owned process."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Any, Literal

import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely import from_wkb, get_num_coordinates
from shapely.errors import GEOSException

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.workflow.scientific_artifacts import MAX_SCIENTIFIC_ARTIFACT_BYTES

_MAX_CONTRACT_BYTES = 64 * 1024
_MAX_DECODED_BYTES = 32 * 1024 * 1024
_MAX_ROWS = 100_000
_MAX_COLUMNS = 256
_MAX_ROW_GROUPS = 4096
_MAX_EXAMPLES = 10
_MAX_GEOMETRY_COORDINATES = 1_000_000
_CRS84 = CRS.from_authority("OGC", "CRS84")
_GEOMETRY_TYPES = frozenset({
    "Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon", "GeometryCollection",
})
_GEOMETRY_TYPES = _GEOMETRY_TYPES | {name + " Z" for name in _GEOMETRY_TYPES}
Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=64)]
Column = Annotated[str, Field(min_length=1, max_length=128)]
Columns = Annotated[tuple[Column, ...], Field(min_length=1, max_length=16)]
Key = tuple[Any, ...]


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class RelationContract(_ContractModel):
    fields: Columns
    target: Identifier
    nullable: bool = False
    cardinality: Literal["many_to_one", "one_to_one"] = "many_to_one"


class ProductFieldContract(_ContractModel):
    type: str = Field(min_length=1, max_length=128, description="Arrow field type, such as string, int64 or bool.")
    nullable: bool = True


class ValueCheck(_ContractModel):
    row: int = Field(strict=True, ge=1, le=_MAX_ROWS, description="One-based physical row number.")
    values: dict[Column, StrictStr | StrictInt | StrictFloat | StrictBool | None] = Field(min_length=1, max_length=16)


class ProductContract(_ContractModel):
    format: Literal["parquet", "geoparquet"]
    primary_key: Columns
    relations: dict[Identifier, RelationContract] = Field(default_factory=dict, max_length=16)
    fields: dict[Column, ProductFieldContract] = Field(default_factory=dict, max_length=_MAX_COLUMNS)
    allow_extra_fields: bool = True
    expected_row_count: int | None = Field(default=None, strict=True, ge=0, le=_MAX_ROWS)
    expected_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    crs: Literal["OGC:CRS84"] | None = None
    value_checks: tuple[ValueCheck, ...] = Field(default=(), max_length=20)

    @model_validator(mode="after")
    def validate_crs_scope(self) -> ProductContract:
        if self.crs is not None and self.format != "geoparquet":
            raise ValueError("A CRS requirement applies to a GeoParquet product.")
        return self


class RelatedProductsContract(_ContractModel):
    products: dict[Identifier, ProductContract] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_keys(self) -> RelatedProductsContract:
        for name, product in self.products.items():
            if len(set(product.primary_key)) != len(product.primary_key):
                raise ValueError(f"{name} primary key fields must be distinct.")
            for relation_name, relation in product.relations.items():
                if relation.target == name or relation.target not in self.products:
                    raise ValueError(f"{name}.{relation_name} must target another declared product.")
                if len(set(relation.fields)) != len(relation.fields):
                    raise ValueError(f"{name}.{relation_name} relation fields must be distinct.")
                if len(relation.fields) != len(self.products[relation.target].primary_key):
                    raise ValueError(f"{name}.{relation_name} must match the target primary key width.")
        return self


@dataclass
class ProductInspection:
    format: str
    row_count: int | None = None
    geoparquet_version: str | None = None
    geometry_column: str | None = None
    crs: str | None = None
    fields: dict[str, str] = field(default_factory=dict)
    sha256: str | None = None
    value_checks: int = 0
    null_primary_keys: int = 0
    duplicate_primary_keys: int = 0
    error: str | None = None

    @property
    def valid(self) -> bool:
        return self.error is None and self.null_primary_keys == self.duplicate_primary_keys == 0


@dataclass
class RelationInspection:
    target: str
    resolved: int = 0
    unresolved_null: int = 0
    forbidden_null: int = 0
    partial_null: int = 0
    dangling: int = 0
    cardinality_violations: int = 0
    example_rows: dict[str, list[int]] = field(default_factory=dict)
    error: str | None = None

    @property
    def valid(self) -> bool:
        return self.error is None and self.forbidden_null == self.partial_null == self.dangling == self.cardinality_violations == 0


@dataclass
class _ProductKeys:
    table: pa.Table
    types: dict[str, pa.DataType]
    primary: set[Key]


@dataclass(frozen=True)
class _GeometryColumn:
    types: frozenset[str]
    crs: CRS | None


def _geo_metadata(raw: bytes | None, schema: pa.Schema, report: ProductInspection) -> dict[str, _GeometryColumn]:
    if report.format == "parquet":
        if raw is not None:
            raise ValueError("Found GeoParquet metadata in a product declared as plain Parquet.")
        return {}
    if raw is None:
        raise ValueError("GeoParquet requires a geo metadata entry.")
    metadata = json.loads(raw)
    if not isinstance(metadata, dict) or metadata.get("version") not in ("1.0.0", "1.1.0"):
        raise ValueError("Expected GeoParquet 1.0.0 or 1.1.0 metadata.")
    primary = metadata.get("primary_column")
    columns = metadata.get("columns")
    if not isinstance(primary, str) or not isinstance(columns, dict) or primary not in columns:
        raise ValueError("GeoParquet metadata must declare a primary geometry column.")
    result = {}
    for name, settings in columns.items():
        if name not in schema.names:
            raise ValueError(f"GeoParquet geometry column {name!r} is missing.")
        data_type = schema.field(name).type
        if not (pa.types.is_binary(data_type) or pa.types.is_large_binary(data_type)):
            raise ValueError(f"GeoParquet geometry column {name!r} must be a top-level binary column.")
        if not isinstance(settings, dict) or settings.get("encoding") != "WKB":
            raise ValueError(f"GeoParquet inspection supports WKB metadata for column {name!r}.")
        types = settings.get("geometry_types")
        if not isinstance(types, list) or any(not isinstance(item, str) or item not in _GEOMETRY_TYPES for item in types):
            raise ValueError(f"GeoParquet column {name!r} must declare standard geometry_types.")
        raw_crs = settings.get("crs")
        crs = _CRS84 if "crs" not in settings else None
        if raw_crs is not None:
            if not isinstance(raw_crs, dict):
                raise ValueError(f"GeoParquet column {name!r} CRS must be a PROJJSON object or null.")
            try:
                crs = CRS.from_json_dict(raw_crs)
            except CRSError as error:
                raise ValueError(f"GeoParquet column {name!r} declares invalid PROJJSON.") from error
        result[name] = _GeometryColumn(frozenset(types), crs)
    report.geoparquet_version = metadata["version"]
    report.geometry_column = primary
    if primary_crs := result[primary].crs:
        authority = primary_crs.to_authority()
        report.crs = ":".join(authority) if authority else primary_crs.name
    return result


def _check_geometry(table: pa.Table, columns: Mapping[str, _GeometryColumn]) -> None:
    coordinates = 0
    for name, spec in columns.items():
        crs84 = spec.crs is not None and spec.crs.equals(_CRS84)
        for row, scalar in enumerate(table[name], 1):
            if not scalar.is_valid:
                continue
            try:
                geometry = from_wkb(scalar.as_py(), on_invalid="raise")
            except GEOSException as error:
                raise ValueError(f"GeoParquet column {name!r}, row {row}, contains invalid WKB.") from error
            coordinates += get_num_coordinates(geometry)
            if coordinates > _MAX_GEOMETRY_COORDINATES:
                raise ValueError("Product exceeds the decoded geometry coordinate limit.")
            geometry_type = geometry.geom_type + (" Z" if geometry.has_z else "")
            if geometry.has_m or not geometry.is_valid:
                raise ValueError(f"GeoParquet column {name!r}, row {row}, contains invalid geometry.")
            if spec.types and geometry_type not in spec.types:
                raise ValueError(f"GeoParquet column {name!r}, row {row}, disagrees with its declared geometry types.")
            if not geometry.is_empty:
                west, south, east, north = geometry.bounds
                if (not all(map(math.isfinite, (west, south, east, north)))
                        or crs84 and not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90)):
                    raise ValueError(f"GeoParquet column {name!r}, row {row}, has coordinates outside its CRS bounds.")


def _check_fields(table: pa.Table, spec: ProductContract, report: ProductInspection) -> None:
    if spec.expected_row_count is not None and table.num_rows != spec.expected_row_count:
        raise ValueError("Product row count differs from its declared requirement.")
    if not spec.allow_extra_fields and set(table.column_names) - spec.fields.keys():
        raise ValueError("Product contains undeclared fields.")
    for name, field_spec in spec.fields.items():
        if name not in table.column_names:
            raise ValueError(f"Declared field {name!r} is missing.")
        column = table[name]
        if str(column.type) != field_spec.type:
            raise ValueError(f"Field {name!r} disagrees with its declared Arrow type.")
        if not field_spec.nullable and column.null_count:
            raise ValueError(f"Field {name!r} contains unpermitted null values.")
    for check in spec.value_checks:
        if check.row > table.num_rows:
            raise ValueError("A declared value check refers to a row beyond the product.")
        for name, expected in check.values.items():
            if name not in table.column_names:
                raise ValueError(f"The declared value check field {name!r} is missing.")
            actual = table[name][check.row - 1].as_py()
            if type(actual) is not type(expected) or actual != expected:
                raise ValueError(f"Field {name!r}, row {check.row}, disagrees with its declared value.")
        report.value_checks += 1


def _key_type(data_type: pa.DataType) -> pa.DataType:
    if pa.types.is_dictionary(data_type):
        data_type = data_type.value_type
    if pa.types.is_integer(data_type):
        return pa.int64()
    if pa.types.is_string(data_type) or pa.types.is_large_string(data_type):
        return pa.string()
    if pa.types.is_binary(data_type) or pa.types.is_large_binary(data_type):
        return pa.binary()
    if (pa.types.is_null(data_type) or pa.types.is_boolean(data_type) or pa.types.is_temporal(data_type)
            or pa.types.is_decimal(data_type)):
        return data_type
    raise ValueError(f"Unsupported key column type {data_type}.")


def _keys(table: pa.Table, columns: Columns) -> Iterator[Key]:
    values = []
    for name in columns:
        column = table[name]
        data_type = column.type
        if pa.types.is_temporal(data_type):
            # Python's time values truncate Arrow nanoseconds. The declared Arrow unit
            # is checked separately when comparing relation field types.
            width32 = pa.types.is_date32(data_type) or pa.types.is_time32(data_type)
            column = column.cast(pa.int32() if width32 else pa.int64())
        values.append(column.to_pylist())
    return zip(*values, strict=True)


def _read_product(path: Path, spec: ProductContract, report: ProductInspection) -> _ProductKeys:
    if not path.is_file() or path.stat().st_size > MAX_SCIENTIFIC_ARTIFACT_BYTES:
        raise ValueError("Product must be a regular file within the artifact byte limit.")
    with path.open("rb") as stream:
        content = stream.read(MAX_SCIENTIFIC_ARTIFACT_BYTES + 1)
    if len(content) > MAX_SCIENTIFIC_ARTIFACT_BYTES:
        raise ValueError("Product exceeds the artifact byte limit.")
    report.sha256 = sha256(content).hexdigest()
    if spec.expected_sha256 is not None and report.sha256 != spec.expected_sha256:
        raise ValueError("Product bytes disagree with the declared SHA-256 digest.")
    with pq.ParquetFile(
        pa.BufferReader(content), thrift_string_size_limit=_MAX_DECODED_BYTES, thrift_container_size_limit=_MAX_ROWS,
    ) as file:
        metadata = file.metadata
        if metadata.num_rows > _MAX_ROWS or metadata.num_columns > _MAX_COLUMNS or metadata.num_row_groups > _MAX_ROW_GROUPS:
            raise ValueError("Product exceeds the row, column or row-group limit.")
        row_groups = [metadata.row_group(index) for index in range(metadata.num_row_groups)]
        if sum(group.total_byte_size for group in row_groups) > _MAX_DECODED_BYTES:
            raise ValueError("Product exceeds the decoded byte limit.")
        if any(group.column(index).file_path for group in row_groups for index in range(group.num_columns)):
            raise ValueError("Product contains column chunks in external files.")
        schema = file.schema_arrow
        if len(set(schema.names)) != len(schema.names):
            raise ValueError("Product contains duplicate column names.")
        report.fields = {item.name: str(item.type) for item in schema}
        geometry_columns = _geo_metadata((metadata.metadata or {}).get(b"geo"), schema, report)
        if spec.crs is not None:
            primary_crs = geometry_columns[report.geometry_column].crs
            if primary_crs is None or not primary_crs.equals(_CRS84):
                raise ValueError("The primary geometry CRS differs from the declared OGC:CRS84.")
        columns = dict.fromkeys((*spec.primary_key, *(name for link in spec.relations.values() for name in link.fields)))
        types = {name: _key_type(schema.field(name).type) for name in columns}
        table = file.read(use_threads=False)
        if table.num_rows != metadata.num_rows:
            raise ValueError("Product row count differs from its metadata.")
        if table.nbytes > _MAX_DECODED_BYTES:
            raise ValueError("Product exceeds the decoded byte limit.")
    report.row_count = table.num_rows
    _check_fields(table, spec, report)
    _check_geometry(table, geometry_columns)
    table = table.select(list(columns))
    primary = set()
    for key in _keys(table, spec.primary_key):
        if None in key:
            report.null_primary_keys += 1
        elif key in primary:
            report.duplicate_primary_keys += 1
        else:
            primary.add(key)
    return _ProductKeys(table, types, primary)


LinkStatus = Literal["resolved", "unresolved_null", "partial_null", "forbidden_null", "dangling", "cardinality"]


def _link_status(key: Key, target: set[Key], nullable: bool) -> LinkStatus:
    nulls = key.count(None)
    if nulls == len(key):
        return "unresolved_null" if nullable else "forbidden_null"
    if nulls:
        return "partial_null"
    return "resolved" if key in target else "dangling"


def _inspect_relation(
    source: _ProductKeys | None, target: _ProductKeys | None, target_valid: bool,
    spec: RelationContract, target_key: Columns,
) -> RelationInspection:
    if source is None or target is None:
        return RelationInspection(spec.target, error="Source or target product could not be inspected.")
    if not target_valid:
        return RelationInspection(spec.target, error="Target primary key is invalid.")
    for source_name, target_name in zip(spec.fields, target_key, strict=True):
        source_type, target_type = source.types[source_name], target.types[target_name]
        if source_type != target_type and not (pa.types.is_null(source_type) or pa.types.is_null(target_type)):
            return RelationInspection(spec.target, error="Relation field types differ from the target primary key.")
    counts: Counter[LinkStatus] = Counter()
    examples: dict[str, list[int]] = {}
    seen = set()
    for row, key in enumerate(_keys(source.table, spec.fields), start=1):
        status = _link_status(key, target.primary, spec.nullable)
        counts[status] += 1
        if status != "resolved" and counts[status] <= _MAX_EXAMPLES:
            examples.setdefault(status, []).append(row)
        if status == "resolved" and spec.cardinality == "one_to_one":
            if key in seen:
                counts["cardinality"] += 1
                if counts["cardinality"] <= _MAX_EXAMPLES:
                    examples.setdefault("cardinality", []).append(row)
            seen.add(key)
    return RelationInspection(
        spec.target, resolved=counts["resolved"], unresolved_null=counts["unresolved_null"],
        forbidden_null=counts["forbidden_null"], partial_null=counts["partial_null"],
        cardinality_violations=counts["cardinality"],
        dangling=counts["dangling"], example_rows=examples,
    )


def inspect_related_products(contract: RelatedProductsContract, paths: Mapping[str, Path]) -> dict[str, Any]:
    if paths.keys() != contract.products.keys():
        raise ValueError("Supply one product file for every declared product name.")
    products = {}
    loaded = {}
    for name, spec in contract.products.items():
        report = products[name] = ProductInspection(spec.format)
        try:
            loaded[name] = _read_product(paths[name], spec, report)
        except (OSError, ValueError, KeyError, pa.ArrowException) as error:
            report.error = str(error)

    relations = {
        name: {
            relation_name: _inspect_relation(
                loaded.get(name), loaded.get(relation.target), products[relation.target].valid,
                relation, contract.products[relation.target].primary_key,
            )
            for relation_name, relation in product.relations.items()
        }
        for name, product in contract.products.items() if product.relations
    }
    return {
        "valid": all(report.valid for report in products.values())
        and all(report.valid for group in relations.values() for report in group.values()),
        "verification_scope": "structural",
        "review_required": True,
        "products": {name: asdict(report) for name, report in products.items()},
        "relations": {
            name: {relation: asdict(report) for relation, report in group.items()} for name, group in relations.items()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--product", action="append", metavar="NAME=PATH", required=True)
    options = parser.parse_args()
    paths = {}
    for binding in options.product:
        name, separator, filename = binding.partition("=")
        if not separator or not filename or name in paths:
            parser.error("Use a distinct NAME=PATH binding for each declared product.")
        paths[name] = Path(filename)
    try:
        with options.contract.open("rb") as stream:
            content = stream.read(_MAX_CONTRACT_BYTES + 1)
        if len(content) > _MAX_CONTRACT_BYTES:
            raise ValueError("Contract exceeds the byte limit.")
        contract = RelatedProductsContract.model_validate_json(content)
        report = inspect_related_products(contract, paths)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
