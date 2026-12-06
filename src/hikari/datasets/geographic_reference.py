"""Resolve dated tabular geographic references against a supplied geographic reference."""

from __future__ import annotations

import json
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, JsonValue, model_validator
from shapely.errors import GEOSException
from shapely.geometry import shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.geojson import (
    DEFAULT_REFERENCE_GEOMETRY_TYPES,
    MAX_COORDINATES,
    ReferenceGeometryType,
    validate_crs84_geometry,
)
from hikari.datasets.parquet import empty_scalar_dataset
from hikari.datasets.profile import DatasetRead, read_dataset
from hikari.inventory.tables import MAX_INPUT_BYTES
from hikari.inventory.workflow_adapters import (
    ArtifactPayload,
    OperatorConfig,
    OperatorDefinition,
)

_CAPABILITY = "geographic_reference_resolution"
_MAX_CANDIDATES = 25
FieldName = Annotated[str, Field(min_length=1, max_length=128)]
Identifier = str | int
Check = Literal["compatible", "conflict", "unknown", "not_assessed"]


class GeographicReferencePolicy(OperatorConfig):
    """Field semantics and the authority for the geometry vintage come from the caller."""

    observation_id_field: FieldName
    observation_grain_field: FieldName
    expected_grain: FieldName
    observation_start_field: FieldName
    observation_end_field: FieldName | None = None
    observation_identifier_field: FieldName | None = None
    reference_id_field: FieldName
    observation_name_field: FieldName | None = None
    reference_name_field: FieldName | None = None
    scope_fields: dict[FieldName, FieldName] = Field(
        default_factory=dict, max_length=8,
        description="Exact observation-to-reference context fields, such as country and parent identifier.",
    )
    reference_vintage: FieldName
    reference_valid_from: date | None = None
    reference_valid_through: date | None = None
    reference_basis: Annotated[str, Field(
        min_length=1, max_length=500,
        description="Evidence citation and rationale for the reference register, grain, and asserted temporal validity.",
    )]
    geometry_types: tuple[ReferenceGeometryType, ...] = Field(
        default=DEFAULT_REFERENCE_GEOMETRY_TYPES, min_length=1, max_length=3,
        description="Geometry types approved for the declared reference purpose and grain.",
    )

    @model_validator(mode="after")
    def validate_matching_policy(self) -> GeographicReferencePolicy:
        if len(set(self.geometry_types)) != len(self.geometry_types):
            raise ValueError("Declared reference geometry types must be distinct.")
        has_names = self.observation_name_field is not None
        if has_names != (self.reference_name_field is not None):
            raise ValueError("Name matching needs both source and reference name fields.")
        if has_names and not self.scope_fields:
            raise ValueError("Name matching needs at least one exact scope field.")
        if not has_names and self.observation_identifier_field is None:
            raise ValueError("Configure identifier matching, scoped name matching, or both.")
        start, end = self.reference_valid_from, self.reference_valid_through
        if (start is None) != (end is None) or (start is not None and end is not None and end < start):
            raise ValueError("Give both dates in the inclusive reference validity window, or leave both unknown.")
        return self


@dataclass(frozen=True)
class _Feature:
    number: int
    identifier: Identifier | None
    name: str | None
    scope: tuple[Identifier | None, ...]
    geometry: dict[str, JsonValue] | None
    geometry_issue: str | None

    @property
    def geometry_status(self) -> str:
        if self.geometry is None:
            return "invalid"
        return "valid_crs84_point" if self.geometry["type"] == "Point" else "valid_crs84_polygon"

    def diagnostics(self, scope_status: Check) -> dict:
        return {
            "reference_id": self.identifier, "reference_feature": self.number,
            "reported_reference_name": self.name, "scope_status": scope_status,
            "geometry_status": self.geometry_status,
            "geometry_issue": self.geometry_issue,
        }


def _token(value: object) -> Identifier | None:
    if (type(value) is str and value.strip()) or (type(value) is int and -(2**63) <= value < 2**63):
        return value
    return None


