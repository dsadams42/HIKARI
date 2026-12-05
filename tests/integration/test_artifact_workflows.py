import json

import pytest

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.artifact_runs import ArtifactResource, ArtifactReview
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowState


TASK = ScientificTask(task_id="experiment", objective="Run a bounded scientific study.", parameters={})
PILOT = ExecutionApproval.EXPERIMENTAL
REVIEW = ArtifactReview(accepted=True, actor="synthetic-reviewer", rationale="Verified fixture outputs.")


def json_resource(value, media_type="application/json"):
    return ArtifactResource(content=json.dumps(value).encode(), media_type=media_type)


def binding(source, port):
    return {"source": source, "port": port}


def step(identifier, capability, bindings, configuration=None):
    return {"operation_id": identifier, "capability_id": capability,
            "bindings": bindings, "configuration": configuration or {}}


def package(steps, inputs, deliverables, *, project_id="synthetic-artifacts"):
    capabilities = tuple(dict.fromkeys(item["capability_id"] for item in steps))
    return ProjectPackage.model_validate({
        "project_id": project_id, "package_version": "2.0.0", "name": "Synthetic study", "objective": TASK.objective,
        "required_capabilities": capabilities, "ontology": {}, "output_schema": {"type": "object"},
        "agents": [{"agent_id": "study", "purpose": "Run approved analysis", "instructions": "Use declared policies.",
                    "capabilities": capabilities, "completion_criteria": ["Review the declared deliverables."]}],
        "extensions": {"artifact_workflow": {"version": "1.0", "steps": steps, "inputs": inputs,
                                             "deliverables": deliverables}},
    })


def app(path, respond=None):
    return ResearchApplication(path, extraction_backend=MockReasoningBackend(respond or {}),
                               allow_unregistered_experimental=True)


def test_reviewed_replay_brief_binds_coverage_artifact_and_resumes(tmp_path):
    pkg = package([
        step("plan", "inventory_coverage_planning", {"coverage_summary": binding("input", "counts")}, {"limit": 1}),
        step("brief", "inventory_acquisition_brief", {"plan": binding("plan", "plan")}, {"source_limit": 1}),
    ], {"counts": "coverage_summary"}, {"brief": binding("brief", "brief")})
    counts = ArtifactResource(media_type="text/csv", content=(
        b"dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        b"v1,quill,Quill County,roof material,20,2,0.5\n"
    ))
    uri = "https://public.example/quill-survey"
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"searches": {"roof material Quill County official report": [
        {"uri": uri, "title": "Quill County roof material survey"},
    ]}, "documents": {uri: {"media_type": "text/plain", "content": "Reports roof material by parcel."}}}))
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / "cache", budget=AcquisitionBudget(
        max_requests=10, max_results=50, max_bytes=4 * 1024 * 1024,
    ))
    root = tmp_path / "research"
    service = app(root).artifact_workflows
    budget = ExecutionBudget(max_tool_calls=4)
    with pytest.raises(ValueError, match="authorized acquisition provider"):
        service.start(pkg, TASK, {"counts": counts}, run_id="study", approval=PILOT)
    with pytest.raises(ValueError, match="authorized runtime resources"):
        service.start(pkg, TASK, {"counts": counts.model_copy(update={"access": "evaluation_only"})},
                      run_id="study", approval=PILOT, provider=provider, budget=budget)
    assert service.start(pkg, TASK, {"counts": counts}, run_id="study", approval=PILOT,
                         budget=budget, provider=provider, max_operations=2).state is WorkflowState.PARTIALLY_COMPLETED
    service = app(root).artifact_workflows
    run = service.resume("study", provider=provider)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert run.tool_calls == provider.budget.requests == 4
    summary = service.inspect("study")
    brief = summary["deliverables"]["brief"]
    assert brief["input_ids"] == [run.operations["plan"].output["artifacts"]["plan"]]
    assert brief["capability_version"] == "1.0.0"
    with pytest.raises(ValueError, match="accepted"):
        service.export("study", "brief")
    assert service.review("study", decision=REVIEW).state is WorkflowState.COMPLETED
    result = json.loads(app(root).artifact_workflows.export("study", "brief"))
    assert result["gap"]["labels_needed"] == 8
    assert result["candidates"][0]["artifact"]["source_uri"] == uri


def test_boundary_and_feasibility_produce_distinct_reviewable_deliverables(tmp_path):
    pkg = package([
        step("compare", "boundary_release_comparison", {"baseline": binding("input", "old"),
             "candidate": binding("input", "new")}, {"baseline_release": "2020", "candidate_release": "2025", "id_field": "id"}),
        step("assess", "evidence_feasibility_assessment", {"evidence": binding("input", "reports")}, {
            "objective": "Check evidence availability.", "as_of": "2025-01-03", "window_start": "2025-01-01",
            "window_end": "2025-01-02", "area_ids": ["quill"],
            "requirements": [{"requirement_id": "eligible", "quantity": "area", "unit": "km2"}],
        }),
    ], {"old": "geographic_dataset", "new": "geographic_dataset", "reports": "feasibility_evidence"}, {
        "comparison": binding("compare", "report"), "crosswalk": binding("compare", "crosswalk"),
        "staged": binding("compare", "staged_layer"), "feasibility": binding("assess", "report"),
    })
    layer = json_resource({"type": "FeatureCollection", "features": [{
        "type": "Feature", "properties": {"id": "quill"},
        "geometry": {"type": "Polygon", "coordinates": [[[10, 0], [11, 0], [11, 1], [10, 1], [10, 0]]]},
    }]}, "application/geo+json")
    service = app(tmp_path).artifact_workflows
    result = service.start(pkg, TASK, {"old": layer, "new": layer, "reports": json_resource({"claims": [], "datasets": []})},
                           run_id="study", approval=PILOT)
    assert result.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert result.operations["compare"].output["artifacts"].keys() == {"report", "staged_layer", "crosswalk"}
    service.review("study", decision=REVIEW)
    assert json.loads(service.export("study", "crosswalk"))[0]["classification"] == "unchanged"
    assert json.loads(service.export("study", "staged"))["type"] == "FeatureCollection"
    assert json.loads(service.export("study", "feasibility"))["finding"] == "insufficient_evidence"


