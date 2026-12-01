from pathlib import Path
from contextlib import closing
import http.client
import json
import socket
import sqlite3
import threading
import time
from uuid import uuid4

import pytest
import uvicorn

from hikari.backends.mock import MockReasoningBackend
from hikari.workbench.browser.jobs import Jobs
from hikari.workbench.browser.materials import Upload, UploadRole, prepare_materials
from hikari.workbench.browser.server import create_app


def test_mixed_materials_keep_pairs_and_downstream_requirements_separate(tmp_path: Path) -> None:
    materials = prepare_materials(
        tmp_path,
        (
            Upload("north-input.json", b'{"region":"north"}', UploadRole.INPUT, "north"),
            Upload("north-output.csv", b"station,value\nA,12\n", UploadRole.OUTPUT, "north"),
            Upload("import-template.csv", b"station,value,evidence_status\n", UploadRole.DOWNSTREAM),
        ),
        project_id="monitoring",
        objective="Collect station values.",
        context="Record missing values explicitly.",
    )
    assert materials.collection is not None
    assert len(materials.collection.demonstrations) == 1
    assert materials.supporting_materials[0]["role"] == "downstream"
    assert "evidence_status" in materials.collection.supplementary_context.original_content
    assert (tmp_path / "demonstrations" / "example-001" / "output.csv").read_bytes() == (
        b"station,value\nA,12\n"
    )


def test_an_incomplete_pair_is_rejected_before_ingestion(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="complete JSON and CSV pair"):
        prepare_materials(
            tmp_path,
            (Upload("north-input.json", b"{}", UploadRole.INPUT, "north"),),
            project_id="monitoring", objective="", context="",
        )
    assert not (tmp_path / "demonstrations").exists()


def test_workbench_restart_surfaces_interrupted_job(tmp_path: Path) -> None:
    initial = Jobs(tmp_path)
    initial.close()
    with closing(sqlite3.connect(initial.path)) as database, database:
        database.execute(
            "INSERT INTO jobs (id, project_id, kind, state, stage, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("run-incomplete", "project-station", "run", "running", "Processing evidence", "2026-11-28"),
        )
    reopened = Jobs(tmp_path)
    try:
        record = reopened.get("project-station", "run-incomplete")
        assert record["state"] == "interrupted"
        assert "stopped" in record["error"]
    finally:
        reopened.close()


