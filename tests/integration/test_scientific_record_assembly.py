import json

import pytest

from hikari.application.artifact_runs import ArtifactReview
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.datasets.profile import read_dataset
from hikari.inventory.workflow_adapters import ArtifactPayload
from hikari.projects.models import ProjectPackage
from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS
from hikari.workflow.models import WorkflowState


CAPABILITY = "scientific_record_assembly"


def observation(identifier, attribute, value, *, entity="unit-a", date="2025-01-31", scope="unit",
                unit=None, method=None, conflict=None, review="draft", evidence=True, identity="record-group-a"):
    citations = [{"artifact_id": "source-a", "fragment_id": f"fragment-{identifier}"}] if evidence else []
    return {
        "observation_id": identifier, "entity_id": entity, "attribute_id": attribute,
        "value_json": json.dumps(value), "unit": unit, "evidence_json": json.dumps(citations),
        "review_status": review, "validation_status": "supported_draft", "reference_date": date,
        "scope": scope, "method": method, "conflict_group": conflict, "correspondence_id": identity,
    }


def assemble(tmp_path, config, observations):
    operator = ARTIFACT_OPERATORS[CAPABILITY]
    source = tmp_path / "observations.json"
    source.write_text(json.dumps(observations), encoding="utf-8")
    result = operator.execute(operator.config_model.model_validate(config), {"observations": source},
                              workspace=tmp_path, provider=None)
    if isinstance(dataset := result["dataset"], ArtifactPayload):
        output = tmp_path / "assembly.parquet"
        output.write_bytes(dataset.content)
        dataset = list(read_dataset(output).records)
    else:
        dataset = json.loads(dataset)
    return dataset, json.loads(result["report"])


def test_assembly_preserves_field_lineage_and_resolves_only_exact_scientific_groups(tmp_path):
    config = {
        "group_keys": ["scope"],
        "fields": {
            "location": {"attributes": ["location"]},
            "measurement": {"attributes": ["measurement", "alternate"], "unit": "m",
                            "constraints": {"method": "standard"}},
        },
    }
    observations = [
        observation("a-location", "location", "center"),
        observation("a-measure", "measurement", 1, unit="m", method="standard"),
        observation("a-alternative", "alternate", 1, unit="m", method="standard"),
        observation("a-other-method", "measurement", 9, unit="m", method="changed"),
        observation("b-date", "location", "east", date="2025-02-28"),
        observation("c-scope", "measurement", 15, scope="group", unit="m", method="standard"),
        observation("d-unscoped", "measurement", 2, scope=None, unit="m", method="standard"),
        observation("other-unit", "measurement", 100, unit="cm", method="standard"),
        observation("no-evidence", "measurement", 12, unit="m", method="standard", evidence=False),
    ]
    rows, report = assemble(tmp_path, config, observations)
    assert len(rows) == 1
    row = rows[0]
    assert (row["entity_id"], row["scope"], row["reference_date"], row["location"], row["measurement"]) == (
        "unit-a", "unit", "2025-01-31", "center", 1,
    )
    assert row["record_status"] == "complete"
    supported = json.loads(row["field_lineage_json"])["measurement"]
    assert [(ref["observation_id"], ref["evidence"][0]["fragment_id"]) for ref in supported] == [
        ("a-alternative", "fragment-a-alternative"), ("a-measure", "fragment-a-measure"),
    ]
    assert report["complete_record_count"] == 1
    assert report["partial_record_count"] == 2
    assert {item["observation_id"] for item in report["unresolved_observations"]} == {
        "d-unscoped", "other-unit", "a-other-method", "no-evidence",
    }
    reversed_rows, _ = assemble(tmp_path, config, observations[::-1])
    assert reversed_rows == rows


def test_malformed_reference_dates_cannot_form_an_undated_record(tmp_path):
    config = {
        "group_keys": ["scope"],
        "fields": {"location": {"attributes": ["location"]}, "measure": {"attributes": ["measurement"]}},
    }
    rows = [
        {**observation("bad-location", "location", "west", entity="invalid", date=None),
         "temporal_context_json": '{"reference_date":20250131}'},
        {**observation("bad-measure", "measurement", 30, entity="invalid", date=None),
         "temporal_context_json": '{"date":20250228}'},
        {**observation("undated-location", "location", "center", date=None), "temporal_context_json": '{}'},
        {**observation("undated-measure", "measurement", 1, date=None), "temporal_context_json": '{}'},
        {**observation("dated-location", "location", "east"),
         "temporal_context_json": '{"reference_date":"2025-01-31"}'},
        {**observation("dated-measure", "measurement", 2), "temporal_context_json": '{"date":"2025-01-31"}'},
    ]
    records, report = assemble(tmp_path, config, rows)
    assert {(row["reference_date"], row["location"], row["measure"]) for row in records} == {
        (None, "center", 1), ("2025-01-31", "east", 2),
    }
    assert {item["observation_id"]: item["invalid_keys"] for item in report["unresolved_observations"]} == {
        "bad-location": ["reference_date"], "bad-measure": ["reference_date"],
    }


