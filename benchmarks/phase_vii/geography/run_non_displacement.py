"""Exercise exact geographic grounding on a synthetic river-monitoring task."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from pyarrow import BufferReader, parquet

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactRef, ArtifactScope


CAPABILITY = "geographic_reference_resolution"
POLICY = {
    "observation_id_field": "reading_id",
    "observation_grain_field": "reporting_grain",
    "expected_grain": "basin",
    "observation_start_field": "sampling_from",
    "observation_end_field": "sampling_through",
    "observation_identifier_field": "register_code",
    "reference_id_field": "basin_code",
    "observation_name_field": "basin",
    "reference_name_field": "formal_name",
    "scope_fields": {"river_system": "parent_system"},
    "reference_vintage": "fictional-basin-register-2024",
    "reference_valid_from": "2024-01-01",
    "reference_valid_through": "2024-12-31",
    "reference_basis": "The controlled fixture defines the 2024 register and the basin measurement support.",
}


def step(identifier, capability, inputs, configuration=None):
    return {"operation_id": identifier, "capability_id": capability, "bindings": inputs,
            "configuration": configuration or {}}


def bind(source, port):
    return {"source": source, "port": port}


def feature(code, parent, west):
    return {"type": "Feature", "properties": {"formal_name": "Upper Willow", "parent_system": parent,
                                            "basin_code": code},
            "geometry": {"type": "Polygon", "coordinates": [
                [[west, 39], [west + 1, 39], [west + 1, 40], [west, 40], [west, 39]],
            ]}}


def resource(value, media_type="application/json"):
    return ArtifactResource(content=json.dumps(value, sort_keys=True).encode(), media_type=media_type)


def execute(workspace):
    steps = [
        step("resolve", CAPABILITY, {"observations": bind("input", "readings"), "reference": bind("input", "basins")}, POLICY),
        step("table", "parquet_export", {"dataset": bind("resolve", "relationships")}),
        step("geography", "geoparquet_export", {"dataset": bind("resolve", "geography")}),
        step("inspect", "artifact_readback", {"dataset": bind("table", "dataset"),
                                             "related_dataset": bind("geography", "dataset")}, {"products": {
            "dataset": {"format": "parquet", "primary_key": ["observation_id"], "relations": {
                "support": {"fields": ["reference_id"], "target": "related_dataset", "nullable": True},
            }},
            "related_dataset": {"format": "geoparquet", "primary_key": ["reference_id"], "crs": "OGC:CRS84"},
        }}),
    ]
    capabilities = [item["capability_id"] for item in steps]
    task = ScientificTask(task_id="basin-nitrate", objective="Ground basin-level nitrate monitoring observations.", parameters={})
    package = ProjectPackage.model_validate({
        "project_id": "river-monitoring", "package_version": "1.0.0", "name": "River monitoring",
        "objective": task.objective, "required_capabilities": capabilities, "ontology": {},
        "output_schema": {"type": "object"},
        "agents": [{"agent_id": "study", "purpose": "Match basin identities", "instructions": "Use the supplied register.",
                    "capabilities": capabilities, "completion_criteria": ["Keep unresolved observations visible."]}],
        "extensions": {"artifact_workflow": {"version": "1.0",
            "inputs": {"readings": "scientific_dataset", "basins": "geographic_dataset"}, "steps": steps,
            "deliverables": {"relationships": bind("table", "dataset"), "geography": bind("geography", "dataset"),
                             "resolution": bind("resolve", "report"), "readback": bind("inspect", "report")}}},
    })
    west = {"basin": "Upper Willow", "river_system": "West Fork", "sampling_from": "2024-06-01",
            "sampling_through": "2024-06-07", "reporting_grain": "basin"}
    resources = {
        "readings": resource([
            {**west, "reading_id": "reading-west", "basin": " UPPER WILLOW ", "nitrate_mg_l": 1.2},
            {**west, "reading_id": "reading-east", "river_system": "East Fork", "register_code": "E-WILLOW",
             "nitrate_mg_l": 1.4},
            {**west, "reading_id": "reading-group", "reporting_grain": "multi-basin group", "nitrate_mg_l": 1.3},
            {**west, "reading_id": "reading-later", "sampling_from": "2025-06-01", "sampling_through": "2025-06-07",
             "nitrate_mg_l": 1.1},
        ]),
        "basins": resource({"type": "FeatureCollection", "features": [
            feature("W-WILLOW", "West Fork", 12), feature("E-WILLOW", "East Fork", 14),
        ]}, "application/geo+json"),
    }
    service = ResearchApplication(workspace, extraction_backend=MockReasoningBackend({}),
                                  allow_unregistered_experimental=True).artifact_workflows
    run = service.start(package, task, resources, run_id=task.task_id, approval=ExecutionApproval.EXPERIMENTAL)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {
        key: operation.error for key, operation in run.operations.items() if operation.error}
    assert run.reasoning_calls == run.tool_calls == 0
    deliverables = {name: ArtifactRef.model_validate(item)
                    for name, item in service.inspect(run.run_id)["deliverables"].items()}
    content = {name: service.store.read(ref.artifact_id, scope=ArtifactScope(
        project_id=ref.project_id, package_digest=ref.package_digest, task_id=ref.task_id, run_id=ref.run_id,
    )) for name, ref in deliverables.items()}
    relationships = parquet.read_table(BufferReader(content["relationships"]), use_threads=False)
    geography = parquet.read_table(BufferReader(content["geography"]), use_threads=False)
    readback = json.loads(content["readback"])
    assert list(zip(relationships["observation_id"].to_pylist(), relationships["reference_id"].to_pylist(), strict=True)) == [
        ("reading-west", "W-WILLOW"), ("reading-east", "E-WILLOW"), ("reading-group", None), ("reading-later", None),
    ]
    assert relationships["reason"].to_pylist() == [None, None, "grain_conflict", "outside_reference_validity"]
    assert geography["reference_id"].to_pylist() == ["W-WILLOW", "E-WILLOW"]
    assert readback["valid"] and readback["relations"]["dataset"]["support"]["resolved"] == 2
    assert readback["relations"]["dataset"]["support"]["unresolved_null"] == 2
    assert "nitrate_mg_l" not in geography.schema.names and "nitrate_mg_l" not in relationships.schema.names
    assert service.inspect(run.run_id)["review"] is None
    return {"case": "Synthetic nitrate monitoring across two basins", "workflow_state": run.state.value,
            "reasoning_calls": run.reasoning_calls, "tool_calls": run.tool_calls,
            "scientific_authority": "controlled fixture only; independent review pending",
            "artifacts": {item: {"sha256": ref.content_hash, "artifact_type": ref.artifact_type,
                                 "review_status": ref.review_status} for item, ref in deliverables.items()},
            "reference_ids": geography["reference_id"].to_pylist(), "relationships": relationships.to_pylist(),
            "resolution": json.loads(content["resolution"]), "structural_readback": readback}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        receipt = execute(Path(temporary))
    args.output.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