def synthetic_backend(exposed):
    def respond(request):
        if "-feasibility-" in request.request_id:
            return {"summary": "Read one supplied document.", "evidence_mode": "local", "steps": [
                {"step_id": "parse", "capability_id": "document_parsing", "purpose": "Parse supplied evidence.",
                 "depends_on": []},
                {"step_id": "read", "capability_id": "evidence_extraction", "purpose": "Read a cited measurement.",
                 "depends_on": ["parse"]},
            ]}
        if "-round-" in request.request_id:
            return {
                "understanding": "Read a station temperature with a citation.",
                "deliverables": ["observations"], "operations": ["evidence_extraction"],
                "requirements": [{
                    "requirement_id": "temperature-kind", "dimension": "scientific_semantics",
                    "knowledge_type": "semantic", "statement": "Extract a reported value.",
                    "origin": "model_proposal", "scope": "workflow",
                }], "issues": [], "resource_requests": [],
                "acceptance_checks": ["Report only supported measurements."],
            }
        if request.request_id.startswith("formulation-"):
            assert request.context["scientific_task_brief"]["assessment"]["deliverables"] == ["observations"]
            return {
                "project_summary": "Read a station temperature.",
                "scientific_objectives": ["Collect explicitly reported temperature."],
                "target_entities": [{"entity_type": "station", "description": "Monitoring station."}],
                "attributes": [{"attribute_id": "temperature", "description": "Temperature in C.",
                                "json_type": "number", "unit": "C", "required": True}],
                "task_variables": [{"variable_id": "region", "input_path": "region", "description": "Station region.",
                                    "data_type": "string"}],
                "source_categories": ["Field reports"], "search_terminology": ["temperature"],
                "evidence_requirements": ["Cite the original report."],
                "validation_requirements": ["Review the numeric value in context."],
                "methodology_alternatives": [
                    {"alternative_id": "direct", "description": "Extract directly.", "tradeoffs": ["Precise source scope."]},
                    {"alternative_id": "unresolved", "description": "Abstain when uncertain.", "tradeoffs": ["Reduced coverage."]},
                ],
                "required_capabilities": ["evidence_extraction"],
            }
        if request.request_id.startswith("adapt-"):
            exposed.append(request.context)
            return {
                "project_summary": "Collect cited station measurements.",
                "scientific_objective": "Extract a supported temperature.",
                "entity_types": ["station"],
                "attribute_definitions": [{"name": "temperature", "description": "Temperature."}],
                "knowledge_assertions": [],
                "task_variables": [{"input_path": "region", "description": "Station region.", "data_type": "string"}],
                "conditional_requirements": [],
                "unresolved_requirements": [],
                "required_capabilities": ["evidence_extraction"],
                "additional_capability_gaps": [],
            }
        fragment = request.context["evidence_fragments"][0]["fragment_id"]
        return {"observations": [{
            "observation_id": "measurement", "entity_id": "station-a", "entity_type": "station",
            "entity_label": "Station A", "attribute_id": "temperature", "value_json": "12",
            "unit": "C", "evidence_fragment_ids": [fragment], "missing_reason": "",
            "conflict_group": "", "geographic_context_json": "{}",
        }]}
    return MockReasoningBackend(respond)


@pytest.fixture
def browser_api(tmp_path: Path):
    """Drive the real loopback server without external model or provider calls."""
    exposed = []
    app = create_app(tmp_path, backend_factory=lambda _: synthetic_backend(exposed))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        for _ in range(150):
            if server.started:
                break
            time.sleep(0.02)
        assert server.started

        def send(method, path, *, data=None, files=None, origin=None):
            headers = {"X-Hikari-Request": "1"}
            if origin is not None:
                headers["Origin"] = origin
            body = None
            if files is not None:
                boundary = uuid4().hex
                separator = f"--{boundary}\r\n".encode()
                chunks = [separator, b'Content-Disposition: form-data; name="metadata"\r\n\r\n',
                          json.dumps(data).encode(), b"\r\n"]
                for name, content in files:
                    chunks.extend([
                        separator, f'Content-Disposition: form-data; name="files"; filename="{name}"\r\n\r\n'.encode(),
                        content, b"\r\n",
                    ])
                chunks.append(f"--{boundary}--\r\n".encode())
                body = b"".join(chunks)
                headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
            elif data is not None:
                body = json.dumps(data).encode()
                headers["Content-Type"] = "application/json"
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                connection.request(method, path, body=body, headers=headers)
                response = connection.getresponse()
                content = response.read()
                if response.headers["Content-Type"].startswith("application/json"):
                    content = json.loads(content)
                return response.status, content
            finally:
                connection.close()

        try:
            yield send, exposed
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


def _finished(send, url: str) -> dict:
    for _ in range(150):
        status, payload = send("GET", url)
        assert status == 200, payload
        if payload["state"] not in {"queued", "running"}:
            assert payload["state"] == "finished", payload
            return payload
        time.sleep(0.03)
    pytest.fail("Browser job did not finish")


def test_browser_serves_workbench_modules(browser_api) -> None:
    send, _ = browser_api
    assert b'type="module"' in send("GET", "/")[1]
    _, app = send("GET", "/assets/app.js")
    for name, export in (("workflow-diagram.mjs", b"function workflowDiagram"),
                         ("upload-files.mjs", b"function droppedFiles")):
        assert f'from "./{name}"'.encode() in app
        status, script = send("GET", f"/assets/{name}")
        assert status == 200
        assert export in script


