"""Read bounded scientific datasets and produce reproducible field profiles."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Literal
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from hikari.acquisition.base import AcquisitionProvider
from hikari.demonstrations.profiling import ColumnProfile
from hikari.inventory.tables import MAX_TABLE_ROWS, parse_json, read_document
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


DatasetFormat = Literal["csv", "tsv", "json", "jsonl", "geojson", "xlsx", "parquet"]
Records = tuple[dict[str, JsonValue], ...]
Geometries = tuple[dict[str, JsonValue] | None, ...]
FeatureIds = tuple[str | int | float | None, ...]
_MAX_FIELDS = 2_000
_MAX_CELLS = 1_000_000
_MAX_EXPANDED_BYTES = 64 * 1024 * 1024
_MAX_SAMPLE_BYTES = 128 * 1024
_GEOMETRIES = {
    "Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection",
}
_TEXT_NUMBER = re.compile(r"[+-]?(?:(?:0|[1-9]\d*)(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)


class DatasetMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_size_bytes: int = Field(ge=0)
    format: DatasetFormat
    field_names: tuple[str, ...]
    record_count: int = Field(ge=0)
    crs: str | None = None
    geometry_types: tuple[str, ...] = ()
    sheet_name: str | None = None


class DatasetRead(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    records: Records
    metadata: DatasetMetadata
    geometries: Geometries = ()
    feature_ids: FeatureIds = ()


class DatasetProfileConfig(OperatorConfig):
    mode: Literal["metadata", "sample", "full"] = "metadata"
    sample_limit: int = Field(default=12, strict=True, ge=1, le=100)
    sheet_name: str | None = Field(default=None, min_length=1, max_length=31)


class DatasetSample(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    row_number: int
    values: dict[str, JsonValue]


class DatasetProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    metadata: DatasetMetadata
    mode: Literal["metadata", "sample", "full"]
    profiled_record_count: int = 0
    columns: tuple[ColumnProfile, ...] = ()
    samples: tuple[DatasetSample, ...] = ()
    sample_limit: int
    omitted_sample_rows: int = 0


def _fields(names: tuple[str, ...]) -> tuple[str, ...]:
    if len(names) > _MAX_FIELDS:
        raise ValueError(f"Dataset exceeds the {_MAX_FIELDS:,}-field limit.")
    if any(not name.strip() or len(name) > 256 for name in names) or len(set(names)) != len(names):
        raise ValueError("Dataset field names must be distinct, nonempty, and at most 256 characters.")
    return names


def _check_size(row_count: int, width: int) -> None:
    if row_count > MAX_TABLE_ROWS or row_count * width > _MAX_CELLS:
        raise ValueError(f"Dataset exceeds {MAX_TABLE_ROWS:,} records or {_MAX_CELLS:,} cells. Supply a bounded extract.")


def _delimited(content: bytes, delimiter: str) -> tuple[tuple[dict[str, JsonValue], ...], tuple[str, ...]]:
    try:
        rows = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), delimiter=delimiter, strict=True)
        headers = _fields(tuple(next(rows, ())))
        if not headers:
            raise ValueError("A delimited dataset requires a header.")
        records = []
        for row_number, row in enumerate(rows, start=2):
            _check_size(row_number - 1, len(headers))
            if len(row) != len(headers):
                raise ValueError(f"Dataset row {row_number} does not match its header width.")
            records.append(dict(zip(headers, row, strict=True)))
        return tuple(records), headers
    except (csv.Error, UnicodeError) as exc:
        raise ValueError("Expected a valid UTF-8 delimited dataset.") from exc


def _record(value: JsonValue) -> dict[str, JsonValue]:
    if not isinstance(value, dict):
        raise ValueError("Every dataset record must be a JSON object.")
    return value


def _jsonlines(content: bytes) -> tuple[dict[str, JsonValue], ...]:
    try:
        records = []
        for line in io.StringIO(content.decode("utf-8-sig")):
            if line.strip():
                _check_size(len(records) + 1, 0)
                records.append(_record(parse_json(line.encode("utf-8"))))
        return tuple(records)
    except UnicodeError as exc:
        raise ValueError("Expected a valid UTF-8 JSON Lines dataset.") from exc


def _geojson(value: JsonValue) -> tuple[Records, Geometries, FeatureIds, str | None]:
    if not isinstance(value, dict) or value.get("type") != "FeatureCollection" or not isinstance(value.get("features"), list):
        raise ValueError("A GeoJSON dataset must be a FeatureCollection.")
    features = value["features"]
    _check_size(len(features), 0)
    records, geometries, identifiers = [], [], []
    for item in features:
        if not isinstance(item, dict) or item.get("type") != "Feature":
            raise ValueError("A GeoJSON FeatureCollection must contain Feature objects.")
        if "properties" not in item or "geometry" not in item:
            raise ValueError("Every GeoJSON feature requires geometry and properties members.")
        properties, geometry, identifier = item["properties"], item["geometry"], item.get("id")
        if geometry is not None:
            kind = geometry.get("type") if isinstance(geometry, dict) else None
            if not isinstance(kind, str) or kind not in _GEOMETRIES:
                raise ValueError("GeoJSON feature geometry must declare a supported geometry type or null.")
            values = geometry.get("geometries" if kind == "GeometryCollection" else "coordinates")
            if not isinstance(values, list):
                raise ValueError("GeoJSON feature geometry must include a coordinate or geometry array.")
        if identifier is not None and type(identifier) not in {str, int, float}:
            raise ValueError("A GeoJSON feature ID must be a string or number.")
        records.append({} if properties is None else _record(properties))
        geometries.append(geometry)
        identifiers.append(identifier)

    crs: str | None = "OGC:CRS84"
    if "crs" in value:
        definition = value["crs"]
        if definition is None:
            crs = None
        elif isinstance(definition, dict) and definition.get("type") == "name":
            properties = definition.get("properties")
            name = properties.get("name") if isinstance(properties, dict) else None
            if not isinstance(name, str) or not name.strip():
                raise ValueError("An explicit GeoJSON named CRS must include its name.")
            crs = name
        else:
            raise ValueError("Only named GeoJSON CRS declarations are supported. Linked definitions cannot be read.")
    return tuple(records), tuple(geometries), tuple(identifiers), crs


def _native_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, (Decimal, timedelta)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_native_value(item) for item in value]
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        return {key: _native_value(item) for key, item in value.items()}
    raise ValueError(f"Dataset contains an unsupported or non-finite native value ({type(value).__name__}).")


def _workbook(content: bytes, sheet_name: str | None) -> tuple[Records, tuple[str, ...], str]:
    try:
        from python_calamine import CalamineError, CalamineWorkbook
    except ImportError as exc:
        raise ValueError("XLSX datasets require the optional python-calamine parser.") from exc
    try:
        with ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > _MAX_EXPANDED_BYTES:
                raise ValueError("XLSX expanded content exceeds 64 MiB. Supply a bounded extract.")
        workbook = CalamineWorkbook.from_filelike(io.BytesIO(content))
    except (BadZipFile, CalamineError, OSError) as exc:
        raise ValueError("XLSX workbook cannot be parsed.") from exc
    try:
        if sheet_name is None:
            if len(workbook.sheet_names) != 1:
                raise ValueError("Select a sheet_name when a workbook has multiple sheets.")
            sheet_name = workbook.sheet_names[0]
        if sheet_name not in workbook.sheet_names:
            raise ValueError("The selected sheet_name is absent from this workbook.")
        sheet = workbook.get_sheet_by_name(sheet_name)
        _check_size(max(0, sheet.height - 1), sheet.width)
        if sheet.width > _MAX_FIELDS or sheet.merged_cell_ranges:
            raise ValueError("The selected sheet is too wide or has merged cells. Supply a rectangular extract.")
        rows = iter(sheet.iter_rows())
        header = tuple(next(rows, ()))
        if not header or not all(isinstance(name, str) for name in header):
            raise ValueError("The selected sheet requires a nonempty text header.")
        fields = _fields(header)
        records = []
        for row in rows:
            _check_size(len(records) + 1, len(fields))
            if len(row) != len(fields):
                raise ValueError("The selected sheet does not have rectangular rows.")
            records.append({name: _native_value(cell) for name, cell in zip(fields, row, strict=True)})
        return tuple(records), fields, sheet_name
    finally:
        workbook.close()


def _parquet(content: bytes) -> tuple[Records, tuple[str, ...]]:
    try:
        from pyarrow import BufferReader, parquet
    except ImportError as exc:
        raise ValueError("Parquet datasets require the optional pyarrow parser.") from exc
    file = parquet.ParquetFile(BufferReader(content))
    try:
        fields = _fields(tuple(file.schema_arrow.names))
        _check_size(file.metadata.num_rows, len(fields))
        if b"geo" in (file.schema_arrow.metadata or {}):
            raise ValueError("GeoParquet is unsupported. Supply a bounded GeoJSON extract.")
        expanded_bytes = sum(file.metadata.row_group(index).total_byte_size for index in range(file.metadata.num_row_groups))
        if expanded_bytes > _MAX_EXPANDED_BYTES:
            raise ValueError("Parquet expanded content exceeds 64 MiB. Supply a bounded extract.")
        records = []
        for batch in file.iter_batches(batch_size=256, use_threads=False):
            _check_size(len(records) + batch.num_rows, len(fields))
            records.extend({name: _native_value(value) for name, value in row.items()} for row in batch.to_pylist())
        return tuple(records), fields
    finally:
        file.close()


def read_dataset(path: Path, *, sheet_name: str | None = None) -> DatasetRead:
    """Read one authorized local dataset with explicit format and scope metadata."""
    extension = path.suffix.lower()
    if extension == ".gpkg":
        raise ValueError("GeoPackage dataset ingestion is unavailable. Supply a bounded GeoJSON extract.")
    formats = {".csv", ".tsv", ".json", ".jsonl", ".ndjson", ".geojson", ".xlsx", ".parquet"}
    if extension not in formats or (sheet_name is not None and extension != ".xlsx"):
        raise ValueError("Unsupported dataset format or sheet_name for this file.")
    content, digest = read_document(path)
    geometries, identifiers, fields = (), (), ()
    crs = None
    format_id = extension[1:]
    if extension in {".csv", ".tsv"}:
        records, fields = _delimited(content, "," if extension == ".csv" else "\t")
    elif extension in {".jsonl", ".ndjson"}:
        records = _jsonlines(content)
        format_id = "jsonl"
    elif extension in {".json", ".geojson"}:
        value = parse_json(content)
        if extension == ".geojson" or (isinstance(value, dict) and value.get("type") == "FeatureCollection"):
            records, geometries, identifiers, crs = _geojson(value)
            format_id = "geojson"
        else:
            rows = value if isinstance(value, list) else [value]
            _check_size(len(rows), 0)
            records = tuple(_record(row) for row in rows)
    elif extension == ".xlsx":
        records, fields, sheet_name = _workbook(content, sheet_name)
    else:
        records, fields = _parquet(content)
    if not fields:
        fields = _fields(tuple(dict.fromkeys(key for row in records for key in row)))
    _check_size(len(records), len(fields))
    return DatasetRead(records=records, geometries=geometries, feature_ids=identifiers, metadata=DatasetMetadata(
        source_sha256=digest, source_size_bytes=len(content), format=format_id,
        field_names=fields, record_count=len(records), crs=crs, sheet_name=sheet_name,
        geometry_types=tuple(sorted({item["type"] for item in geometries if item is not None})),
    ))


def _json_bytes(value: JsonValue) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _scalar(value: JsonValue, infer_text: bool) -> tuple[str, JsonValue]:
    if value is None or isinstance(value, str) and not value.strip():
        return "null", None
    if isinstance(value, str):
        token = value.strip()
        if infer_text and token.lower() in {"true", "false"}:
            return "boolean", token.lower() == "true"
        if infer_text and _TEXT_NUMBER.fullmatch(token):
            try:
                return "integer", int(token)
            except ValueError:
                parsed = float(token)
                if math.isfinite(parsed):
                    return "number", parsed
        if infer_text and len(token) == 10:
            try:
                date.fromisoformat(token)
            except ValueError:
                pass
            else:
                return "date", token
        return "string", value
    kind = {bool: "boolean", int: "integer", float: "number", dict: "object", list: "array"}[type(value)]
    return kind, value


def _profile_column(field: str, rows: tuple[dict[str, JsonValue], ...], infer_text: bool) -> ColumnProfile:
    observed: set[str] = set()
    distinct: set[bytes] = set()
    values: Counter[str] = Counter()
    numbers: list[int | float] = []
    missing = 0
    for row in rows:
        raw = row.get(field)
        kind, value = _scalar(raw, infer_text)
        if kind == "null":
            missing += 1
            continue
        observed.add(kind)
        distinct.add(_json_bytes(raw))
        if type(value) in {int, float}:
            numbers.append(value)
        if kind == "string" and isinstance(value, str) and len(value) <= 128:
            values[value] += 1
    if len(observed) <= 1:
        inferred = next(iter(observed), "null")
    else:
        inferred = "number" if observed <= {"integer", "number"} else "mixed"
    identifier = field.casefold() == "id" or field.casefold().endswith("_id")
    return ColumnProfile(
        name=field, inferred_type=inferred, missing_count=missing,
        missing_rate=missing / len(rows) if rows else 0, unique_count=len(distinct),
        categorical_values=dict(sorted(values.items(), key=lambda item: (-item[1], item[0]))[:20]) if inferred == "string" else {},
        numeric_min=min(numbers, default=None), numeric_max=max(numbers, default=None),
        candidate_roles=("identifier",) if identifier and rows and len(distinct) == len(rows) else (),
    )


def profile_dataset(dataset: DatasetRead, config: DatasetProfileConfig) -> DatasetProfile:
    if config.mode == "metadata":
        return DatasetProfile(metadata=dataset.metadata, mode=config.mode, sample_limit=config.sample_limit)
    size = len(dataset.records)
    count = min(size, config.sample_limit)
    indices = tuple(index * (size - 1) // max(1, count - 1) for index in range(count))
    rows = dataset.records if config.mode == "full" else tuple(dataset.records[index] for index in indices)
    samples = []
    remaining = _MAX_SAMPLE_BYTES
    for index in indices:
        record = dataset.records[index]
        length = len(_json_bytes(record))
        if length <= remaining:
            samples.append(DatasetSample(row_number=index + 1, values=record))
            remaining -= length
    return DatasetProfile(
        metadata=dataset.metadata, mode=config.mode, profiled_record_count=len(rows), sample_limit=config.sample_limit,
        columns=tuple(_profile_column(field, rows, dataset.metadata.format in {"csv", "tsv"})
                      for field in dataset.metadata.field_names),
        samples=tuple(samples), omitted_sample_rows=len(indices) - len(samples),
    )


def _profile_operator(
    config: DatasetProfileConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    dataset = read_dataset(inputs["dataset"], sheet_name=config.sheet_name)
    return {"profile": _json_bytes(profile_dataset(dataset, config).model_dump(mode="json"))}


DATASET_PROFILE_OPERATORS = MappingProxyType({
    "dataset_profiling": OperatorDefinition(
        "dataset_profiling", "1.0.0", DatasetProfileConfig,
        {"dataset": ("scientific_dataset", "geographic_dataset")}, {"profile": "dataset_profile"}, _profile_operator,
    ),
})
