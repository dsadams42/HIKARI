import hashlib
import json

import pytest

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.models import ProjectPackage
from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS
from hikari.workflow.models import WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactRef, ArtifactScope

CAPABILITY = "geographic_reference_resolution"
POLICY = {
    "observation_id_field": "reading_id", "observation_grain_field": "grain", "expected_grain": "district",
    "observation_start_field": "begins", "observation_end_field": "ends",
    "observation_identifier_field": "reported_code", "reference_id_field": "code",
    "observation_name_field": "reported_name", "reference_name_field": "designation",
    "scope_fields": {"country": "nation", "parent": "province"},
    "reference_vintage": "register-2024", "reference_valid_from": "2024-01-01",
    "reference_valid_through": "2024-12-31", "reference_basis": "Test register documents official district reporting units.",
}


def reading(**overrides):
    return {"reading_id": "r-1", "reported_name": "São Bento", "country": "AA", "parent": "North",
            "grain": "district", "begins": "2024-02-01", "ends": "2024-02-15", "concentration": 17.5, **overrides}


def reference(code, parent, *, west=2, name="São Bento", **overrides):
    geometry = {"type": "Polygon", "coordinates": [
        [[west, 38], [west + 1, 38], [west + 1, 39], [west, 39], [west, 38]],
    ]}
    return {"type": "Feature", "properties": {"code": code, "designation": name, "nation": "AA",
                                            "province": parent}, "geometry": geometry, **overrides}


def layer(*features):
    return {"type": "FeatureCollection", "features": features}


def run(tmp_path, rows, features, **changes):
    operator = ARTIFACT_OPERATORS[CAPABILITY]
    table = tmp_path / "observations.json"
    table.write_text(json.dumps(rows), encoding="utf-8")
    geography = tmp_path / "reference.geojson"
    geography.write_text(json.dumps(layer(*features)), encoding="utf-8")
    output = operator.execute(operator.config_model.model_validate({**POLICY, **changes}),
                              {"observations": table, "reference": geography}, workspace=tmp_path, provider=None)
    report = json.loads(output["report"])
    assert report["reference_sha256"] == hashlib.sha256(geography.read_bytes()).hexdigest()
    assert report["observations_sha256"] == hashlib.sha256(table.read_bytes()).hexdigest()
    return json.loads(output["relationships"]), json.loads(output["geography"]), report


def test_scoped_names_link_exact_unicode_and_geometry_once_without_measurements(tmp_path):
    features = [reference("north", "North"), reference("south", "South", west=3)]
    rows = [reading(reported_name="  SA\u0303O  BENTO "),
            reading(reading_id="r-2", reported_code="north", reported_name=None)]
    relationships, geography, report = run(tmp_path, rows, features)

    assert [(item["observation_id"], item["reference_id"], item["method"]) for item in relationships] == [
        ("r-1", "north", "normalized_name"), ("r-2", "north", "exact_identifier"),
    ]
    assert all(item["status"] == "matched" and item["reference_feature"] == 1 for item in relationships)
    assert all(item["measurement_attribution"] == "not_assessed" for item in relationships)
    assert all("concentration" not in item for item in relationships)
    assert len(geography["features"]) == 1
    assert geography["features"][0]["id"] == "north"
    assert geography["features"][0]["geometry"] == features[0]["geometry"]
    assert geography["features"][0]["properties"]["reference_vintage"] == "register-2024"
    assert "concentration" not in geography["features"][0]["properties"]
    assert report["review_required"] is True


