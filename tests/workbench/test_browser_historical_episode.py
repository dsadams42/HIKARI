import asyncio
import json

from hikari.workbench.browser.server import create_app
from hikari.workbench.browser.workspace import Workspace


def _parts(files):
    boundary = "hikari-test-multipart"
    metadata = json.dumps({"paths": [name for name, _ in files]})
    items = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="metadata"\r\n\r\n{metadata}\r\n'.encode(),
    ]
    for path, data in files:
        name = path.rsplit("/", 1)[-1]
        items += [
            f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n\r\n'.encode(),
            data, b"\r\n",
        ]
    return f"multipart/form-data; boundary={boundary}", b"".join([*items, f"--{boundary}--\r\n".encode()])


async def _request(app, path, *, content=b"", media_type="application/json", method="GET"):
    messages = []
    delivered = False

    async def receive():
        nonlocal delivered
        if delivered:
            await asyncio.Event().wait()
        delivered = True
        return {"type": "http.request", "body": content}

    async def send(message):
        messages.append(message)

    await app({
        "type": "http", "method": method, "path": path, "query_string": b"",
        "headers": [(b"host", b"127.0.0.1"), (b"x-hikari-request", b"1"),
                    (b"content-type", media_type.encode()), (b"content-length", str(len(content)).encode())],
        "client": ("127.0.0.1", 1),
    }, receive, send)
    data = b"".join(message["body"] for message in messages[1:])
    try:
        result = json.loads(data)
    except ValueError:
        result = data.decode()
    return messages[0]["status"], result


def _files():
    return [
        ("input.json", b'{"task":"historical"}'),
        ("products.json", json.dumps({
            "products": [
                {"name": "areas", "kind": "geographic_vector", "path": "products/areas.geojson", "primary_key": ["area_id"]},
                {"name": "totals", "kind": "table", "path": "products/totals.csv"},
            ],
            "relationships": [
                {"kind": "foreign_key", "source": "totals", "target": "areas",
                 "source_keys": ["area_id"], "target_keys": ["area_id"], "cardinality": "many_to_one"},
            ],
        }).encode()),
        ("products/areas.geojson", b'{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"area_id":"private-site"},"geometry":{"type":"Point","coordinates":[48.919263,33.899481]}}]}'),
        ("products/totals.csv", b"area_id,count\nprivate-site,173\n"),
    ]


def test_artifact_workbench_stages_only_declared_products_and_requires_separate_consent(tmp_path):
    def unexpected_backend(*args, **kwargs):
        raise AssertionError("Local inspection and unauthorized proposals must never instantiate a backend.")

    workspace = Workspace(tmp_path)
    workspace.create("project-training", name="Training", objective="Review historical products.", context="", uploads=())
    app = create_app(tmp_path, backend_factory=unexpected_backend)
    base = "/api/projects/project-training/artifacts"

    async def inspect():
        async with app.router.lifespan_context(app):
            files = _files()
            media, body = _parts([*files, ("holdout.csv", b"private-label\n1\n")])
            status, _ = await _request(app, base + "/historical-episode", method="POST", content=body, media_type=media)
            assert status == 400
            media, body = _parts(files)
            status, preview = await _request(app, base + "/historical-episode", method="POST", content=body, media_type=media)
            assert status == 201, preview
            assert preview["record_count"] == 2
            assert [item["name"] for item in preview["products"]] == ["areas", "totals"]
            assert preview["relationships"][0]["cardinality"] == "many_to_one"
            assert preview["products"][0]["geometry_types"] == ["Point"]
            assert all(secret not in json.dumps(preview) for secret in ("private-site", "48.919263", ".geojson"))
            status, snapshot = await _request(app, base)
            assert status == 200
            assert snapshot["historical_episode"] == preview
            proposal = {
                "request_id": "fa7a43a7-766c-4ee2-ac50-99ad182ef8e4",
                "objective": "Publish observations.", "inputs": {}, "deliverables": {"table": "parquet_table"},
                "compose_observations": True, "authorized": True, "historical_episode_id": preview["id"],
            }
            status, denied = await _request(app, base + "/propose", method="POST", content=json.dumps(proposal).encode())
            assert status == 400
            assert "historical product profiles" in json.dumps(denied).lower()

    asyncio.run(inspect())


