"""Read portable historical product bundles without widening training authorization."""

from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import get_args

from hikari.core.redaction import is_sensitive_key
from hikari.demonstrations.products import (
    PRODUCT_BUNDLE_FILENAME,
    HistoricalProduct,
    ProductBundleDeclaration,
    ProductColumn,
    ProductDeclaration,
    ProductFormat,
    ProductProfile,
    ProductSample,
    is_coordinate_field,
    safe_product_cell,
)
from hikari.demonstrations.profiling import TableProfile, is_source_column, is_source_field
from hikari.demonstrations.tabular_products import PRODUCT_FILENAMES
from hikari.evaluation.isolation import _is_link_or_reparse
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore

_MIB = 1024 * 1024
_MAX_BYTES = 64 * _MIB
_MAX_ROWS = 100_000
_MAX_COLUMNS = 128
_GEOMETRY_TYPES = {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection"}
_CRS_IDENTIFIER = re.compile(r"(?:OGC:[A-Za-z0-9_-]{1,32}|EPSG:[0-9]{1,8})")
_MEDIA_TYPES = {
    "csv": "text/csv", "json": "application/json", "parquet": "application/vnd.apache.parquet",
    "geojson": "application/geo+json", "geoparquet": "application/vnd.apache.parquet",
    "md": "text/markdown", "txt": "text/plain", "pdf": "application/pdf",
}


@dataclass(frozen=True)
class PreparedProduct:
    declaration: ProductDeclaration
    path: Path
    file_format: ProductFormat
    content: bytes
    profile: ProductProfile

    def archive(self, store: ArtifactStore) -> HistoricalProduct:
        artifact = store.put_bytes(
            self.content, source_uri=self.path.as_uri(), media_type=_MEDIA_TYPES[self.file_format],
            artifact_type=ArtifactType.DOCUMENT if self.declaration.kind == "report" else ArtifactType.DATASET,
            metadata={"historical_demonstration": True, "original_name": self.path.name},
        )
        return HistoricalProduct(
            name=self.declaration.name, kind=self.declaration.kind, file_format=self.file_format,
            relative_path=self.declaration.path, artifact_id=artifact.artifact_id, content_hash=artifact.content_hash,
            primary_key=self.declaration.primary_key, profile=self.profile,
        )


def _read_local(folder: Path, relative: str, limit: int) -> tuple[Path, bytes]:
    candidate = folder
    for segment in relative.split("/"):
        candidate = candidate / segment
        if _is_link_or_reparse(candidate):
            raise ValueError("Product files must stay inside the episode and cannot be symbolic links or junctions.")
    if not candidate.is_file():
        raise ValueError(f"Required product file is missing: {relative}")
    with candidate.open("rb") as stream:
        content = stream.read(limit + 1)
    if len(content) > limit:
        raise ValueError(f"Product exceeds the authorized bundle or file size: {relative}")
    return candidate, content


def _protected(product: ProductDeclaration, name: str) -> bool:
    return (name in product.sensitive_fields or is_sensitive_key(name) or is_coordinate_field(name)
            or any(ord(character) < 32 for character in name) or safe_product_cell(name, hide_evidence=False) != name)


def _check_fields(columns: tuple[str, ...], records: int) -> None:
    if len(columns) > _MAX_COLUMNS or records > _MAX_ROWS or len(columns) * records > 1_000_000:
        raise ValueError("Product exceeds the 128-column, 100,000-record, or 1,000,000-cell limit.")
    if any(not name.strip() or len(name) > 128 for name in columns) or len(columns) != len(set(columns)):
        raise ValueError("Product field names must be distinct, nonempty, and at most 128 characters.")


def _csv_shape(content: bytes) -> None:
    rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    names = tuple(next(rows, ()))
    for count, _ in enumerate(rows, 1):
        if count > _MAX_ROWS or len(names) * count > 1_000_000:
            raise ValueError("CSV product exceeds the record or cell limit.")
    _check_fields(names, 0)


def _table_profile(product: ProductDeclaration, table: TableProfile, size: int) -> ProductProfile:
    _check_fields(tuple(column.name for column in table.columns), table.record_count)
    columns = tuple(ProductColumn(
        name=column.name, inferred_type=column.inferred_type, missing_count=column.missing_count,
        unique_count=column.unique_count, protected=_protected(product, column.name),
        source_reference=is_source_column(column) or is_source_field(column.name),
    ) for column in table.columns)
    sample_fields = tuple(column.name for column in columns if not column.protected)[:12]
    return ProductProfile(
        columns=columns, record_count=table.record_count, byte_size=size,
        representative_records=tuple(ProductSample(
            row_number=record.row_number,
            values={name: safe_product_cell(record.values[name], hide_evidence=False) for name in sample_fields},
        ) for record in table.representative_records[:5]),
    )


def _geojson_profile(product: ProductDeclaration, content: bytes) -> ProductProfile:
    from hikari.datasets.profile import _geojson
    from hikari.inventory.tables import parse_json

    records, geometries, _, crs = _geojson(parse_json(content))
    names = tuple(dict.fromkeys(key for row in records for key in row))
    _check_fields(names, len(records))
    type_names = {"str": "string", "int": "integer", "float": "number",
                  "bool": "boolean", "dict": "complex", "list": "complex"}
    columns = []
    for name in names:
        values = {type(row[name]).__name__ for row in records if row.get(name) is not None}
        derived = {type_names.get(value, "complex") for value in values}
        column_type = next(iter(derived)) if len(derived) == 1 else "mixed" if derived else "null"
        columns.append(ProductColumn(
            name=name, inferred_type=column_type, protected=_protected(product, name), source_reference=is_source_field(name),
        ))
    return ProductProfile(
        columns=tuple(columns), record_count=len(records), byte_size=len(content),
        geometry_types=tuple(sorted({geometry["type"] for geometry in geometries if geometry is not None})),
        crs=crs if crs and _CRS_IDENTIFIER.fullmatch(crs) else None,
    )


def _arrow_type(data_type):
    import pyarrow as pa

    types = pa.types
    if types.is_dictionary(data_type):
        data_type = data_type.value_type
    for name, check in (
        ("boolean", types.is_boolean), ("integer", types.is_integer), ("number", types.is_floating),
        ("number", types.is_decimal), ("date", types.is_temporal), ("string", types.is_string),
        ("string", types.is_large_string), ("binary", types.is_binary), ("binary", types.is_large_binary),
        ("null", types.is_null),
    ):
        if check(data_type):
            return name
    return "complex"


def _parquet_details(product: ProductDeclaration, content: bytes) -> ProductProfile | None:
    import pyarrow as pa
    from pyarrow import parquet

    with parquet.ParquetFile(
        io.BytesIO(content), thrift_string_size_limit=_MAX_BYTES, thrift_container_size_limit=_MAX_ROWS,
    ) as file:
        metadata = file.metadata
        schema = file.schema_arrow
        _check_fields(tuple(schema.names), metadata.num_rows)
        if metadata.num_row_groups > 1024 or metadata.num_columns > _MAX_COLUMNS:
            raise ValueError("Parquet product exceeds the row-group or leaf-column limit.")
        groups = [metadata.row_group(index) for index in range(metadata.num_row_groups)]
        if sum(group.total_byte_size for group in groups) > _MAX_BYTES:
            raise ValueError("Parquet product exceeds the decoded byte limit.")
        if any(group.column(index).file_path for group in groups for index in range(group.num_columns)):
            raise ValueError("Product contains column chunks in external files.")
        encoded = (metadata.metadata or {}).get(b"geo")
        if product.kind == "table":
            if encoded is not None:
                raise ValueError("GeoParquet products require the geographic_vector kind.")
            return None
        geo = json.loads(encoded) if encoded is not None else None
        if not isinstance(geo, dict) or geo.get("version") not in {"1.0.0", "1.1.0"}:
            raise ValueError("Geographic Parquet product requires GeoParquet 1.0.0 or 1.1.0 metadata.")
        primary, geometry_columns = geo.get("primary_column"), geo.get("columns")
        if not isinstance(primary, str) or not isinstance(geometry_columns, dict) or primary not in geometry_columns:
            raise ValueError("GeoParquet product requires a declared primary geometry column.")
        geometry_types = set()
        for name, definition in geometry_columns.items():
            if (name not in schema.names or not isinstance(definition, dict) or definition.get("encoding") != "WKB"
                    or not (pa.types.is_binary(schema.field(name).type) or pa.types.is_large_binary(schema.field(name).type))):
                raise ValueError("Geographic profiling supports GeoParquet with WKB geometry columns.")
            types = definition.get("geometry_types")
            supported = {f"{kind}{suffix}" for kind in _GEOMETRY_TYPES for suffix in ("", " Z")}
            if not isinstance(types, list) or any(not isinstance(kind, str) or kind not in supported for kind in types):
                raise ValueError("GeoParquet product requires standardized geometry types.")
            geometry_types.update(types)
        crs = geometry_columns[primary].get("crs", {"id": {"authority": "OGC", "code": "CRS84"}})
        identifier = crs.get("id") if isinstance(crs, dict) else None
        authority = identifier.get("authority") if isinstance(identifier, dict) else None
        code = identifier.get("code") if isinstance(identifier, dict) else None
        crs_label = f"{authority}:{code}"
        attributes = tuple(
            ProductColumn(
                name=field.name, inferred_type=_arrow_type(field.type), protected=_protected(product, field.name),
                source_reference=is_source_field(field.name),
            )
            for field in schema if field.name not in geometry_columns
        )
        return ProductProfile(
            columns=attributes, record_count=metadata.num_rows, byte_size=len(content),
            geometry_types=tuple(sorted(geometry_types)),
            crs=crs_label if _CRS_IDENTIFIER.fullmatch(crs_label) else None,
        )


def _profile(product: ProductDeclaration, path: Path, content: bytes, table_profiler: Callable[..., TableProfile]):
    extension = path.suffix.lower().removeprefix(".")
    if extension not in get_args(ProductFormat):
        raise ValueError(f"Unsupported scientific product extension: {path.suffix}")
    if product.kind == "report" and extension in {"txt", "md", "pdf"}:
        if extension == "pdf":
            if not content.startswith(b"%PDF-"):
                raise ValueError("Supporting PDF product requires a PDF header.")
        elif not content.decode("utf-8-sig").strip():
            raise ValueError("Supporting report product must contain readable text.")
        return extension, ProductProfile(byte_size=len(content))
    if product.kind == "geographic_vector" and extension in {"geojson", "json"}:
        return "geojson", _geojson_profile(product, content)
    if product.kind == "geographic_vector" and extension in {"parquet", "geoparquet"}:
        return "geoparquet", _parquet_details(product, content)
    if product.kind == "table" and extension in {"csv", "json", "parquet"}:
        if extension == "csv":
            _csv_shape(content)
        if extension == "parquet":
            _parquet_details(product, content)
        return extension, _table_profile(product, table_profiler(path, content, max_representative_records=5), len(content))
    raise ValueError(f"File extension {path.suffix} is incompatible with the declared {product.kind} product.")


def load_product_bundle(
    folder: Path, table_profiler: Callable[..., TableProfile],
) -> tuple[ProductBundleDeclaration, tuple[PreparedProduct, ...]]:
    if _is_link_or_reparse(folder):
        raise ValueError("Product episode directories cannot be symbolic links or junctions.")
    _, content = _read_local(folder, PRODUCT_BUNDLE_FILENAME, 64 * 1024)
    declaration = ProductBundleDeclaration.model_validate_json(content)
    declared = {product.path.casefold() for product in declaration.products}
    if any((folder / name).exists() and name not in declared for name in PRODUCT_FILENAMES):
        raise ValueError("A bundle cannot contain an undeclared legacy output product.")
    available = {}
    result = []
    remaining = 128 * _MIB
    for product in sorted(declaration.products, key=lambda item: item.name):
        reserved = {"input.json", PRODUCT_BUNDLE_FILENAME, "evidence", "reviews", "traces", "procedures"}
        if product.path.split("/")[0].casefold() in reserved:
            raise ValueError("Task inputs, declarations, and known supervision locations cannot be product files.")
        path, contents = _read_local(folder, product.path, min(remaining, _MAX_BYTES))
        remaining -= len(contents)
        file_format, profile = _profile(product, path, contents, table_profiler)
        names = {column.name for column in profile.columns}
        if not set((*product.primary_key, *product.sensitive_fields)) <= names:
            raise ValueError("A product declaration names fields absent from its scientific schema.")
        available[product.name] = names
        result.append(PreparedProduct(product, path, file_format, contents, profile))
    for link in declaration.relationships:
        if not (set(link.source_keys) <= available[link.source] and set(link.target_keys) <= available[link.target]):
            raise ValueError("A product relationship names fields absent from the corresponding scientific schemas.")
    return declaration, tuple(result)
