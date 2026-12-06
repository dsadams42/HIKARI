"""Qualify a byte-preserved public GeoJSON response for scoped reference use."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated

from pydantic import Field, model_validator
from shapely.errors import GEOSException
from shapely.geometry import shape

from hikari.acquisition.base import AcquisitionProvider
from hikari.datasets.geojson import (
    DEFAULT_REFERENCE_GEOMETRY_TYPES,
    MAX_COORDINATES,
    ReferenceGeometryType,
    validate_crs84_geometry,
)
from hikari.datasets.profile import read_dataset
from hikari.inventory.catalog import public_uri_key
from hikari.inventory.tables import MAX_INPUT_BYTES, read_json
from hikari.inventory.workflow_adapters import (
    ArtifactPayload,
    OperatorConfig,
    OperatorDefinition,
)

FieldName = Annotated[str, Field(min_length=1, max_length=128)]
Identifier = Annotated[str, Field(min_length=1, max_length=160)]


class GeographicPreparationPolicy(OperatorConfig):
    approved_source_uri: Annotated[str, Field(min_length=1, max_length=2048)]
    id_field: FieldName
    property_map: dict[FieldName, FieldName] = Field(default_factory=dict, max_length=20)
    scope_properties: dict[FieldName, Identifier] = Field(min_length=1, max_length=8)
    expected_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=250)
    reference_vintage: Identifier
    authority_basis: str = Field(min_length=1, max_length=500)
    reuse_basis: str = Field(min_length=1, max_length=500)
    geometry_types: tuple[ReferenceGeometryType, ...] = Field(
        default=DEFAULT_REFERENCE_GEOMETRY_TYPES, min_length=1, max_length=3,
        description="Geometry types approved for the declared reference purpose and grain.",
    )

    @model_validator(mode="after")
    def validate_projection(self) -> GeographicPreparationPolicy:
        if len(set(self.geometry_types)) != len(self.geometry_types):
            raise ValueError("Declared reference geometry types must be distinct.")
        if public_uri_key(self.approved_source_uri) is None:
            raise ValueError("Declare a credential-free public source URI for the scoped reference.")
        names = (*self.property_map, *self.scope_properties, "reference_id")
        if len(set(names)) != len(names):
            raise ValueError("Use disjoint source property aliases, scope properties, and reference_id.")
        if len(set(self.expected_ids)) != len(self.expected_ids):
            raise ValueError("Requested reference identifiers must be distinct.")
        return self


def _prepare(
    policy: GeographicPreparationPolicy, inputs: Mapping[str, Path], *, workspace: Path,
    provider: AcquisitionProvider | None,
) -> dict[str, bytes | ArtifactPayload]:
    dataset = read_dataset(inputs["sample"])
    receipt, receipt_hash = read_json(inputs["acquisition"])
    if (
        not isinstance(receipt, dict) or receipt.get("access_verified") is not True
        or receipt.get("sample_acquired") is not True
        or receipt.get("sample_sha256") != dataset.metadata.source_sha256
        or not isinstance(receipt.get("source_uri"), str)
        or public_uri_key(receipt["source_uri"]) is None
        or receipt.get("provider") not in {"direct-http", "replay"}
    ):
        raise ValueError("The source bytes must match an approved byte-preserving acquisition receipt.")
    if public_uri_key(receipt["source_uri"]) != public_uri_key(policy.approved_source_uri):
        raise ValueError("The acquisition receipt does not match the approved source URI.")
    if dataset.metadata.format != "geojson" or dataset.metadata.crs != "OGC:CRS84":
        raise ValueError("Request a bounded CRS84 GeoJSON response with longitude/latitude axes.")
    if len(dataset.records) > 250:
        raise ValueError("The geographic response exceeds 250 features.")
    features = []
    identifiers = set()
    coordinates = 0
    for row, geometry in zip(dataset.records, dataset.geometries, strict=True):
        identifier = row.get(policy.id_field)
        if not isinstance(identifier, str) or not identifier.strip():
            raise ValueError("Each feature requires its original nonempty string identifier.")
        if identifier in identifiers:
            raise ValueError("The reference response contains a duplicate identifier.")
        identifiers.add(identifier)
        properties = {alias: row.get(source) for alias, source in policy.property_map.items()}
        if any(value is None or not isinstance(value, (str, int, float, bool)) for value in properties.values()):
            raise ValueError("Every mapped source property must be a present scalar.")
        if geometry is None or geometry.get("type") not in policy.geometry_types:
            raise ValueError("The geographic reference does not use an approved geometry type.")
        coordinates += validate_crs84_geometry(geometry)
        if coordinates > MAX_COORDINATES:
            raise ValueError("The geographic reference exceeds the coordinate budget.")
        try:
            decoded = shape(geometry)
        except (ValueError, TypeError, GEOSException) as exc:
            raise ValueError("The geographic reference contains invalid geometry.") from exc
        if decoded.is_empty or not decoded.is_valid or decoded.has_z or decoded.has_m:
            raise ValueError("The geographic reference contains invalid or non-2D geometry.")
        features.append({
            "type": "Feature", "id": identifier, "geometry": geometry,
            "properties": {"reference_id": identifier, **properties, **policy.scope_properties},
        })
    if identifiers != set(policy.expected_ids):
        raise ValueError("Reference coverage differs from the approved identifier set.")
    output = json.dumps({"type": "FeatureCollection", "features": features}, allow_nan=False, sort_keys=True).encode()
    if len(output) > MAX_INPUT_BYTES:
        raise ValueError("Prepared reference exceeds the geographic byte limit.")
    report = {
        "source_uri": receipt["source_uri"], "source_sha256": dataset.metadata.source_sha256,
        "acquisition_sha256": receipt_hash, "crs": dataset.metadata.crs, "features": len(features),
        "feature_ids": sorted(identifiers), "coordinate_count": coordinates,
        "policy": policy.model_dump(mode="json"), "review_required": True,
        "source_uri_verified_against_policy": True,
        "scope_and_vintage_basis": "operator_declared_pending_scientific_review",
        "scientific_attribution": "not_assessed",
    }
    return {"geography": ArtifactPayload(output, "application/geo+json"),
            "report": json.dumps(report, sort_keys=True).encode()}


GEOGRAPHIC_PREPARATION_OPERATORS = {
    "geographic_reference_preparation": OperatorDefinition(
        "geographic_reference_preparation", "1.0.0", GeographicPreparationPolicy,
        {"sample": ("scientific_dataset",), "acquisition": ("dataset_access_report",)},
        {"geography": "geographic_dataset", "report": "geographic_reference_preparation_report"}, _prepare,
    ),
}
