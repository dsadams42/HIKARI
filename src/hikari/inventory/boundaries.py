"""Bounded comparison of two operator-supplied vector boundary releases."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pyproj import Transformer
from shapely import STRtree, transform, union_all
from shapely.errors import GEOSException
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from hikari.inventory.tables import read_json


_MAX_FEATURES = 1000
_MAX_VERTICES = 150_000
_MAX_PAIRS = 50_000
_MAX_FIELDS = 256
_ANALYSIS_CRS = "EPSG:6933"
_MAX_LATITUDE = 86
_Label = Annotated[str, Field(min_length=1, max_length=200)]
_Side = Literal["baseline", "candidate"]
_Classification = Literal["unchanged", "renamed", "modified", "split", "merged", "introduced", "removed", "unresolved"]


class BoundaryModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BoundaryPolicy(BoundaryModel):
    """Explicit release identities, output field mappings, and overlap thresholds."""

    baseline_release: _Label
    candidate_release: _Label
    baseline_publication_date: date | None = None
    candidate_publication_date: date | None = None
    baseline_effective_date: date | None = None
    candidate_effective_date: date | None = None
    id_field: _Label
    name_field: _Label | None = None
    parent_field: _Label | None = None
    level_field: _Label | None = None
    level_order: tuple[_Label, ...] = Field(default=(), max_length=24)
    candidate_fields: dict[_Label, _Label] = Field(default_factory=dict, max_length=_MAX_FIELDS)
    overlap_threshold: float = Field(default=0.15, gt=0, le=1)
    minimum_group_coverage: float = Field(default=0.8, gt=0, le=1)
    overlap_tolerance: float = Field(default=0.02, ge=0, le=0.1)

    @model_validator(mode="after")
    def validate_configuration(self) -> BoundaryPolicy:
        fields = [field for field in (self.id_field, self.name_field, self.parent_field, self.level_field) if field]
        if len(fields) != len(set(fields)):
            raise ValueError("ID, name, parent and level fields must be distinct")
        if self.parent_field and not self.level_field:
            raise ValueError("Boundary hierarchy comparison requires explicit parent and level fields")
        if len(self.candidate_fields) != len(set(self.candidate_fields.values())):
            raise ValueError("Candidate field mapping must use distinct source fields")
        if len(self.level_order) != len(set(self.level_order)) or (self.level_order and self.level_field is None):
            raise ValueError("An explicit level order requires a level field and distinct levels")
        if self.overlap_threshold > self.minimum_group_coverage:
            raise ValueError("Pair overlap threshold must not exceed minimum group coverage")
        return self


class BoundaryReleaseReference(BoundaryModel):
    release: str
    publication_date: date | None
    effective_date: date | None
    sha256: str
    feature_count: int


class BoundaryIssue(BoundaryModel):
    release_side: _Side
    unit_id: str
    code: str
    detail: str


class BoundaryCorrespondence(BoundaryModel):
    baseline_id: str
    candidate_id: str
    shared_identifier: bool
    identifier_changed: bool
    name_changed: bool | None
    parent_changed: bool | None
    intersection_square_metres: float | None
    baseline_area_fraction: float | None
    candidate_area_fraction: float | None


class BoundaryChange(BoundaryModel):
    baseline_ids: tuple[str, ...]
    candidate_ids: tuple[str, ...]
    classification: _Classification
    explanation: str
    correspondences: tuple[BoundaryCorrespondence, ...]
    changed_fields: tuple[str, ...] = ()


class BoundaryComparison(BoundaryModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    approval_state: Literal["review_required"] = "review_required"
    baseline: BoundaryReleaseReference
    candidate: BoundaryReleaseReference
    analysis_crs: str = _ANALYSIS_CRS
    policy: BoundaryPolicy
    crosswalk: tuple[BoundaryChange, ...]
    issues: tuple[BoundaryIssue, ...]
    staged_layer: dict[str, Any]


@dataclass(frozen=True)
class _Unit:
    unit_id: str
    properties: dict[str, Any]
    geometry_json: dict[str, Any]
    geometry: BaseGeometry | None
    parent: str | None
    level: str | int | None
    name: str | None


def _issue(side: _Side, unit_id: str, code: str, detail: str) -> BoundaryIssue:
    return BoundaryIssue(release_side=side, unit_id=unit_id, code=code, detail=detail)


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError("Each boundary identifier must be a nonempty string of at most 200 characters")
    return value


def _geometry(raw: Any, forward: Transformer, remaining: int) -> tuple[dict[str, Any], BaseGeometry | None, int]:
    if not isinstance(raw, dict) or raw.get("type") not in ("Polygon", "MultiPolygon"):
        raise ValueError("Boundary features must contain a Polygon or MultiPolygon")
    if "crs" in raw:
        raise ValueError("Boundary geometry must use 2D WGS84 GeoJSON without a CRS override")
    kind = raw["type"]
    coordinates = raw.get("coordinates")
    polygons = [coordinates] if kind == "Polygon" else coordinates
    if not isinstance(polygons, list) or not polygons:
        raise ValueError("Boundary polygon coordinates must contain at least one polygon")
    count = 0
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise ValueError("Boundary polygon coordinates must contain at least one ring")
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < 4 or ring[0] != ring[-1]:
                raise ValueError("Boundary polygon rings require at least four positions and explicit closure")
            count += len(ring)
            if count > remaining:
                raise ValueError("Boundary release exceeds the vertex budget")
            for position in ring:
                if (
                    not isinstance(position, list) or len(position) != 2
                    or type(position[0]) not in (int, float) or type(position[1]) not in (int, float)
                    or not -180 <= position[0] <= 180
                    or not -_MAX_LATITUDE <= position[1] <= _MAX_LATITUDE
                ):
                    raise ValueError("Boundary positions must be 2D WGS84 longitude and latitude within supported bounds")
            if max(position[0] for position in ring) - min(position[0] for position in ring) >= 180:
                raise ValueError("Boundary release contains an unsupported antimeridian-spanning ring")
    geojson = {"type": kind, "coordinates": coordinates}
    original = shape(geojson)
    if original.is_empty or not original.is_valid or original.area <= 0:
        return geojson, None, count
    projected = transform(original, forward.transform, interleaved=False)
    return geojson, projected if projected.is_valid and projected.area > 0 else None, count


def _read_units(
    path: Path, side: _Side, policy: BoundaryPolicy, forward: Transformer,
) -> tuple[dict[str, _Unit], str, list[BoundaryIssue]]:
    payload, digest = read_json(path)
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection" or "crs" in payload:
        raise ValueError("Provide a WGS84 GeoJSON FeatureCollection without a CRS override")
    features = payload.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= _MAX_FEATURES:
        raise ValueError(f"Provide between 1 and {_MAX_FEATURES} boundary features per release")
    units: dict[str, _Unit] = {}
    issues: list[BoundaryIssue] = []
    remaining = _MAX_VERTICES
    for feature in features:
        if not isinstance(feature, dict) or feature.get("type") != "Feature" or "crs" in feature:
            raise ValueError("Boundary releases must contain WGS84 GeoJSON Features")
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise ValueError("Each boundary feature requires an object of properties")
        if side == "candidate":
            original_properties = properties
            properties = {
                key: value for key, value in original_properties.items() if key not in policy.candidate_fields
            }
            properties.update({
                output: original_properties[source] for output, source in policy.candidate_fields.items()
                if source in original_properties
            })
        unit_id = _identifier(properties.get(policy.id_field))
        if unit_id in units:
            raise ValueError(f"{side} release contains a duplicate unit identifier")
        parent = properties.get(policy.parent_field) if policy.parent_field else None
        if parent is not None and (not isinstance(parent, str) or not parent.strip() or len(parent) > 200):
            issues.append(_issue(side, unit_id, "invalid_parent", "Parent reference must be a stable string identifier."))
            parent = None
        level = properties.get(policy.level_field) if policy.level_field else None
        if policy.level_field and (
            (type(level) not in (str, int) or level == "")
            or (policy.level_order and level not in policy.level_order)
        ):
            issues.append(_issue(side, unit_id, "invalid_level", "Configured level is missing or unsupported."))
            level = None
        name = properties.get(policy.name_field) if policy.name_field else None
        if policy.name_field and (not isinstance(name, str) or not name.strip()):
            issues.append(_issue(side, unit_id, "invalid_name", "Configured name field has no usable value."))
            name = None
        geometry_json, geometry, size = _geometry(feature.get("geometry"), forward, remaining)
        remaining -= size
        if geometry is None:
            issues.append(_issue(side, unit_id, "invalid_geometry", "Invalid or zero-area polygon excluded from spatial comparison."))
        units[unit_id] = _Unit(unit_id, properties, geometry_json, geometry, parent, level, name)
    return units, digest, issues


def _hierarchy(
    units: dict[str, _Unit], side: _Side, policy: BoundaryPolicy,
) -> list[BoundaryIssue]:
    issues = []
    levels = {value: rank for rank, value in enumerate(policy.level_order)}
    resolved: set[str] = set()
    for unit in units.values():
        if unit.parent is None:
            continue
        parent = units.get(unit.parent)
        if parent is None:
            issues.append(_issue(side, unit.unit_id, "parent_missing", "Parent identifier is absent from the supplied release."))
            continue
        if policy.level_field and parent.level is not None and unit.level is not None:
            parent_rank = levels.get(str(parent.level), parent.level)
            unit_rank = levels.get(str(unit.level), unit.level)
            if parent.level == unit.level or (
                isinstance(parent_rank, int) and isinstance(unit_rank, int) and parent_rank >= unit_rank
            ):
                issues.append(_issue(side, unit.unit_id, "parent_level", "Parent must be at a higher administrative level."))
        if unit.geometry is not None and parent.geometry is not None:
            matching_area = unit.geometry.intersection(parent.geometry).area
            if 1 - matching_area / unit.geometry.area > policy.overlap_tolerance:
                issues.append(_issue(side, unit.unit_id, "child_outside_parent", "Child area extends beyond the supplied parent."))
        path: set[str] = set()
        pointer = unit
        while pointer.unit_id not in resolved:
            if pointer.unit_id in path:
                for key in sorted(path):
                    issues.append(_issue(side, key, "parent_cycle", "Parent chain enters a cycle."))
                break
            path.add(pointer.unit_id)
            if pointer.parent is None or pointer.parent not in units:
                break
            pointer = units[pointer.parent]
        resolved.update(path)
    return issues


def _fraction(area: float, geometry: BaseGeometry) -> float:
    return min(1.0, max(0.0, area / geometry.area))


def _find_connections(
    old: dict[str, _Unit], new: dict[str, _Unit], overlap_threshold: float, *, level_requested: bool,
) -> dict[tuple[str, str], BoundaryCorrespondence]:
    indexed = [(unit, unit.geometry) for unit in new.values() if unit.geometry is not None]
    tree = STRtree([geometry for _, geometry in indexed])
    edges: dict[tuple[str, str], BoundaryCorrespondence] = {}
    evaluated = 0
    for predecessor in old.values():
        ids = {indexed[int(index)][0].unit_id for index in tree.query(predecessor.geometry)} if predecessor.geometry is not None else set()
        if predecessor.unit_id in new:
            ids.add(predecessor.unit_id)
        evaluated += len(ids)
        if evaluated > _MAX_PAIRS:
            raise ValueError("Boundary comparison exceeds the spatial pair budget; provide a smaller geographic extract")
        for unit_id in sorted(ids):
            successor = new[unit_id]
            shared_id = predecessor.unit_id == successor.unit_id
            same_level = not level_requested or (predecessor.level is not None and predecessor.level == successor.level)
            if not shared_id and not same_level:
                continue
            a, b = predecessor.geometry, successor.geometry
            area = a.intersection(b).area if a is not None and b is not None else None
            old_fraction = _fraction(area, a) if area is not None and a is not None else None
            new_fraction = _fraction(area, b) if area is not None and b is not None else None
            sufficient_overlap = max(old_fraction or 0, new_fraction or 0) >= overlap_threshold
            if shared_id or sufficient_overlap:
                edges[(predecessor.unit_id, successor.unit_id)] = BoundaryCorrespondence(
                    baseline_id=predecessor.unit_id,
                    candidate_id=successor.unit_id,
                    shared_identifier=shared_id,
                    identifier_changed=not shared_id,
                    name_changed=predecessor.name != successor.name if predecessor.name and successor.name else None,
                    parent_changed=predecessor.parent != successor.parent,
                    intersection_square_metres=area,
                    baseline_area_fraction=old_fraction,
                    candidate_area_fraction=new_fraction,
                )
    return edges


def _classification(
    old: list[_Unit], new: list[_Unit], edges: tuple[BoundaryCorrespondence, ...], policy: BoundaryPolicy,
    changed_fields: tuple[str, ...],
) -> tuple[_Classification, str]:
    units = old + new
    if any(unit.geometry is None or (policy.level_field and unit.level is None) for unit in units):
        return "unresolved", "Geometry or configured level is unusable; review the corresponding release issues."
    if not old:
        return "introduced", "No predecessor was located in the supplied baseline under this policy."
    if not new:
        return "removed", "No successor was located in the supplied candidate release under this policy."
    if len({unit.level for unit in units}) > 1:
        return "unresolved", "A shared identifier crosses configured administrative levels."
    if len(old) == len(new) == 1:
        link = edges[0]
        if min(link.baseline_area_fraction or 0, link.candidate_area_fraction or 0) < policy.minimum_group_coverage:
            return "unresolved", "Overlap is insufficient for a one-to-one correspondence."
        a, b = old[0].geometry, new[0].geometry
        geometry_equal = a is not None and b is not None and a.equals(b)
        if geometry_equal and link.shared_identifier and not link.parent_changed:
            if link.name_changed and changed_fields == (policy.name_field,):
                return "renamed", "The name changed while identifier, parent and geometry agree."
            if not changed_fields and (not policy.name_field or link.name_changed is False):
                return "unchanged", "Geometry and comparable baseline properties agree."
        return "modified", "One-to-one overlap supports review of changed identifiers, properties or geometry."
    if len(old) > 1 and len(new) > 1:
        return "unresolved", "Overlapping evidence supports a many-to-many candidate group."
    single, parts = (old[0], new) if len(old) == 1 else (new[0], old)
    assert single.geometry is not None
    part_geometry = [part.geometry for part in parts if part.geometry is not None]
    combined = union_all(part_geometry)
    duplicate_fraction = (sum(shape.area for shape in part_geometry) - combined.area) / combined.area
    single_coverage = _fraction(single.geometry.intersection(combined).area, single.geometry)
    coverages = [link.candidate_area_fraction if len(old) == 1 else link.baseline_area_fraction for link in edges]
    if (
        duplicate_fraction > policy.overlap_tolerance
        or single_coverage < policy.minimum_group_coverage
        or min(value or 0 for value in coverages) < policy.minimum_group_coverage
    ):
        return "unresolved", "Candidate parts overlap or do not cover both sides sufficiently for a split or merge."
    return (
        ("split", "Multiple candidate units jointly cover the prior unit.")
        if len(old) == 1 else ("merged", "Multiple prior units jointly cover the candidate unit.")
    )


def _changed_fields(old: _Unit, new: _Unit) -> tuple[str, ...]:
    return tuple(sorted(
        key for key, value in old.properties.items()
        if key not in new.properties
        or type(value) is not type(new.properties[key])
        or value != new.properties[key]
    ))


def _crosswalk(
    old: dict[str, _Unit], new: dict[str, _Unit], edges: dict[tuple[str, str], BoundaryCorrespondence],
    policy: BoundaryPolicy,
) -> tuple[BoundaryChange, ...]:
    old_links: dict[str, set[str]] = defaultdict(set)
    new_links: dict[str, set[str]] = defaultdict(set)
    for predecessor, successor in edges:
        old_links[predecessor].add(successor)
        new_links[successor].add(predecessor)
    visited_old, visited_new = set(), set()
    result = []
    for start in sorted(old):
        if start in visited_old:
            continue
        predecessors, successors = {start}, set()
        pending = [start]
        while pending:
            for successor in old_links[pending.pop()] - successors:
                successors.add(successor)
                connected = new_links[successor] - predecessors
                predecessors.update(connected)
                pending.extend(connected)
        visited_old.update(predecessors)
        visited_new.update(successors)
        old_ids, new_ids = tuple(sorted(predecessors)), tuple(sorted(successors))
        links = tuple(edges[(key, match)] for key in old_ids for match in sorted(old_links[key]))
        changed = _changed_fields(old[old_ids[0]], new[new_ids[0]]) if len(old_ids) == len(new_ids) == 1 else ()
        kind, explanation = _classification(
            [old[key] for key in old_ids], [new[key] for key in new_ids], links, policy, changed,
        )
        result.append(BoundaryChange(
            baseline_ids=old_ids, candidate_ids=new_ids, classification=kind,
            explanation=explanation, correspondences=links, changed_fields=changed,
        ))
    for key in sorted(new.keys() - visited_new):
        kind, explanation = _classification([], [new[key]], (), policy, ())
        result.append(BoundaryChange(
            baseline_ids=(), candidate_ids=(key,), classification=kind,
            explanation=explanation, correspondences=(),
        ))
    return tuple(result)


def _stage(
    old: dict[str, _Unit], new: dict[str, _Unit],
) -> tuple[dict[str, Any], list[BoundaryIssue]]:
    field_types: dict[str, set[type]] = defaultdict(set)
    for unit in old.values():
        for name, value in unit.properties.items():
            expected = field_types[name]
            if value is not None:
                expected.add(type(value))
    issues = []
    features = []
    for key in sorted(new):
        unit = new[key]
        if unit.geometry is None:
            continue
        properties = {}
        for name, expected in sorted(field_types.items()):
            value = unit.properties.get(name)
            if name not in unit.properties:
                issues.append(_issue("candidate", key, "field_missing", f"Candidate has no value for baseline field {name!r}."))
            elif value is not None and expected and type(value) not in expected:
                issues.append(_issue("candidate", key, "field_type", f"Candidate value differs from the observed baseline type for {name!r}."))
            properties[name] = value
        features.append({"type": "Feature", "properties": properties, "geometry": unit.geometry_json})
    return {"type": "FeatureCollection", "features": features}, issues


def compare_boundary_releases(
    baseline_path: Path, candidate_path: Path, policy: BoundaryPolicy,
) -> BoundaryComparison:
    """Report potential correspondences and compatibility for scientific review."""
    forward = Transformer.from_crs("EPSG:4326", _ANALYSIS_CRS, always_xy=True)
    old, old_digest, old_issues = _read_units(baseline_path, "baseline", policy, forward)
    new, new_digest, new_issues = _read_units(candidate_path, "candidate", policy, forward)
    baseline_fields = {name for unit in old.values() for name in unit.properties}
    if len(baseline_fields) > _MAX_FIELDS:
        raise ValueError(f"Baseline release exceeds the {_MAX_FIELDS}-field staging budget")
    if set(policy.candidate_fields) - baseline_fields:
        raise ValueError("Candidate field mapping targets must belong to the baseline release")
    try:
        edges = _find_connections(old, new, policy.overlap_threshold, level_requested=policy.level_field is not None)
        crosswalk = _crosswalk(old, new, edges, policy)
        hierarchy_issues = [*_hierarchy(old, "baseline", policy), *_hierarchy(new, "candidate", policy)]
    except GEOSException as failure:
        raise ValueError("Boundary comparison could not complete a geometry operation; review the supplied polygons") from failure
    staged_layer, staging_issues = _stage(old, new)
    return BoundaryComparison(
        baseline=BoundaryReleaseReference(
            release=policy.baseline_release, publication_date=policy.baseline_publication_date,
            effective_date=policy.baseline_effective_date,
            sha256=old_digest, feature_count=len(old),
        ),
        candidate=BoundaryReleaseReference(
            release=policy.candidate_release, publication_date=policy.candidate_publication_date,
            effective_date=policy.candidate_effective_date,
            sha256=new_digest, feature_count=len(new),
        ),
        policy=policy,
        crosswalk=crosswalk,
        issues=tuple(sorted(
            [*old_issues, *new_issues, *hierarchy_issues, *staging_issues],
            key=lambda issue: (issue.release_side, issue.unit_id, issue.code, issue.detail),
        )),
        staged_layer=staged_layer,
    )
