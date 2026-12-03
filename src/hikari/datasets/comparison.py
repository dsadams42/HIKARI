"""Compare two bounded dataset snapshots using operator-declared exact keys."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.profile import DatasetMetadata, DatasetRead, read_dataset
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


_DETAIL_BYTES = 4 * 1024 * 1024
_STATUS_ORDER = ("baseline_only", "candidate_only", "changed", "unchanged", "ambiguous_key", "unkeyed")
Name = Annotated[str, Field(min_length=1, max_length=256)]
Status = Literal["baseline_only", "candidate_only", "changed", "unchanged", "ambiguous_key", "unkeyed"]


class DatasetComparisonConfig(OperatorConfig):
    key_fields: tuple[Name, ...] = Field(min_length=1, max_length=16)
    compare_fields: tuple[Name, ...] = Field(default=(), max_length=2_000)
    max_findings: int = Field(default=100, strict=True, ge=1, le=500)
    baseline_sheet_name: str | None = Field(default=None, min_length=1, max_length=31)
    candidate_sheet_name: str | None = Field(default=None, min_length=1, max_length=31)

    @model_validator(mode="after")
    def distinct_fields(self) -> DatasetComparisonConfig:
        keys = set(self.key_fields)
        compared = set(self.compare_fields)
        if len(keys) != len(self.key_fields) or len(compared) != len(self.compare_fields) or keys & compared:
            raise ValueError("Provide distinct key fields and comparison fields without overlap.")
        return self


class FieldDifference(OperatorConfig):
    field: str
    baseline_present: bool
    baseline_value: JsonValue = None
    candidate_present: bool
    candidate_value: JsonValue = None


class ComparisonFinding(OperatorConfig):
    status: Status
    key: tuple[JsonValue, ...] | None = None
    baseline_record_numbers: tuple[int, ...] = ()
    candidate_record_numbers: tuple[int, ...] = ()
    invalid_key_fields: tuple[str, ...] = ()
    field_differences: tuple[FieldDifference, ...] = ()
    omitted_field_differences: int = 0


class DatasetComparison(OperatorConfig):
    comparison_scope: Literal["supplied_snapshots"] = "supplied_snapshots"
    baseline: DatasetMetadata
    candidate: DatasetMetadata
    key_fields: tuple[str, ...]
    compare_fields: tuple[str, ...]
    added_fields: tuple[str, ...]
    removed_fields: tuple[str, ...]
    counts: dict[Status, int]
    changed_field_counts: dict[str, int]
    findings: tuple[ComparisonFinding, ...]
    omitted_findings: int


def _canonical(value: JsonValue) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _valid_key(value: JsonValue) -> bool:
    return type(value) in {bool, int, float} or isinstance(value, str) and bool(value.strip())


def _index(dataset: DatasetRead, fields: tuple[str, ...]) -> tuple[dict[str, list[int]], dict[int, tuple[str, ...]]]:
    indexed: dict[str, list[int]] = defaultdict(list)
    invalid = {}
    for index, record in enumerate(dataset.records, start=1):
        missing = tuple(field for field in fields if not _valid_key(record.get(field)))
        if missing:
            invalid[index] = missing
        else:
            key = _canonical([record[field] for field in fields])
            indexed[key].append(index)
    return indexed, invalid


def _changes(
    left: dict[str, JsonValue], right: dict[str, JsonValue], fields: tuple[str, ...],
) -> tuple[FieldDifference, ...]:
    differences = []
    for field in fields:
        baseline_value, candidate_value = left.get(field), right.get(field)
        in_baseline, in_candidate = field in left, field in right
        if in_baseline != in_candidate or _canonical(baseline_value) != _canonical(candidate_value):
            differences.append(FieldDifference(
                field=field, baseline_present=in_baseline, baseline_value=baseline_value,
                candidate_present=in_candidate, candidate_value=candidate_value,
            ))
    return tuple(differences)


def _classify(left: tuple[int, ...], right: tuple[int, ...], differences: tuple[FieldDifference, ...]) -> Status:
    if len(left) > 1 or len(right) > 1:
        return "ambiguous_key"
    if not left:
        return "candidate_only"
    if not right:
        return "baseline_only"
    return "changed" if differences else "unchanged"


def compare_datasets(baseline: DatasetRead, candidate: DatasetRead, config: DatasetComparisonConfig) -> DatasetComparison:
    if "geojson" in {baseline.metadata.format, candidate.metadata.format}:
        raise ValueError("Use a geographic comparison operator for GeoJSON releases.")
    baseline_fields = set(baseline.metadata.field_names)
    candidate_fields = set(candidate.metadata.field_names)
    available = baseline_fields | candidate_fields
    keys = set(config.key_fields)
    for label, dataset, known in (("baseline", baseline, baseline_fields), ("candidate", candidate, candidate_fields)):
        if (known or dataset.records) and keys - known:
            raise ValueError(f"Missing {label} key fields: {', '.join(sorted(keys - known))}.")
    if set(config.compare_fields) - available:
        raise ValueError("The comparison fields must belong to at least one dataset.")
    fields = config.compare_fields or tuple(sorted(available - keys))
    left, left_invalid = _index(baseline, config.key_fields)
    right, right_invalid = _index(candidate, config.key_fields)
    counts = Counter(dict.fromkeys(_STATUS_ORDER, 0))
    changed_fields: Counter[str] = Counter()
    findings: list[ComparisonFinding] = []
    remaining_bytes = _DETAIL_BYTES

    def retain(finding: ComparisonFinding) -> None:
        nonlocal remaining_bytes
        if len(findings) == config.max_findings:
            return
        size = len(finding.model_dump_json().encode("utf-8"))
        if size > remaining_bytes and finding.field_differences:
            finding = finding.model_copy(update={
                "omitted_field_differences": len(finding.field_differences), "field_differences": (),
            })
            size = len(finding.model_dump_json().encode("utf-8"))
        if size <= remaining_bytes:
            findings.append(finding)
            remaining_bytes -= size

    for encoded in sorted(left.keys() | right.keys()):
        left_rows = tuple(left.get(encoded, ()))
        right_rows = tuple(right.get(encoded, ()))
        differences = ()
        if len(left_rows) == len(right_rows) == 1:
            differences = _changes(baseline.records[left_rows[0] - 1], candidate.records[right_rows[0] - 1], fields)
            changed_fields.update(item.field for item in differences)
        status = _classify(left_rows, right_rows, differences)
        counts[status] += 1
        if status != "unchanged" and len(findings) < config.max_findings:
            retain(ComparisonFinding(
                status=status, key=tuple(json.loads(encoded)), baseline_record_numbers=left_rows,
                candidate_record_numbers=right_rows, field_differences=differences,
            ))
    counts["unkeyed"] = len(left_invalid) + len(right_invalid)
    for index, invalid in left_invalid.items():
        retain(ComparisonFinding(status="unkeyed", baseline_record_numbers=(index,), invalid_key_fields=invalid))
    for index, invalid in right_invalid.items():
        retain(ComparisonFinding(status="unkeyed", candidate_record_numbers=(index,), invalid_key_fields=invalid))

    return DatasetComparison(
        baseline=baseline.metadata, candidate=candidate.metadata, key_fields=config.key_fields, compare_fields=fields,
        added_fields=tuple(sorted(candidate_fields - baseline_fields)), removed_fields=tuple(sorted(baseline_fields - candidate_fields)),
        counts=dict(counts), changed_field_counts=dict(sorted(changed_fields.items())), findings=tuple(findings),
        omitted_findings=sum(counts.values()) - counts["unchanged"] - len(findings),
    )


def _compare_operator(
    config: DatasetComparisonConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    baseline = read_dataset(inputs["baseline"], sheet_name=config.baseline_sheet_name)
    candidate = read_dataset(inputs["candidate"], sheet_name=config.candidate_sheet_name)
    report = compare_datasets(baseline, candidate, config)
    return {"report": _canonical(report.model_dump(mode="json")).encode("utf-8")}


DATASET_COMPARISON_OPERATORS = MappingProxyType({
    "dataset_comparison": OperatorDefinition(
        "dataset_comparison", "1.0.0", DatasetComparisonConfig,
        {"baseline": ("scientific_dataset",), "candidate": ("scientific_dataset",)},
        {"report": "dataset_comparison_report"}, _compare_operator,
    ),
})
