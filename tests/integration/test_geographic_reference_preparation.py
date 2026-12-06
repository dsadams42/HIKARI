from __future__ import annotations

import hashlib
import json

import pytest

from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS


def _source(tmp_path, identifiers=("08", "35"), crs=None, source_uri="https://example.org/reference"):
    raw = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"GEOID": identifier, "STUSAB": postal},
                "geometry": {"type": "Polygon", "coordinates": [[[-110, 32], [-105, 32], [-105, 34],
                                                                  [-110, 34], [-110, 32]]]},
            }
            for identifier, postal in zip(identifiers, ("CO", "NM"), strict=True)
        ],
    }
    if crs is not None:
        raw["crs"] = {"type": "name", "properties": {"name": crs}}
    source = tmp_path / "reference.geojson"
    source.write_text(json.dumps(raw), encoding="utf-8")
    report = tmp_path / "acquisition.json"
    report.write_text(json.dumps({
        "access_verified": True,
        "sample_acquired": True,
        "sample_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "source_uri": source_uri,
        "provider": "direct-http",
        "acquisition_mode": "live",
    }), encoding="utf-8")
    return {"sample": source, "acquisition": report}


def _run(tmp_path, inputs, **changes):
    operator = ARTIFACT_OPERATORS["geographic_reference_preparation"]
    config = operator.config_model.model_validate_json(json.dumps({
        "id_field": "GEOID", "property_map": {"code": "STUSAB"},
        "approved_source_uri": "https://example.org/reference",
        "scope_properties": {"country": "Test country", "admin_level": "state"},
        "expected_ids": ["08", "35"], "reference_vintage": "2024",
        "authority_basis": "Published administrative geometry for study display.",
        "reuse_basis": "Public geo test fixture.", **changes,
    }))
    return operator.execute(config, inputs, workspace=tmp_path, provider=None)


def test_maps_bounded_geojson_and_carries_the_exact_acquisition_hash(tmp_path):
    inputs = _source(tmp_path)
    outputs = _run(tmp_path, inputs)
    geography = json.loads(outputs["geography"].content)
    report = json.loads(outputs["report"])
    assert [feature["id"] for feature in geography["features"]] == ["08", "35"]
    assert geography["features"][0]["properties"] == {
        "reference_id": "08", "code": "CO", "country": "Test country", "admin_level": "state",
    }
    assert report["review_required"] and report["features"] == 2
    assert report["source_sha256"] == hashlib.sha256(inputs["sample"].read_bytes()).hexdigest()


@pytest.mark.parametrize(("identifiers", "crs", "expected"), [
    (("08", "08"), None, "duplicate"),
    (("08", "49"), None, "coverage"),
    (("08", "35"), "EPSG:3857", "CRS84"),
])
def test_rejects_duplicate_wrong_coverage_or_projected_reference(tmp_path, identifiers, crs, expected):
    with pytest.raises(ValueError, match=expected):
        _run(tmp_path, _source(tmp_path, identifiers, crs))


def test_rejects_a_reference_different_from_the_received_bytes(tmp_path):
    inputs = _source(tmp_path)
    with inputs["sample"].open("a", encoding="utf-8") as source:
        source.write("\n")
    with pytest.raises(ValueError, match="acquisition receipt"):
        _run(tmp_path, inputs)


def test_rejects_matching_bytes_from_a_different_reference_uri(tmp_path):
    with pytest.raises(ValueError, match="approved source URI"):
        _run(tmp_path, _source(tmp_path, source_uri="https://example.net/old-reference"))


def test_prepares_only_explicitly_authorized_point_reference(tmp_path):
    inputs = _source(tmp_path)
    raw = json.loads(inputs["sample"].read_bytes())
    for feature in raw["features"]:
        feature["geometry"] = {"type": "Point", "coordinates": [-107, 33]}
    inputs["sample"].write_text(json.dumps(raw), encoding="utf-8")
    acquisition = json.loads(inputs["acquisition"].read_bytes())
    acquisition["sample_sha256"] = hashlib.sha256(inputs["sample"].read_bytes()).hexdigest()
    inputs["acquisition"].write_text(json.dumps(acquisition), encoding="utf-8")

    with pytest.raises(ValueError, match="geometry"):
        _run(tmp_path, inputs)
    outputs = _run(tmp_path, inputs, geometry_types=["Point"])
    geography = json.loads(outputs["geography"].content)
    assert [feature["geometry"]["type"] for feature in geography["features"]] == ["Point", "Point"]
    assert json.loads(outputs["report"])["coordinate_count"] == 2