def test_audit_consumes_a_reviewed_reference_from_the_same_project(tmp_path):
    def extract(request):
        return {"observations": [{"observation_id": "record-a", "entity_id": "station-a", "entity_type": "station",
            "entity_label": "Station A", "attribute_id": "temperature", "value_json": "18", "unit": "C",
            "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
            "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}"}]}

    application = app(tmp_path, extract)
    previous = ProjectPackage.model_validate({
        "project_id": "synthetic-artifacts", "package_version": "1.0.0", "name": "Reference", "objective": TASK.objective,
        "required_capabilities": ["evidence_extraction", "scientific_validation"], "ontology": {},
        "output_schema": {"type": "object"}, "agents": [{"agent_id": "read", "purpose": "Read station values",
        "instructions": "Cite actual evidence.", "capabilities": ["evidence_extraction"],
        "completion_criteria": ["Review output."]}], "validation_policy": {
            "policy_id": "check", "version": "1.0.0", "semantic_validation_required": False,
        },
    })
    result = application.execute_local(previous, TASK, (EvidenceInput(source_uri="https://public.example/report",
        media_type="text/plain", content=b"Station A recorded 18 C."),), run_id="reference", approval=PILOT)
    assert result.workflow.state is WorkflowState.REQUIRES_HUMAN_INPUT
    application.review.accept(application.observations()[0].observation_id, reviewer_id="reviewer", rationale="Checked source.")
    assert application.resume("reference", human_input={"human-review": {"approved_for_review": True}}).state is WorkflowState.COMPLETED
    stages = [step("audit", "inventory_audit", {"inventory": binding("input", "records"),
              "reviewed_run": binding("input", "reference")}, {"record_id_field": "id", "fields": [
                  {"field": "temperature", "comparison": "numeric", "unit": "C"},
              ]})]
    inputs = {"records": "scientific_dataset", "reference": "reviewed_observations"}
    delivery = {"audit": binding("audit", "report")}
    resources = {"records": json_resource([{"id": "station-a", "temperature": 16}]),
                 "reference": json_resource({"run_id": "reference"})}
    service = application.artifact_workflows
    bad = service.start(package(stages, inputs, delivery, project_id="unrelated"), TASK, resources,
                        run_id="wrong-scope", approval=PILOT)
    assert bad.operations["audit"].state is WorkflowState.TERMINAL_FAILURE
    assert "in this project" in bad.operations["audit"].error
    result = service.start(package(stages, inputs, delivery), TASK, resources, run_id="audit", approval=PILOT)
    assert result.state is WorkflowState.REQUIRES_HUMAN_INPUT
    service.review("audit", decision=REVIEW)
    finding = json.loads(service.export("audit", "audit"))["findings"][0]
    assert finding["verdict"] == "contradicted" and finding["suggested_value"] == 18


