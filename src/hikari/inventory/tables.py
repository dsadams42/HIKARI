"""Read bounded operator-supplied tables without losing source identity."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any


MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_TABLE_ROWS = 10_000


def read_document(path: Path) -> tuple[bytes, str]:
    with path.open("rb") as stream:
        content = stream.read(MAX_INPUT_BYTES + 1)
    if len(content) > MAX_INPUT_BYTES:
        raise ValueError(f"{path.name} exceeds 8 MiB. Supply a sample or an aggregate export.")
    return content, hashlib.sha256(content).hexdigest()


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON value is not supported: {value}")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("A JSON number exceeds the supported floating-point range.")
    return result


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for key, value in pairs:
        if key in fields:
            raise ValueError(f"Duplicate JSON key: {key}")
        fields[key] = value
    return fields


def parse_json(content: bytes) -> Any:
    try:
        return json.loads(
            content, parse_constant=_reject_constant, parse_float=_finite_float, object_pairs_hook=_unique_object,
        )
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("Expected a valid JSON document.") from exc


def read_json(path: Path) -> tuple[Any, str]:
    content, digest = read_document(path)
    return parse_json(content), digest


def read_table(path: Path) -> tuple[list[dict[str, Any]], str]:
    content, digest = read_document(path)
    if path.suffix.lower() == ".json":
        rows = parse_json(content)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("Inventory JSON must be an array of records.")
    elif path.suffix.lower() == ".csv":
        rows = []
        try:
            reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
            header = next(reader, [])
            if not header or any(not field.strip() for field in header) or len(set(header)) != len(header):
                raise ValueError("CSV headers must be distinct and nonempty.")
            for line, row in enumerate(reader, start=2):
                if len(row) != len(header):
                    raise ValueError(f"CSV record {line} does not match the header width.")
                if len(rows) == MAX_TABLE_ROWS:
                    raise ValueError("Table exceeds 10,000 rows. Supply a sample or an aggregate export.")
                rows.append(dict(zip(header, row, strict=True)))
        except (csv.Error, UnicodeError) as exc:
            raise ValueError("Expected a valid UTF-8 CSV table.") from exc
    else:
        raise ValueError("Supply a UTF-8 CSV table or a JSON array of objects.")
    if not 1 <= len(rows) <= MAX_TABLE_ROWS:
        raise ValueError("Supply between 1 and 10,000 rows.")
    return rows, digest