def _name(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = unicodedata.normalize("NFC", " ".join(value.casefold().split()))
    return normalized or None


def _iso_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _scope(query: tuple[Identifier | None, ...], feature: _Feature) -> Check:
    fields = tuple(zip(query, feature.scope, strict=True))
    if any(left is not None and right is not None and left != right for left, right in fields):
        return "conflict"
    if any(left is None or right is None for left, right in fields):
        return "unknown"
    return "compatible"


def _reference_features(dataset: DatasetRead, policy: GeographicReferencePolicy) -> list[_Feature]:
    if dataset.records and policy.reference_id_field not in dataset.metadata.field_names:
        raise ValueError("The reference layer must supply its declared stable identifier property.")
    features, coordinate_count = [], 0
    for number, (record, geometry) in enumerate(zip(dataset.records, dataset.geometries, strict=True), 1):
        issue = None
        try:
            if geometry is None or geometry.get("type") not in policy.geometry_types:
                raise ValueError("The feature does not use an approved reference geometry type.")
            coordinate_count += validate_crs84_geometry(geometry)
            if coordinate_count > MAX_COORDINATES:
                raise OverflowError("The reference layer exceeds the bounded geometry processing limit.")
            decoded = shape(geometry)
            if decoded.is_empty or not decoded.is_valid or decoded.has_z or decoded.has_m:
                raise ValueError("Use a valid, nonempty, two-dimensional feature without geometry repair.")
        except (AttributeError, IndexError, TypeError, ValueError, GEOSException) as exc:
            issue = str(exc)[:200]
        raw_name = record.get(policy.reference_name_field) if policy.reference_name_field else None
        features.append(_Feature(
            number, _token(record.get(policy.reference_id_field)),
            raw_name if isinstance(raw_name, str) else None,
            tuple(_token(record.get(field)) for field in policy.scope_fields.values()),
            geometry if issue is None else None, issue,
        ))
    if len({type(feature.identifier) for feature in features if feature.identifier is not None}) > 1:
        raise ValueError("The reference identifier property must use one supported scalar type.")
    return features


def _period(row: Mapping[str, JsonValue], policy: GeographicReferencePolicy) -> tuple[Check, str | None]:
    start = _iso_date(row.get(policy.observation_start_field))
    end = _iso_date(row.get(policy.observation_end_field or policy.observation_start_field))
    if start is None or end is None or end < start:
        return "unknown", "unknown_observation_period"
    valid_from, valid_through = policy.reference_valid_from, policy.reference_valid_through
    if valid_from is None or valid_through is None:
        return "unknown", "unknown_reference_validity"
    if start < valid_from or end > valid_through:
        return "conflict", "outside_reference_validity"
    return "compatible", None


def _choose(
    candidates: list[tuple[_Feature, Check]], *, method: str, label: str | None,
    provided_identifier: object, scope: tuple[Identifier | None, ...], id_counts: Counter[Identifier],
) -> tuple[_Feature | None, Check, str, str | None]:
    if not candidates:
        if method == "exact_identifier":
            reason = "invalid_identifier" if _token(provided_identifier) is None else "unknown_identifier"
            return None, "not_assessed", "no_match", reason
        if method == "normalized_name":
            return None, "not_assessed", "no_match", "unknown_name"
        return None, "not_assessed", "unresolved", "missing_identifier_or_name"
    if method == "exact_identifier" and len(candidates) > 1:
        return None, "not_assessed", "ambiguous", "duplicate_reference_identifier"
    possible = [feature for feature, status in candidates if status != "conflict"]
    if not possible:
        return None, "conflict", "conflict", "scope_conflict"
    if None in scope:
        return None, "unknown", "unresolved", "missing_scope"
    if any(status == "unknown" for _, status in candidates):
        return None, "unknown", "unresolved", "incomplete_reference_scope"
    if len(possible) > 1:
        return None, "compatible", "ambiguous", "multiple_candidates"
    feature = possible[0]
    if feature.identifier is None:
        return feature, "compatible", "unresolved", "missing_reference_identifier"
    if id_counts[feature.identifier] > 1:
        return feature, "compatible", "ambiguous", "duplicate_reference_identifier"
    if method == "exact_identifier" and label is not None and _name(feature.name) not in (None, label):
        return feature, "compatible", "conflict", "name_conflict"
    return feature, "compatible", "matched", None


def _bounded_json(value: object) -> bytes:
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, allow_nan=False)
    output = bytearray()
    for chunk in encoder.iterencode(value):
        encoded = chunk.encode("utf-8")
        if len(output) + len(encoded) > MAX_INPUT_BYTES:
            raise ValueError("Geographic resolution outputs exceed 8 MiB. Supply a bounded extract.")
        output.extend(encoded)
    return bytes(output)