def test_conflicting_and_flagged_observations_remain_visible_in_partial_records(tmp_path):
    config = {
        "entity_key": "correspondence_id", "group_keys": ["reference_date"], "include_partial": True,
        "fields": {
            "location": {"attributes": ["location"]},
            "measure": {"attributes": ["measurement"]},
            "method": {"attributes": ["method"], "required": False},
        },
    }
    records = [
        observation("a-loc", "location", "west", entity="different-normalized-entity"),
        observation("a-measure", "measurement", 3, unit="m"),
        observation("a-measure-2", "measurement", 3, unit="cm"),
        observation("a-flagged", "method", "method-1", conflict="conflict-1"),
        observation("a-rejected", "measurement", 3, unit="m", review="rejected"),
        observation("b-undated", "location", "center", date=None),
    ]
    output, report = assemble(tmp_path, config, records + records[:1])
    assert len(output) == 1
    assert output[0]["record_status"] == "partial" and output[0]["location"] == "west"
    assert output[0]["measure"] is None and output[0]["method"] is None
    fields = report["records"][0]["fields"]
    assert fields["measure"]["status"] == fields["method"]["status"] == "conflict"
    assert {item["unit"] for item in fields["measure"]["alternatives"]} == {"m", "cm"}
    assert len(fields["location"]["observations"]) == 1
    assert {item["observation_id"] for item in report["unresolved_observations"]} == {
        "b-undated", "a-rejected",
    }


def test_optional_context_changes_product_completeness_without_relaxing_measurement_evidence(tmp_path):
    fields = {
        "measure": {"attributes": ["count"], "unit": "person"},
        "location": {"attributes": ["venue"]},
        "speaker": {"attributes": ["speaker"]},
    }
    inputs = [
        observation("count-one", "count", 15, entity="venue-one", unit="person"),
        observation("venue-one", "venue", "documented venue", entity="venue-one"),
        observation("count-two", "count", 30, entity="venue-two", unit="person"),
        observation("invalid-count", "count", 99, entity="venue-three", unit="person", evidence=False),
    ]
    policy = {"group_keys": ["scope"], "fields": fields, "include_partial": True}
    baseline, baseline_report = assemble(tmp_path, policy, inputs)
    amended_fields = {**fields, "speaker": {**fields["speaker"], "required": False}}
    revised, revised_report = assemble(tmp_path, {**policy, "fields": amended_fields}, inputs)
    assert baseline_report["complete_record_count"] == 0
    assert revised_report["complete_record_count"] == 1
    assert {row["entity_id"]: row["record_status"] for row in revised} == {
        "venue-one": "complete", "venue-two": "partial",
    }
    assert sorted(row["measure"] for row in baseline) == sorted(row["measure"] for row in revised) == [15, 30]
    assert {row["observation_id"] for row in revised_report["unresolved_observations"]} == {"invalid-count"}

    complete_only, complete_only_report = assemble(tmp_path, policy | {"include_partial": False, "fields": fields}, inputs)
    assert complete_only == []
    assert complete_only_report["emitted_record_count"] == 0
    assert complete_only_report["records"] == baseline_report["records"]
    assert {row["fields"]["measure"]["value"] for row in complete_only_report["records"]} == {15, 30}


def test_empty_assembly_keeps_schema_and_reports_ineligible_observations(tmp_path):
    operator = ARTIFACT_OPERATORS[CAPABILITY]
    config = operator.config_model.model_validate({
        "group_keys": ["reference_date"],
        "fields": {"location": {"attributes": ["site"]}},
        "accepted_only": True,
    })
    source = tmp_path / "observations.json"
    source.write_text(json.dumps([
        observation("bad-review", "site", "west", review={"unknown": True}),
        observation("draft-only", "site", "west"),
        {**observation("nonfinite", "site", 0, review="accepted"), "value_json": "1e400"},
    ]), encoding="utf-8")
    result = operator.execute(config, {"observations": source}, workspace=tmp_path, provider=None)
    dataset = result["dataset"]
    assert isinstance(dataset, ArtifactPayload)
    output = tmp_path / "assembly.parquet"
    output.write_bytes(dataset.content)
    staged = read_dataset(output)
    assert staged.records == ()
    assert set(staged.metadata.field_names) == {
        "record_id", "record_status", "entity_id", "reference_date", "location", "field_lineage_json",
    }
    report = json.loads(result["report"])
    assert report["complete_record_count"] == 0
    assert [(item["observation_id"], item["reason"]) for item in report["unresolved_observations"]] == [
        ("bad-review", "ineligible_review_status"), ("draft-only", "ineligible_review_status"),
        ("nonfinite", "missing_or_invalid_value"),
    ]


