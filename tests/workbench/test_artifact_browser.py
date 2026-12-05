from uuid import uuid4

import pytest
import test_browser_workspace

from hikari.adaptation.ledger import KnowledgeLedger
from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.models import OnboardingMode
from hikari.initialization.service import InitializationOutcome
from hikari.projects.models import ProjectPackage
from hikari.workbench.browser.workspace import Workspace
from test_browser_workspace import _finished, browser_api


def _proposal(request):
    assert request.context["available_inputs"] == {"summary": "coverage_summary"}
    assert request.available_tools == ()
    return {"unresolved": [], "workflow": {
        "version": "1.0", "steps": [{
            "operation_id": "prioritize", "capability_id": "inventory_coverage_planning",
            "configuration_json": '{"limit": 2}',
            "bindings": [{"name": "coverage_summary", "source": "input", "port": "summary"}],
            "depends_on": [],
        }],
        "deliverables": [{"name": "priorities", "source": "prioritize", "port": "plan"}],
    }}


@pytest.fixture
def artifact_browser_api(request, monkeypatch):
    monkeypatch.setattr(test_browser_workspace, "synthetic_backend", lambda *_args, **_kwargs: MockReasoningBackend(_proposal))
    return request.getfixturevalue("browser_api")[0]


def test_browser_artifact_draft_approval_run_review_and_export(artifact_browser_api):
    send = artifact_browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Coverage", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "initial", "objective": "Track coverage."},
    })
    assert status == 201
    project = intake["intent"]["project_id"]
    base = f"/api/projects/{project}/artifacts"
    draft_request = {
        "request_id": str(uuid4()), "objective": "Prioritize observed coverage gaps.",
        "inputs": {"summary": "coverage_summary"}, "deliverables": {"priorities": "coverage_plan"},
    }
    assert send("POST", base + "/propose", data={**draft_request, "authorized": False})[0] == 400
    status, draft = send("POST", base + "/propose", data={**draft_request, "authorized": True})
    assert status == 202, draft
    preview = _finished(send, base + "/jobs/" + draft["id"])["result"]
    assert [item["operation_id"] for item in preview["operations"]] == ["artifact-inputs", "prioritize", "artifact-review"]
    assert preview["operations"][1]["depends_on"] == ["artifact-inputs"]
    approval = {"digest": preview["digest"], "actor": "Scientist", "rationale": "Checked the inputs, rules and output."}
    assert send("POST", base + "/approve", data={**approval, "pilot": True})[0] == 200
    assert send("GET", base)[1]["active"]["pilot"] is True
    metadata = {"request_id": str(uuid4()), "digest": preview["digest"]}
    csv = (b"dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
           b"v1,quill,Quill County,roof material,20,2,0.5\n")
    status, start = send("POST", base + "/runs", data=metadata, files=[("summary", "summary.csv", csv)])
    assert status == 202, start
    run_id = _finished(send, base + "/jobs/" + start["id"])["result"]["run_id"]
    run = base + "/runs/" + run_id
    details = send("GET", run)[1]
    assert details["run"]["state"] == "requires_human_input"
    output = details["deliverables"]["priorities"]
    assert send("GET", run + "/items/" + output["artifact_id"])[1]["data"]["targets"][0]["labels_needed"] == 8
    assert send("GET", run + "/export/priorities")[0] == 400
    assert send("POST", run + "/review", data={
        "actor": "Scientist", "rationale": "Counts and coverage scope checked.", "accepted": True,
    })[0] == 200
    status, exported = send("GET", run + "/export/priorities")
    assert status == 200, exported
    assert exported["targets"][0]["labels_needed"] == 8
    assert send("POST", run + "/review", data={
        "actor": "Scientist", "rationale": "A second decision would rewrite the recorded review.", "accepted": False,
    })[0] == 400
    assert send("POST", base + "/approve", data=approval)[0] == 200
    assert send("GET", base)[1]["active"]["pilot"] is False
    assert send("GET", f"/api/projects/{project}")[1]["active_package"] is None



