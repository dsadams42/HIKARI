"""Aggregate bounded datasets under an explicit scientific method."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import DatasetMetadata, DatasetRead, read_dataset
from hikari.inventory.tables import MAX_INPUT_BYTES
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


_MAX_GROUPS = 512
_DECIMAL = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", flags=re.ASCII)
FieldName = Annotated[str, Field(min_length=1, max_length=256)]
Definition = Annotated[str, Field(min_length=1, max_length=1_000)]
Method = Literal["sum", "count", "mean", "weighted_mean", "pooled_ratio"]


class MeasureBinding(OperatorConfig):
    value_field: FieldName
    quantity_field: FieldName
    quantity: Definition
    unit_field: FieldName
    unit: Definition
    definition_field: FieldName
    definition: Definition

    @property
    def fields(self) -> tuple[str, ...]:
        return self.value_field, self.quantity_field, self.unit_field, self.definition_field


class ScientificAggregationConfig(OperatorConfig):
    operation: Method
    measure: MeasureBinding
    scientific_rationale: Definition
    group_fields: tuple[FieldName, ...] = Field(max_length=16)
    member_key_fields: tuple[FieldName, ...] = Field(min_length=1, max_length=16)
    compatibility_fields: tuple[FieldName, ...] = Field(default=(), max_length=16)
    dependence_key_fields: tuple[FieldName, ...] = Field(default=(), max_length=16)
    missing_policy: Literal["abstain", "omit"] = "abstain"
    disjoint_members_declared: bool = Field(default=False, strict=True)
    weight: MeasureBinding | None = None
    denominator: MeasureBinding | None = None
    output_precision: int = Field(default=34, ge=1, le=100, strict=True)
    sheet_name: str | None = Field(default=None, min_length=1, max_length=31)

    @model_validator(mode="after")
    def require_consistent_method(self) -> ScientificAggregationConfig:
        for fields in (self.group_fields, self.member_key_fields, self.compatibility_fields, self.dependence_key_fields):
            if len(fields) != len(set(fields)):
                raise ValueError("Grouping, identity, compatibility, and dependence fields must each be distinct.")
        if not self.scientific_rationale.strip():
            raise ValueError("Record the scientific rationale for the proposed method.")
        if (self.weight is not None) != (self.operation == "weighted_mean"):
            raise ValueError("A weight measure is required only for a weighted mean.")
        if (self.denominator is not None) != (self.operation == "pooled_ratio"):
            raise ValueError("A denominator measure is required only for a pooled ratio.")
        if self.denominator is not None and self.denominator.unit != self.measure.unit:
            raise ValueError("A pooled proportion requires equal numerator and denominator units.")
        return self


class ExcludedRecord(OperatorConfig):
    record_number: int
    reason: str


class AggregationGroup(OperatorConfig):
    group: dict[str, JsonValue]
    status: Literal["calculated", "abstained"]
    unit: str
    value: str | None = None
    exact_result: str | None = None
    rounding_applied: bool = False
    numerator: str | None = None
    denominator: str | None = None
    record_numbers: tuple[int, ...]
    included_record_numbers: tuple[int, ...] = ()
    duplicate_record_numbers: tuple[int, ...] = ()
    dependent_record_numbers: tuple[int, ...] = ()
    excluded_records: tuple[ExcludedRecord, ...] = ()
    reasons: tuple[str, ...] = ()


class ScientificAggregation(OperatorConfig):
    source: DatasetMetadata
    methodology: ScientificAggregationConfig
    formula: str
    groups: tuple[AggregationGroup, ...]
    unassigned_group_records: tuple[ExcludedRecord, ...] = ()
    interpretation: Literal["supplied_records"] = "supplied_records"


_FORMULAS = {
    "sum": "sum(values)",
    "count": "count(eligible_records)",
    "mean": "sum(values) / count(eligible_records)",
    "weighted_mean": "sum(value × weight) / sum(weights)",
    "pooled_ratio": "sum(numerators) / sum(denominators)",
}


def _canonical(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _missing(value: JsonValue) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def _key(record: Mapping[str, JsonValue], fields: tuple[str, ...]) -> str | None:
    values = [record.get(field) for field in fields]
    if any(_missing(value) or type(value) not in {str, bool, int, float} for value in values):
        return None
    return _canonical(values)


def _number(value: JsonValue) -> Fraction | None:
    if type(value) not in {int, float, str}:
        return None
    text = str(value).strip()
    if len(text) > 128 or _DECIMAL.fullmatch(text) is None:
        return None
    try:
        decimal = Decimal(text)
    except InvalidOperation:
        return None
    if not decimal.is_finite() or abs(decimal.as_tuple().exponent) > 300 or abs(decimal.adjusted()) > 300:
        return None
    return Fraction(decimal)


def _measure(row: Mapping[str, JsonValue], contract: MeasureBinding) -> tuple[Fraction | None, str | None, bool]:
    for field, expected in (
        (contract.quantity_field, contract.quantity), (contract.unit_field, contract.unit),
        (contract.definition_field, contract.definition),
    ):
        supplied = row.get(field)
        if not _missing(supplied) and supplied != expected:
            return None, f"Scientific measure tag differs from the declared {field}.", False
    absent = [name for name in contract.fields if _missing(row.get(name))]
    if absent:
        return None, "Missing measure fields: " + ", ".join(absent), True
    value = _number(row[contract.value_field])
    if value is None:
        return None, f"Field {contract.value_field} is outside the accepted decimal representation.", False
    return value, None, False


def _repeated_indices(dataset: DatasetRead, fields: tuple[str, ...]) -> set[int]:
    if not fields:
        return set()
    groups: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(dataset.records, start=1):
        if (key := _key(row, fields)) is not None:
            groups[key].append(index)
    return {index for records in groups.values() if len(records) > 1 for index in records}


def _operands(
    dataset: DatasetRead, config: ScientificAggregationConfig, indices: list[int],
) -> tuple[list[tuple[int, Fraction, Fraction]], list[ExcludedRecord], list[str]]:
    eligible = []
    exclusions = []
    reasons: set[str] = set()
    contexts = set()
    auxiliary = config.weight or config.denominator
    for index in indices:
        row = dataset.records[index - 1]
        member = _key(row, config.member_key_fields)
        dependence = _key(row, config.dependence_key_fields)
        context = _key(row, config.compatibility_fields)
        if member is None or dependence is None or context is None:
            exclusions.append(ExcludedRecord(record_number=index, reason="Missing or invalid identity, dependence, or compatibility keys."))
            if config.missing_policy == "abstain":
                reasons.add("Required member metadata is incomplete.")
            continue
        value, error, missing = _measure(row, config.measure)
        factor = Fraction(1)
        if error is None and auxiliary is not None:
            factor, error, missing = _measure(row, auxiliary)
        if error is not None:
            exclusions.append(ExcludedRecord(record_number=index, reason=error))
            if not missing or config.missing_policy == "abstain":
                reasons.add(error)
            continue
        assert value is not None and factor is not None
        if (config.operation == "weighted_mean" and factor < 0) or (
            config.operation == "pooled_ratio" and not 0 <= value <= factor
        ):
            reason = "Weight is negative or numerator is outside its declared denominator."
            exclusions.append(ExcludedRecord(record_number=index, reason=reason))
            reasons.add(reason)
            continue
        contexts.add(context)
        eligible.append((index, value, factor))
    if len(contexts) > 1:
        reasons.add("Scientific compatibility fields differ within this group.")
    return eligible, exclusions, sorted(reasons)


def _formula(method: Method, records: list[tuple[int, Fraction, Fraction]]) -> tuple[Fraction, Fraction]:
    if method == "count":
        return Fraction(len(records)), Fraction(1)
    if method == "weighted_mean":
        return (sum((value * weight for _, value, weight in records), Fraction(0)),
                sum((weight for _, _, weight in records), Fraction(0)))
    numerator = sum((value for _, value, _ in records), Fraction(0))
    if method == "pooled_ratio":
        return numerator, sum((value for _, _, value in records), Fraction(0))
    return numerator, Fraction(len(records) if method == "mean" else 1)


def _aggregate_group(
    dataset: DatasetRead, config: ScientificAggregationConfig, group: dict[str, JsonValue], indices: list[int],
    duplicates: set[int], dependents: set[int], *, missing_group_keys: bool,
) -> AggregationGroup:
    eligible, exclusions, reasons = _operands(dataset, config, indices)
    duplicate_rows = tuple(index for index in indices if index in duplicates)
    dependent_rows = tuple(index for index in indices if index in dependents)
    if duplicate_rows:
        reasons.append("Duplicate member keys require adjudication.")
    if dependent_rows:
        reasons.append("The declared dependence keys identify repeated contributors.")
    if config.operation in {"sum", "pooled_ratio"} and not config.disjoint_members_declared:
        reasons.append("This method requires an explicit declaration of disjoint members.")
    if missing_group_keys and config.missing_policy == "abstain":
        reasons.append("Some input records could not be assigned to groups.")
    if not eligible:
        reasons.append("No records meet the declared measure and identity requirements.")
    unit = "count" if config.operation == "count" else "1" if config.operation == "pooled_ratio" else config.measure.unit
    shared = dict(group=group, unit=unit, record_numbers=tuple(indices), duplicate_record_numbers=duplicate_rows,
                  dependent_record_numbers=dependent_rows, excluded_records=tuple(exclusions))
    numerator, denominator = _formula(config.operation, eligible)
    if denominator == 0:
        reasons.append("The aggregate denominator is zero.")
    if reasons:
        return AggregationGroup(status="abstained", reasons=tuple(reasons), **shared)
    exact = numerator / denominator
    with localcontext() as context:
        context.prec = config.output_precision
        rendered = Decimal(exact.numerator) / Decimal(exact.denominator)
    return AggregationGroup(
        status="calculated", numerator=str(numerator), denominator=str(denominator), exact_result=str(exact),
        value=str(rendered), rounding_applied=Fraction(rendered) != exact,
        included_record_numbers=tuple(index for index, _, _ in eligible), **shared,
    )


def aggregate_dataset(dataset: DatasetRead, config: ScientificAggregationConfig) -> ScientificAggregation:
    if dataset.metadata.format == "geojson":
        raise ValueError("Supply an explicitly prepared tabular dataset for scientific aggregation.")
    fields = {*config.measure.fields, *config.group_fields, *config.compatibility_fields,
              *config.dependence_key_fields, *config.member_key_fields}
    for binding in (config.weight, config.denominator):
        if binding is not None:
            fields.update(binding.fields)
    if missing := fields - set(dataset.metadata.field_names):
        raise ValueError(f"Dataset lacks declared aggregation fields: {', '.join(sorted(missing))}.")

    groups: dict[str, list[int]] = defaultdict(list)
    unassigned = []
    for index, record in enumerate(dataset.records, start=1):
        if (group := _key(record, config.group_fields)) is None:
            unassigned.append(ExcludedRecord(record_number=index, reason="Missing or invalid group keys."))
        else:
            groups[group].append(index)
            if len(groups) > _MAX_GROUPS:
                raise ValueError("This operation supports up to 512 groups. Supply a bounded extract.")
    duplicates = _repeated_indices(dataset, config.member_key_fields)
    dependents = _repeated_indices(dataset, config.dependence_key_fields)
    output = tuple(
        _aggregate_group(dataset, config, dict(zip(config.group_fields, json.loads(group), strict=True)),
                         groups[group], duplicates, dependents, missing_group_keys=bool(unassigned))
        for group in sorted(groups)
    )
    return ScientificAggregation(source=dataset.metadata, methodology=config, formula=_FORMULAS[config.operation],
                                 groups=output, unassigned_group_records=tuple(unassigned))


def _aggregate_operator(
    config: ScientificAggregationConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    dataset = read_dataset(inputs["dataset"], sheet_name=config.sheet_name)
    report = aggregate_dataset(dataset, config)
    encoded = _canonical(report.model_dump(mode="json")).encode("utf-8")
    records = [{
        **{f"group.{field}": value for field, value in group.group.items()},
        "status": group.status,
        "value": group.value,
        "exact_result": group.exact_result,
        "unit": group.unit,
        "quantity": config.measure.quantity,
        "definition": config.measure.definition,
        "operation": config.operation,
        "source_sha256": dataset.metadata.source_sha256,
        "included_record_numbers_json": _canonical(list(group.included_record_numbers)),
    } for group in report.groups]
    staged = _canonical(records).encode("utf-8")
    if max(len(encoded), len(staged)) > MAX_INPUT_BYTES:
        raise ValueError("Aggregation outputs exceed 8 MiB. Supply a bounded extract.")
    return {"report": encoded, "dataset": staged}


SCIENTIFIC_AGGREGATION_OPERATORS = MappingProxyType({
    "scientific_aggregation": OperatorDefinition(
        "scientific_aggregation", "1.0.0", ScientificAggregationConfig,
        {"dataset": ("scientific_dataset",)},
        {"report": "scientific_aggregation_report", "dataset": "scientific_dataset"}, _aggregate_operator,
    ),
})
