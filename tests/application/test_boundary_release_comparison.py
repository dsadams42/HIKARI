from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.inventory.boundaries import BoundaryPolicy, compare_boundary_releases


def _feature(
    code: str, west: float, east: float, *, name: str | None = None,
    parent: str | None = "root", level: int = 1,
) -> dict:
    return {
        "type": "Feature",
        "properties": {"code": code, "label": name or code, "parent": parent, "level": level},
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[west, 0], [east, 0], [east, 1], [west, 1], [west, 0]]],
        },
    }


def _release(path: Path, features: list[dict], **extra: object) -> Path:
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features, **extra}), encoding="utf-8")
    return path


def _policy(**extra: object) -> BoundaryPolicy:
    return BoundaryPolicy.model_validate({
        "baseline_release": "r01", "candidate_release": "r02",
        "id_field": "code", "name_field": "label", "parent_field": "parent", "level_field": "level",
        **extra,
    })


def test_boundary_crosswalk_preserves_change_groups_and_stages_compatible_geojson(tmp_path: Path) -> None:
    baseline = _release(tmp_path / "baseline.geojson", [
        _feature("root", 0, 20, parent=None, level=0),
        _feature("rename", 0, 1, name="Original"),
        _feature("split", 2, 4),
        _feature("merge-a", 5, 6), _feature("merge-b", 6, 7),
        _feature("old-id", 8, 9, name="Same district"),
        _feature("ambiguous", 10, 12),
        _feature("removed", 14, 15),
    ])
    candidates = [
        _feature("root", 0, 20, parent=None, level=0),
        _feature("rename", 0, 1, name="Replacement name"),
        _feature("split-a", 2, 3), _feature("split-b", 3, 4),
        _feature("merged", 5, 7),
        _feature("new-id", 8, 9, name="Same district"),
        _feature("match-a", 10, 12), _feature("match-b", 10.25, 11.75),
        _feature("added", 16, 17, parent="missing"),
    ]
    for feature in candidates:
        properties = feature["properties"]
        properties["new_label"] = properties.pop("label")
        properties["irrelevant"] = "Ignore this property"
    candidate = _release(tmp_path / "candidate.geojson", candidates)
    report = compare_boundary_releases(
        baseline, candidate, _policy(candidate_fields={"label": "new_label"}),
    )
    groups = {group.baseline_ids: group for group in report.crosswalk}
    assert groups[("root",)].classification == "unchanged"
    assert groups[("rename",)].classification == "renamed"
    assert groups[("split",)].classification == "split"
    assert groups[("split",)].candidate_ids == ("split-a", "split-b")
    assert len(groups[("split",)].correspondences) == 2
    assert groups[("merge-a", "merge-b")].classification == "merged"
    assert groups[("merge-a", "merge-b")].candidate_ids == ("merged",)
    assert groups[("old-id",)].classification == "modified"
    assert groups[("old-id",)].correspondences[0].identifier_changed is True
    assert groups[("ambiguous",)].classification == "unresolved"
    assert groups[("ambiguous",)].candidate_ids == ("match-a", "match-b")
    assert groups[("removed",)].classification == "removed"
    assert groups[()].classification == "introduced"
    assert any(item.code == "parent_missing" and item.unit_id == "added" for item in report.issues)
    staged = {item["properties"]["code"]: item for item in report.staged_layer["features"]}
    assert staged["rename"]["properties"] == {"code": "rename", "label": "Replacement name", "level": 1, "parent": "root"}
    assert report.baseline.sha256 != report.candidate.sha256
    assert report.approval_state == "review_required"
    assert "population_allocation_weight" not in report.model_dump_json()


def test_stable_identifier_without_spatial_support_stays_unresolved(tmp_path: Path) -> None:
    baseline = _release(tmp_path / "old.geojson", [_feature("one", 1, 2, parent=None)])
    candidate = _release(tmp_path / "new.geojson", [_feature("one", 8, 9, parent=None)])
    report = compare_boundary_releases(baseline, candidate, _policy())
    group = report.crosswalk[0]
    assert group.classification == "unresolved"
    assert group.correspondences[0].shared_identifier
    assert group.correspondences[0].intersection_square_metres == 0


