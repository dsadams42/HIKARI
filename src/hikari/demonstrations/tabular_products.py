"""Normalize structured demonstration products for deterministic tabular profiling."""

from __future__ import annotations

import csv
import io
import json
import math
from collections.abc import Callable
from datetime import date, time
from decimal import Decimal
from typing import Any

from hikari.demonstrations.profiling import TableProfile, profile_table

PRODUCT_SUFFIXES = (".csv", ".json", ".parquet")
PRODUCT_FILENAMES = tuple("output" + suffix for suffix in PRODUCT_SUFFIXES)
_MAX_COLUMNS = 256
_MAX_ROWS = 100_000
_MAX_DECODED_BYTES = 64 * 1024 * 1024


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON product contains duplicate keys.")
    return result


def _json_rows(content: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    payload = json.loads(content.decode("utf-8-sig"), object_pairs_hook=_unique_object)
    rows = payload.get("records") if isinstance(payload, dict) else payload
    if not isinstance(rows, list) or len(rows) > _MAX_ROWS or any(not isinstance(row, dict) for row in rows):
        raise ValueError("JSON product requires an array of up to 100,000 objects.")
    return list(dict.fromkeys(key for row in rows for key in row)), rows


def _parquet_rows(content: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    from pyarrow import parquet

    with parquet.ParquetFile(io.BytesIO(content), thrift_string_size_limit=_MAX_DECODED_BYTES) as file:
        metadata = file.metadata
        if (metadata.num_rows > _MAX_ROWS or metadata.num_columns > _MAX_COLUMNS
                or sum(metadata.row_group(i).total_byte_size for i in range(metadata.num_row_groups)) > _MAX_DECODED_BYTES):
            raise ValueError("Parquet product exceeds the row, column, or decoded size limit.")
        rows = file.read(use_threads=False).to_pylist()
        return file.schema_arrow.names, rows


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (str, int)):
        return str(value)
    if isinstance(value, (float, Decimal)) and math.isfinite(value):
        return str(value)
    if isinstance(value, (date, time)):
        return value.isoformat()
    raise ValueError("Scientific product cells must be finite scalars or temporal values.")


def _structured_table(content: bytes, file_format: str) -> tuple[list[str], list[dict[str, Any]]]:
    if file_format not in {"json", "parquet"}:
        raise ValueError(f"Unsupported scientific product format {file_format!r}.")
    if len(content) > _MAX_DECODED_BYTES:
        raise ValueError("Structured product exceeds the file size limit.")
    columns, rows = _json_rows(content) if file_format == "json" else _parquet_rows(content)
    if (not columns or len(columns) > _MAX_COLUMNS or not all(name.strip() for name in columns)
            or len({name.strip() for name in columns}) != len(columns)):
        raise ValueError("Scientific product requires 1 to 256 unique, nonempty columns.")
    return columns, rows


def profile_structured_product(
    content: bytes, file_format: str, *, max_representative_records: int = 12,
    included_columns: list[str] | None = None, clean_text: Callable[[str], str] = str,
) -> TableProfile:
    columns, rows = _structured_table(content, file_format)
    if included_columns is not None:
        columns = [name for name in columns if name in included_columns]
    rendered = []
    remaining = _MAX_DECODED_BYTES
    for row in rows:
        cells = {name: clean_text(_cell(row.get(name))) for name in columns}
        remaining -= sum(len(value.encode("utf-8")) for value in cells.values())
        if remaining < 0:
            raise ValueError("Structured product exceeds the normalized size limit.")
        rendered.append(cells)
    return profile_table(columns, rendered, typed_rows=rows, max_representative_records=max_representative_records)


def as_csv(content: bytes, file_format: str) -> str:
    """Return a transient CSV view for citation discovery."""
    if file_format == "csv":
        return content.decode("utf-8-sig")
    columns, rows = _structured_table(content, file_format)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    for row in rows:
        writer.writerow([_cell(row.get(name)) for name in columns])
        if buffer.tell() > _MAX_DECODED_BYTES:
            raise ValueError("Structured product exceeds the normalized size limit.")
    return buffer.getvalue()