@pytest.mark.parametrize(("changes", "features", "status", "reason", "candidates"), [
    ({"parent": None}, [reference("north", "North")], "unresolved", "missing_scope", ["north"]),
    ({}, [reference("north", "North"), reference("other", None)], "unresolved",
     "incomplete_reference_scope", ["north", "other"]),
    ({}, [reference("north", "North"), reference("other", "North")], "ambiguous",
     "multiple_candidates", ["north", "other"]),
    ({"parent": "Western"}, [reference("north", "North")], "conflict", "scope_conflict", ["north"]),
    ({"reported_code": "unknown"}, [reference("north", "North")], "no_match", "unknown_identifier", []),
    ({"reported_code": 1}, [reference("01", "North")], "no_match", "unknown_identifier", []),
    ({"reported_code": "north"}, [reference("north", "North"), reference("north", "South")],
     "ambiguous", "duplicate_reference_identifier", ["north", "north"]),
    ({"reported_code": "north", "reported_name": "Other"}, [reference("north", "North")],
     "conflict", "name_conflict", ["north"]),
    ({"grain": None}, [reference("north", "North")], "unresolved", "missing_grain", ["north"]),
    ({"grain": "regional-group"}, [reference("north", "North")], "conflict", "grain_conflict", ["north"]),
    ({"ends": "2025-01-01"}, [reference("north", "North")], "unresolved", "outside_reference_validity", ["north"]),
    ({"begins": "20240201"}, [reference("north", "North")], "unresolved", "unknown_observation_period", ["north"]),
    ({}, [reference("north", "North", geometry=None)], "unresolved", "invalid_reference_geometry", ["north"]),
    ({"reported_name": "Sao Bento"}, [reference("north", "North")], "no_match", "unknown_name", []),
])
def test_resolution_retains_unmatched_or_ambiguous_references(
    tmp_path, changes, features, status, reason, candidates,
):
    relationships, geography, report = run(tmp_path, [reading(**changes)], features)
    relation, = relationships
    assert (relation["status"], relation["reason"]) == (status, reason)
    assert relation["reference_id"] is None
    assert relation["measurement_attribution"] == "not_assessed"
    assert [candidate["reference_id"] for candidate in report["findings"][0]["candidates"]] == candidates
    assert geography["features"] == []


def test_unknown_reference_period_keeps_the_candidate_without_geometry(tmp_path):
    relationships, geography, report = run(
        tmp_path, [reading()], [reference("north", "North")],
        reference_valid_from=None, reference_valid_through=None,
    )
    assert relationships[0]["reason"] == "unknown_reference_validity"
    assert report["findings"][0]["candidates"][0]["reference_id"] == "north"
    assert geography["features"] == []



def test_point_policy_keeps_distinct_matched_features_and_withholds_out_of_period_links(tmp_path):
    point = {"type": "Point", "coordinates": [2.5, 38.5]}
    features = [reference("north", "North", geometry=point), reference("south", "South", west=3)]
    rows = [
        reading(reported_code="north"),
        reading(reading_id="r-2", reported_code="south", parent="South"),
        reading(reading_id="r-3", reported_code="north", ends="2025-03-01"),
    ]

    old_links, old_geography, _ = run(tmp_path, rows, features)
    assert old_links[0]["reason"] == "invalid_reference_geometry"
    assert [item["id"] for item in old_geography["features"]] == ["south"]

    links, geography, report = run(tmp_path, rows, features, geometry_types=["Point", "Polygon", "MultiPolygon"])
    assert [(row["reference_id"], row["geometry_status"], row["reason"]) for row in links] == [
        ("north", "valid_crs84_point", None),
        ("south", "valid_crs84_polygon", None),
        (None, "valid_crs84_point", "outside_reference_validity"),
    ]
    assert [item["id"] for item in geography["features"]] == ["north", "south"]
    assert geography["features"][0]["geometry"] == point
    assert report["findings"][0]["candidates"][0]["geometry_status"] == "valid_crs84_point"


def test_oversized_relationship_report_stops_before_whole_artifact_encoding(tmp_path, monkeypatch):
    from hikari.datasets import geographic_reference

    dumps = json.dumps

    def refuse_whole_report(value, *args, **kwargs):
        if isinstance(value, dict) and "findings" in value:
            pytest.fail("Bulk serialization materialized a repeated-candidate report before checking its output budget.")
        return dumps(value, *args, **kwargs)

    monkeypatch.setattr(geographic_reference, "MAX_INPUT_BYTES", 1500)
    monkeypatch.setattr(geographic_reference.json, "dumps", refuse_whole_report)
    with pytest.raises(ValueError, match="bounded extract"):
        run(tmp_path, [reading(reading_id=f"r-{number}") for number in range(10)], [reference("north", "North")])


def test_conflicting_observation_id_cannot_create_untraceable_links(tmp_path):
    with pytest.raises(ValueError, match="distinct observation"):
        run(tmp_path, [reading(), reading(concentration=123)], [reference("north", "North")])


