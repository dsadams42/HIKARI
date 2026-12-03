from uuid import uuid4

import pytest
import test_browser_workspace

from hikari.backends.mock import MockReasoningBackend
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