def test_composed_browser_run_reviews_source_observations_before_export(tmp_path, request, monkeypatch):
    def respond(reasoning):
        if "observation_handoff" in reasoning.context:
            assert "reading" in reasoning.context["observation_handoff"]["attributes"]
            return {"unresolved": [], "observation_views": [{"name": "readings", "attributes": ["reading"], "fields": []}],
                    "workflow": {"version": "1.0", "steps": [{
                        "operation_id": "publish", "capability_id": "parquet_export", "configuration_json": "{}",
                        "bindings": [{"name": "dataset", "source": "input", "port": "readings"}], "depends_on": [],
                    }], "deliverables": [{"name": "table", "source": "publish", "port": "dataset"}]}}
        fragment = reasoning.context["evidence_fragments"][0]["fragment_id"]
        return {"observations": [{
            "observation_id": "reading-one", "entity_id": "sensor-one", "entity_type": "sensor",
            "entity_label": "Sensor 1", "attribute_id": "reading", "value_json": "18", "unit": "C",
            "evidence_fragment_ids": [fragment], "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}",
        }]}

    monkeypatch.setattr(test_browser_workspace, "synthetic_backend", lambda *_args, **_kwargs: MockReasoningBackend(respond))
    send, _ = request.getfixturevalue("browser_api")
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Readings", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "initial", "objective": "Read station temperatures."},
    })
    assert status == 201
    project = intake["intent"]["project_id"]
    workspace = Workspace(tmp_path)
    package = ProjectPackage.model_validate({
        "project_id": project, "package_version": "1.0.0", "name": "Readings", "objective": "Read station temperatures.",
        "required_capabilities": ["evidence_extraction", "scientific_validation"], "ontology": {},
        "output_schema": {"type": "object", "properties": {"reading": {"type": "integer"}}},
        "agents": [{"agent_id": "read", "purpose": "Read station values", "instructions": "Cite actual evidence.",
                    "capabilities": ["evidence_extraction"], "completion_criteria": ["Review output."]}],
        "validation_policy": {"policy_id": "check", "version": "1.0.0", "semantic_validation_required": False},
    })
    workspace._save_candidate(workspace.project(project), InitializationOutcome(
        mode=OnboardingMode.OBJECTIVE_DRIVEN, package=package, ledger=KnowledgeLedger(project_id=project, assertions=()),
    ))
    base = f"/api/projects/{project}/artifacts"
    assert send("GET", base)[1]["observation_candidate_available"]
    status, draft = send("POST", base + "/propose", data={
        "request_id": str(uuid4()), "objective": "Publish supported readings.", "inputs": {},
        "deliverables": {"table": "parquet_table"}, "compose_observations": True, "authorized": True,
    })
    assert status == 202, draft
    preview = _finished(send, base + "/jobs/" + draft["id"])["result"]
    assert preview["observation_handoff"]["datasets"]["readings"]["attributes"] == ["reading"]
    assert "artifact-inputs" in [operation["operation_id"] for operation in preview["operations"]]
    assert send("POST", base + "/approve", data={
        "digest": preview["digest"], "actor": "Scientist", "rationale": "Checked the dataset view.", "pilot": True,
    })[0] == 200
    status, start = send("POST", base + "/runs", data={
        "request_id": str(uuid4()), "digest": preview["digest"], "reasoning_authorized": True,
    }, files=[("source-1", "source.txt", b"Sensor 1 recorded 18 C.")])
    assert status == 202, start
    run_id = _finished(send, base + "/jobs/" + start["id"])["result"]["run_id"]
    run = base + "/runs/" + run_id
    transfer = send("GET", run)[1]["observation_materialization"]
    assert transfer["row_counts"] == {"readings": 1}
    observation_id, = transfer["observation_ids"]
    observation = f"/api/projects/{project}/runs/{run_id}/observations/{observation_id}"
    assert send("GET", observation)[1]["evidence"][0]["source_uri"] == "supplied-evidence:source-1"
    decision = {"actor": "Scientist", "rationale": "Checked the cited source."}
    assert send("POST", run + "/review", data={**decision, "accepted": True})[0] == 400
    assert send("POST", observation, data={**decision, "action": "accept"})[1]["status"] == "accepted"
    assert send("POST", run + "/review", data={**decision, "accepted": True})[0] == 200
    status, data = send("GET", run + "/export/table")
    assert status == 200
    assert data.startswith(b"PAR1")