def test_many_to_many_overlap_is_retained_without_area_allocations(tmp_path: Path) -> None:
    baseline = _release(tmp_path / "old.geojson", [
        _feature("west", 0, 1, parent=None), _feature("east", 1, 2, parent=None),
    ])
    south = _feature("south", 0, 2, parent=None)
    south["geometry"]["coordinates"] = [[[0, 0], [2, 0], [2, 0.5], [0, 0.5], [0, 0]]]
    north = _feature("north", 0, 2, parent=None)
    north["geometry"]["coordinates"] = [[[0, 0.5], [2, 0.5], [2, 1], [0, 1], [0, 0.5]]]
    candidate = _release(tmp_path / "new.geojson", [south, north])
    report = compare_boundary_releases(baseline, candidate, _policy())
    group, = report.crosswalk
    assert group.baseline_ids == ("east", "west")
    assert group.candidate_ids == ("north", "south")
    assert group.classification == "unresolved"
    assert len(group.correspondences) == 4
    assert all(edge.candidate_area_fraction == pytest.approx(0.5) for edge in group.correspondences)


def test_parent_cycles_and_invalid_geometry_preserve_unresolved_state(tmp_path: Path) -> None:
    baseline = _release(tmp_path / "old.geojson", [
        _feature("root", 0, 10, parent=None, level=0),
        _feature("a", 0, 1), _feature("b", 1, 2),
    ])
    invalid = _feature("a", 0, 1, parent="b")
    invalid["geometry"]["coordinates"] = [[[0, 0], [1, 1], [0, 1], [1, 0], [0, 0]]]
    candidate = _release(tmp_path / "new.geojson", [
        _feature("root", 0, 10, parent=None, level=0),
        invalid, _feature("b", 1, 2, parent="a"),
    ])
    report = compare_boundary_releases(baseline, candidate, _policy())
    assert {"parent_cycle", "invalid_geometry", "parent_level"} <= {item.code for item in report.issues}
    groups = {group.baseline_ids: group for group in report.crosswalk}
    assert groups[("a",)].classification == "unresolved"
    assert {row["properties"]["code"] for row in report.staged_layer["features"]} == {"root", "b"}


def test_missing_incompatible_and_changed_properties_are_visible(tmp_path: Path) -> None:
    old = _feature("stable", 0, 1, parent=None)
    old["properties"].update({"published_area": 3000, "source_license": "Demo license"})
    new = _feature("stable", 0, 1, parent=None)
    new["properties"].update({"raw_area": "3000"})
    report = compare_boundary_releases(
        _release(tmp_path / "old.geojson", [old]),
        _release(tmp_path / "new.geojson", [new]),
        _policy(candidate_fields={"published_area": "raw_area"}),
    )
    assert report.crosswalk[0].classification == "modified"
    assert report.crosswalk[0].changed_fields == ("published_area", "source_license")
    assert {"field_type", "field_missing"} == {issue.code for issue in report.issues}
    assert report.staged_layer["features"][0]["properties"]["source_license"] is None


def test_boundary_inputs_reject_duplicate_ids_legacy_crs_and_nonpolygon_coordinates(tmp_path: Path) -> None:
    baseline = _release(tmp_path / "old.geojson", [_feature("only", 0, 1, parent=None)])
    candidate = tmp_path / "new.geojson"
    with pytest.raises(ValueError, match="duplicate unit identifier"):
        compare_boundary_releases(
            baseline, _release(candidate, [_feature("a", 0, 1), _feature("a", 1, 2)]), _policy(),
        )
    with pytest.raises(ValueError, match="WGS84"):
        compare_boundary_releases(
            baseline, _release(candidate, [_feature("a", 0, 1)], crs={"name": "untrusted"}), _policy(),
        )
    with pytest.raises(ValueError, match="Polygon or MultiPolygon"):
        feature = _feature("a", 0, 1)
        feature["geometry"] = {"type": "Point", "coordinates": [0, 1]}
        compare_boundary_releases(baseline, _release(candidate, [feature]), _policy())
    with pytest.raises(ValueError, match="2D WGS84"):
        feature = _feature("a", 0, 1)
        feature["geometry"]["coordinates"][0][1] = ["__import__('os')", 0]
        compare_boundary_releases(baseline, _release(candidate, [feature]), _policy())
    with pytest.raises(ValueError, match="antimeridian"):
        compare_boundary_releases(baseline, _release(candidate, [_feature("a", -176, 176)]), _policy())
