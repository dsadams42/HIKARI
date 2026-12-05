"""Staged field mappings and bounded, conflict-aware dataset integration."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal, Mapping

from pydantic import Field, JsonValue, StrictBool, StrictFloat, StrictInt, StrictStr, StringConstraints, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.parquet import empty_scalar_dataset
from hikari.datasets.profile import read_dataset
from hikari.evidence.models import Observation
from hikari.inventory.tables import read_json
from hikari.inventory.workflow_adapters import ArtifactPayload, OperatorConfig, OperatorDefinition
from hikari.transformations.engine import ScientificRuleEngine
from hikari.transformations.models import DeclarativeRule, RuleOperator


Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class ScientificField(OperatorConfig):
    field: Label
    data_type: Literal["string", "integer", "number", "boolean", "date"]
    definition: Label
    required: bool = True
    nullable: bool | None = None
    unit: Label | None = None


class ScientificSchema(OperatorConfig):
    fields: tuple[ScientificField, ...] = Field(min_length=1, max_length=80)
    primary_key: tuple[Label, ...] = Field(default=(), max_length=16)
    date_intervals: tuple[tuple[Label, Label], ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def unique_fields(self):
        fields = {item.field: item for item in self.fields}
        if len(fields) != len(self.fields):
            raise ValueError("Target field names must be unique.")
        if len(self.primary_key) != len(set(self.primary_key)) or set(self.primary_key) - fields.keys():
            raise ValueError("Primary key fields must be distinct and declared.")
        if any(not fields[name].required or fields[name].nullable or fields[name].data_type not in {"string", "integer"}
               for name in self.primary_key):
            raise ValueError("Primary key fields must be required, nonnullable strings or integers.")
        for start, end in self.date_intervals:
            if start == end or any(name not in fields or fields[name].data_type != "date" for name in (start, end)):
                raise ValueError("Date intervals need distinct declared date fields.")
        return self


class MappingPolicy(OperatorConfig):
    """Propose exact-name correspondences for review."""


class FieldMapping(OperatorConfig):
    source: Label
    target: Label
    scientific_basis: Label
    source_unit: Label | None = None
    transform: Literal["copy", "type_conversion", "unit_conversion", "date_normalization",
                       "categorical_mapping", "text_normalization", "identifier_normalization"] = "copy"
    categories: dict[str, JsonValue] = Field(default_factory=dict, max_length=250)

    @model_validator(mode="after")
    def required_parameters(self):
        if self.transform == "unit_conversion" and not self.source_unit:
            raise ValueError("A unit conversion requires the source unit.")
        if bool(self.categories) != (self.transform == "categorical_mapping"):
            raise ValueError("Category mappings require a nonempty crosswalk.")
        return self


class HarmonizationPolicy(OperatorConfig):
    target_schema: ScientificSchema
    mappings: tuple[FieldMapping, ...] = Field(min_length=1, max_length=80)
    row_filter: dict[Label, StrictStr | StrictInt | StrictFloat | StrictBool] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def validate_mappings(self):
        targets = {item.target for item in self.mappings}
        fields = {item.field: item for item in self.target_schema.fields}
        if len(targets) != len(self.mappings) or targets - fields.keys():
            raise ValueError("Every mapping must have a unique declared target field.")
        if {item.field for item in fields.values() if item.required} - targets:
            raise ValueError("Every required output field must have an explicit mapping.")
        for item in self.mappings:
            unit = fields[item.target].unit
            if item.transform == "unit_conversion" and not unit:
                raise ValueError("A unit conversion requires the target unit.")
            if unit != item.source_unit and item.transform != "unit_conversion":
                raise ValueError("Changing a measurement unit requires an explicit conversion.")
        return self


class IntegrationPolicy(OperatorConfig):
    operation: Literal["append", "left_join"]
    compatibility_basis: Label
    left_keys: tuple[Label, ...] = Field(min_length=1, max_length=8)
    right_keys: tuple[Label, ...] = Field(min_length=1, max_length=8)
    cardinality: Literal["one_to_one", "many_to_one"] = "one_to_one"

    @model_validator(mode="after")
    def matched_keys(self):
        if len(self.left_keys) != len(self.right_keys) or (
            len(set(self.left_keys)) != len(self.left_keys) or len(set(self.right_keys)) != len(self.right_keys)
        ):
            raise ValueError("Join keys must be distinct and aligned on both sides.")
        return self


def _bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()


def _mapping(config: MappingPolicy, inputs: Mapping[str, Path], *, workspace: Path,
             provider: AcquisitionProvider | None) -> dict[str, bytes]:
    profile, profile_hash = read_json(inputs["source_profile"])
    target, schema_hash = read_json(inputs["target_schema"])
    schema = ScientificSchema.model_validate(target)
    metadata = profile.get("metadata") if isinstance(profile, dict) else None
    fields = metadata.get("field_names") if isinstance(metadata, dict) else None
    if not isinstance(fields, list) or not all(isinstance(field, str) for field in fields):
        raise ValueError("The source profile does not declare a field list.")
    interpretations, assessment_hash = [], None
    if "source_semantics" in inputs:
        assessment, assessment_hash = read_json(inputs["source_semantics"])
        if not isinstance(assessment, dict) or assessment.get("profile_sha256") != profile_hash:
            raise ValueError("The semantic assessment must reference the supplied source profile.")
        interpretations = assessment.get("fields", [])
        if not isinstance(interpretations, list):
            raise ValueError("The semantic assessment must contain field interpretations.")
    candidates = []
    for item in schema.fields:
        proposals = {entry["field"]: "matching documented interpretation" for entry in interpretations
                     if isinstance(entry, dict) and isinstance(entry.get("field"), str) and entry["field"] in fields
                     and entry.get("status") == "documented" and entry.get("interpretation") == item.definition}
        if item.field in fields:
            proposals.setdefault(item.field, "exact field name")
        candidates.extend({"source": field, "target": item.field, "basis": basis,
                           "status": "unconfirmed", "scientific_definition": item.definition}
                          for field, basis in sorted(proposals.items()))
    proposed_targets = {candidate["target"] for candidate in candidates}
    return {"mapping": _bytes({"schema_version": "1.0", "source_profile_sha256": profile_hash,
            "target_schema_sha256": schema_hash, "source_semantics_sha256": assessment_hash, "candidates": candidates,
            "unmapped": [item.field for item in schema.fields if item.field not in proposed_targets],
            "review_required": True})}


def _matches(value, data_type: str) -> bool:
    if data_type == "number":
        return type(value) in {int, float} and math.isfinite(value)
    if data_type == "date":
        try:
            return isinstance(value, str) and date.fromisoformat(value).isoformat() == value
        except ValueError:
            return False
    return type(value) is {"string": str, "integer": int, "boolean": bool}[data_type]


def _validate_conversion(source: JsonValue, result: JsonValue, target: ScientificField, *, primary: bool) -> None:
    if target.data_type not in {"integer", "number"}:
        return
    if primary and isinstance(source, str) and source != str(result):
        raise ValueError("numeric conversion would change the spelling of a primary identifier")
    try:
        if Decimal(str(source)) == Decimal(str(result)):
            return
    except InvalidOperation:
        pass
    raise ValueError("type conversion would change the numeric value")


def _harmonize(config: HarmonizationPolicy, inputs: Mapping[str, Path], *, workspace: Path,
               provider: AcquisitionProvider | None) -> dict[str, bytes | ArtifactPayload]:
    dataset = read_dataset(inputs["dataset"])
    if dataset.metadata.format == "geojson":
        raise ValueError("Use a geographic workflow when geometries must be preserved.")
    if dataset.metadata.field_names and config.row_filter.keys() - set(dataset.metadata.field_names):
        raise ValueError("One or more declared row filter fields are absent from the source dataset.")
    targets = {item.field: item for item in config.target_schema.fields}
    engine = ScientificRuleEngine()
    rules = {}
    for mapping in config.mappings:
        if mapping.transform == "copy":
            continue
        schema = targets[mapping.target]
        rules[mapping.target] = DeclarativeRule(
            rule_id=f"field-{len(rules)+1}", version="1.0.0", operator=RuleOperator(mapping.transform),
            input_observation_ids=("source",), output_attribute_id=mapping.target, output_unit=schema.unit,
            parameters={"target_type": schema.data_type, "mapping": mapping.categories}, assumptions=(mapping.scientific_basis,),
        )
    candidates, unresolved, excluded = [], [], []
    for index, source in enumerate(dataset.records, start=1):
        if any(type(source.get(field)) is not type(value) or source[field] != value
               for field, value in config.row_filter.items()):
            excluded.append(index)
            continue
        record, problems = {}, []
        for mapping in config.mappings:
            value = source.get(mapping.source)
            target = targets[mapping.target]
            if mapping.source in source and value is None and target.nullable is True:
                record[target.field] = None
                continue
            if value is None or value == "":
                if mapping.source in source and value is None and target.nullable is False:
                    problems.append({"field": target.field, "reason": "source value is null in a nonnullable field"})
                elif target.required:
                    problems.append({"field": target.field, "reason": "required source value missing"})
                continue
            try:
                if rule := rules.get(target.field):
                    raw = value
                    if mapping.transform == "unit_conversion" and isinstance(raw, str):
                        raw = float(raw)
                    inp = Observation(observation_id="source", entity_id="row", attribute_id=mapping.source,
                                      value=raw, unit=mapping.source_unit)
                    result = engine.execute(rule, {"source": inp}, output_observation_id="target")
                    value = result.output_observation.value if result.output_observation is not None else None
                    if mapping.transform == "type_conversion":
                        _validate_conversion(raw, value, target, primary=target.field in config.target_schema.primary_key)
                if not _matches(value, target.data_type):
                    raise ValueError("transformed value disagrees with the target type")
                if target.field in config.target_schema.primary_key and isinstance(value, str) and not value.strip():
                    raise ValueError("a primary identifier cannot consist of whitespace")
            except (ValueError, OverflowError) as exc:
                problems.append({"field": target.field, "reason": str(exc)})
                continue
            record[target.field] = value
        for start, end in config.target_schema.date_intervals:
            if record.get(start) is not None and record.get(end) is not None and record[start] > record[end]:
                problems.append({"field": end, "reason": f"interval end date precedes {start}"})
        if problems:
            unresolved.append({"source_row": index, "problems": problems})
        else:
            key = tuple(record[name] for name in config.target_schema.primary_key) or None
            candidates.append((index, record, key))
    counts = Counter(key for _, _, key in candidates if key is not None)
    rows, lineage = [], []
    for index, record, key in candidates:
        if key is not None and counts[key] > 1:
            unresolved.append({"source_row": index, "problems": [{"reason": "duplicate primary key"}]})
        else:
            lineage.append({"output_row": len(rows) + 1, "source_row": index})
            rows.append(record)
    staged = _bytes(rows) if rows else empty_scalar_dataset({
        name: "string" if item.data_type == "date" else item.data_type for name, item in targets.items()
    })
    report = {
        "input_sha256": dataset.metadata.source_sha256, "input_rows": len(dataset.records), "staged_rows": len(rows),
        "unmapped_source_fields": sorted(set(dataset.metadata.field_names) - {item.source for item in config.mappings}),
        "lineage": lineage, "unresolved": sorted(unresolved, key=lambda issue: issue["source_row"]), "review_required": True,
    }
    if config.row_filter:
        report["excluded_source_rows"] = excluded
    return {"dataset": staged, "report": _bytes(report)}


def _integrate(config: IntegrationPolicy, inputs: Mapping[str, Path], *, workspace: Path,
               provider: AcquisitionProvider | None) -> dict[str, bytes]:
    left, right = read_dataset(inputs["left"]), read_dataset(inputs["right"])
    if any(snapshot.metadata.format == "geojson" for snapshot in (left, right)):
        raise ValueError("Use a geometry-preserving operator for geographic datasets.")
    for data, names in ((left, config.left_keys), (right, config.right_keys)):
        if set(names) - set(data.metadata.field_names):
            raise ValueError("One or more declared keys are absent from the input schema.")

    def keys(rows, fields):
        return [tuple(_bytes(row[field]) for field in fields)
                if all(type(row.get(field)) in {str, int, float, bool} and row[field] != "" for field in fields)
                else None for row in rows]

    left_keys, right_keys = keys(left.records, config.left_keys), keys(right.records, config.right_keys)
    left_counts, right_counts = Counter(left_keys), Counter(right_keys)
    duplicate_keys = {key for key in right_counts if key is not None and right_counts[key] > 1}
    if config.cardinality == "one_to_one" or config.operation == "append":
        duplicate_keys.update(key for key in left_counts if key is not None and left_counts[key] > 1)
    right_by_key = {key: (index, row) for index, (key, row) in enumerate(zip(right_keys, right.records, strict=True), 1)
                    if key is not None and key not in duplicate_keys}
    output, provenance, issues, used = [], [], [], set()
    if config.operation == "append" and (config.left_keys != config.right_keys or
            set(left.metadata.field_names) != set(right.metadata.field_names)):
        raise ValueError("Append requires compatible field and key names.")
    for index, (key, row) in enumerate(zip(left_keys, left.records, strict=True), 1):
        candidate = dict(row)
        match = right_by_key.get(key)
        if key is None or key in duplicate_keys:
            issues.append({"left_row": index, "reason": "missing or nonunique key"})
        elif match and config.operation == "left_join":
            right_index, attrs = match
            used.add(right_index)
            for field, value in attrs.items():
                if field in config.right_keys:
                    continue
                if field in candidate and candidate[field] is not None and value is not None and _bytes(candidate[field]) != _bytes(value):
                    issues.append({"left_row": index, "right_row": right_index, "field": field,
                                   "reason": "conflict", "left": candidate[field], "right": value})
                elif candidate.get(field) is None:
                    candidate[field] = value
        elif config.operation == "left_join":
            issues.append({"left_row": index, "reason": "unmatched"})
        provenance.append({"left_row": index, "right_row": match[0] if match and config.operation == "left_join" else None})
        output.append(candidate)
    for index, (key, row) in enumerate(zip(right_keys, right.records, strict=True), 1):
        if config.operation == "append" and key is not None and key not in left_counts and key not in duplicate_keys:
            output.append(row)
            provenance.append({"left_row": None, "right_row": index})
        elif index not in used:
            issues.append({"right_row": index, "reason": "duplicate or missing key" if config.operation == "append" else "unmatched or ambiguous"})
    return {"dataset": _bytes(output), "report": _bytes({
        "left_sha256": left.metadata.source_sha256, "right_sha256": right.metadata.source_sha256,
        "output_rows": len(output), "row_lineage": provenance, "unresolved": issues, "review_required": True,
    })}


DATASET_HARMONIZATION_OPERATORS = {
    "schema_mapping": OperatorDefinition("schema_mapping", "1.0.0", MappingPolicy,
        {"source_profile": ("dataset_profile",), "target_schema": ("scientific_schema",),
         "source_semantics": ("dataset_semantic_assessment",)}, {"mapping": "schema_mapping"}, _mapping,
        optional_inputs=frozenset({"source_semantics"})),
    "dataset_harmonization": OperatorDefinition("dataset_harmonization", "1.0.0", HarmonizationPolicy,
        {"dataset": ("scientific_dataset",)}, {"dataset": "scientific_dataset", "report": "harmonization_report"}, _harmonize),
    "dataset_integration": OperatorDefinition("dataset_integration", "1.0.0", IntegrationPolicy,
        {"left": ("scientific_dataset",), "right": ("scientific_dataset",)},
        {"dataset": "scientific_dataset", "report": "integration_report"}, _integrate),
}
