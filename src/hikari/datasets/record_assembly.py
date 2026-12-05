"""Assemble evidenced attributes under an explicit scientific correspondence policy."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, TypeGuard

from pydantic import (
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    model_validator,
)

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.parquet import ScalarType, empty_scalar_dataset
from hikari.datasets.profile import read_dataset
from hikari.inventory.tables import MAX_INPUT_BYTES, parse_json
from hikari.inventory.workflow_adapters import (
    ArtifactPayload,
    OperatorConfig,
    OperatorDefinition,
)
from hikari.review.models import ReviewStatus
from hikari.validation.models import ValidationDisposition

_MAX_OBSERVATIONS = 2000
_RESULT_COLUMNS = frozenset({"record_id", "record_status", "field_lineage_json"})
_REFERENCE_DATE = "reference_date"
_ROW_COLUMNS = frozenset({
    "observation_id", "entity_id", "attribute_id", "value_json", "unit", "evidence_json",
    "review_status", "validation_status",
})
_UNAVAILABLE_KEYS = _RESULT_COLUMNS | (_ROW_COLUMNS - {"entity_id", "unit"}) | {
    "entity_label", "value", "missing_reason", "conflict_group", "derivation_json",
    "geographic_context_json", "temporal_context_json", "scientific_context_json", "metadata_json",
}
Name = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$", max_length=128)]
Token = Annotated[str, Field(min_length=1, max_length=512)]
Scalar = Token | StrictBool | StrictInt | StrictFloat


class RecordField(OperatorConfig):
    attributes: tuple[Name, ...] = Field(
        min_length=1, max_length=12,
        description="Declared equivalent source attributes for this field under the configured constraints.",
    )
    required: bool = Field(default=True, strict=True, description="The record requires a resolved value for this field.")
    unit: Token | None = Field(
        default=None, description="Exact required unit. Without a prescribed unit, all eligible alternatives must share a unit.",
    )
    constraints: dict[Name, Scalar] = Field(
        default_factory=dict, max_length=16,
        description="Exact scalar requirements on projected observation columns, such as measurement definition or scope.",
    )

    @model_validator(mode="after")
    def validate_attributes(self) -> RecordField:
        if len(set(self.attributes)) != len(self.attributes):
            raise ValueError("A record field requires distinct source attributes.")
        if self.unit is not None and not self.unit.strip():
            raise ValueError("An assembly unit must be nonempty.")
        if self.constraints.keys() & (_UNAVAILABLE_KEYS | {"unit"}):
            raise ValueError("Field constraints require projected scientific context or a record key column.")
        if any(not value.strip() for value in self.constraints.values() if isinstance(value, str)):
            raise ValueError("A scientific constraint value must be nonempty.")
        return self


class ScientificRecordAssemblyPolicy(OperatorConfig):
    entity_key: Name = Field(
        default="entity_id",
        description="Use the normalized entity ID or a projected, evidence-supported correspondence identifier.",
    )
    group_keys: tuple[Name, ...] = Field(
        max_length=12,
        description="Exact non-null observation columns declaring compatible periods, geography, or aggregation scope. "
                    "A supplied reference_date always separates records.",
    )
    fields: dict[Name, RecordField] = Field(min_length=1, max_length=40)
    include_partial: bool = Field(
        default=False, strict=True, description="Include explicitly labeled partial records in the dataset as well as the report.",
    )
    accepted_only: bool = Field(
        default=False, strict=True, description="Restrict input to observations already accepted in the supplied snapshot.",
    )

    @model_validator(mode="after")
    def validate_keys_and_fields(self) -> ScientificRecordAssemblyPolicy:
        keys = (self.entity_key, *self.group_keys)
        if len(keys) != len(set(keys)) or _UNAVAILABLE_KEYS.intersection(keys):
            raise ValueError("Use distinct evidence-supported entity and grouping columns.")
        if self.entity_key in {_REFERENCE_DATE, "unit"}:
            raise ValueError("The entity key must express identity.")
        if self.fields.keys() & (_RESULT_COLUMNS | {_REFERENCE_DATE, *keys}):
            raise ValueError("An assembled field cannot replace a record key or lineage column.")
        attributes = [attribute for field in self.fields.values() for attribute in field.attributes]
        if len(attributes) != len(set(attributes)):
            raise ValueError("A source attribute must map to a single output field.")
        if not any(field.required for field in self.fields.values()):
            raise ValueError("Declare at least one required scientific field.")
        return self


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _text(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value.strip())


def _key(value: JsonValue) -> bool:
    return _text(value) or type(value) in {bool, int, float}


def _identify(value: JsonValue) -> bool:
    return _text(value) or type(value) is int


def _decode(value: JsonValue) -> JsonValue:
    if not isinstance(value, str):
        return None
    try:
        return parse_json(value.encode("utf-8"))
    except ValueError:
        return None


def _valid_reference_date(row: Mapping[str, JsonValue]) -> bool:
    projected = row.get(_REFERENCE_DATE)
    if projected is not None and not _text(projected):
        return False
    serialized = row.get("temporal_context_json")
    if serialized is None:
        return True
    context = _decode(serialized)
    if not isinstance(context, dict):
        return False
    # The handoff projects a text date and retains source context separately.
    # A missing projection can represent either no source date or a malformed one.
    for name in (_REFERENCE_DATE, "date"):
        if name in context:
            return _text(context[name]) and context[name] == projected
    return True


def _evidence(value: JsonValue) -> list[dict[str, JsonValue]] | None:
    citations = _decode(value)
    if not isinstance(citations, list) or not citations:
        return None
    entries: list[dict[str, JsonValue]] = []
    for item in citations:
        if not isinstance(item, dict) or not _text(item.get("fragment_id")) or not _text(item.get("artifact_id")):
            return None
        entries.append(item)
    return sorted(entries, key=_canonical)


@dataclass(frozen=True)
class _Candidate:
    value: JsonValue
    lineage: dict

    @property
    def signature(self) -> str:
        return _canonical([self.value, self.lineage["unit"]])


def _field_result(candidates: list[_Candidate]) -> dict:
    if not candidates:
        return {"status": "missing", "value": None, "observations": []}
    grouped: dict[str, list[_Candidate]] = defaultdict(list)
    for candidate in candidates:
        grouped[candidate.signature].append(candidate)
    alternatives = [
        {"value": group[0].value, "unit": group[0].lineage["unit"],
         "observations": [candidate.lineage for candidate in group]}
        for _, group in sorted(grouped.items())
    ]
    if len(alternatives) > 1 or any(item.lineage["conflict_group"] for item in candidates):
        return {"status": "conflict", "value": None, "observations": [], "alternatives": alternatives}
    return {"status": "resolved", **alternatives[0]}


def _assessment(
    row: dict[str, JsonValue], field: RecordField, allowed_reviews: set[str],
) -> tuple[JsonValue, dict, str | None]:
    citations = _evidence(row.get("evidence_json"))
    value = _decode(row.get("value_json"))
    lineage = {
        "observation_id": row["observation_id"], "entity_id": row.get("entity_id"),
        "attribute_id": row["attribute_id"], "unit": row.get("unit"), "evidence": citations or [],
        "review_status": row.get("review_status"), "validation_status": row.get("validation_status"),
        "conflict_group": row.get("conflict_group"),
    }
    if row.get("derivation_json") is not None:
        lineage["derivation"] = _decode(row["derivation_json"])
    reason = None
    unit = row.get("unit")
    review_status = row.get("review_status")
    if value is None or isinstance(value, str) and not value.strip():
        reason = "missing_or_invalid_value"
    elif row.get("validation_status") != ValidationDisposition.SUPPORTED_DRAFT.value:
        reason = "unsupported_observation"
    elif not isinstance(review_status, str) or review_status not in allowed_reviews:
        reason = "ineligible_review_status"
    elif citations is None:
        reason = "missing_or_invalid_evidence"
    elif (unit is not None and not _text(unit)) or (field.unit is not None and unit != field.unit):
        reason = "incompatible_unit"
    elif any(_canonical(row.get(name)) != _canonical(expected) for name, expected in field.constraints.items()):
        reason = "incompatible_or_missing_context"
    return value, lineage, reason


def _unique_rows(records: tuple[dict[str, JsonValue], ...]) -> list[dict[str, JsonValue]]:
    unique: dict[str, tuple[str, dict]] = {}
    for row in records:
        identifier = row.get("observation_id")
        if not _text(identifier) or not _text(row.get("attribute_id")):
            raise ValueError("Record assembly requires stable observation and attribute identifiers.")
        canonical = _canonical(row)
        if identifier in unique and canonical != unique[identifier][0]:
            raise ValueError("A repeated observation identifier has inconsistent contents.")
        unique[identifier] = (canonical, row)
    return [entry[1] for _, entry in sorted(unique.items())]


def _records(
    config: ScientificRecordAssemblyPolicy, groups: dict[str, dict[str, list[_Candidate]]],
) -> tuple[list[dict], list[dict]]:
    staged, records = [], []
    for canonical_key, candidates in sorted(groups.items()):
        key = json.loads(canonical_key)
        identifier = "record-" + hashlib.sha256(canonical_key.encode("utf-8")).hexdigest()
        fields = {name: _field_result(candidates.get(name, [])) for name in config.fields}
        partial = any(
            result["status"] == "conflict" or (config.fields[name].required and result["status"] == "missing")
            for name, result in fields.items()
        )
        status = "partial" if partial else "complete"
        records.append({"record_id": identifier, "record_status": status, "key": key, "fields": fields})
        if not partial or config.include_partial:
            staged.append({
                "record_id": identifier, "record_status": status, **key,
                **{name: item["value"] for name, item in fields.items()},
                "field_lineage_json": _canonical({
                    name: item["observations"] for name, item in fields.items() if item["status"] == "resolved"
                }),
            })
    return staged, records


def _assemble(
    config: ScientificRecordAssemblyPolicy, inputs: Mapping[str, Path], *,
    workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    source = read_dataset(inputs["observations"])
    if len(source.records) > _MAX_OBSERVATIONS:
        raise ValueError("The observation dataset exceeds the bounded assembly row allowance.")
    columns = set(source.metadata.field_names)
    if source.metadata.format == "geojson" or columns and not _ROW_COLUMNS <= columns:
        raise ValueError("Record assembly requires a materialized observation dataset with evidence and review fields.")
    key_names = (config.entity_key, *config.group_keys)
    # A dated assertion is never assigned to another date or to an undated group.
    all_keys = tuple(dict.fromkeys((*key_names, _REFERENCE_DATE)))
    mapping = {attribute: name for name, spec in config.fields.items() for attribute in spec.attributes}
    reviews = {ReviewStatus.ACCEPTED.value}
    if not config.accepted_only:
        reviews.add(ReviewStatus.DRAFT.value)
    groups: dict[str, dict[str, list[_Candidate]]] = defaultdict(lambda: defaultdict(list))
    unresolved = []
    rows = _unique_rows(source.records)
    for row in rows:
        if (field_name := mapping.get(row["attribute_id"])) is None:
            continue
        value, lineage, reason = _assessment(row, config.fields[field_name], reviews)
        keys = {name: row.get(name) for name in all_keys}
        invalid_keys = [name for name in config.group_keys if not _key(keys[name])]
        if not _identify(keys[config.entity_key]):
            invalid_keys.append(config.entity_key)
        if not _valid_reference_date(row):
            invalid_keys.append(_REFERENCE_DATE)
        if reason is not None or invalid_keys:
            unresolved.append({
                **lineage, "key": keys, "value": value, "output_field": field_name,
                "reason": reason or "missing_or_invalid_record_key", "invalid_keys": sorted(set(invalid_keys)),
            })
        else:
            groups[_canonical(keys)][field_name].append(_Candidate(value, lineage))

    dataset, records = _records(config, groups)
    complete = sum(record["record_status"] == "complete" for record in records)
    report = {
        "schema_version": "1.0.0", "source_sha256": source.metadata.source_sha256, "review_required": True,
        "policy": config.model_dump(mode="json"), "input_row_count": len(source.records),
        "duplicate_row_count": len(source.records) - len(rows), "complete_record_count": complete,
        "partial_record_count": len(records) - complete, "emitted_record_count": len(dataset),
        "unresolved_observations": unresolved, "records": records,
    }
    report_json = _canonical(report).encode("utf-8")
    data_json = _canonical(dataset).encode("utf-8")
    if max(len(report_json), len(data_json)) > MAX_INPUT_BYTES:
        raise ValueError("Record assembly outputs exceed 8 MiB. Supply a bounded extract.")
    effective_types: dict[str, ScalarType | None] = {
        "record_id": "string", "record_status": "string", "field_lineage_json": "string",
    }
    effective_types.update(dict.fromkeys((*all_keys, *config.fields)))
    return {"dataset": data_json if dataset else empty_scalar_dataset(effective_types), "report": report_json}


SCIENTIFIC_RECORD_ASSEMBLY_OPERATORS = {
    "scientific_record_assembly": OperatorDefinition(
        "scientific_record_assembly", "1.0.0", ScientificRecordAssemblyPolicy,
        {"observations": ("scientific_dataset",)},
        {"dataset": "scientific_dataset", "report": "scientific_record_assembly_report"}, _assemble,
    ),
}
