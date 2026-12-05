import hashlib
import http.client
import json
import os
import socket
import sqlite3
import sys
import threading
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest
import uvicorn

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)
from hikari.backends.mock import MockReasoningBackend
from hikari.workbench.browser.jobs import Jobs
from hikari.workbench.browser.materials import Upload, UploadRole, prepare_materials
from hikari.workbench.browser.server import _workspace_lock, create_app
from hikari.workbench.browser.server import main as browser_main
from hikari.workbench.browser.workspace import Workspace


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


def test_quit_interrupts_running_jobs_and_cancels_queued_jobs(tmp_path: Path) -> None:
    jobs = Jobs(tmp_path)
    started = [threading.Event(), threading.Event()]
    release = threading.Event()
    queued_started = threading.Event()

    def work(progress, ready):
        ready.set()
        assert release.wait(5)
        progress("Finishing")
        return {"finished": True}

    try:
        for index, ready in enumerate(started):
            jobs.submit(f"project-{index}", f"job-{index}", "run", lambda progress, ready=ready: work(progress, ready))
        assert all(ready.wait(3) for ready in started)
        jobs.submit("project-2", "job-2", "run", lambda progress: queued_started.set() or {})
        assert jobs.interrupt() == 3
        assert jobs.interrupt() == 0
        with pytest.raises(ValueError, match="shutting down"):
            jobs.submit("project-3", "job-3", "run", lambda progress: {})
    finally:
        release.set()
        jobs.close()
    assert not queued_started.is_set()
    for index in range(3):
        assert jobs.get(f"project-{index}", f"job-{index}")["state"] == "interrupted"


@pytest.mark.skipif(os.name == "nt", reason="This regression checks POSIX process groups.")
def test_quit_stops_owned_command_and_its_child(tmp_path: Path) -> None:
    from hikari.core.processes import run_process

    jobs = Jobs(tmp_path)
    marker = tmp_path / "child-started"
    returned = threading.Event()
    child = "import time; time.sleep(4)"
    command = (
        "from pathlib import Path; import subprocess, sys, time; "
        f"subprocess.Popen([sys.executable, '-c', {child!r}]); "
        "Path(sys.argv[1]).touch(); time.sleep(4)"
    )

    def work(progress):
        try:
            run_process([sys.executable, "-c", command, str(marker)], "", 5)
        finally:
            returned.set()
        return {}

    try:
        jobs.submit("project-station", "job-station", "run", work)
        for _ in range(125):
            if marker.is_file():
                break
            time.sleep(0.02)
        assert marker.is_file()
        assert jobs.interrupt() == 1
        # The child inherits the command's output pipes.
        assert returned.wait(2)
        assert jobs.get("project-station", "job-station")["state"] == "interrupted"
    finally:
        jobs.close()