def test_materialized_record_assembly_reaches_review_and_exports_related_products(tmp_path):
    uri = "https://public.example/fictional-location"
    values = {"longitude": -12.5, "latitude": 4.5, "height": 3}

    def extract(request):
        return {"observations": [
            {
                "observation_id": name, "entity_id": "instrument-a", "entity_type": "instrument",
                "entity_label": "Instrument A", "attribute_id": name, "value_json": json.dumps(value),
                "unit": "m" if name == "height" else "degree",
                "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
                "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}",
                "temporal_context_json": '{"reference_date":"2025-01-31"}',
            }
            for name, value in values.items()
        ]}

    task = ScientificTask(task_id="assembly", objective="Create the instrument record and map.", parameters={})
    capabilities = ["evidence_extraction", "scientific_validation", CAPABILITY,
                    "geographic_dataset_construction"]
    def binding(source, port):
        return {"source": source, "port": port}

    package = ProjectPackage.model_validate({
        "project_id": "record-assembly", "package_version": "1.0.0", "name": "Record assembly",
        "objective": task.objective, "required_capabilities": capabilities, "ontology": {},
        "output_schema": {"type": "object", "properties": {
            field: {"type": "number"} for field in values
        }},
        "agents": [{"agent_id": "construct", "purpose": task.objective, "instructions": "Use cited values.",
                    "capabilities": capabilities, "completion_criteria": ["Complete the draft record."]}],
        "validation_policy": {"policy_id": "verify", "version": "1.0.0", "semantic_validation_required": False},
        "extensions": {
            "observation_handoff": {"version": "1.0", "datasets": {"observations": {"attributes": list(values)}}},
            "artifact_workflow": {"version": "1.0", "inputs": {"observations": "scientific_dataset"}, "steps": [
                {"operation_id": "assemble", "capability_id": CAPABILITY,
                 "bindings": {"observations": binding("input", "observations")},
                 "configuration": {"group_keys": ["reference_date"], "fields": {
                     field: {"attributes": [field], "unit": "m" if field == "height" else "degree"}
                     for field in values
                 }}},
                {"operation_id": "construct", "capability_id": "geographic_dataset_construction",
                 "bindings": {"dataset": binding("assemble", "dataset")},
                 "configuration": {"crs": "OGC:CRS84", "longitude_field": "longitude",
                                   "latitude_field": "latitude", "feature_id_field": "record_id"}},
            ], "deliverables": {"table": binding("assemble", "dataset"), "map": binding("construct", "dataset"),
                                "assembly_report": binding("assemble", "report")}},
        },
    })
    application = ResearchApplication(tmp_path, extraction_backend=MockReasoningBackend(extract),
                                      allow_unregistered_experimental=True)
    result = application.execute_local(package, task, (EvidenceInput(
        source_uri=uri, media_type="text/plain",
        content=b"On January 31, 2025, Instrument A at -12.5 longitude, 4.5 latitude measured a height of 3 m.",
    ),), run_id="records", approval=ExecutionApproval.EXPERIMENTAL)
    assert result.workflow.state is WorkflowState.REQUIRES_HUMAN_INPUT, {
        operation_id: operation.error for operation_id, operation in result.workflow.operations.items()
        if operation.error
    }
    service = application.artifact_workflows
    assert service.inspect("records")["deliverables"]["table"]["input_ids"] == [
        result.workflow.operations["artifact-inputs"].output["artifacts"]["observations"]
    ]
    review = ArtifactReview(accepted=True, actor="synthetic-reviewer", rationale="Checked record and map.")
    with pytest.raises(ValueError, match="source observations"):
        service.review("records", decision=review)
    for source in application.observations():
        application.review.accept(source.observation_id, reviewer_id="synthetic-reviewer", rationale="Checked source.")
    assert service.review("records", decision=review).state is WorkflowState.COMPLETED
    table = json.loads(service.export("records", "table"))
    point = json.loads(service.export("records", "map"))["features"][0]
    assert point["id"] == table[0]["record_id"]
    assert point["geometry"]["coordinates"] == [-12.5, 4.5]
    field = json.loads(table[0]["field_lineage_json"])["height"][0]
    assert field["observation_id"] in {item.observation_id for item in application.observations()}
    assert field["evidence"][0]["source_uri"] == uri
    assert json.loads(service.export("records", "assembly_report"))["complete_record_count"] == 1