@pytest.mark.parametrize(("observations", "matched", "unresolved"), [
    ([reading(), reading(reading_id="r-2", parent="Elsewhere")], 1, 1),
    ([reading(grain="multi-district aggregate")], 0, 1),
    ([], 0, 0),
])
def test_reference_resolution_compiles_to_related_parquet_drafts(tmp_path, observations, matched, unresolved):
    def bind(source, port):
        return {"source": source, "port": port}

    def step(operation, capability, bindings, config=None):
        return {"operation_id": operation, "capability_id": capability, "bindings": bindings,
                "configuration": config or {}}

    steps = [
        step("resolve", CAPABILITY, {"observations": bind("input", "measurements"),
                                    "reference": bind("input", "boundary")}, POLICY),
        step("spatial-file", "geoparquet_export", {"dataset": bind("resolve", "geography")},
             {"field_types": {"reference_id": "string"}}),
        step("link-file", "parquet_export", {"dataset": bind("resolve", "relationships")},
             {"field_types": {"reference_id": "string", "observation_id": "string"}}),
        step("inspect", "artifact_readback", {"dataset": bind("link-file", "dataset"),
                                             "related_dataset": bind("spatial-file", "dataset")}, {
            "products": {
                "dataset": {"format": "parquet", "primary_key": ["observation_id"], "relations": {
                    "support": {"fields": ["reference_id"], "target": "related_dataset", "nullable": True},
                }},
                "related_dataset": {"format": "geoparquet", "primary_key": ["reference_id"], "crs": "OGC:CRS84"},
            },
        }),
    ]
    capabilities = [item["capability_id"] for item in steps]
    task = ScientificTask(task_id="monitoring-regions", objective="Ground district air quality measurements.", parameters={})
    package = ProjectPackage.model_validate({
        "project_id": "monitoring-districts", "package_version": "1.0.0", "name": "District air quality",
        "objective": task.objective, "required_capabilities": capabilities, "ontology": {},
        "output_schema": {"type": "object"},
        "agents": [{"agent_id": "study", "purpose": "Resolve districts", "instructions": "Use the approved reference.",
                    "capabilities": capabilities, "completion_criteria": ["Retain unmatched inputs."]}],
        "extensions": {"artifact_workflow": {
            "version": "1.0", "inputs": {"measurements": "scientific_dataset", "boundary": "geographic_dataset"},
            "steps": steps, "deliverables": {"links": bind("link-file", "dataset"),
                "geography": bind("spatial-file", "dataset"), "readback": bind("inspect", "report"),
                "diagnostics": bind("resolve", "report")},
        }},
    })
    resources = {
        "measurements": ArtifactResource(
            content=json.dumps(observations).encode(),
            media_type="application/json",
        ),
        "boundary": ArtifactResource(content=json.dumps(layer(reference("north", "North"))).encode(),
                                     media_type="application/geo+json"),
    }
    service = ResearchApplication(tmp_path, extraction_backend=MockReasoningBackend({}),
                                  allow_unregistered_experimental=True).artifact_workflows
    result = service.start(package, task, resources, run_id="monitoring", approval=ExecutionApproval.EXPERIMENTAL)
    assert result.state is WorkflowState.REQUIRES_HUMAN_INPUT, {
        key: status.error for key, status in result.operations.items() if status.error}
    assert all(port in result.operations["resolve"].output["artifacts"] for port in ("geography", "relationships", "report"))
    assert result.reasoning_calls == result.tool_calls == 0
    deliverables = service.inspect("monitoring")["deliverables"]
    assert len(deliverables["geography"]["input_ids"]) == 1
    ref = ArtifactRef.model_validate(deliverables["readback"])
    scope = ArtifactScope(project_id=ref.project_id, package_digest=ref.package_digest,
                          task_id=ref.task_id, run_id=ref.run_id)
    report = json.loads(service.store.read(ref.artifact_id, scope=scope))
    assert report["valid"]
    assert report["relations"]["dataset"]["support"]["resolved"] == matched
    assert report["relations"]["dataset"]["support"]["unresolved_null"] == unresolved