def test_reviewed_episode_profiles_reach_only_the_authorized_composed_proposal(tmp_path):
    from uuid import uuid4

    from hikari.adaptation.ledger import KnowledgeLedger
    from hikari.backends.mock import MockReasoningBackend
    from hikari.initialization.models import OnboardingMode
    from hikari.initialization.service import InitializationOutcome
    from hikari.projects.models import ProjectPackage

    calls = []

    def respond(request):
        calls.append(request.context)
        return {"workflow": None, "observation_views": [], "unresolved": ["Review the output grain."]}

    project_id = "project-training"
    workspace = Workspace(tmp_path)
    workspace.create(project_id, name="Training", objective="Review historical products.", context="", uploads=())
    package = ProjectPackage.model_validate({
        "project_id": project_id, "package_version": "1.0.0", "name": "Training", "objective": "Read station temperatures.",
        "required_capabilities": ["evidence_extraction", "scientific_validation"], "ontology": {},
        "output_schema": {"type": "object", "properties": {"reading": {"type": "integer"}}},
        "agents": [{"agent_id": "read", "purpose": "Read station values", "instructions": "Cite actual evidence.",
                    "capabilities": ["evidence_extraction"], "completion_criteria": ["Review output."]}],
        "validation_policy": {"policy_id": "check", "version": "1.0.0", "semantic_validation_required": False},
    })
    workspace._save_candidate(workspace.project(project_id), InitializationOutcome(
        mode=OnboardingMode.OBJECTIVE_DRIVEN, package=package, ledger=KnowledgeLedger(project_id=project_id, assertions=()),
    ))
    app = create_app(tmp_path, backend_factory=lambda _: MockReasoningBackend(respond))
    base = f"/api/projects/{project_id}/artifacts"

    async def propose(payload):
        data = {**payload, "request_id": str(uuid4()), "objective": "Publish observations.", "inputs": {},
                "deliverables": {"table": "parquet_table"}, "compose_observations": True, "authorized": True}
        status, queued = await _request(app, base + "/propose", method="POST", content=json.dumps(data).encode())
        assert status == 202, queued
        for _ in range(200):
            _, job = await _request(app, base + "/jobs/" + queued["id"])
            if job["state"] not in {"running", "queued"}:
                return job
            await asyncio.sleep(0.02)
        raise AssertionError("The proposal did not complete.")

    async def verify():
        async with app.router.lifespan_context(app):
            media, body = _parts(_files())
            status, preview = await _request(app, base + "/historical-episode", method="POST", content=body, media_type=media)
            assert status == 201, preview
            assert not calls
            assert (await propose({}))["state"] == "finished"
            assert "reviewed_scientific_metadata" not in calls[0]
            options = {"historical_episode_id": preview["id"], "historical_products_authorized": True}
            assert (await propose(options))["state"] == "finished"
            metadata = calls[1]["reviewed_scientific_metadata"]
            profile, = metadata["related_training_products"]
            assert profile["products"] == preview["products"]
            assert profile["relationships"] == preview["relationships"]
            assert all(value not in json.dumps(profile) for value in ("private-site", "173", "48.919263", ".geojson"))
            status, replacement = await _request(
                app, base + "/historical-episode", method="POST", content=body, media_type=media,
            )
            assert status == 201 and replacement["id"] != preview["id"]
            stale = await propose(options)
            assert stale["state"] == "failed" and "Inspect the current historical episode" in stale["error"]
            assert len(calls) == 2

    asyncio.run(verify())