@pytest.mark.parametrize(("area", "attribute", "source", "target", "unit_in", "unit_out", "expected"), [
    ("Quill County", "length", "height_cm", "height", "cm", "m", 1.25),
    ("Tern Basin", "rainfall", "rainfall_cm", "rainfall", "cm", "mm", 1250),
])
def test_dataset_discovery_stages_a_bounded_harmonized_sample(
    tmp_path, area, attribute, source, target, unit_in, unit_out, expected,
):
    uri = "https://public.example/bounded-dataset"
    schema = {"fields": [{"field": target, "data_type": "number", "definition": target, "unit": unit_out}]}
    pkg = package([
        step("plan", "inventory_coverage_planning", {"coverage_summary": binding("input", "counts")}),
        step("brief", "inventory_acquisition_brief", {"plan": binding("plan", "plan")}, {"source_limit": 1}),
        step("access", "dataset_access_assessment", {"brief": binding("brief", "brief")}, {"approved_endpoint": uri}),
        step("profile", "dataset_profiling", {"dataset": binding("access", "sample")}),
        step("semantics", "dataset_semantic_assessment", {"profile": binding("profile", "profile"),
             "documentation": binding("input", "dictionary")}, {"intended_use": "stage a sample", "fields": [source]}),
        step("map", "schema_mapping", {"source_profile": binding("profile", "profile"),
             "target_schema": binding("input", "target"), "source_semantics": binding("semantics", "assessment")}),
        step("stage", "dataset_harmonization", {"dataset": binding("access", "sample")}, {
            "target_schema": schema, "mappings": [{"source": source, "target": target, "source_unit": unit_in,
                "transform": "unit_conversion", "scientific_basis": "The fixture measures the target quantity."}],
        }),
    ], {"counts": "coverage_summary", "target": "scientific_schema", "dictionary": "data_dictionary"}, {
        "stage": binding("stage", "dataset"), "sample": binding("access", "sample"),
        "access": binding("access", "assessment"), "mapping": binding("map", "mapping"),
    })
    content = f"id,{source}\n1,125\n2,\n"
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({"searches": {f"{attribute} {area} official report": [
        {"uri": uri, "title": f"{area} {attribute} sample"},
    ]}, "documents": {uri: {"media_type": "text/csv", "content": content}}}))
    provider = ReplayAcquisitionProvider(corpus, cache_root=tmp_path / "cache", budget=AcquisitionBudget(
        max_requests=5, max_results=50, max_bytes=4 * 1024 * 1024,
    ))
    counts = ArtifactResource(media_type="text/csv", content=(
        "dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        f"v1,region,{area},{attribute},20,2,0.5\n".encode()
    ))
    excerpt = f"{source} measures {target} in {unit_in}."
    requests = []

    def assess(request):
        assert not request.available_tools and request.context["documentation"] == excerpt
        requests.append(request)
        return {"unit_of_analysis": "one fixture row", "fields": [{"field": source,
                "interpretation": target, "unit": unit_in, "status": "documented", "documentation_excerpt": excerpt}],
                "limitations": [], "resource_requests": []}

    resources = {"counts": counts, "target": json_resource(schema),
                 "dictionary": ArtifactResource(media_type="text/plain", content=excerpt.encode())}
    service = app(tmp_path / "workspace", assess).artifact_workflows
    with pytest.raises(ValueError, match="bounded scientific context"):
        service.start(pkg, TASK, resources, run_id="dataset", budget=ExecutionBudget(max_tool_calls=5),
                      provider=provider, approval=PILOT)
    assert provider.budget.requests == 0 and requests == []
    run = service.start(pkg, TASK, resources, run_id="dataset", budget=ExecutionBudget(max_tool_calls=5),
                        provider=provider, approval=PILOT, reasoning_authorized=True)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {
        key: state.error for key, state in run.operations.items() if state.error}
    assert run.tool_calls == provider.budget.requests == 5
    assert run.reasoning_calls == len(requests) == 1
    service.review("dataset", decision=REVIEW)
    assert service.export("dataset", "sample") == content.encode()
    assert json.loads(service.export("dataset", "stage")) == [{target: expected}]
    access = json.loads(service.export("dataset", "access"))
    assert access["sample_acquired"] and not access["scientific_fitness_assessed"]
    mapping = json.loads(service.export("dataset", "mapping"))
    assert mapping["unmapped"] == [] and mapping["candidates"][0]["status"] == "unconfirmed"
    items = service.inspect("dataset")
    assert items["deliverables"]["stage"]["input_ids"] == [items["deliverables"]["sample"]["artifact_id"]]


