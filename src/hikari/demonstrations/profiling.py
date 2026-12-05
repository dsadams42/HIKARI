"""Deterministic profiling and representative sampling for demonstrations."""

from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class JsonFieldProfile(ProfileModel):
    path: str
    inferred_types: tuple[str, ...]
    values: tuple[Any, ...]


class JsonProfile(ProfileModel):
    fields: tuple[JsonFieldProfile, ...]


class JsonProfileComparison(ProfileModel):
    stable_values: dict[str, Any] = Field(default_factory=dict)
    variable_values: dict[str, tuple[Any, ...]] = Field(default_factory=dict)
    intermittently_present: tuple[str, ...] = ()


class ColumnProfile(ProfileModel):
    name: str
    inferred_type: str
    missing_count: int = Field(ge=0)
    missing_rate: float = Field(ge=0, le=1)
    unique_count: int = Field(ge=0)
    categorical_values: dict[str, int] = Field(default_factory=dict)
    numeric_min: float | int | None = None
    numeric_max: float | int | None = None
    candidate_roles: tuple[str, ...] = ()


def is_source_field(name: str) -> bool:
    words = set(re.findall(r"[A-Z]+(?=[A-Z][a-z]|[^a-zA-Z]|$)|[A-Z]?[a-z]+", name))
    return bool({word.casefold() for word in words} & {"url", "uri", "urls", "uris", "excerpt", "quote", "quotation", "citation"})


def is_source_column(column: ColumnProfile) -> bool:
    parts = set(column.name.lower().replace("-", "_").split("_"))
    return "source_url" in column.candidate_roles or bool(parts & {"excerpt", "quote", "quotation", "citation"})


class RepresentativeRecord(ProfileModel):
    row_number: int = Field(ge=1)
    values: dict[str, str]
    selection_reasons: tuple[str, ...] = Field(min_length=1)


class TableProfile(ProfileModel):
    columns: tuple[ColumnProfile, ...]
    record_count: int = Field(ge=0)
    representative_records: tuple[RepresentativeRecord, ...] = ()
    sampling_strategy: str = "missing-rare-numeric-boundary-then-first"
    sampling_limit: int = Field(gt=0)


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    return type(value).__name__


def _flatten_json(value: Any, path: str, output: dict[str, list[Any]]) -> None:
    if isinstance(value, dict):
        for key in sorted(value):
            child = f"{path}.{key}" if path else str(key)
            _flatten_json(value[key], child, output)
        return
    if isinstance(value, list):
        array_path = f"{path}[]"
        if not value:
            output[array_path].append([])
        for item in value:
            _flatten_json(item, array_path, output)
        return
    output[path].append(value)


def profile_json(value: dict[str, Any]) -> JsonProfile:
    flattened: dict[str, list[Any]] = defaultdict(list)
    _flatten_json(value, "", flattened)
    fields = []
    for path in sorted(flattened):
        values = flattened[path]
        types = tuple(sorted({_json_type(item) for item in values}))
        fields.append(
            JsonFieldProfile(path=path, inferred_types=types, values=tuple(values))
        )
    return JsonProfile(fields=tuple(fields))


def compare_json_profiles(profiles: list[JsonProfile]) -> JsonProfileComparison:
    if not profiles:
        return JsonProfileComparison()
    mappings = [{field.path: field.values for field in profile.fields} for profile in profiles]
    all_paths = sorted(set().union(*(mapping.keys() for mapping in mappings)))
    stable: dict[str, Any] = {}
    variable: dict[str, tuple[Any, ...]] = {}
    intermittent: list[str] = []
    for path in all_paths:
        present = [mapping[path] for mapping in mappings if path in mapping]
        if len(present) != len(mappings):
            intermittent.append(path)
        if len(present) == len(mappings) and all(
            values == present[0] for values in present[1:]
        ):
            stable[path] = (
                present[0][0] if len(present[0]) == 1 else list(present[0])
            )
            continue
        flattened_values: list[Any] = []
        for values in present:
            for value in values:
                if value not in flattened_values:
                    flattened_values.append(value)
        if flattened_values:
            variable[path] = tuple(flattened_values)
    return JsonProfileComparison(
        stable_values=stable,
        variable_values=variable,
        intermittently_present=tuple(intermittent),
    )


def _parse_scalar(value: str) -> tuple[str, Any]:
    stripped = value.strip()
    if stripped == "":
        return "missing", None
    lowered = stripped.lower()
    if lowered in {"true", "false"}:
        return "boolean", lowered == "true"
    if re.fullmatch(r"[-+]?\d+", stripped):
        return "integer", int(stripped)
    if re.fullmatch(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?", stripped):
        number = float(stripped)
        if math.isfinite(number):
            return "number", number
    try:
        date.fromisoformat(stripped)
    except ValueError:
        return "string", stripped
    return "date", stripped


def _inferred_type(types: set[str]) -> str:
    nonmissing = types - {"missing"}
    if not nonmissing:
        return "null"
    if nonmissing <= {"integer"}:
        return "integer"
    if nonmissing <= {"integer", "number"}:
        return "number"
    if len(nonmissing) == 1:
        return next(iter(nonmissing))
    return "mixed"


def _typed_scalar(value: Any, rendered: str) -> tuple[str, Any]:
    if not rendered.strip():
        return "missing", None
    if isinstance(value, bool):
        return "boolean", value
    if isinstance(value, int):
        return "integer", value
    if isinstance(value, (float, Decimal)):
        return "number", float(value)
    if type(value) is date:
        return "date", rendered
    return "string", rendered


def _candidate_roles(name: str, values: list[str], inferred: str, unique: int, rows: int) -> tuple[str, ...]:
    lowered = name.lower()
    roles: list[str] = []
    nonempty = [value for value in values if value.strip()]
    if (lowered == "id" or lowered.endswith("_id")) and rows > 0 and unique == rows:
        roles.append("identifier")
    name_parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|[^a-zA-Z]|$)|[A-Z]?[a-z]+", name)
    if {part.casefold() for part in name_parts} & {"url", "uri", "urls", "uris"} or (
        nonempty and all(value.startswith(("http://", "https://")) for value in nonempty)
    ):
        roles.append("source_url")
    if inferred == "date" or any(token in lowered for token in ("date", "time", "year")):
        roles.append("temporal")
    if any(token in lowered for token in ("country", "region", "latitude", "longitude", "address", "geograph")):
        roles.append("geographic")
    return tuple(roles)


