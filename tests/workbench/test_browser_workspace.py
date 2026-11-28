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


def test_browser_build_approve_run_reopen_review_and_export(browser_api) -> None:
    send, exposed = browser_api
    assert b"Build my workflow" in send("GET", "/")[1]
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
    assert send("GET", run_path)[1]["observations"][0]["review_status"] == "draft"
    observation = run_path + "/observations/measurement"
    _, details = send("GET", observation)
    assert details["evidence"][0]["content"] == "Synthetic station A reported 12 C."
    artifact = details["evidence"][0]["artifact_id"]
    assert send("GET", observation + "/sources/" + artifact)[1] == b"Synthetic station A reported 12 C."
    status, details = send("POST", observation, data={
        "action": "accept", "actor": "reader", "rationale": "Checked against field notes.",
    })
    assert status == 200, details
    assert details["status"] == "accepted"
    status, exported = send("POST", run_path + "/export", data={})
    assert status == 200, exported
    assert json.loads(send("GET", exported["downloads"]["accepted_json"])[1]) == [{"temperature": 12}]

    status, revised = send("POST", prefix + "/revision", data={
        "authorized": True, "feedback": "Keep missing readings separate from zero.",
    })
    assert status == 202, revised
    _finished(send, prefix + "/jobs/" + revised["id"])
    _, revisited = send("GET", prefix)
    assert revisited["candidate"]["package"]["package_version"] == "0.1.1"
    assert revisited["candidate"]["parent_package_digest"] == project["candidate_digest"]
    assert revisited["active"]["package_digest"] == project["candidate_digest"]
    assert "Keep missing readings separate from zero." in exposed[-1]["supplementary_context"]