def test_dataset_join_preserves_competing_and_unmatched_values(tmp_path):
    pkg = package([step("join", "dataset_integration", {
        "left": binding("input", "first"), "right": binding("input", "second"),
    }, {"operation": "left_join", "compatibility_basis": "Same fixtures and reporting interval.",
        "left_keys": ["id"], "right_keys": ["id"]})], {"first": "scientific_dataset", "second": "scientific_dataset"},
        {"dataset": binding("join", "dataset"), "report": binding("join", "report")})
    resources = {"first": json_resource([{"id": 1, "value": 10}, {"id": 2, "value": 20}, {"id": 3, "value": 30}]),
                 "second": json_resource([{"id": 1, "value": 12}, {"id": 2, "value": 24}, {"id": 2, "value": 25}])}
    service = app(tmp_path).artifact_workflows
    run = service.start(pkg, TASK, resources, run_id="join", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    service.review("join", decision=REVIEW)
    assert json.loads(service.export("join", "dataset")) == json.loads(resources["first"].content)
    findings = json.loads(service.export("join", "report"))["unresolved"]
    assert findings[0]["left"] == 10 and findings[0]["right"] == 12
    assert {item["reason"] for item in findings} >= {"missing or nonunique key", "unmatched"}


def test_release_comparison_and_fitness_on_a_bounded_profile(tmp_path):
    from pyarrow import BufferReader, parquet

    graph = package([
        step("compare", "dataset_comparison", {"baseline": binding("input", "baseline"),
             "candidate": binding("input", "candidate")}, {"key_fields": ["id"]}),
        step("profile", "dataset_profiling", {"dataset": binding("input", "candidate")}, {"mode": "sample"}),
        step("aggregate", "scientific_aggregation", {"dataset": binding("input", "candidate")}, {
            "operation": "mean", "group_fields": ["watershed"], "member_key_fields": ["id"],
            "missing_policy": "abstain", "scientific_rationale": "Same reporting period and calibrated scale.",
            "measure": {"value_field": "measurement", "quantity_field": "quantity", "quantity": "temperature",
                        "unit_field": "unit", "unit": "C", "definition_field": "meaning",
                        "definition": "Measured water temperature"},
        }),
        step("publish_aggregates", "parquet_export", {"dataset": binding("aggregate", "dataset")}),
        step("fit", "fitness_for_use_assessment", {"profile": binding("profile", "profile")}, {
            "intended_use": "Use a compatible archive.", "criteria": [
                {"kind": "required_fields", "fields": ["id", "measurement"]},
                {"kind": "full_dataset_completeness", "field": "measurement", "minimum_share": 0.9},
                {"kind": "scientific_judgment", "requirement": "Same methods and geographic coverage."},
            ],
        }),
    ], {"baseline": "scientific_dataset", "candidate": "scientific_dataset"}, {
        "comparison": binding("compare", "report"), "fitness": binding("fit", "assessment"),
        "aggregates": binding("aggregate", "report"), "aggregate_table": binding("publish_aggregates", "dataset"),
    })
    resources = {"baseline": json_resource([{"id": 1, "measurement": 1.5}]),
                 "candidate": json_resource([
                     {"id": 1, "measurement": 1.8, "watershed": "west", "quantity": "temperature", "unit": "C",
                      "meaning": "Measured water temperature"},
                     {"id": 2, "measurement": 2.2, "watershed": "west", "quantity": "temperature", "unit": "C",
                      "meaning": "Measured water temperature"},
                     {"id": 3, "watershed": "east", "quantity": "temperature", "unit": "C",
                      "meaning": "Measured water temperature"},
                 ])}
    service = app(tmp_path).artifact_workflows
    run = service.start(graph, TASK, resources, run_id="fit", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    service.review("fit", decision=REVIEW)
    fitness = json.loads(service.export("fit", "fitness"))
    assert fitness["finding"] == "indeterminate"
    assert [item["status"] for item in fitness["criteria"]] == [
        "satisfied", "insufficient_evidence", "requires_scientific_judgment"]
    comparison = json.loads(service.export("fit", "comparison"))
    assert comparison["baseline"]["source_sha256"] != fitness["dataset_sha256"]
    assert comparison["candidate"]["source_sha256"] == fitness["dataset_sha256"]
    assert comparison["counts"]["changed"] == 1
    groups = {item["group"]["watershed"]: item for item in json.loads(service.export("fit", "aggregates"))["groups"]}
    assert groups["west"]["value"] == "2" and groups["west"]["included_record_numbers"] == [1, 2]
    assert groups["east"]["status"] == "abstained"
    aggregate_table = parquet.read_table(BufferReader(service.export("fit", "aggregate_table")))
    records = {row["group.watershed"]: row for row in aggregate_table.to_pylist()}
    assert records["west"]["value"] == records["west"]["exact_result"] == "2"
    assert records["west"]["unit"] == "C"
    assert records["west"]["definition"] == "Measured water temperature"
    assert records["west"]["included_record_numbers_json"] == "[1,2]"
    assert records["east"]["status"] == "abstained"
    assert records["east"]["value"] is None


def test_document_vector_sampling_and_uncertainty_deliver_scientific_artifacts(tmp_path):
    graph = package([
        step("route", "document_structure_assessment", {"document": binding("input", "notes")}),
        step("locate", "vector_spatial_analysis", {"left": binding("input", "points"),
             "right": binding("input", "areas")}, {"operation": "point_in_polygon", "analysis_crs": "EPSG:32631"}),
        step("sample", "sampling_design", {"frame": binding("input", "records")}, {
            "method": "stratified_random", "target_population": "The provided monitoring stations.",
            "seed": 17, "unit_id_field": "id", "stratum_field": "type", "sample_size": 1,
        }),
        step("uncertainty", "uncertainty_propagation", {"intervals": binding("input", "intervals")}, {
            "operator": "ratio", "applicability_basis": "Compatible measurement intervals.",
        }),
        step("grid", "raster_spatial_analysis", {"raster": binding("input", "grid")}, {
            "grid_crs": "EPSG:32631", "sample_points": [{"point_id": "north", "x": "500004", "y": "4010014"}],
        }),
    ], {"notes": "source_document", "points": "geographic_dataset", "areas": "geographic_dataset",
        "records": "scientific_dataset", "intervals": "interval_estimates", "grid": "raster_dataset"}, {
        "document": binding("route", "report"), "spatial": binding("locate", "report"),
        "sample": binding("sample", "sample"), "uncertainty": binding("uncertainty", "report"),
        "raster": binding("grid", "report"),
    })

    def layer(*geometries):
        return json_resource({"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {}, "geometry": geometry} for geometry in geometries
        ]}, "application/geo+json")

    resources = {
        "notes": ArtifactResource(media_type="text/plain", content=b"Measurements supplied by field teams."),
        "points": layer({"type": "Point", "coordinates": [3.05, 45.05]}, None,
                        {"type": "Point", "coordinates": [3.2, 45.1]}),
        "areas": layer({"type": "Polygon", "coordinates": [[[3.0, 45.0], [3.1, 45.0], [3.1, 45.1],
                                                               [3.0, 45.1], [3.0, 45.0]]]}),
        "records": json_resource([{"id": index, "type": "river" if index < 2 else "ocean"} for index in range(4)]),
        "intervals": json_resource({"left": {"lower": "2.1", "upper": "3.5", "unit": "m", "basis": "survey"},
                                     "right": {"lower": "0", "upper": "1", "unit": "m", "basis": "survey"}}),
        "grid": ArtifactResource(media_type="text/x-esri-ascii-grid", content=(
            b"ncols 2\nnrows 2\nxllcorner 500000\nyllcorner 4010000\ncellsize 10\nNODATA_value -9999\n8 5\n-9999 2\n"
        )),
    }
    service = app(tmp_path).artifact_workflows
    run = service.start(graph, TASK, resources, run_id="methods", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {key: item.error for key, item in run.operations.items()}
    service.review("methods", decision=REVIEW)
    assert b"Measurements supplied by field teams" in service.export("methods", "document")
    spatial = json.loads(service.export("methods", "spatial"))
    assert spatial["matches"] == [{"left_feature": 1, "right_feature": 1, "relation": "interior"}]
    assert spatial["left_issues"][0]["source_feature"] == 2 and spatial["unmatched_left_features"] == [3]
    assert len(json.loads(service.export("methods", "sample"))["selection"]) == 2
    assert json.loads(service.export("methods", "uncertainty"))["bound"] is None
    assert json.loads(service.export("methods", "raster"))["samples"][0]["value"] == "8"
    resources["intervals"] = json_resource({"left": {"lower": "2.1", "upper": "3.5", "unit": "m", "basis": "survey"},
                                           "right": {"lower": "2", "upper": "3", "unit": "m", "basis": "survey"}})
    repeated = service.start(graph, TASK, resources, run_id="repeat", approval=PILOT)
    assert repeated.state is WorkflowState.REQUIRES_HUMAN_INPUT
    service.review("repeat", decision=REVIEW)
    assert service.export("repeat", "sample") == service.export("methods", "sample")
    result = json.loads(service.export("repeat", "uncertainty"))["bound"]
    assert result["lower"] == {"numerator": 7, "denominator": 10}
    assert result["upper"] == {"numerator": 7, "denominator": 4}


def test_related_parquet_deliverables_preserve_separate_scope_and_review(tmp_path):
    from pyarrow import BufferReader, parquet
    from shapely import from_wkb

    pkg = package([
        step("write_layer", "geoparquet_export", {"dataset": binding("input", "sites")}),
        step("write_measurements", "parquet_export", {"dataset": binding("input", "measurements")}),
    ], {"sites": "geographic_dataset", "measurements": "scientific_dataset"}, {
        "site_layer": binding("write_layer", "dataset"), "measurement_table": binding("write_measurements", "dataset"),
    })
    sites = json_resource({
        "type": "FeatureCollection", "features": [
            {"id": "station-a", "type": "Feature", "properties": {"group_id": "network-1"},
             "geometry": {"type": "Point", "coordinates": [10, 20]}},
            {"id": "station-b", "type": "Feature", "properties": {"group_id": "network-1"},
             "geometry": {"type": "Polygon", "coordinates": [[[10, 20], [11, 20], [11, 21], [10, 20]]]}},
        ],
    }, "application/geo+json")
    measurements = json_resource([
        {"measurement_id": "m-1", "group_id": "network-1", "sample_count": 35},
        {"measurement_id": "m-2", "group_id": None, "sample_count": 12},
    ])
    service = app(tmp_path).artifact_workflows
    run = service.start(pkg, TASK, {"sites": sites, "measurements": measurements}, run_id="publish",
                        approval=PILOT, budget=ExecutionBudget(max_tool_calls=0, max_reasoning_calls=1))
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert run.tool_calls == run.reasoning_calls == 0
    info = service.inspect("publish")
    assert len(info["deliverables"]["site_layer"]["input_ids"]) == 1
    assert info["deliverables"]["site_layer"]["input_ids"] != info["deliverables"]["measurement_table"]["input_ids"]
    with pytest.raises(ValueError, match="accepted"):
        service.export("publish", "site_layer")
    service.review("publish", decision=REVIEW)
    layer = parquet.read_table(BufferReader(service.export("publish", "site_layer")))
    table = parquet.read_table(BufferReader(service.export("publish", "measurement_table")))
    geo = json.loads(layer.schema.metadata[b"geo"])
    assert geo["version"] == "1.1.0"
    primary = geo["primary_column"]
    assert geo["columns"][primary]["geometry_types"] == ["Point", "Polygon"]
    assert layer["feature_id"].to_pylist() == ["station-a", "station-b"]
    assert from_wkb(layer[primary][0].as_py()).wkt == "POINT (10 20)"
    assert "sample_count" not in layer.column_names
    assert table.to_pylist() == [
        {"measurement_id": "m-1", "group_id": "network-1", "sample_count": 35},
        {"measurement_id": "m-2", "group_id": None, "sample_count": 12},
    ]


@pytest.mark.parametrize(("addition", "why"), [
    ({"crs": None}, "requires an OGC:CRS84"),
    ({"crs": {"type": "name", "properties": {"name": "EPSG:3857"}}}, "requires an OGC:CRS84"),
    ({"feature_override": {"properties": {"geometry": "retained-source-field"}}}, "collides"),
    ({"feature_override": {"geometry": {"type": "Point", "coordinates": [181, 20]}}}, "longitude and latitude"),
    ({"feature_override": {"geometry": {"type": "Point", "coordinates": [10, 20, 1]}}}, "two-dimensional"),
])
def test_geoparquet_publication_fails_closed_for_unrepresentable_geometry(tmp_path, addition, why):
    from hikari.datasets.parquet import PARQUET_OPERATORS, ParquetExportPolicy

    layer = {
        "type": "FeatureCollection", "features": [{
            "type": "Feature", "geometry": {"type": "Point", "coordinates": [10, 20]}, "properties": {"label": "A"},
        }],
        **{key: value for key, value in addition.items() if key != "feature_override"},
    }
    layer["features"][0].update(addition.get("feature_override", {}))
    source = tmp_path / "layer.geojson"
    source.write_text(json.dumps(layer), encoding="utf-8")
    with pytest.raises(ValueError, match=why):
        PARQUET_OPERATORS["geoparquet_export"].execute(
            ParquetExportPolicy(), {"dataset": source}, workspace=tmp_path, provider=None,
        )


def test_parquet_publication_refuses_to_discard_rows_without_fields(tmp_path):
    from hikari.datasets.parquet import PARQUET_OPERATORS, ParquetExportPolicy

    source = tmp_path / "table.json"
    source.write_text("[{}, {}]", encoding="utf-8")
    with pytest.raises(ValueError, match="at least one column"):
        PARQUET_OPERATORS["parquet_export"].execute(
            ParquetExportPolicy(), {"dataset": source}, workspace=tmp_path, provider=None,
        )


@pytest.mark.parametrize("geometry", [
    {"type": "Point", "coordinates": [True, 2]},
    {"type": "Point", "coordinates": ["1", "2"]},
    {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1]]]},
    {"type": "GeometryCollection", "geometries": [{"type": "Point", "coordinates": [1, 2, 3]}]},
])
def test_geoparquet_publication_does_not_repair_source_coordinates(tmp_path, geometry):
    from hikari.datasets.parquet import PARQUET_OPERATORS, ParquetExportPolicy

    source = tmp_path / "layer.geojson"
    source.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": geometry, "properties": {"label": "A"},
    }]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Unable to publish geometry"):
        PARQUET_OPERATORS["geoparquet_export"].execute(
            ParquetExportPolicy(), {"dataset": source}, workspace=tmp_path, provider=None,
        )