def _resolve(
    policy: GeographicReferencePolicy, inputs: Mapping[str, Path], *,
    workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    observations = read_dataset(inputs["observations"])
    reference = read_dataset(inputs["reference"])
    if observations.metadata.format == "geojson" or reference.metadata.format != "geojson":
        raise ValueError("Use a scientific table and a reference GeoJSON FeatureCollection.")
    if reference.metadata.crs != "OGC:CRS84":
        raise ValueError("Supply an OGC:CRS84 reference layer with longitude/latitude axes.")
    if len(observations.records) > 2000 or len(reference.records) > 1000:
        raise ValueError("Supply a bounded extract of at most 2,000 observations and 1,000 reference features.")
    row_ids = [_token(row.get(policy.observation_id_field)) for row in observations.records]
    if None in row_ids or len(set(row_ids)) != len(row_ids) or len({type(value) for value in row_ids}) > 1:
        raise ValueError("Use distinct observation identifiers of one supported scalar type.")

    records = _reference_features(reference, policy)
    by_id, by_name = defaultdict(list), defaultdict(list)
    for feature in records:
        if feature.identifier is not None:
            by_id[feature.identifier].append(feature)
        if label := _name(feature.name):
            by_name[label].append(feature)
    id_counts = Counter(feature.identifier for feature in records if feature.identifier is not None)

    relationships, findings, emitted = [], [], {}
    for number, (row, observation_id) in enumerate(zip(observations.records, row_ids, strict=True), 1):
        identifier = row.get(policy.observation_identifier_field) if policy.observation_identifier_field else None
        label = _name(row.get(policy.observation_name_field)) if policy.observation_name_field else None
        if identifier is not None and identifier != "":
            method, selected = "exact_identifier", by_id.get(_token(identifier), [])
        elif label:
            method, selected = "normalized_name", by_name.get(label, [])
        else:
            method, selected = "none", []
        scope = tuple(_token(row.get(field)) for field in policy.scope_fields)
        candidates = [(feature, _scope(scope, feature)) for feature in selected]
        feature, scope_status, status, reason = _choose(
            candidates, method=method, label=label, provided_identifier=identifier, scope=scope, id_counts=id_counts,
        )
        grain = _token(row.get(policy.observation_grain_field))
        grain_status = "unknown" if grain is None else "compatible" if grain == policy.expected_grain else "conflict"
        temporal_status, temporal_issue = _period(row, policy)
        geometry_status = "not_assessed" if feature is None else feature.geometry_status
        if status == "matched":
            if grain_status == "conflict":
                status, reason = "conflict", "grain_conflict"
            elif grain_status == "unknown":
                status, reason = "unresolved", "missing_grain"
            elif temporal_issue:
                status, reason = "unresolved", temporal_issue
            elif geometry_status == "invalid":
                status, reason = "unresolved", "invalid_reference_geometry"

        supported = feature if status == "matched" else None
        if supported is not None:
            emitted[supported.number] = {
                "type": "Feature", "id": supported.identifier, "geometry": supported.geometry,
                "properties": {"reference_id": supported.identifier, "reference_vintage": policy.reference_vintage,
                               "geographic_grain": policy.expected_grain, "reference_name": supported.name},
            }
        relationship = {
            "observation_id": observation_id, "observation_row": number, "status": status, "method": method,
            "reference_id": supported.identifier if supported else None,
            "reference_feature": supported.number if supported else None,
            "reference_vintage": policy.reference_vintage,
            "relationship": "reported_geographic_support" if supported else None,
            "reason": reason, "scope_status": scope_status, "grain_status": grain_status,
            "temporal_status": temporal_status, "geometry_status": geometry_status,
            "measurement_attribution": "not_assessed",
        }
        relationships.append(relationship)
        # Keep viable alternatives ahead of explicitly conflicting features when bounding the report.
        candidates.sort(key=lambda entry: entry[1] == "conflict")
        findings.append({**relationship, "candidate_count": len(candidates),
                         "candidates": [candidate.diagnostics(check) for candidate, check in candidates[:_MAX_CANDIDATES]]})

    payloads = {
        "geography": {"type": "FeatureCollection", "features": [emitted[number] for number in sorted(emitted)]},
        "report": {
            "schema_version": "1.0.0", "observations_sha256": observations.metadata.source_sha256,
            "reference_sha256": reference.metadata.source_sha256, "crs": reference.metadata.crs,
            "policy": policy.model_dump(mode="json"), "review_required": True,
            "observation_count": len(relationships), "reference_feature_count": len(records),
            "emitted_feature_count": len(emitted), "findings": findings,
            "maximum_reported_alternatives_per_observation": _MAX_CANDIDATES,
            "limitations": [
                "Geographic support follows the supplied register, field mappings, and validity policy.",
                "Scientific attribution, cross-source membership, disclosure, and allocation require separate evidence.",
            ],
        },
    }
    outputs: dict[str, bytes | ArtifactPayload] = {
        port: _bounded_json(value)
        for port, value in payloads.items()
    }
    if relationships:
        outputs["relationships"] = _bounded_json(relationships)
    else:
        outputs["relationships"] = empty_scalar_dataset({
            "observation_id": None, "observation_row": "integer", "reference_id": None,
            "reference_feature": "integer", "reference_vintage": "string", "status": "string", "method": "string",
            "relationship": "string", "reason": "string", "scope_status": "string", "grain_status": "string",
            "temporal_status": "string", "geometry_status": "string", "measurement_attribution": "string",
        })
    return outputs


GEOGRAPHIC_REFERENCE_OPERATORS = {
    _CAPABILITY: OperatorDefinition(
        _CAPABILITY, "1.0.0", GeographicReferencePolicy,
        {"observations": ("scientific_dataset",), "reference": ("geographic_dataset",)},
        {"relationships": "scientific_dataset", "geography": "geographic_dataset", "report": "geographic_resolution_report"},
        _resolve,
    ),
}