@pytest.mark.parametrize("action", ["attach", "explore"])
def test_guided_uploads_accept_files_above_the_json_request_limit(browser_api, action: str) -> None:
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Stations", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "daily-readings", "objective": "Collect station readings."},
    })
    assert status == 201, intake
    prefix = "/api/projects/" + intake["intent"]["project_id"]
    intake_path = prefix + "/intakes/" + intake["session_id"]
    if action == "attach":
        status, payload = send("POST", intake_path + "/attach", data={
            "name": "reports.txt", "roles": ["context"],
        }, files=[("reports.txt", b"Station measurements\n" * 4000)])
        assert status == 200, payload
    else:
        status, payload = send("POST", intake_path + "/explore", data={
            "query": "station reports", "revision": intake["revision"], "mode": "replay",
        }, files=[("replay.json", b'{"searches":{}}' + b" " * 70_000)])
        assert status == 202, payload
        _finished(send, prefix + "/jobs/" + payload["id"] + "?workflow=daily-readings")
    status, _ = send("POST", intake_path + "/advance", data={"oversized": "x" * 70_000})
    assert status == 413


def test_guided_browser_intake_builds_and_reuses_an_independent_workflow(browser_api) -> None:
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Stations", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "daily-readings", "objective": "Collect station readings.",
                   "downstream_use": "Join on the station code."},
    })
    assert status == 201, intake
    project_id = intake["intent"]["project_id"]
    prefix = f"/api/projects/{project_id}"
    workflow = "?workflow=daily-readings"
    action = prefix + "/intakes/" + intake["session_id"]
    status, _ = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": False})
    assert status == 400
    status, job = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    assert state["intake"]["readiness"] == "ready_for_candidate"
    status, blocked = send("POST", action + "/build", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 400 and "feasibility" in blocked["error"]
    status, job = send("POST", action + "/feasibility", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    assert state["intake"]["feasibility"]["verdict"] == "pilot_ready"
    status, job = send("POST", action + "/build", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    package = state["candidate"]["package"]
    assert package["extensions"]["scientific_intent"]["workflow_id"] == "daily-readings"
    assert package["extensions"]["scientific_intent"]["feasibility_basis_sha256"] == state["intake"]["feasibility"]["basis_sha256"]
    proposal = next(item for item in state["candidate"]["ledger"]["assertions"]
                    if item["description"] == "Extract a reported value.")
    assert proposal["status"] == "tentatively_inferred"
    assert proposal["assertion_id"] not in {item["rule_id"] for item in package["knowledge_rules"]}
    status, response = send("POST", prefix + "/approve" + workflow, data={
        "digest": state["candidate_digest"], "actor": "reader", "rationale": "Confirmed bounded extraction.",
        "pilot": True,
    })
    assert status == 200, response
    assert send("GET", prefix + workflow)[1]["active"]["state"] == "approved_for_bounded_pilot"
    status, sibling = send("POST", prefix + "/intakes", data={
        "workflow_id": "station-audit", "objective": "Check an existing station register against source evidence.",
    })
    assert status == 201, sibling
    other = send("GET", prefix + "?workflow=station-audit")[1]
    assert other["active_package"] is None
    assert len(other["intakes"]) == 2
    status, job = send("POST", prefix + "/runs" + workflow, data={
        "request_id": str(uuid4()), "digest": state["candidate_digest"], "authorized": True,
        "objective": package["objective"], "parameters": {"region": "east"}, "rounds": 1,
    }, files=[("unseen-station.txt", b"Fictional station A reported 12 C.")])
    assert status == 202, job
    completed = _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    assert completed["result"]["state"] == "requires_human_input"
    result = send("GET", prefix + "/runs/" + job["id"] + workflow)[1]
    assert result["observations"][0]["review_status"] == "draft"
    observation_id = result["observations"][0]["observation_id"]
    status, review = send("POST", prefix + "/runs/" + job["id"] + "/observations/" + observation_id + workflow, data={
        "action": "accept", "actor": "reader", "rationale": "Verified the fictional pilot source.",
    })
    assert status == 200, review
    status, response = send("POST", prefix + "/approve" + workflow, data={
        "digest": state["candidate_digest"], "actor": "reader", "rationale": "Approved after reviewing the pilot.",
    })
    assert status == 200, response
    assert send("GET", prefix + workflow)[1]["active"]["state"] == "approved_for_supervised_experimentation"


@pytest.mark.parametrize("objective", ["", "Collect cited field measurements."])
def test_guided_demonstrations_use_existing_adapter(tmp_path: Path, objective: str) -> None:
    from hikari.initialization.elicitation import Elicitation, IntakeInput
    from hikari.initialization.elicitation_models import IntakeResource
    from hikari.initialization.guided import build_guided_workflow
    from hikari.initialization.models import OnboardingMode

    observed = []
    base_backend = synthetic_backend(observed)

    def respond(request):
        output = base_backend.reason(request).structured_output
        if "-round-" in request.request_id:
            review = next(item for item in request.context["resource_inventory"] if item["name"] == "review.txt")
            return {**output, "resource_reviews": [{
                "resource_id": review["resource_id"], "suggested_role": "reviewed_example",
                "usefulness": "supporting", "reason": "Documents accepted evidence.",
            }]}
        return output

    backend = MockReasoningBackend(respond)
    engine = Elicitation(tmp_path / "intake", backend)
    mode = OnboardingMode.HYBRID if objective else OnboardingMode.DEMONSTRATION_DRIVEN
    session = engine.start(IntakeInput(
        project_id="station-project", workflow_id="readings", objective=objective, mode=mode,
    ))
    for name, role, content in (
        ("earlier.json", "historical_input", b'{"region": "fictional"}'),
        ("records.csv", "historical_output", b"temperature\n12\n"),
        ("review.txt", None, b"Observed value appears in the station report."),
    ):
        session = engine.attach(session.session_id, IntakeResource.model_validate({
            "name": name, "roles": [role] if role else [], "pair": "earlier" if role else "",
            "transfer_allowed": True,
        }), content)
    engine.advance(session.session_id, authorized=True)
    engine.assess_feasibility(session.session_id, authorized=True)
    outcome, brief = build_guided_workflow(
        engine, session.session_id, project_name="Fictional project", authorized=True,
        acknowledge_pilot_assumptions=False, output=tmp_path / "candidate", backend=backend,
    )
    assert outcome.mode == mode and outcome.package.demonstration_ids
    assert observed[0]["scientific_task_brief"]["session_id"] == brief.session_id
    assert [item["name"] for item in observed[0]["supporting_materials"]] == ["review.txt"]
    assert "station report" in observed[0]["supporting_materials"][0]["excerpts"]


def test_browser_build_approve_run_reopen_review_and_export(browser_api) -> None:
    send, exposed = browser_api
    assert b"Start guided intake" in send("GET", "/")[1]
    upload = [
        ("north-input.json", b'{"region":"north"}'),
        ("north-output.csv", b"temperature\n12\n"),
        ("south-input.json", b'{"region":"south"}'),
        ("south-output.csv", b"temperature\n16\n"),
        ("import-template.csv", b"temperature,evidence_status\n"),
    ]
    metadata = {
        "request_id": str(uuid4()), "name": "Station inventory.exe", "authorized": True,
        "files": [
            {"role": "input", "pair": "north"}, {"role": "output", "pair": "north"},
            {"role": "input", "pair": "south"}, {"role": "output", "pair": "south"},
            {"role": "downstream"},
        ],
    }
    status, data = send("POST", "/api/projects", data=metadata, files=upload, origin="https://unrelated.test")
    assert status == 403
    status, data = send("POST", "/api/projects", data={**metadata, "authorized": False}, files=upload)
    assert status == 400
    status, data = send("POST", "/api/projects", data=metadata, files=upload)
    assert status == 202, data
    project_id = data["project_id"]
    prefix = "/api/projects/" + project_id
    job_id = data["job"]["id"]
    same = send("POST", "/api/projects", data=metadata, files=upload)[1]
    assert same["job"]["id"] == job_id
    _finished(send, prefix + "/jobs/" + job_id)
    _, project = send("GET", prefix)
    assert len(exposed) == 1
    assert "evidence_status" in exposed[0]["supplementary_context"]
    assert project["name"] == "Station inventory.exe"
    assert project["active"] is None
    assert project["candidate"]["package"]["task_variables"][0]["input_path"] == "region"
    assert [item["role"] for item in project["uploads"]] == ["input", "output", "input", "output", "downstream"]

    status, approved = send("POST", prefix + "/approve", data={
        "digest": project["candidate_digest"], "actor": "reader", "rationale": "Synthetic pilot.",
    })
    assert status == 200, approved
    status, run = send("POST", prefix + "/runs", data={
        "request_id": str(uuid4()), "digest": project["candidate_digest"], "authorized": True,
        "objective": "Collect from an unseen station.", "parameters": {"region": "east"},
    }, files=[("field-notes.txt", b"Synthetic station A reported 12 C.")])
    assert status == 202, run
    completed = _finished(send, prefix + "/jobs/" + run["id"])
    assert completed["result"]["state"] == "requires_human_input"
    assert send("GET", prefix)[1]["jobs"][0]["id"] == run["id"]
    run_path = prefix + "/runs/" + run["id"]
    snapshot = send("GET", run_path)[1]
    assert snapshot["package_version"] == "0.1.0"
    (row,) = snapshot["observations"]
    assert row["review_status"] == "draft"
    decision = {"actor": "reader", "rationale": "Finish the synthetic review."}
    assert send("POST", run_path + "/complete-review", data=decision)[0] == 400
    observation = run_path + "/observations/" + row["observation_id"]
    _, details = send("GET", observation)
    assert details["evidence"][0]["content"] == "Synthetic station A reported 12 C."
    artifact = details["evidence"][0]["artifact_id"]
    assert send("GET", observation + "/sources/" + artifact)[1] == b"Synthetic station A reported 12 C."
    status, details = send("POST", observation, data={
        "action": "accept", "actor": "reader", "rationale": "Checked against field notes.",
    })
    assert status == 200, details
    assert details["status"] == "accepted"
    status, closed = send("POST", run_path + "/complete-review", data=decision)
    assert status == 200 and closed["state"] == "completed"
    status, exported = send("POST", run_path + "/export", data={})
    assert status == 200, exported
    assert json.loads(send("GET", exported["downloads"]["accepted_json"])[1]) == [{"temperature": 12}]
    provenance = json.loads(send("GET", exported["downloads"]["provenance"])[1])
    assert provenance["fixed_evidence"]["corpus"]["sources"][0]["source_uri"] == "upload:field-notes.txt"
    assert provenance["fixed_evidence"]["package_digest"] == project["candidate_digest"]

    status, revised = send("POST", prefix + "/revision", data={
        "authorized": True, "feedback": "Keep missing readings separate from zero.",
    })
    assert status == 202, revised
    _finished(send, prefix + "/jobs/" + revised["id"])
    _, revisited = send("GET", prefix)
    assert revisited["candidate"]["package"]["package_version"] == "0.1.1"
    assert revisited["candidate"]["parent_package_digest"] == project["candidate_digest"]
    assert revisited["active"]["package_digest"] == project["candidate_digest"]
    assert send("GET", run_path)[1]["package_version"] == "0.1.0"
    assert "Keep missing readings separate from zero." in exposed[-1]["supplementary_context"]