def test_geoparquet_rejects_an_over_budget_feature_before_geometry_processing(tmp_path, monkeypatch):
    from hikari.datasets import parquet as publication

    source = tmp_path / "layer.geojson"
    source.write_text(json.dumps({"type": "FeatureCollection", "features": [{
        "type": "Feature", "geometry": {"type": "LineString", "coordinates": [[1, 2], [2, 3]]},
        "properties": {"label": "A"},
    }]}), encoding="utf-8")
    monkeypatch.setattr(publication, "_MAX_COORDINATES", 1)

    def unexpected_shape(_geometry):
        pytest.fail("Over-budget geometry reached the geometry library.")

    monkeypatch.setattr(publication, "shape", unexpected_shape)
    with pytest.raises(ValueError, match="geometry processing limit"):
        publication.PARQUET_OPERATORS["geoparquet_export"].execute(
            publication.ParquetExportPolicy(), {"dataset": source}, workspace=tmp_path, provider=None,
        )


@pytest.mark.parametrize("geometry_config,geometry_field", [
    ({"longitude_field": "x", "latitude_field": "y"}, {"x": 0, "y": 45}),
    ({"geometry_field": "source_wkt"}, {"source_wkt": "POINT (0 45)"}),
])
def test_constructed_geography_and_tabular_products_can_be_read_back(tmp_path, geometry_config, geometry_field):
    from pyarrow import BufferReader, parquet
    from shapely import from_wkb

    pkg = package([
        step("construct", "geographic_dataset_construction", {"dataset": binding("input", "coordinates")},
             {"crs": "OGC:CRS84", "feature_id_field": "id", "geometry_types": ["Point"], **geometry_config}),
        step("geography", "geoparquet_export", {"dataset": binding("construct", "dataset")}),
        step("values", "parquet_export", {"dataset": binding("input", "observations")}),
        step("check", "artifact_readback", {"dataset": binding("values", "dataset"),
             "related_dataset": binding("geography", "dataset")}, {"products": {
                 "dataset": {"format": "parquet", "primary_key": ["record_id"], "relations": {
                     "scope": {"fields": ["scope_id"], "target": "related_dataset", "nullable": True},
                 }},
                 "related_dataset": {"format": "geoparquet", "primary_key": ["id"]},
             }}),
    ], {"coordinates": "scientific_dataset", "observations": "scientific_dataset"}, {
        "geometry": binding("geography", "dataset"), "report": binding("check", "report"),
    })
    service = app(tmp_path).artifact_workflows
    run = service.start(pkg, TASK, {
        "coordinates": json_resource([{"id": "007", **geometry_field}]),
        "observations": json_resource([{"record_id": "a", "scope_id": "007"}, {"record_id": "b", "scope_id": None}]),
    }, run_id="read-back", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {key: item.error for key, item in run.operations.items()}
    service.review("read-back", decision=REVIEW)
    table = parquet.read_table(BufferReader(service.export("read-back", "geometry")))
    assert table["id"].to_pylist() == table["feature_id"].to_pylist() == ["007"]
    assert from_wkb(table["geometry"][0].as_py()).wkt == "POINT (0 45)"
    report = json.loads(service.export("read-back", "report"))
    assert report["valid"]
    assert report["verification_scope"] == "structural"
    assert report["relations"]["dataset"]["scope"]["resolved"] == 1
    assert report["relations"]["dataset"]["scope"]["unresolved_null"] == 1


def test_empty_geo_branch_keeps_declared_publication_schema(tmp_path):
    from pyarrow import BufferReader, parquet

    pkg = package([
        step("construct", "geographic_dataset_construction", {"dataset": binding("input", "source")},
             {"crs": "OGC:CRS84", "geometry_field": "source_wkt", "feature_id_field": "id"}),
        step("write", "geoparquet_export", {"dataset": binding("construct", "dataset")},
             {"field_types": {"id": "string", "reference_date": "string", "feature_id": "string"}}),
        step("check", "artifact_readback", {"dataset": binding("write", "dataset")}, {"products": {
            "dataset": {"format": "geoparquet", "primary_key": ["id"]},
        }}),
    ], {"source": "scientific_dataset"}, {
        "geometry": binding("write", "dataset"), "report": binding("check", "report"),
    })
    service = app(tmp_path).artifact_workflows
    run = service.start(pkg, TASK, {"source": json_resource([])}, run_id="empty-layer", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {key: item.error for key, item in run.operations.items()}
    service.review("empty-layer", decision=REVIEW)
    table = parquet.read_table(BufferReader(service.export("empty-layer", "geometry")))
    assert table.num_rows == 0
    assert {name: str(table[name].type) for name in table.column_names} == {
        "id": "string", "reference_date": "string", "feature_id": "string", "geometry": "binary",
    }
    assert json.loads(service.export("empty-layer", "report"))["valid"]


@pytest.mark.parametrize("data,geometry_config,reason", [
    ([{"id": "a", "x": 0, "y": 91}], {"longitude_field": "x", "latitude_field": "y"}, "longitude and latitude"),
    ([{"id": "a", "x": "0", "y": 20}], {"longitude_field": "x", "latitude_field": "y"}, "numeric positions"),
    ([{"id": "a", "x": 0, "y": 20}, {"id": "a", "x": 0, "y": 10}],
     {"longitude_field": "x", "latitude_field": "y"}, "duplicate feature ID"),
    ([{"id": "a", "wkt": "POLYGON ((0 0, 1 0, 1 1, 0 1))"}], {"geometry_field": "wkt"}, "Unable to construct"),
    ([{"id": "a", "wkt": "POINT (0 20) POINT (1 1)"}], {"geometry_field": "wkt"}, "Unable to construct"),
    ([{"id": "a", "source_geometry": {"type": "Point", "coordinates": [0, 20], "crs": "EPSG:3857"}}],
     {"geometry_field": "source_geometry", "geometry_encoding": "geojson"}, "nested CRS"),
])
def test_geographic_construction_rejects_invalid_rows_without_repair(tmp_path, data, geometry_config, reason):
    from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS

    source = tmp_path / "records.json"
    source.write_text(json.dumps(data))
    operator = ARTIFACT_OPERATORS.get("geographic_dataset_construction")
    assert operator is not None
    policy = operator.config_model.model_validate({"crs": "OGC:CRS84", "feature_id_field": "id", **geometry_config})
    with pytest.raises(ValueError, match=reason):
        operator.execute(policy, {"dataset": source}, workspace=tmp_path, provider=None)


def test_harmonization_selects_exact_scope_and_reports_excluded_source_rows(tmp_path):
    from hikari.datasets.harmonization import DATASET_HARMONIZATION_OPERATORS

    source = tmp_path / "records.json"
    source.write_text(json.dumps([
        {"scope": True, "number": 1},
        {"scope": 1, "number": 0},
        {"scope": "temperature", "number": 25},
        {"number": 9},
    ]))
    operator = DATASET_HARMONIZATION_OPERATORS["dataset_harmonization"]
    policy = operator.config_model.model_validate({
        "row_filter": {"scope": 1},
        "target_schema": {"fields": [{"field": "count", "data_type": "integer", "definition": "Count"}]},
        "mappings": [{"source": "number", "target": "count", "scientific_basis": "Declared count scope"}],
    })
    result = operator.execute(policy, {"dataset": source}, workspace=tmp_path, provider=None)
    assert json.loads(result["dataset"]) == [{"count": 0}]
    report = json.loads(result["report"])
    assert report["lineage"] == [{"output_row": 1, "source_row": 2}]
    assert report["excluded_source_rows"] == [1, 3, 4]


def test_harmonization_preserves_identifiers_and_flags_invalid_dates_and_duplicate_keys(tmp_path):
    from hikari.datasets.harmonization import DATASET_HARMONIZATION_OPERATORS

    source = tmp_path / "records.json"
    source.write_text(json.dumps([
        {"id": "007", "start": "2026-01-01", "end": None},
        {"id": "008", "start": "2026-02-30", "end": None},
        {"id": "009", "start": "2026-01-02", "end": "2026-01-01"},
        {"id": "010", "start": "2026-01-01", "end": "2026-02-01"},
        {"id": "010", "start": "2026-01-01", "end": "2026-03-01"},
        {"id": "011", "start": "2026-01-01"},
    ]))
    operator = DATASET_HARMONIZATION_OPERATORS["dataset_harmonization"]
    policy = operator.config_model.model_validate({
        "target_schema": {
            "fields": [{"field": "id", "data_type": "string", "definition": "Identifier"},
                       {"field": "start", "data_type": "date", "definition": "Start date"},
                       {"field": "end", "data_type": "date", "definition": "End date", "nullable": True}],
            "primary_key": ["id"], "date_intervals": [["start", "end"]],
        },
        "mappings": [{"source": key, "target": key, "scientific_basis": "Declared source field"}
                     for key in ("id", "start", "end")],
    })
    result = operator.execute(policy, {"dataset": source}, workspace=tmp_path, provider=None)
    assert json.loads(result["dataset"]) == [{"id": "007", "start": "2026-01-01", "end": None}]
    report = json.loads(result["report"])
    assert {item["source_row"] for item in report["unresolved"]} == {2, 3, 4, 5, 6}
    assert report["lineage"] == [{"output_row": 1, "source_row": 1}]


def test_harmonization_does_not_truncate_fractional_values_during_a_type_conversion(tmp_path):
    from hikari.datasets.harmonization import DATASET_HARMONIZATION_OPERATORS

    source = tmp_path / "records.json"
    source.write_text('[{"measure": 1.5}, {"measure": 2.0}]')
    operator = DATASET_HARMONIZATION_OPERATORS["dataset_harmonization"]
    policy = operator.config_model.model_validate({
        "target_schema": {"fields": [{"field": "value", "data_type": "integer", "definition": "Quantity"}]},
        "mappings": [{"source": "measure", "target": "value", "scientific_basis": "Exact integer count",
                      "transform": "type_conversion"}],
    })
    result = operator.execute(policy, {"dataset": source}, workspace=tmp_path, provider=None)
    assert json.loads(result["dataset"]) == [{"value": 2}]
    report = json.loads(result["report"])
    assert [item["source_row"] for item in report["unresolved"]] == [1]


@pytest.mark.parametrize("semantic_validation", [False, True])
def test_validated_observations_flow_to_a_reviewed_parquet_workflow(tmp_path, semantic_validation):
    from pyarrow import BufferReader, parquet

    def extract(request):
        if "observation" in request.context:
            return {"supported": True, "outcome": "supported", "reasons": ["The source states 18 C."],
                    "qualifiers_preserved": True, "misleading": False}
        return {"observations": [{
            "observation_id": "reading-1", "entity_id": "sensor-1", "entity_type": "sensor",
            "entity_label": "Sensor 1", "attribute_id": "reading", "value_json": "18", "unit": "C",
            "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
            "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}",
            "temporal_context_json": '{"reference_date":"2001-02-03"}',
        }]}

    base = package([step("publish", "parquet_export", {"dataset": binding("input", "observations")})],
                   {"observations": "scientific_dataset"}, {"table": binding("publish", "dataset")})
    pkg = ProjectPackage.model_validate({
        **base.model_dump(), "required_capabilities": ["evidence_extraction", "scientific_validation", "parquet_export"],
        "output_schema": {"type": "object", "properties": {"reading": {"type": "integer"}}},
        "validation_policy": {"policy_id": "verify", "version": "1.0.0", "semantic_validation_required": semantic_validation},
        "extensions": {**base.extensions, "observation_handoff": {
            "version": "1.0", "datasets": {"observations": {"attributes": ["reading"]}},
        }},
    })
    root = tmp_path / "research"
    application = app(root, extract)
    result = application.execute_local(pkg, TASK, (EvidenceInput(
        source_uri="https://public.example/sensor", media_type="text/plain", content=b"Sensor 1 recorded 18 C.",
    ),), run_id="composed", approval=PILOT, max_operations=2,
        budget=ExecutionBudget(max_reasoning_calls=12, max_tool_calls=2))
    assert result.workflow.workflow.budget.max_tool_calls == 2
    assert result.workflow.workflow.budget.max_reasoning_calls == 12
    assert result.workflow.state is WorkflowState.PARTIALLY_COMPLETED
    application = app(root, extract)
    run = application.resume("composed")
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert run.reasoning_calls == (2 if semantic_validation else 1)
    detail = application.artifact_workflows.inspect("composed")
    assert detail["deliverables"]["table"]["input_ids"] == [run.operations["artifact-inputs"].output["artifacts"]["observations"]]
    with pytest.raises(ValueError, match="scientific artifact review"):
        application.resume("composed", human_input={"artifact-review": {"accepted": True}})
    with pytest.raises(ValueError, match="source observations"):
        application.artifact_workflows.review("composed", decision=REVIEW)
    observation_id = application.observations()[0].observation_id
    application.review.accept(observation_id, reviewer_id="synthetic-reviewer", rationale="Checked fixture evidence.")
    application.artifact_workflows.review("composed", decision=REVIEW)
    data = parquet.read_table(BufferReader(application.artifact_workflows.export("composed", "table"))).to_pylist()
    assert data[0]["value"] == 18
    assert data[0]["observation_id"] == observation_id
    assert data[0]["review_status"] == "draft"
    assert json.loads(data[0]["evidence_json"])[0]["source_uri"] == "https://public.example/sensor"



def test_failed_structural_readback_keeps_artifact_draft_inspectable(tmp_path):
    pkg = package([
        step("publish", "parquet_export", {"dataset": binding("input", "data")}),
        step("verify", "artifact_readback", {"dataset": binding("publish", "dataset")}, {
            "products": {"dataset": {"format": "parquet", "primary_key": ["id"], "expected_row_count": 2}},
        }),
    ], {"data": "scientific_dataset"}, {"table": binding("publish", "dataset")})
    service = app(tmp_path).artifact_workflows
    run = service.start(pkg, TASK, {"data": json_resource([{"id": "only-row"}])}, run_id="readback-blocked", approval=PILOT)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    report_id = run.operations["verify"].output["artifacts"]["report"]
    assert any(item["artifact_id"] == report_id for item in service.inspect(run.run_id)["artifacts"])
    with pytest.raises(ValueError, match="failed structural readback"):
        service.review(run.run_id, decision=REVIEW)
    with pytest.raises(ValueError, match="accepted"):
        service.export(run.run_id, "table")
    assert service.review(run.run_id, decision=REVIEW.model_copy(update={"accepted": False})).state is WorkflowState.COMPLETED