def profile_csv(
    content: str | bytes,
    *,
    max_representative_records: int = 12,
) -> TableProfile:
    text = content.decode("utf-8-sig") if isinstance(content, bytes) else content
    reader = csv.DictReader(io.StringIO(text, newline=""), restval="")
    if not reader.fieldnames:
        raise ValueError("CSV requires a header")
    return profile_table(list(reader.fieldnames), list(reader), max_representative_records=max_representative_records)


def profile_table(
    fieldnames: list[str], rows: list[dict[str, str]], *, max_representative_records: int = 12,
    typed_rows: list[dict[str, Any]] | None = None,
) -> TableProfile:
    """Profile display values and keep source cell types when the format supplies them."""
    reasons: dict[int, set[str]] = defaultdict(set)
    if rows:
        reasons[0].add("baseline:first")
    column_profiles: list[ColumnProfile] = []
    numeric_values: dict[str, list[tuple[int, float | int]]] = defaultdict(list)
    parsed_types: dict[str, set[str]] = defaultdict(set)
    value_counts: dict[str, Counter[str]] = {}

    for name in fieldnames:
        values = [row.get(name, "") or "" for row in rows]
        counter = Counter(value for value in values if value.strip())
        value_counts[name] = counter
        missing_count = sum(not value.strip() for value in values)
        for index, value in enumerate(values):
            scalar_type, parsed = (
                _typed_scalar(typed_rows[index].get(name), value) if typed_rows is not None else _parse_scalar(value)
            )
            parsed_types[name].add(scalar_type)
            if scalar_type == "missing":
                reasons[index].add(f"missing:{name}")
            elif scalar_type in {"integer", "number"}:
                numeric_values[name].append((index, parsed))
        inferred = _inferred_type(parsed_types[name])
        numeric = numeric_values[name]
        numeric_min = min((value for _, value in numeric), default=None)
        numeric_max = max((value for _, value in numeric), default=None)
        if numeric:
            min_index = next(index for index, value in numeric if value == numeric_min)
            max_index = next(index for index, value in numeric if value == numeric_max)
            reasons[min_index].add(f"minimum:{name}")
            reasons[max_index].add(f"maximum:{name}")
        if inferred == "string" and 1 < len(counter) <= max(2, math.ceil(len(rows) / 2)):
            for value, count in counter.items():
                if count == 1:
                    index = values.index(value)
                    reasons[index].add(f"rare:{name}={value}")
        column_profiles.append(
            ColumnProfile(
                name=name,
                inferred_type=inferred,
                missing_count=missing_count,
                missing_rate=(missing_count / len(rows) if rows else 0.0),
                unique_count=len(counter),
                categorical_values=(dict(counter.most_common(20)) if inferred == "string" else {}),
                numeric_min=numeric_min,
                numeric_max=numeric_max,
                candidate_roles=_candidate_roles(name, values, inferred, len(counter), len(rows)),
            )
        )

    kind_order = ("missing", "minimum", "maximum", "rare", "baseline")
    features_by_kind = {
        kind: sorted(
            {
                reason
                for row_reasons in reasons.values()
                for reason in row_reasons
                if reason.split(":", 1)[0] == kind
            }
        )
        for kind in kind_order
    }
    selected_set: set[int] = set()
    covered: set[str] = set()
    while len(selected_set) < max_representative_records:
        progressed = False
        for kind in kind_order:
            feature = next(
                (item for item in features_by_kind[kind] if item not in covered),
                None,
            )
            if feature is None:
                continue
            candidates = [index for index, row_reasons in reasons.items() if feature in row_reasons]
            chosen = min(
                candidates,
                key=lambda index: (
                    -len(reasons[index] - covered),
                    index,
                ),
            )
            selected_set.add(chosen)
            covered.update(reasons[chosen])
            progressed = True
            if len(selected_set) >= max_representative_records:
                break
        if not progressed:
            break
    if len(selected_set) < max_representative_records:
        for index in sorted(reasons):
            if len(selected_set) >= max_representative_records:
                break
            selected_set.add(index)
    selected = sorted(selected_set)
    representative_records = tuple(
        RepresentativeRecord(
            row_number=index + 1,
            values=rows[index],
            selection_reasons=tuple(sorted(reasons[index])),
        )
        for index in selected
    )
    return TableProfile(
        columns=tuple(column_profiles),
        record_count=len(rows),
        representative_records=representative_records,
        sampling_limit=max_representative_records,
    )