def synthetic_backend(exposed, *, include_binding=False):
    def respond(request):
        if request.request_id.startswith("historical-link-"):
            segment = request.context["segments"][0]
            links = []
            for claim in request.context["claims"]:
                value = str(claim["reported_value"])
                if value not in segment["content"]:
                    continue
                quote = "12 C" if value == "12" else value
                links.append({
                    "claim_id": claim["claim_id"],
                    "source_id": segment["source_id"],
                    "segment_id": segment["segment_id"],
                    "supporting_quote": quote,
                    "relationship_status": "supported",
                    "value_match": True,
                    "unit_match": True,
                })
            return {"links": links}
        if "-feedback-" in request.request_id:
            context = request.context
            message = context["scientist_message"]
            if message == "Use absolute readings. Do the notes identify the units?":
                return {
                    "message": "Yes. The station notes report readings in Celsius.",
                    "decision": "confirm",
                    "decision_text": "Use absolute readings.",
                }
            if message == "What unit did the source report?":
                return {"message": "The notes report Celsius.", "decision": "confirm",
                        "decision_text": "Use Celsius for calibration."}
            if message == "Add scientific validation to the proposal.":
                proposal = context["current_plan"]["proposal"]
                assert context["selected_edge"] == {"from_step_id": "parse", "to_step_id": "read"}
                return {"message": "I’ve added a proposed validation step.", "edit": {
                    "kind": "workflow_proposal",
                    "proposal": {**proposal, "steps": [*proposal["steps"], {
                        "step_id": "check", "capability_id": "scientific_validation",
                        "purpose": "Verify the measurement against its citation.", "depends_on": ["read"],
                    }]},
                }}
            if message == "Keep searching until the complete-row target is reached.":
                assert context["selected_step"] == "discover"
                return {"message": "Repeat discovery within the approved budgets.", "edit": {"kind": "complete_rows"}}
            if message == "Revise my objective to compare station temperatures across seasons.":
                return {"message": "We can focus the draft on comparisons across seasons.", "edit": {
                    "kind": "intent_text", "field": "objective",
                    "value": "Compare cited station temperatures across seasons.",
                }}
            if "Rename the output" in message:
                return {"message": "Use a stable site ID and a cited temperature.", "edit": {
                    "kind": "output_design",
                    "design": {
                        "entity_id_column": "site_id",
                        "fields": [{
                            "name": "air_temperature", "data_type": "number", "include_source": True,
                            "historical_column": "unavailable" if "unavailable" in message else None,
                        }],
                        "scope_note": "Calibration decisions are outside this pilot.",
                    },
                    "out_of_scope_issue_ids": ["calibration"],
                }}
            if "source-note.txt" in message:
                resource = next(item for item in context["resources"] if item["path"] == "source-note.txt")
                return {"message": "This is a method note.", "edit": {
                    "kind": "resource_role", "resource_id": resource["resource_id"], "role": "context",
                }}
            return {"message": "Add discovery and retrieval before parsing.", "edit": {
                "kind": "evidence_route", "route": "live",
            }}
        if "-feasibility-" in request.request_id:
            live = request.context["planned_evidence_route"] == "live"
            unsupported = (request.context["intent"]["objective"] == "Test pilot preparation." and
                           not request.context.get("plan_revision"))
            if request.context.get("plan_revision"):
                assert request.context["plan_revision"]["direction"] == "Use the pilot’s built-in search limit."
                assert any(item["kind"] == "missing_capability"
                           for item in request.context["plan_revision"]["blocking_findings"])
            return {"summary": "Find and read a station report." if live else "Read one supplied document.",
                    "evidence_mode": "live" if live else "local", "steps": [
                *([{"step_id": "bind", "capability_id": "task_binding", "purpose": "Bind the run parameters.",
                    "depends_on": []}] if include_binding else []),
                *([{"step_id": "discover", "capability_id": "information_discovery", "purpose": "Find a report.",
                    "depends_on": []},
                   {"step_id": "retrieve", "capability_id": "information_acquisition", "purpose": "Retrieve the report.",
                    "depends_on": ["discover"]}] if live else []),
                {"step_id": "parse", "capability_id": "document_parsing", "purpose": "Parse supplied evidence.",
                 "depends_on": ["retrieve"] if live else []},
                {"step_id": "read", "capability_id": "evidence_extraction", "purpose": "Read a cited measurement.",
                 "depends_on": ["parse"]},
                *([{"step_id": "control", "capability_id": "custom_collection_control",
                    "purpose": "Control the number of samples collected.", "depends_on": ["read"]}]
                  if unsupported else []),
            ]}
        if "-round-" in request.request_id and "intent" in request.context:
            is_conversation = request.context["intent"]["objective"] == "Discuss the station notes."
            return {
                "understanding": "Read a station temperature with a citation.",
                **({"material_readback": {
                    "observed": [{"statement": "The station notes report Celsius.",
                                  "supporting_refs": [request.context["resource_inventory"][0]["resource_id"]]}],
                    "inferred_process": "A field worker likely copied a reading from the station log.",
                    "uncertainty": "The notes leave the calibration choice open.",
                }} if is_conversation and request.context["resource_inventory"] else {}),
                "deliverables": ["observations"], "operations": ["evidence_extraction"],
                "requirements": [{
                    "requirement_id": "temperature-kind", "dimension": "scientific_semantics",
                    "knowledge_type": "semantic", "statement": "Extract a reported value.",
                    "origin": "model_proposal", "scope": "workflow",
                }], "issues": [{
                    "issue_id": "calibration", "question": "Which calibration should be used?",
                    "severity": "blocking", "impact": 80, "why": "Calibration affects comparability.",
                    "dimension": "scientific_semantics", "knowledge_type": "semantic",
                    "requirement": "Select a calibration.",
                    "alternatives": [
                        {"interpretation": "Use absolute readings.", "consequence": "Preserve the recorded value."},
                        {"interpretation": "Use relative readings.", "consequence": "Apply a baseline."},
                    ],
                }] if is_conversation or request.context["intent"]["objective"] == "Draft output fields." else [],
                "resource_requests": [],
                "acceptance_checks": ["Report only supported measurements."],
                "output_design_proposal": {
                    "entity_id_column": "station_id",
                    "fields": [{"name": "temperature", "data_type": "number", "include_source": True}],
                },
                "resource_reviews": [
                    {"resource_id": item["resource_id"], "suggested_role": "data_dictionary",
                     "usefulness": "supporting", "reason": "Describes the meaning of a reported value."}
                    for item in request.context.get("resource_inventory", []) if item["name"] == "fields.txt"
                ],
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

    class SourceReviewProvider(AcquisitionProvider):
        def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
            content = b"Station A reported 12 C in the cited public report."
            return RetrievedArtifact(
                request_id=request.request_id,
                uri=request.uri,
                mode=AcquisitionMode.LIVE,
                provider="codex-web",
                media_type="text/markdown",
                content=content,
                content_hash=hashlib.sha256(content).hexdigest(),
            )

        def search(self, request: SearchRequest) -> SearchResponse:
            return SearchResponse(
                request_id=request.request_id,
                query=request.query,
                mode=AcquisitionMode.LIVE,
                provider="codex-web",
                candidates=(),
            )

    def source_review_provider(
        _root: Path, budget: AcquisitionBudget, _domains: tuple[str, ...]
    ) -> AcquisitionProvider:
        return SourceReviewProvider(cache_root=tmp_path / "source-review-cache", budget=budget)

    app = create_app(
        tmp_path,
        backend_factory=lambda _: synthetic_backend(exposed, include_binding=True),
        source_review_provider_factory=source_review_provider,
    )
    app.state.request_shutdown = lambda: setattr(server, "should_exit", True)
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

        def send(method, path, *, data=None, files=None, origin=None, reviewed_default=False):
            headers = {"X-Hikari-Request": "1"}
            if origin is not None:
                headers["Origin"] = origin
            body = None
            if (data is not None and "/intakes/" in path and path.split("?")[0].endswith(("/prepare", "/build"))
                    and not reviewed_default and "design_review" not in data):
                data = {**data, "design_review": False}
            if files is not None:
                boundary = uuid4().hex
                separator = f"--{boundary}\r\n".encode()
                chunks = [separator, b'Content-Disposition: form-data; name="metadata"\r\n\r\n',
                          json.dumps(data).encode(), b"\r\n"]
                for item in files:
                    field_name, name, content = item if len(item) == 3 else ("files", *item)
                    chunks.extend([
                        separator, f'Content-Disposition: form-data; name="{field_name}"; filename="{name}"\r\n\r\n'.encode(),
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

        send.port = port
        try:
            yield send, exposed
        finally:
            server.should_exit = True
            thread.join(5)
            assert not thread.is_alive()


def _finished(send, url: str, *, expected_state: str = "finished") -> dict:
    for _ in range(150):
        status, payload = send("GET", url)
        assert status == 200, payload
        if payload["state"] not in {"queued", "running"}:
            assert payload["state"] == expected_state, payload
            return payload
        time.sleep(0.03)
    pytest.fail("Browser job did not finish")


def test_browser_serves_workbench_modules(browser_api) -> None:
    send, _ = browser_api
    homepage = send("GET", "/")[1]
    assert b'type="module"' in homepage
    assert b'src="/assets/mermaid.tiny.js"' in homepage
    status, bundle = send("GET", "/assets/mermaid.tiny.js")
    assert status == 200 and b'globalThis["mermaid"]' in bundle
    _, app = send("GET", "/assets/app.js")
    for name, export in (("workflow-diagram.mjs", b"function workflowDiagram"),
                         ("upload-files.mjs", b"function droppedFiles"),
                         ("intake-conversation.mjs", b"function intakeConversation")):
        assert f'from "./{name}"'.encode() in app
        status, script = send("GET", f"/assets/{name}")
        assert status == 200
        assert export in script


def test_browser_serves_local_typography(browser_api) -> None:
    send, _ = browser_api
    status, css = send("GET", "/assets/app.css")
    assert status == 200
    for filename in (
        "chakra-petch-medium.ttf", "chakra-petch-semibold.ttf", "chakra-petch-bold.ttf",
        "ibm-plex-sans-variable.ttf", "space-mono-regular.ttf", "space-mono-bold.ttf",
    ):
        status, font = send("GET", f"/assets/{filename}")
        assert status == 200
        assert font.startswith(b"\x00\x01\x00\x00")
        assert f'url("./{filename}")'.encode() in css
    assert send("GET", "/assets/unlisted.ttf")[0] == 404


def test_learning_review_keeps_failed_scoped_build_and_omits_evaluator_details(tmp_path) -> None:
    import asyncio

    from hikari.initialization.elicitation_models import IntakeInput

    project_id = "project-stations"
    workflow = "station-method"
    job_id = "failed-review"
    main = Workspace(tmp_path)
    main.create(project_id, name="Stations", objective="Assess station readings.", context="", uploads=())
    main.start_intake(IntakeInput(project_id=project_id, workflow_id=workflow, objective="Assess station readings."))
    workspace = main.scoped(project_id, workflow)
    output = workspace.project(project_id) / "browser-builds" / job_id
    output.mkdir(parents=True)
    (output / "episode-preparation-report.md").write_text("Two task episodes. Procedure missing.", encoding="utf-8")
    (output / "candidate-archive.json").write_text(json.dumps({
        "status": "blocked", "stop_reason": "scientist_decision", "hypothesis_strategy": "task_conditioned",
        "families": [{"id": "family-1", "hypothesis": {"id": "procedural", "direction": "Check repeat readings."},
                      "status": "blocked", "stop_reason": "scientist_decision",
                      "attempts": [{"candidate_id": "family-1-attempt-1", "decision": "revised",
                                    "development": {"passed_cases": 1, "cases": [{"expected": "PRIVATE TARGET"}],
                                                    "scientific_evaluation": {"correct_coverage": 0.5, "cases": [
                                                        {"expected": "PRIVATE TARGET"}]}}}]}],
        "earlier_attempts_for_review": ["family-1-attempt-1"],
        "configuration_comparison": {"pairwise": [{
            "candidate_ids": ["family-1-attempt-1", "family-2-attempt-1"],
            "components": {
                "G": [{"field": "operations", "classification": "operational",
                       "left": [{"operation_id": "extract", "capability_id": "evidence_extraction",
                                 "artifact_path": "/private/fixture/PRIVATE TARGET"}],
                       "right": [{"operation_id": "normalize", "capability_id": "deterministic_transformation"}]}],
                "K": [{"field": "knowledge_rules", "classification": "unclassified",
                       "left": [{"statement": "PRIVATE TARGET"}], "right": []}],
                "R": [{"field": "declarative_rules", "classification": "scientific",
                       "left": [{"operator": "weighted_sum", "parameters": {"weights": [1, 2], "secret": "PRIVATE TARGET"}}],
                       "right": [{"operator": "add", "assumptions": ["PRIVATE TARGET"]}]}],
                "V": [{"field": "validation_policy", "classification": "scientific",
                       "left": {"minimum_independent_sources": 1}, "right": {"minimum_independent_sources": 2}}],
            },
        }]},
        "active_elicitation": {"questions": [{"question_id": "recheck", "question": "When is a recheck required?"}]},
    }), encoding="utf-8")
    endpoint = f"/api/projects/{project_id}/jobs/{job_id}/learning-review"
    app = create_app(tmp_path)

    async def get(query=b""):
        messages = []
        received = False

        async def receive():
            nonlocal received
            if received:
                await asyncio.Event().wait()
            received = True
            return {"type": "http.request"}

        async def send(message):
            messages.append(message)

        await app({"type": "http", "method": "GET", "path": endpoint, "query_string": query,
                   "headers": [(b"host", b"127.0.0.1")], "client": ("127.0.0.1", 1)}, receive, send)
        return messages[0]["status"], b"".join(item["body"] for item in messages if item["type"] == "http.response.body")

    async def request_review():
        async with app.router.lifespan_context(app):
            assert (await get())[0] == 404
            return await get(b"workflow=station-method")

    jobs = Jobs(tmp_path)
    try:
        with closing(sqlite3.connect(tmp_path / "browser-jobs.sqlite3")) as database, database:
            database.execute(
                "INSERT INTO jobs (id, project_id, kind, state, stage, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (job_id, f"{project_id}:{workflow}", "intake-build", "failed", "Needs attention", "2026-12-04"),
            )
    finally:
        jobs.close()
    status, body = asyncio.run(request_review())
    assert status == 200, body
    result = json.loads(body)
    assert result["job_state"] == "failed"
    assert result["preparation_report"] == "Two task episodes. Procedure missing."
    review = result["candidate_review"]
    assert review["stop_reason"] == "scientist_decision"
    attempt, = review["families"][0]["attempts"]
    assert attempt["earlier_attempt_for_review"]
    assert attempt["development"]["case_count"] == 1
    assert attempt["development"]["scientific_evaluation"] == {"correct_coverage": 0.5}
    assert review["questions"][0]["question"] == "When is a recheck required?"
    pair, = review["differences"]
    assert pair["components"]["G"][0]["left"] == [{"operation_id": "extract", "capability_id": "evidence_extraction"}]
    assert pair["components"]["G"][0]["right"][0]["operation_id"] == "normalize"
    assert pair["components"]["R"][0]["left"] == [{"operator": "weighted_sum", "parameters": {"weights": [1, 2]}}]
    assert pair["components"]["V"][0]["right"] == {"minimum_independent_sources": 2}
    assert "left" not in pair["components"]["K"][0]
    assert "PRIVATE TARGET" not in json.dumps(result)


def test_browser_serves_layered_branding(browser_api) -> None:
    send, _ = browser_api
    status, emblem = send("GET", "/assets/emblem.svg")
    assert status == 200
    for layer in (b"emblem-outer", b"emblem-inner", b"central-h"):
        assert b'id="' + layer + b'"' in emblem
    status, traces = send("GET", "/assets/workbench-traces.svg")
    assert status == 200
    assert b"<svg" in traces


def test_browser_quit_is_local_and_releases_the_workspace(browser_api, tmp_path: Path) -> None:
    send, _ = browser_api
    assert b"Quit HIKARI" in send("GET", "/")[1]
    assert send("POST", "/api/app/quit", data={}, origin="https://unrelated.test")[0] == 403
    status, payload = send("POST", "/api/app/quit", data={})
    assert status == 202 and payload == {"shutting_down": True, "interrupted_jobs": 0}
    for _ in range(125):
        try:
            with _workspace_lock(tmp_path.resolve()):
                break
        except RuntimeError:
            time.sleep(0.02)
    else:
        pytest.fail("HIKARI did not release the workspace lock.")


def test_second_browser_launch_reopens_only_the_matching_workspace(browser_api, tmp_path, monkeypatch, capsys):
    send, _ = browser_api
    expected_url = f"http://127.0.0.1:{send.port}"
    opened = []
    monkeypatch.setattr(sys, "argv", ["hikari", "--port", str(send.port)])
    monkeypatch.setenv("HIKARI_WORKBENCH_ROOT", str(tmp_path))
    monkeypatch.setattr("webbrowser.open", opened.append)

    browser_main()

    assert opened == [expected_url]
    assert "already running" in capsys.readouterr().out
    assert send("GET", "/")[0] == 200

    monkeypatch.setenv("HIKARI_WORKBENCH_ROOT", str(tmp_path / "another-workspace"))
    with pytest.raises(SystemExit, match="different HIKARI workspace"):
        browser_main()
    assert opened == [expected_url]
    assert send("GET", "/")[0] == 200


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


def test_guided_uploads_change_eligibility_together_without_running_reasoning(browser_api) -> None:
    send, exposed = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Folder", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "reports", "objective": "Collect measurements."},
    })
    assert status == 201, intake
    endpoint = f"/api/projects/{intake['intent']['project_id']}/intakes/{intake['session_id']}"
    resource_ids = []
    for index in range(61):
        name = f"context-{index}.txt"
        status, attached = send("POST", endpoint + "/attach?compact=1", data={
            "name": name, "source_path": "reports/" + name,
        }, files=[(name, name.encode())])
        assert status == 200, attached
        resource_ids.append(attached["resource_id"])
    detail = send("GET", f"/api/projects/{intake['intent']['project_id']}?workflow=reports")[1]["intake"]
    payload = {"resource_ids": resource_ids, "transfer_allowed": True, "revision": detail["revision"]}
    status, _ = send("POST", endpoint + "/transfer", data=payload, origin="https://example.org")
    assert status == 403
    status, _ = send("POST", endpoint + "/transfer?workflow=another-workflow", data=payload)
    assert status == 400
    status, updated = send("POST", endpoint + "/transfer", data=payload)
    assert status == 200, updated
    assert updated["pending_resource_ids"] == resource_ids
    assert updated["reasoning_calls"] == 0 and not exposed
    status, _ = send("POST", endpoint + "/transfer", data=payload)
    assert status == 400
    status, job = send("POST", endpoint + "/advance", data={"revision": updated["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, f"/api/projects/{intake['intent']['project_id']}/jobs/{job['id']}?workflow=reports")
    assessed = send("GET", f"/api/projects/{intake['intent']['project_id']}?workflow=reports")[1]["intake"]
    assert assessed["reasoning_calls"] == 2 and not assessed["pending_resource_ids"]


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
    library = "/api/projects?saved=1"
    assert send("GET", library) == (200, [])
    assert send("POST", prefix + "/archive", data={"archived": True})[0] == 400
    status, intake = send("POST", action + "/attach", data={
        "name": "methods.txt", "roles": ["context"], "transfer_allowed": True,
    }, files=[("methods.txt", b"Prefer direct measurements.")])
    assert status == 200, intake
    resource_id = intake["resources"][0]["resource_id"]
    status, _ = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": False})
    assert status == 400
    status, job = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    assert state["intake"]["readiness"] == "ready_for_candidate"
    status, blocked = send("POST", action + "/build", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 400 and "feasibility" in blocked["error"]
    status, blocked = send("POST", action + "/feasibility", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 400 and "output fields" in blocked["error"]
    design = state["intake"]["assessment"]["output_design_proposal"]
    status, designed = send("POST", action + "/output-design", data={
        "revision": state["intake"]["revision"], "design": design,
    })
    assert status == 200 and not designed["needs_output_design"], designed
    status, blocked = send("POST", action + "/feasibility", data={"revision": designed["revision"], "authorized": True})
    assert status == 400 and "how runs get evidence" in blocked["error"]
    status, scoped = send("POST", action + "/plan-route", data={"revision": designed["revision"], "route": "local"})
    assert status == 200, scoped
    status, job = send("POST", action + "/feasibility", data={"revision": scoped["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    assert state["intake"]["feasibility"]["verdict"] == "pilot_ready"
    assert send("GET", library) == (200, [])
    status, job = send("POST", action + "/build", data={"revision": state["intake"]["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    _, state = send("GET", prefix + workflow)
    package = state["candidate"]["package"]
    saved, = send("GET", library)[1]
    assert saved["id"] == project_id
    assert saved["name"] == "Stations"
    assert saved["workflow_id"] == "daily-readings"
    assert saved["saved_at"] and not saved["archived"]
    assert package["extensions"]["scientific_intent"]["workflow_id"] == "daily-readings"
    assert "task_binding" not in package["extensions"]["scientific_intent"]["intake_capability_gaps"]
    assert package["extensions"]["scientific_intent"]["feasibility_basis_sha256"] == state["intake"]["feasibility"]["basis_sha256"]
    workflow_review = state["candidate_workflow_review"]
    assert [item["capability_id"] for item in workflow_review["operations"]] == [
        "task_binding", "evidence_extraction", "scientific_validation", "coverage_assessment", "human_review",
    ]
    assert workflow_review["operations"][-1]["depends_on"] == ["coverage-assessment"]
    assert workflow_review["added_capabilities"] == ["scientific_validation", "coverage_assessment"]
    assert workflow_review["requires_acknowledgement"]
    proposal = next(item for item in state["candidate"]["ledger"]["assertions"]
                    if item["description"] == "Extract a reported value.")
    assert proposal["status"] == "tentatively_inferred"
    assert proposal["assertion_id"] not in {item["rule_id"] for item in package["knowledge_rules"]}
    approval = {
        "digest": state["candidate_digest"], "actor": "reader", "rationale": "Confirmed bounded extraction.",
        "pilot": True,
    }
    status, response = send("POST", prefix + "/approve" + workflow, data=approval)
    assert status == 400 and "Reassessed compiled workflow" in response["error"]
    status, response = send("POST", prefix + "/approve" + workflow, data={
        **approval, "workflow_review_digest": "0" * 64,
    })
    assert status == 400 and "Reassessed compiled workflow" in response["error"]
    status, response = send("POST", prefix + "/approve" + workflow, data={
        **approval, "workflow_review_digest": workflow_review["digest"],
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
    assert send("GET", library)[1][0]["workflow_id"] == "daily-readings"
    status, archived = send("POST", prefix + "/archive", data={"archived": True})
    assert status == 200 and archived["archived"]
    assert send("GET", library) == (200, [])
    assert send("GET", library + "&include_archived=1")[1][0]["archived"]
    archived_view = send("GET", prefix + workflow)[1]
    assert archived_view["archived"] and archived_view["candidate_digest"] == state["candidate_digest"]
    assert all(item["project_id"] != project_id for item in send("GET", "/api/workflows")[1])
    status, restored = send("POST", prefix + "/archive", data={"archived": False})
    assert status == 200 and not restored["archived"]
    assert send("GET", library)[1] == [saved]
    status, job = send("POST", prefix + "/runs" + workflow, data={
        "request_id": str(uuid4()), "digest": state["candidate_digest"], "authorized": True,
        "objective": package["objective"], "parameters": {"region": "east"}, "rounds": 1,
    }, files=[("unseen-station.txt", b"Fictional station A reported 12 C.")])
    assert status == 202, job
    completed = _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    assert completed["result"]["state"] == "requires_human_input"
    result = send("GET", prefix + "/runs/" + job["id"] + workflow)[1]
    assert [item["name"] for item in result["operations"]] == [
        item["operation_id"] for item in workflow_review["operations"]
    ]
    assert result["observations"][0]["review_status"] == "draft"
    observation_id = result["observations"][0]["observation_id"]
    status, review = send("POST", prefix + "/runs/" + job["id"] + "/observations/" + observation_id + workflow, data={
        "action": "accept", "actor": "reader", "rationale": "Verified the fictional pilot source.",
    })
    assert status == 200, review
    status, export = send("POST", prefix + "/runs/" + job["id"] + "/export" + workflow, data={})
    assert status == 200, export
    status, payload = send("GET", export["downloads"]["accepted_json"] + workflow)
    assert status == 200
    rows = json.loads(payload)
    assert len(rows) == 1
    assert set(rows[0]) == {"station_id", "temperature", "temperature_source"}
    assert rows[0]["temperature_source"][0]["source_uri"] == "upload:unseen-station.txt"
    status, response = send("POST", prefix + "/approve" + workflow, data={
        "digest": state["candidate_digest"], "actor": "reader", "rationale": "Approved after reviewing the pilot.",
        "workflow_review_digest": workflow_review["digest"],
    })
    assert status == 200, response
    assert send("GET", prefix + workflow)[1]["active"]["state"] == "approved_for_supervised_experimentation"
    latest = send("GET", prefix + workflow)[1]["intake"]
    status, withdrawn = send("POST", action + "/transfer", data={
        "resource_ids": [resource_id], "transfer_allowed": False, "revision": latest["revision"],
    })
    assert status == 200 and withdrawn["transfer_scope_revision"] > 0
    status, error = send("POST", prefix + "/approve" + workflow, data={
        "digest": state["candidate_digest"], "actor": "reader", "rationale": "Prior candidate."})
    assert status == 400 and "Permissions changed" in error["error"]
    assert send("GET", prefix + "/runs/" + job["id"] + workflow)[0] == 200


def test_browser_assesses_unclassified_files_before_requesting_a_confirmed_learning_source(browser_api) -> None:
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Station archive", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "reports", "mode": "demonstration_driven"},
    })
    assert status == 201, intake
    prefix = f"/api/projects/{intake['intent']['project_id']}"
    endpoint = prefix + "/intakes/" + intake["session_id"]
    status, uploaded = send("POST", endpoint + "/attach", data={"name": "fields.txt"},
                            files=[("fields.txt", b"Temperature is a reported measurement in Celsius.")])
    assert status == 200, uploaded
    resource_id = uploaded["resources"][0]["resource_id"]
    assert uploaded["resources"][0]["resource"]["roles"] == []
    status, eligible = send("POST", endpoint + "/transfer", data={
        "resource_ids": [resource_id], "revision": uploaded["revision"], "transfer_allowed": True,
    })
    assert status == 200, eligible
    status, job = send("POST", endpoint + "/advance", data={"authorized": True, "revision": eligible["revision"]})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + "?workflow=reports")
    assessed = send("GET", prefix + "?workflow=reports")[1]["intake"]
    review, = assessed["assessment"]["resource_reviews"]
    assert review["resource_id"] == resource_id and review["suggested_role"] == "data_dictionary"
    assert assessed["resources"][0]["resource"]["roles"] == []
    status, error = send("POST", endpoint + "/feasibility", data={"authorized": True, "revision": assessed["revision"]})
    assert status == 400 and "historical pair or add a scientific objective" in error["error"]
    status, corrected = send("POST", endpoint + "/classify", data={
        "resource_id": resource_id, "revision": assessed["revision"],
        "metadata": {"name": "fields.txt", "roles": ["scientific_policy"], "transfer_allowed": True},
    })
    assert status == 200, corrected
    assert corrected["resources"][0]["resource"]["roles"] == ["scientific_policy"]


def test_browser_reviews_historical_material_before_allowing_model_assessment(browser_api) -> None:
    send, _ = browser_api
    _, intake = send("POST", "/api/intake-projects", data={
        "name": "Station archive", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "reports", "objective": "Collect station reports."},
    })
    endpoint = f"/api/projects/{intake['intent']['project_id']}/intakes/{intake['session_id']}"
    for name, role, content in [("source-task.json", "historical_input", b"{"),
                                ("observations.csv", "historical_output", b"station,temperature\nA,12\n")]:
        status, updated = send("POST", endpoint + "/attach", data={
            "name": name, "source_path": "reports/north/" + name,
            "roles": [role], "pair": "north", "transfer_allowed": True,
        }, files=[(name, content)])
        assert status == 200, updated
    status, report = send("GET", endpoint + "/materials")
    assert status == 200, report
    assert report["pairs"][0]["status"] == "invalid"
    assert "source-task.json" in str(report["issues"])
    status, error = send("POST", endpoint + "/advance", data={"authorized": True, "revision": updated["revision"]})
    assert status == 400 and "source-task.json" in error["error"]
    assert send("GET", endpoint + "/materials")[1]["revision"] == updated["revision"]
    source_id = updated["resources"][0]["resource_id"]
    status, updated = send("POST", endpoint + "/replace", data={
        "revision": updated["revision"], "resource_id": source_id,
    }, files=[("source-task.json", b'{"region":"north","sampling_method":"direct"}')])
    assert status == 200, updated
    replacement = next(entry for entry in updated["resources"] if entry["resource"]["name"] == "source-task.json")
    assert replacement["resource"]["source_path"] == "reports/north/source-task.json"
    assert not replacement["resource"]["transfer_allowed"]
    status, updated = send("POST", endpoint + "/transfer", data={
        "revision": updated["revision"], "resource_ids": [replacement["resource_id"]], "transfer_allowed": True,
    })
    assert status == 200, updated
    report = send("GET", endpoint + "/materials")[1]
    assert report["pairs"][0]["status"] == "complete"
    example, = report["example_coverage"]["examples"]
    url = endpoint + "/examples/" + example["input_resource_id"]
    status, preview = send("GET", url)
    assert status == 200, preview
    assert json.loads(preview["input_preview"])["sampling_method"] == "direct"
    assert preview["representative_rows"][0]["values"]["temperature"] == "12"
    status, scoped = send("POST", endpoint + "/example-scope", data={
        "revision": updated["revision"], "fields": ["region", "sampling_method"],
    })
    assert status == 200, scoped
    assert scoped["reasoning_calls"] == 0
    assert send("GET", endpoint + "/materials")[1]["example_coverage"]["scope_fields"] == ["region", "sampling_method"]
    status, error = send("POST", endpoint + "/example-scope", data={
        "revision": updated["revision"], "fields": None,
    })
    assert status == 400, error
    status, scoped = send("POST", endpoint + "/transfer", data={
        "revision": scoped["revision"], "resource_ids": [example["input_resource_id"]], "transfer_allowed": False,
    })
    assert status == 200, scoped
    assert send("GET", url)[0] == 404


def test_browser_prepares_and_explicitly_authorizes_live_historical_source_review(
    browser_api,
) -> None:
    send, exposed = browser_api
    _, intake = send("POST", "/api/intake-projects", data={
        "name": "Cited station archive",
        "request_id": str(uuid4()),
        "intent": {
            "project_id": "pending",
            "workflow_id": "reports",
            "objective": "Collect cited measurements.",
        },
    })
    project_id = intake["intent"]["project_id"]
    endpoint = f"/api/projects/{project_id}/intakes/{intake['session_id']}"
    for name, role, content in [
        ("input.json", "historical_input", b'{"region":"north"}'),
        (
            "output.csv",
            "historical_output",
            b"station,temperature,source_url\nStation A,12,https://station.example/report\n",
        ),
    ]:
        status, attached = send(
            "POST",
            endpoint + "/attach",
            data={
                "name": name,
                "source_path": "north/" + name,
                "roles": [role],
                "pair": "north",
                "transfer_allowed": True,
            },
            files=[(name, content)],
        )
        assert status == 200, attached

    status, materials = send("GET", endpoint + "/materials")
    assert status == 200, materials
    assert materials["source_review"] == {
        "cited_source_count": 1,
        "candidate_claim_count": 2,
        "citation_scope_count": 1,
        "evidence_link_count": 0,
        "verified_link_count": 0,
        "ambiguous_link_count": 0,
        "unsupported_link_count": 0,
        "unresolved_claim_count": 2,
        "reviewed_source_count": 0,
        "unavailable_source_count": 0,
        "provider": "codex-web",
        "fidelity": "model_mediated_provisional",
        "human_review_required": True,
        "live_review_enabled": False,
        "semantic_linking_enabled": False,
        "operational_readiness": "unavailable",
        "readiness_counts": {"ready": 0, "partial": 0, "unavailable": 0},
    }

    status, denied = send("POST", endpoint + "/source-review", data={
        "revision": attached["revision"],
        "authorized": False,
        "max_requests": 4,
        "max_results": 8,
        "max_bytes": 100_000,
    })
    assert status == 400 and "authorized" in denied["error"].lower()

    status, stale = send("POST", endpoint + "/source-review", data={
        "revision": attached["revision"] - 1,
        "authorized": True,
    })
    assert status == 400 and "latest intake revision" in stale["error"]

    status, job = send("POST", endpoint + "/source-review", data={
        "revision": attached["revision"],
        "authorized": True,
        "max_requests": 4,
        "max_results": 8,
        "max_bytes": 100_000,
    })
    assert status == 202, job
    finished = _finished(send, f"/api/projects/{project_id}/jobs/{job['id']}?workflow=reports")
    summary = finished["result"]["source_review"]
    assert summary["reviewed_source_count"] == 1
    assert summary["fidelity"] == "model_mediated_provisional"
    assert summary["human_review_required"] is True

    project = f"/api/projects/{project_id}"
    workflow = "?workflow=reports"
    status, job = send("POST", endpoint + "/advance", data={
        "revision": attached["revision"], "authorized": True,
    })
    assert status == 202, job
    _finished(send, project + f"/jobs/{job['id']}" + workflow)
    _, state = send("GET", project + workflow)
    status, designed = send("POST", endpoint + "/output-design", data={
        "revision": state["intake"]["revision"],
        "design": state["intake"]["assessment"]["output_design_proposal"],
    })
    assert status == 200, designed
    status, routed = send("POST", endpoint + "/plan-route", data={
        "revision": designed["revision"], "route": "local",
    })
    assert status == 200, routed
    status, job = send("POST", endpoint + "/prepare", data={
        "revision": routed["revision"], "authorized": True, "design_review": False,
    })
    assert status == 202, job
    before = _finished(send, project + f"/jobs/{job['id']}" + workflow)["result"]["digest"]
    assert exposed[-1]["demonstrations"][0]["historical_source_evidence"] is None
    _, state = send("GET", project + workflow)
    revision = state["intake"]["revision"]

    status, denied = send("POST", endpoint + "/source-link", data={
        "revision": revision,
        "authorized": False,
    })
    assert status == 400 and "authorized" in denied["error"].lower()

    status, stale = send("POST", endpoint + "/source-link", data={
        "revision": attached["revision"],
        "authorized": True,
    })
    assert status == 400 and "latest intake revision" in stale["error"]

    status, job = send("POST", endpoint + "/source-link", data={
        "revision": revision,
        "authorized": True,
    })
    assert status == 202, job
    finished = _finished(send, f"/api/projects/{project_id}/jobs/{job['id']}?workflow=reports")
    summary = finished["result"]["source_review"]
    assert summary["verified_link_count"] == 2
    assert summary["unresolved_claim_count"] == 0
    assert summary["semantic_linking_enabled"] is True
    assert summary["operational_readiness"] == "ready"
    assert summary["readiness_counts"] == {
        "ready": 1,
        "partial": 0,
        "unavailable": 0,
    }

    _, state = send("GET", project + workflow)
    assert state["candidate_historical_evidence_changed"] is True
    status, rejected = send("POST", project + "/approve" + workflow, data={
        "digest": before, "actor": "scientist", "rationale": "Test the recorded proposal.", "pilot": True,
    })
    assert status == 400 and "Historical source evidence changed" in rejected["error"]
    status, job = send("POST", endpoint + "/build", data={
        "revision": revision, "authorized": True, "design_review": False,
    })
    assert status == 202, job
    after = _finished(send, project + f"/jobs/{job['id']}" + workflow)["result"]["digest"]
    assert after != before
    _, state = send("GET", project + workflow)
    assert state["candidate_historical_evidence_changed"] is False
    history = exposed[-1]["demonstrations"][0]["historical_source_evidence"]
    assert history["operational_readiness"]["status"] == "ready"
    measurement, = [claim for claim in history["claims"] if claim["field_name"] == "temperature"]
    linked, = measurement["verified_evidence"]
    assert linked["supporting_quote"] == "12 C"
    assert linked["excerpt"] == "Station A reported 12 C in the cited public report."
    assert {claim["field_name"] for claim in history["claims"]} == {"temperature"}


def test_browser_source_review_controls_are_explicit_and_show_fidelity(browser_api) -> None:
    send, _ = browser_api
    _, app = send("GET", "/assets/app.js")
    assert b"Review cited sources live" in app
    assert b"Link claims to reviewed evidence" in app
    assert b"model-mediated provisional" in app
    assert b"Live review is off until you authorize it" in app
    assert b"Candidate claims" in app
    assert b"Verified links" in app
    assert b"Evidence readiness" in app


@pytest.mark.parametrize("objective", ["", "Collect cited field measurements."])
@pytest.mark.parametrize("design_review", [False, True])
def test_guided_demonstrations_use_existing_adapter(tmp_path: Path, objective: str, design_review: bool) -> None:
    from hikari.initialization.elicitation import Elicitation, IntakeInput
    from hikari.initialization.elicitation_models import IntakeResource
    from hikari.initialization.guided import build_guided_workflow
    from hikari.initialization.models import OnboardingMode
    from hikari.projects.output_design import OutputDesign

    observed = []
    base_backend = synthetic_backend(observed)

    def respond(request):
        if request.request_id.startswith("methods-"):
            return {"summary": "Extract cited measurements from reports.", "domain_summary": "Use dated station readings.",
                "geographic_search": "not_material", "modules": [{
                "module_id": "reading-extraction", "purpose": "Extract evidence-backed readings.",
                "capabilities": ["evidence_extraction"], "inputs": ["Source report"], "outputs": ["Readings"],
                "failure_behavior": "Abstain without evidence.", "source_ids": [], "checks": [
                    {"check_id": "extraction", "scenario": "A report contains a reading.",
                     "expected": "Evidence extraction is supported in the compiled workflow."}],
            }]}
        if request.request_id.startswith("critique-"):
            assert any(item["capability_id"] == "evidence_extraction" for item in request.context["compiled"]["operations"])
            return {"checks": [{"check_id": "extraction", "disposition": "satisfied", "reason": "Extraction compiled.",
                                "references": ["operation:evidence-extraction"]}]}
        if "reviewed_induction" in request.context:
            field = "formulation" if request.request_id.startswith("formulation-") else "adaptation"
            original = {**request.output_schema["properties"][field], "$defs": request.output_schema["$defs"]}
            return {field: base_backend.reason(request.model_copy(update={"output_schema": original})).structured_output,
                    "collection_policy": None}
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
        ("earlier.json", "historical_input", b'{"region": "fictional", "sampling_method": "direct"}'),
        ("records.csv", "historical_output", b"temperature,internal_status\n12,provisional\n"),
        ("review.txt", None, b"Observed value appears in the station report."),
    ):
        session = engine.attach(session.session_id, IntakeResource.model_validate({
            "name": name, "roles": [role] if role else [], "pair": "earlier" if role else "",
            "transfer_allowed": True,
        }), content)
    session = engine.advance(session.session_id, authorized=True)
    session = engine.confirm_output_design(session.session_id, OutputDesign.model_validate({
        "entity_id_column": "station_id",
        "fields": [{"name": "reading", "data_type": "number", "historical_column": "temperature"}],
    }), revision=session.revision)
    engine.assess_feasibility(session.session_id, authorized=True)
    outcome, brief = build_guided_workflow(
        engine, session.session_id, project_name="Fictional project", authorized=True,
        acknowledge_pilot_assumptions=False, output=tmp_path / "candidate", backend=backend,
        design_review_options={} if design_review else None,
    )
    assert outcome.mode == mode and outcome.package.demonstration_ids
    if design_review:
        assert outcome.package.extensions["induction_design_review"]["status"] == "ready_for_scientist"
    assert set(outcome.package.output_schema["properties"]) == {"reading"}
    assert outcome.package.extensions["output_design"]["entity_id_column"] == "station_id"
    assert observed[0]["demonstrations"][0]["representative_output_records"][0]["values"] == {"reading": "12"}
    scope = outcome.package.extensions["demonstration_scope"]
    assert scope["fields"] == ["sampling_method"]
    assert scope["cases"] == [{"values": ["direct"], "demonstration_ids": list(outcome.package.demonstration_ids)}]
    variable, = [item for item in outcome.package.task_variables if item.input_path == "sampling_method"]
    assert variable.required and variable.observed_values == ("direct",)
    assert observed[0]["scientific_task_brief"]["session_id"] == brief.session_id
    assert [item["name"] for item in observed[0]["supporting_materials"]] == ["review.txt"]
    assert "station report" in observed[0]["supporting_materials"][0]["excerpts"]
    report = (tmp_path / "candidate" / "episode-preparation-report.md").read_text(encoding="utf-8")
    assert "Report schema 2" in report
    assert "historical_draft" in report and "exploratory" in report
    assert "Observed value appears in the station report." not in report


@pytest.mark.parametrize("method", ["rule", "reviewed_rule", "operator_only", "deterministic_transformation", "evidence_synthesis",
                                   "planned_synthesis"])
def test_post_induction_reassesses_new_scientific_method(tmp_path: Path, method: str) -> None:
    from hikari.initialization.elicitation import Elicitation, IntakeInput
    from hikari.initialization.elicitation_models import IntakeResource
    from hikari.initialization.guided import (
        approve_workflow_candidate,
        build_guided_workflow,
        repair_unplanned_calculation,
    )
    from hikari.initialization.service import ProjectInitializationService
    from hikari.initialization.workflow_feasibility import review_candidate_workflow
    from hikari.persistence.database import Database
    from hikari.projects.lifecycle import PackageLifecycleRegistry
    from hikari.projects.loader import package_digest

    original = synthetic_backend([])

    def respond(request):
        if request.request_id.startswith("methods-"):
            return {"summary": "Use a declared unit conversion.", "domain_summary": "Distinguish Celsius from Kelvin.",
                "geographic_search": "not_material", "modules": [{
                "module_id": "normalization", "purpose": "Convert the source reading to Kelvin.",
                "capabilities": ["evidence_synthesis"], "inputs": ["Celsius"], "outputs": ["Kelvin"],
                "failure_behavior": "Abstain if units are unavailable.", "source_ids": [], "checks": [
                    {"check_id": "conversion", "scenario": "The source reports Celsius.",
                     "expected": "The compiled conversion rule is active."}],
            }]}
        if request.request_id.startswith("critique-"):
            assert request.context["compiled"]["rules"][0]["active_for_preview"]
            return {"checks": [{"check_id": "conversion", "disposition": "satisfied",
                                "reason": "The rule compiled.", "references": ["rule:normalize-temperature"]}]}
        wrapped = "reviewed_induction" in request.context
        base_request = request
        if wrapped:
            schema = request.output_schema
            base_request = request.model_copy(update={"output_schema": {**schema["properties"]["formulation"], "$defs": schema["$defs"]}})
        output = original.reason(base_request).structured_output
        if "-feasibility-" in request.request_id and method == "planned_synthesis":
            output["steps"].append({
                "step_id": "derive", "capability_id": "evidence_synthesis",
                "purpose": "Derive the requested result.", "depends_on": ["read"],
            })
        if request.request_id.startswith("formulation-"):
            if method in {"rule", "reviewed_rule"}:
                output["attributes"].append({
                    "attribute_id": "temperature_kelvin", "description": "Reported temperature normalized to K.",
                    "json_type": "number", "unit": "kelvin", "required": True,
                })
                output["executable_rules"] = [{
                    "rule_id": "normalize-temperature", "description": "Convert the supported Celsius reading.",
                    "operator": "unit_conversion", "input_attributes": ["temperature"],
                    "output_attribute": "temperature_kelvin", "output_unit": "kelvin", "origin": "model_hypothesis",
                }]
            elif method == "operator_only":
                output["additional_capability_requirements"] = [{
                    "capability_id": "inventory_audit", "requirement": "Verify the original inventory entries.",
                    "reason": "The candidate must compare measurements with an inventory.",
                }]
            else:
                output["required_capabilities"].append(
                    "evidence_synthesis" if method == "planned_synthesis" else method
                )
        return {"formulation": output, "collection_policy": None} if wrapped else output

    backend = MockReasoningBackend(respond)
    engine = Elicitation(tmp_path / "intake", backend)
    session = engine.start(IntakeInput(
        project_id="fictional-stations", workflow_id="normalize-readings", objective="Collect station readings.",
    ))
    engine.attach(session.session_id, IntakeResource(
        name="method.txt", roles=("context",), transfer_allowed=True,
    ), b"Use temperatures reported by the station.")
    engine.advance(session.session_id, authorized=True)
    engine.assess_feasibility(session.session_id, authorized=True)
    candidate_path = tmp_path / "candidate"
    outcome, brief = build_guided_workflow(
        engine, session.session_id, project_name="Fictional stations", authorized=True,
        acknowledge_pilot_assumptions=False, output=candidate_path, backend=backend,
        design_review_options={} if method == "reviewed_rule" else None,
    )
    assert brief.feasibility.verdict == "pilot_ready"
    planned = {"document_parsing", "evidence_extraction"}
    if method == "planned_synthesis":
        planned.add("evidence_synthesis")
    assert {step.step.capability_id for step in brief.feasibility.steps} == planned
    review = json.loads((candidate_path / "candidate-workflow-review.json").read_text(encoding="utf-8"))
    registry = PackageLifecycleRegistry(Database(tmp_path / "lifecycle.sqlite3"))
    if method in {"rule", "reviewed_rule"}:
        assert "evidence_synthesis" in review["added_capabilities"]
        assert review["status"] == "ready_for_review"
        assert review["rules"][0]["rule_id"] == "normalize-temperature"
        assert review["rules"][0]["active_for_preview"] is True
        with pytest.raises(ValueError, match="Reassessed compiled workflow"):
            approve_workflow_candidate(registry, outcome.package, actor="scientist", rationale="Rationale", pilot=True)
        digest = approve_workflow_candidate(
            registry, outcome.package, actor="scientist", rationale="Reviewed the normalization graph.", pilot=True,
            workflow_review_digest=review["digest"],
        )
        assert registry.active(outcome.package.project_id).package_digest == digest
        if method == "reviewed_rule":
            confirmed = ProjectInitializationService().confirm_induced_rule(
                outcome, "normalize-temperature", actor="scientist", rationale="Approved the conversion.",
            )
            confirmed_review = review_candidate_workflow(confirmed.package)
            assert confirmed_review["status"] == "ready_for_review"
            prior = review["induction_design_review"]["reviewed_package_digest"]
            assert confirmed_review["induction_design_review"]["model_reviewed_package_digest"] == prior
            assert confirmed_review["digest"] != review["digest"]
            approve_workflow_candidate(registry, confirmed.package, actor="scientist", rationale="Reviewed the final graph.",
                                       workflow_review_digest=confirmed_review["digest"])
    elif method in {"deterministic_transformation", "evidence_synthesis"}:
        assert review["status"] == "ready_for_review"
        assert method not in outcome.package.required_capabilities
        assert method not in outcome.package.workflow["steps"]
        assert all(method not in agent.capabilities for agent in outcome.package.agents)
        assert method not in {item["capability_id"] for item in review["operations"]}
        legacy = outcome.model_copy(update={"package": outcome.package.model_copy(update={
            "required_capabilities": (*outcome.package.required_capabilities, method),
        })})
        original = registry.register(legacy.package)
        assert review_candidate_workflow(legacy.package)["status"] == "blocked"
        corrected = repair_unplanned_calculation(legacy, brief.feasibility)
        assert corrected.parent_package_digest == original.package_digest
        registry.register(corrected.package, parent_digest=corrected.parent_package_digest)
        assert review_candidate_workflow(corrected.package)["status"] == "ready_for_review"
        assert registry.load(original.package_digest) == legacy.package
        assert package_digest(corrected.package) != original.package_digest
        assert repair_unplanned_calculation(corrected, brief.feasibility) is corrected
    else:
        assert review["status"] == "blocked"
        if method == "operator_only":
            assert any("inventory_audit" in issue for issue in review["blockers"])
            assert review["operator_handoffs"][0]["command"] == "inventory audit"
            assert not review["operations"]
        else:
            assert any("no executable calculation" in issue for issue in review["blockers"])
            assert "evidence_synthesis" in {item["capability_id"] for item in review["operations"]}
        with pytest.raises(ValueError, match="Reassessed compiled workflow is blocked"):
            approve_workflow_candidate(
                registry, outcome.package, actor="scientist", rationale="Reviewed the graph.", pilot=True,
                workflow_review_digest=review["digest"],
            )


def test_browser_build_approve_run_reopen_review_and_export(browser_api) -> None:
    send, exposed = browser_api
    assert b"Start conversation" in send("GET", "/")[1]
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
    saved, = send("GET", "/api/projects?saved=1")[1]
    assert (saved["id"], saved["workflow_id"]) == (project_id, "")
    status, guided = send("POST", prefix + "/intakes", data={
        "workflow_id": "new-station-workflow", "objective": "Compare station measurements.",
    })
    assert status == 201, guided
    status, child = send("GET", prefix + "?workflow=new-station-workflow")
    assert status == 200 and child["root_workflow_saved"]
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


def test_recurring_browser_collection_exposes_the_research_table(browser_api, tmp_path, monkeypatch):
    from hikari.core.contracts import AgentDefinition
    from hikari.coverage.models import CoverageObjective
    from hikari.initialization.guided import approve_workflow_candidate
    from hikari.projects.loader import package_digest
    from hikari.projects.models import ProjectPackage
    from hikari.validation.models import ScientificValidationPolicy

    send, _ = browser_api
    workspace = Workspace(tmp_path)
    project_id = "table-browser"
    objective = "Find station temperatures."
    workspace.create(project_id, name="Station research", objective=objective, context="", uploads=())
    package = ProjectPackage(
        project_id=project_id, package_version="1.0.0", name="Station research", objective=objective,
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={"type": "object", "properties": {"temperature": {"type": "number"}}},
        agents=(AgentDefinition(agent_id="station-extractor", purpose="Read station records.",
                                instructions="Cite supplied evidence.", capabilities=("evidence_extraction",),
                                completion_criteria=("Cited observations",)),),
        required_capabilities=("evidence_extraction", "scientific_validation", "coverage_assessment"),
        workflow={"steps": ["evidence_extraction", "scientific_validation", "coverage_assessment", "human_review"]},
        coverage_objective=CoverageObjective(required_attributes=("temperature",)),
        validation_policy=ScientificValidationPolicy(policy_id="station-policy", version="1.0.0",
                                                      semantic_validation_required=False),
    )
    registry = workspace._registry(workspace.project(project_id))
    registry.register(package)
    approve_workflow_candidate(registry, package, actor="reviewer", rationale="Synthetic recurring workflow.")
    from hikari.initialization.elicitation_models import IntakeInput

    workspace.start_intake(IntakeInput(project_id=project_id, workflow_id="second-workflow", objective="Review stations."))
    child = workspace.scoped(project_id, "second-workflow")
    second = package.model_copy(update={"name": "Another approved workflow", "objective": "Review stations."})
    child_registry = child._registry(child.project(project_id))
    child_registry.register(second)
    approve_workflow_candidate(child_registry, second, actor="reviewer", rationale="Synthetic second workflow.")
    workspace.start_intake(IntakeInput(project_id=project_id, workflow_id="unapproved-draft", objective="Leave as a draft."))

    status, catalog = send("GET", "/api/workflows")
    assert status == 200, catalog
    assert {(item["project_id"], item["workflow_id"]) for item in catalog} == {
        (project_id, ""), (project_id, "second-workflow"),
    }
    href = f"/api/projects/{project_id}"
    status, preview = send("GET", href + "/run-preview?workflow=second-workflow")
    assert status == 200 and preview["package_digest"] == package_digest(second)
    assert any(item["capability_id"] == "evidence_extraction" for item in preview["operations"])
    assert send("GET", href + "/run-preview?workflow=unapproved-draft")[0] == 404

    started, release = threading.Event(), threading.Event()
    original = synthetic_backend

    def controlled_backend(*args, **kwargs):
        backend = original(*args, **kwargs)
        reason = backend.reason

        def hold_extraction(request):
            if request.request_id.startswith("extract-"):
                started.set()
                assert release.wait(10)
            return reason(request)

        monkeypatch.setattr(backend, "reason", hold_extraction)
        return backend

    monkeypatch.setattr(sys.modules[__name__], "synthetic_backend", controlled_backend)
    uri = "https://station.example/report"
    replay = json.dumps({
        "searches": {"station official report": [{"uri": uri, "title": "Station A"}]},
        "documents": {uri: {"media_type": "text/plain", "content": "Station A reported 12 C."}},
    }).encode()
    payload = {
        "request_id": str(uuid4()), "digest": package_digest(package), "objective": objective,
        "authorized": True, "mode": "replay", "terminology": ["station"], "rounds": 2,
        "table_as_search": True, "row_quota": 1,
    }
    files = [("replay.json", replay)]
    assert send("POST", href + "/runs", data={**payload, "rounds": 1}, files=files)[0] == 400
    status, job = send("POST", href + "/runs", data=payload, files=files)
    assert status == 202, job
    activity_url = href + "/jobs/" + job["id"] + "/activity"
    try:
        assert started.wait(5)
        status, activity = send("GET", activity_url)
        assert status == 200, activity
        assert activity["job"]["state"] == "running"
        assert activity["round_number"] == 1
        assert activity["run"]["run_id"].endswith("-round-1")
        active = next(item for item in activity["run"]["operations"] if item["state"] == "running")
        assert active["capability_id"] == "evidence_extraction" and active["depends_on"]
        assert send("GET", activity_url + "?workflow=second-workflow")[0] == 404
    finally:
        release.set()
    result = _finished(send, href + "/jobs/" + job["id"])["result"]
    assert send("GET", activity_url)[1]["run"]["state"] == "requires_human_input"
    assert result["state"] == "completed"
    assert result["row_quota_progress"] == {"target": 1, "complete_rows": 1, "shortfall": 0}
    assert result["search_table"]["columns"] == ["temperature"]
    (row,) = result["search_table"]["rows"]
    assert row["label"] == "Station A"
    assert row["cells"][0]["status"] == "supported"
    assert row["cells"][0]["value"] == 12
    assert row["cells"][0]["evidence_fragment_ids"]


def test_workbench_feedback_revises_selected_stage_without_expanding_permissions(browser_api):
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Source route", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "sources", "objective": "Collect cited measurements."},
    })
    assert status == 201
    prefix = f"/api/projects/{intake['intent']['project_id']}"
    workflow = "?workflow=sources"
    action = prefix + "/intakes/" + intake["session_id"]
    status, intake = send("POST", action + "/attach", data={
        "name": "source-note.txt", "roles": [], "transfer_allowed": False,
    }, files=[("source-note.txt", b"LOCAL-ONLY CONTENT")])
    assert status == 200
    status, job = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)

    def state():
        return send("GET", prefix + workflow)[1]["intake"]

    def revision():
        return state()["revision"]

    def discuss(stage, message, step_id=None):
        status, job = send("POST", action + "/workflow-feedback", data={
            "revision": revision(), "authorized": True, "stage": stage, "message": message, "step_id": step_id,
        })
        assert status == 202, job
        _finished(send, prefix + "/jobs/" + job["id"] + workflow)
        return state()["feedback_turns"][-1]

    def apply(turn):
        status, updated = send("POST", action + "/apply-feedback", data={
            "revision": revision(), "turn_id": turn["turn_id"],
        })
        assert status == 200, updated
        return updated

    assert send("POST", action + "/output-design", data={
        "revision": revision(), "design": state()["assessment"]["output_design_proposal"],
    })[0] == 200
    assert send("POST", action + "/plan-route", data={"revision": revision(), "route": "local"})[0] == 200
    status, job = send("POST", action + "/feasibility", data={"revision": revision(), "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    turn = discuss("plan", "I expected web calls to find sources.", "parse")
    assert state()["feasibility"]["proposal"]["evidence_mode"] == "local"
    updated = apply(turn)
    assert updated["planned_evidence_route"] == "live"
    assert not updated["intent"]["allow_live_evidence"]
    steps = updated["feasibility"]["steps"]
    assert [item["step"]["capability_id"] for item in steps[:4]] == [
        "task_binding", "information_discovery", "information_acquisition", "document_parsing",
    ]
    assert steps[1]["step"]["depends_on"] == ["bind"]

    turn = discuss("materials", "Classify source-note.txt as context.")
    updated = apply(turn)
    resource, = updated["resources"]
    assert resource["resource"]["roles"] == ["context"]
    assert resource["resource"]["transfer_allowed"] is False
    assert updated["feasibility_stale"]


def test_chat_stages_output_fields_and_leaves_the_scope_decision_for_confirmation(browser_api):
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Output fields chat", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "observations", "objective": "Draft output fields."},
    })
    assert status == 201
    prefix = f"/api/projects/{intake['intent']['project_id']}"
    workflow = "?workflow=observations"
    action = prefix + "/intakes/" + intake["session_id"]

    def state():
        return send("GET", prefix + workflow)[1]["intake"]

    def send_feedback(message):
        status, job = send("POST", action + "/workflow-feedback", data={
            "revision": state()["revision"], "stage": "outputs", "message": message, "authorized": True,
        })
        assert status == 202, job
        return prefix + "/jobs/" + job["id"] + workflow

    status, job = send("POST", action + "/advance", data={"revision": intake["revision"], "authorized": True})
    assert status == 202, job
    _finished(send, prefix + "/jobs/" + job["id"] + workflow)
    initial = state()
    assert [issue["issue_id"] for issue in initial["unresolved"]] == ["calibration"]
    status, confirmed = send("POST", action + "/output-design", data={
        "revision": initial["revision"], "design": initial["assessment"]["output_design_proposal"],
    })
    assert status == 200, confirmed

    _finished(send, send_feedback("Rename the output and leave calibration out."))
    draft_state = state()
    draft = draft_state["output_design_draft"]
    design = draft["design"]
    assert design["entity_id_column"] == "site_id"
    assert [field["name"] for field in design["fields"]] == ["air_temperature"]
    assert design["fields"][0]["include_source"]
    assert draft["out_of_scope_issue_ids"] == ["calibration"]
    assert draft_state["feedback_turns"][-1]["applied"]
    assert draft_state["intent"]["output_design"]["entity_id_column"] == "station_id"
    assert draft_state["needs_output_design"]
    assert [issue["issue_id"] for issue in draft_state["unresolved"]] == ["calibration"]

    _finished(send, send_feedback("Rename the output and map it to unavailable."), expected_state="failed")
    after_invalid_edit = state()
    assert after_invalid_edit["output_design_draft"] == draft
    assert after_invalid_edit["feedback_turns"] == draft_state["feedback_turns"]

    status, updated = send("POST", action + "/output-design", data={
        "revision": after_invalid_edit["revision"], "design": design, "out_of_scope_issue_ids": ["calibration"],
    })
    assert status == 200, updated
    assert updated["intent"]["output_design"]["entity_id_column"] == "site_id"
    assert updated["output_design_draft"] is None
    assert not updated["needs_output_design"]
    assert updated["unresolved"] == []
    assert updated["responses"][-1]["disposition"] == "out_of_scope"


@pytest.mark.parametrize("route", ["local", "live"])
def test_reviewed_proposal_approves_and_starts_one_run(browser_api, route, tmp_path, monkeypatch):
    from hikari.acquisition.replay import ReplayAcquisitionProvider

    queries = []
    if route == "live":
        fixture = tmp_path / "live-route-fixture.json"
        uri = "https://example.test/station"
        fixture.write_text(json.dumps({"searches": {}, "documents": {
            uri: {"media_type": "text/plain", "content": "Synthetic station A reported 12 C."},
        }}))

        class FixtureWebProvider(ReplayAcquisitionProvider):
            evidence_route = "codex-web"

            def __init__(self, config, *, cache_root, budget):
                assert config.external_transfer_authorized
                super().__init__(fixture, cache_root=cache_root, budget=budget)

            def search(self, request):
                queries.append(request.query)
                title = "Registro de temperatura de la estación oriental"
                self.fixture["searches"][request.query] = [{
                    "uri": uri, "title": title,
                }]
                if request.terminology_seeds:
                    self.fixture.setdefault("terminology_suggestions", {})[request.query] = [
                        {"term": term, "language": "es", "role": role, "replaces": seed,
                         "source_uri": uri, "excerpt": title}
                        for term, seed, role in (
                            ("estación oriental", "east station", "target_concept"),
                            ("temperatura", "temperature", "target_measurement"),
                        )
                    ]
                return super().search(request)

        monkeypatch.setattr("hikari.workbench.browser.workspace.CodexWebSearchProvider", FixtureWebProvider)
        monkeypatch.setattr("hikari.workbench.browser.workspace.shutil.which", lambda _: "codex")

    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "One step launch", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "readings", "objective": "Collect station readings."},
    })
    assert status == 201, intake
    prefix = f"/api/projects/{intake['intent']['project_id']}"
    query = "?workflow=readings"
    action = prefix + "/intakes/" + intake["session_id"]

    def state():
        return send("GET", prefix + query)[1]

    def prepare(name, **options):
        status, job = send("POST", action + "/" + name + query, data={
            "revision": state()["intake"]["revision"], "authorized": True, **options,
        })
        assert status == 202, job
        return _finished(send, prefix + "/jobs/" + job["id"] + query)

    prepare("advance")
    status, _ = send("POST", action + "/plan-route" + query, data={
        "revision": state()["intake"]["revision"], "route": route,
    })
    assert status == 200
    status, reviewed = send("POST", action + "/output-design" + query, data={
        "revision": state()["intake"]["revision"],
        "design": {"entity_id_column": "station_id", "fields": [
            {"name": "temperature", "data_type": "number", "required": True},
            {"name": "instrument", "data_type": "string", "required": False},
        ]},
    })
    assert status == 200, reviewed
    prepare("prepare")
    draft = state()
    assert draft["active"] is None
    assert draft["intake"]["intent"]["output_design"]["entity_id_column"] == "station_id"
    package = draft["candidate"]["package"]
    assert package["coverage_objective"]["required_attributes"] == ["temperature"]
    assert "instrument" in package["output_schema"]["properties"]
    assert package["extensions"]["output_design"]["fields"][1]["required"] is False
    assert draft["candidate_workflow_review"]["status"] == "ready_for_review"

    payload = {
        "request_id": str(uuid4()), "digest": draft["candidate_digest"],
        "objective": draft["candidate"]["package"]["objective"], "parameters": {"region": "east"},
        "authorized": True, "rounds": 1, "proposal_review_digest": "0" * 64,
    }
    files = [("source.txt", b"Synthetic station A reported 12 C.")] if route == "local" else []
    if route == "live":
        payload.update(mode="codex-web", terminology=["east station", "temperature"], web_authorized=False)
        assert send("POST", prefix + "/runs" + query, data=payload, files=files)[0] == 400
        assert not queries
        payload["web_authorized"] = True
        payload["pilot_target_rows"] = 2
    assert send("POST", prefix + "/runs" + query, data=payload, files=files)[0] == 400
    assert state()["active"] is None

    payload["proposal_review_digest"] = draft["candidate_workflow_review"]["digest"]
    status, invalid = send("POST", prefix + "/runs" + query, data={
        **payload, "request_id": str(uuid4()), "parameters": {"region": 7},
    }, files=files)
    assert status == 400 and "region" in invalid["error"], invalid
    assert state()["active"] is None and not queries
    status, job = send("POST", prefix + "/runs" + query, data=payload, files=files)
    assert status == 202, job
    result = _finished(send, prefix + "/jobs/" + job["id"] + query)
    assert result["result"]["state"] == "requires_human_input"
    assert state()["active"]["state"] == "approved_for_bounded_pilot"
    if route == "live":
        assert queries == ["east station temperature official report", "estación oriental temperatura"]
        (run_id,) = result["result"]["workflow_run_ids"]
        project_id = intake["intent"]["project_id"]
        root = Workspace(tmp_path).scoped(project_id, "readings").project(project_id)
        receipt = root / "execution" / "runs" / run_id / "discovery.json"
        trace = json.loads(receipt.read_text(encoding="utf-8"))
        assert [probe["outcome"] for probe in trace["search_probes"]] == [
            "no_relevant_candidates", "relevant_candidates",
        ]
        assert trace["search_probes"][1]["query_origin"] == "local_terminology"
        pilot_url = prefix + "/pilots/" + job["id"]
        status, pilot = send("GET", pilot_url + query)
        assert status == 200, pilot
        assert pilot["target_rows"] == 2
        assert pilot["verified_rows"] == 0 and not pilot["can_save"]
        assert send("POST", pilot_url + "/save" + query, data={"authorized": True})[0] == 400
        result_url = prefix + "/runs/" + run_id
        _, results = send("GET", result_url + query)
        for observation in results["observations"]:
            status, accepted = send("POST", result_url + "/observations/" + observation["observation_id"] + query,
                                    data={"action": "accept", "actor": "reviewer", "rationale": "Checked the cited report."})
            assert status == 200, accepted
        status, pilot = send("GET", pilot_url + query)
        assert status == 200, pilot
        assert pilot["verified_rows"] == 1 and pilot["can_save"]
        assert pilot["shortfall"] == 1
        status, saved = send("POST", pilot_url + "/save" + query, data={"authorized": True})
        assert status == 200, saved
        assert state()["active"]["state"] == "approved_for_supervised_experimentation"
    status, retried = send("POST", prefix + "/runs" + query, data=payload, files=files)
    assert status == 202 and retried["id"] == job["id"]
    assert len([item for item in state()["jobs"] if item["kind"] == "run"]) == 1


def test_prepare_preserves_a_blocked_report_until_the_scientist_requests_a_change(browser_api):
    send, _ = browser_api
    status, intake = send("POST", "/api/intake-projects", data={
        "name": "Blocked plan", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "workflow-1", "objective": "Test pilot preparation."},
    })
    assert status == 201, intake
    project = f"/api/projects/{intake['intent']['project_id']}"
    actions = project + "/intakes/" + intake["session_id"]
    query = "?workflow=workflow-1"

    def state():
        return send("GET", project + query)[1]

    def post(action, **fields):
        return send("POST", f"{actions}/{action}{query}", data={"revision": state()["intake"]["revision"], **fields})

    status, job = post("advance", authorized=True)
    assert status == 202, job
    _finished(send, f"{project}/jobs/{job['id']}{query}")
    assert post("plan-route", route="live")[0] == 200
    status, job = post("prepare", authorized=True, use_suggested_fields=True)
    assert status == 202, job
    report = _finished(send, f"{project}/jobs/{job['id']}{query}")["result"]["feasibility"]
    assert report["verdict"] == "blocked"
    assert state()["candidate"] is None
    assert state()["intake"]["feasibility_calls"] == 1

    status, error = post("prepare", authorized=True, use_suggested_fields=True)
    assert status == 400, error
    assert state()["intake"]["feasibility_calls"] == 1
    assert state()["intake"]["feasibility"] == report

    status, job = post("prepare", authorized=True, plan_revision="Use the pilot’s built-in search limit.")
    assert status == 202, job
    _finished(send, f"{project}/jobs/{job['id']}{query}")
    assert state()["intake"]["feasibility_calls"] == 2
    draft = state()
    assert draft["candidate_workflow_review"]["status"] == "ready_for_review"
    before = draft["intake"]["feasibility"]
    status, job = post("workflow-feedback", authorized=True, stage="plan",
                       edge={"from_step_id": "read", "to_step_id": "parse"}, message="Try a reversed dependency.")
    assert status == 202
    rejected = _finished(send, f"{project}/jobs/{job['id']}{query}", expected_state="failed")
    assert "Select a dependency" in rejected["error"]
    assert state()["intake"]["feedback_turns"] == []
    status, job = post("workflow-feedback", authorized=True, stage="plan",
                       edge={"from_step_id": "parse", "to_step_id": "read"},
                       message="Add scientific validation to the proposal.")
    assert status == 202, job
    _finished(send, f"{project}/jobs/{job['id']}{query}")
    discussed = state()["intake"]
    assert discussed["feasibility"] == before
    turn = discussed["feedback_turns"][-1]
    assert turn["edge"] == {"from_step_id": "parse", "to_step_id": "read", "repeat": False}
    assert turn["plan_review"]["verdict"] == "pilot_ready"
    status, updated = post("apply-feedback", turn_id=turn["turn_id"])
    assert status == 200, updated
    assert updated["feasibility"]["steps"][-1]["step"]["step_id"] == "check"
    assert updated["feasibility"]["basis_sha256"] != before["basis_sha256"]
    assert state()["candidate_digest"] == draft["candidate_digest"]
    assert state()["active"] is None
    status, job = post("workflow-feedback", authorized=True, stage="plan", step_id="discover",
                       message="Keep searching until the complete-row target is reached.")
    assert status == 202, job
    _finished(send, f"{project}/jobs/{job['id']}{query}")
    intake = state()["intake"]
    assert not intake["intent"]["require_complete_rows"]
    assert intake["feedback_turns"][-1]["step_id"] == "discover"
    status, updated = post("apply-feedback", turn_id=intake["feedback_turns"][-1]["turn_id"])
    assert status == 200 and updated["intent"]["require_complete_rows"]
    assert updated["feasibility"]["verdict"] == "pilot_ready"
    assert state()["candidate_digest"] == draft["candidate_digest"] and state()["active"] is None


def test_intake_conversation_reads_material_and_records_explicit_decisions(browser_api):
    send, _ = browser_api
    status, initial = send("POST", "/api/intake-projects", data={
        "name": "Station notes", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "notes", "objective": "Discuss the station notes."},
    })
    assert status == 201, initial
    prefix = f"/api/projects/{initial['intent']['project_id']}"
    query = "?workflow=notes"
    action = prefix + "/intakes/" + initial["session_id"]

    def state():
        return send("GET", prefix + query)[1]["intake"]

    def run_job(name, **options):
        status, job = send("POST", action + "/" + name + query, data={
            "revision": state()["revision"], "authorized": True, **options,
        })
        assert status == 202, job
        _finished(send, prefix + "/jobs/" + job["id"] + query)
        return state()

    status, _ = send("POST", action + "/attach" + query, data={
        "name": "station.txt", "roles": ["context"], "transfer_allowed": True,
    }, files=[("station.txt", b"Station readings are in Celsius.")])
    assert status == 200
    assessed = run_job("advance")
    readback = assessed["assessment"]["material_readback"]
    assert [item["statement"] for item in readback["observed"]] == ["The station notes report Celsius."]
    assert "likely" in readback["inferred_process"]
    assert readback["uncertainty"] == "The notes leave the calibration choice open."

    question = run_job("workflow-feedback", stage="materials", question_id="calibration",
                       message="What unit did the source report?")
    assert question["responses"] == []
    question_turn = question["feedback_turns"][-1]
    assert question_turn["reply"]["message"] == "The notes report Celsius."
    assert question_turn["reply"]["decision_text"] == "Use Celsius for calibration."
    assert question_turn["answered_issue_id"] is None
    assert [item["issue_id"] for item in question["unresolved"]] == ["calibration"]
    assert not question["input_changed"]

    proposed = run_job("workflow-feedback", stage="materials", question_id="calibration",
                       message="Use absolute readings. Do the notes identify the units?")
    turn = proposed["feedback_turns"][-1]
    assert proposed["responses"] == []
    assert turn["answered_issue_id"] is None
    assert turn["question_id"] == "calibration"
    assert turn["reply"]["decision_text"] == "Use absolute readings."
    assert "Celsius" in turn["reply"]["message"]

    confirmation = {
        "revision": proposed["revision"], "turn_id": turn["turn_id"], "question_id": "calibration",
        "text": "Use absolute readings in Celsius.",
    }
    for invalid in ({"revision": question["revision"]}, {"turn_id": question_turn["turn_id"]},
                    {"question_id": "other-question"}, {"text": "  "}):
        status, _ = send("POST", action + "/confirm-feedback" + query, data={**confirmation, **invalid})
        assert status == 400
        assert state()["responses"] == []

    status, answered = send("POST", action + "/confirm-feedback" + query, data=confirmation)
    assert status == 200, answered
    assert answered["responses"][-1]["issue_id"] == "calibration"
    assert answered["responses"][-1]["disposition"] == "confirm"
    assert answered["responses"][-1]["text"] == "Use absolute readings in Celsius."
    assert answered["input_changed"]
    assert answered["feedback_turns"][-1]["answered_issue_id"] == "calibration"
    assert answered["feedback_turns"][-1]["confirmed_response"] == answered["responses"][-1]
    status, _ = send("POST", action + "/confirm-feedback" + query, data={
        **confirmation, "revision": answered["revision"],
    })
    assert status == 400
    assert state()["responses"] == answered["responses"]

    suggested = run_job("workflow-feedback", stage="materials",
                        message="Revise my objective to compare station temperatures across seasons.")
    assert suggested["intent"]["objective"] == "Discuss the station notes."
    status, revised = send("POST", action + "/apply-feedback" + query, data={
        "revision": suggested["revision"], "turn_id": suggested["feedback_turns"][-1]["turn_id"],
    })
    assert status == 200, revised
    assert revised["intent"]["objective"] == "Compare cited station temperatures across seasons."
    assert revised["input_changed"]


def test_reassessment_reports_new_attachment_ids_and_uses_only_approved_files(browser_api):
    send, _ = browser_api
    status, initial = send("POST", "/api/intake-projects", data={
        "name": "Field readings", "request_id": str(uuid4()),
        "intent": {"project_id": "pending", "workflow_id": "notes", "objective": "Discuss the station notes."},
    })
    assert status == 201, initial
    prefix = f"/api/projects/{initial['intent']['project_id']}"
    query = "?workflow=notes"
    action = prefix + "/intakes/" + initial["session_id"]

    def attach(name, content, *, allowed=False):
        status, updated = send("POST", action + "/attach" + query,
                               data={"name": name, "transfer_allowed": allowed}, files=[(name, content)])
        assert status == 200, updated
        return updated

    def state():
        return send("GET", prefix + query)[1]["intake"]

    def advance(**options):
        status, job = send("POST", action + "/advance" + query, data={
            "authorized": True, "revision": state()["revision"], **options,
        })
        assert status == 202, job
        _finished(send, prefix + "/jobs/" + job["id"] + query)
        return state()

    attach("older-notes.txt", b"Keep this old file local.")
    attach("station.txt", b"Station A reports temperatures in Celsius.", allowed=True)
    assert advance()["newly_attached_resource_ids"] == []
    add = attach("method.md", b"Calibration used the field standard.")
    selected = add["resources"][-1]["resource_id"]
    add = attach("private-draft.md", b"Keep this new file local.")
    unselected = add["resources"][-1]["resource_id"]
    assert state()["newly_attached_resource_ids"] == [selected, unselected]
    assert not state()["pending_resource_ids"]
    status, _ = send("POST", action + "/transfer" + query, data={
        "revision": add["revision"], "resource_ids": [selected], "transfer_allowed": True,
    })
    assert status == 200
    reviewed = advance(review_request="Re-review the calibration details.")
    assert selected in reviewed["assessed_resource_ids"]
    assert unselected not in reviewed["assessed_resource_ids"]
    assert reviewed["newly_attached_resource_ids"] == []
