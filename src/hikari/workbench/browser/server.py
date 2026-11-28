"""Loopback browser workbench with bounded uploads and background execution."""

from __future__ import annotations

import argparse
import os
import re
from collections.abc import AsyncGenerator, Generator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from hikari.compiler.models import ScientificTask
from hikari.initialization.models import ClarificationResponse
from hikari.workbench.browser.jobs import Jobs
from hikari.workbench.browser.materials import (
    MAX_FILE_BYTES, MAX_FILES, MAX_REQUEST_BYTES, Upload, UploadRole, safe_upload_name,
    validate_materials,
)
from hikari.workbench.browser.workspace import BackendFactory, Workspace, identifier
from hikari.workbench.shared import PROJECT_ROOT, workbench_root


STATIC = Path(__file__).with_name("static")


class WireModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FileRole(WireModel):
    role: UploadRole
    pair: str = Field(default="", max_length=100)


class ProjectRequest(WireModel):
    request_id: UUID
    name: str = Field(min_length=1, max_length=100)
    objective: str = Field(default="", max_length=4000)
    context: str = Field(default="", max_length=4000)
    files: list[FileRole] = Field(default_factory=list, max_length=MAX_FILES)
    authorized: Literal[True]


class RunRequest(WireModel):
    request_id: UUID
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    objective: str = Field(min_length=1, max_length=4000)
    parameters: dict[str, Any] = Field(default_factory=dict)
    mode: Literal["local", "replay", "codex-web"] = "local"
    terminology: tuple[str, ...] = Field(default=(), max_length=12)
    allowed_domains: tuple[str, ...] = Field(default=(), max_length=12)
    rounds: int = Field(default=2, ge=1, le=4)
    authorized: Literal[True]
    web_authorized: bool = False
    geocoding_contact: str = Field(default="", max_length=240)
    geocoding_authorized: bool = False


class RevisionRequest(WireModel):
    feedback: str = Field(default="", max_length=4000)
    authorized: Literal[True]


class ResumeRequest(WireModel):
    authorized: Literal[True]
    geocoding_authorized: bool = False
    geocoding_contact: str = Field(default="", max_length=240)


class ApprovalRequest(WireModel):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    actor: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=1, max_length=2000)


class ClarifyRequest(WireModel):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    question_id: str = Field(min_length=1, max_length=120)
    response: str = Field(min_length=1, max_length=2000)
    actor: str = Field(min_length=1, max_length=100)


class ReviewRequest(WireModel):
    action: Literal["accept", "reject", "defer", "correct"]
    actor: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=1, max_length=2000)
    value: Any = None
    unit: str | None = Field(default=None, max_length=100)
    quote: str | None = Field(default=None, max_length=4000)


class LoopbackGuard(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        host = request.headers.get("host", "")
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host):
            return JSONResponse({"error": "Use the local workbench address."}, status_code=403)
        if request.method == "POST":
            if (
                request.headers.get("x-hikari-request") != "1"
                or request.headers.get("origin", f"http://{host}") != f"http://{host}"
            ):
                return JSONResponse({"error": "This request must come from the local workbench."}, status_code=403)
            limit = MAX_REQUEST_BYTES if request.url.path in {"/api/projects"} or request.url.path.endswith("/runs") else 64_000
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or len(length) > 9 or int(length) > limit:
                return JSONResponse({"error": "The request is missing a size or exceeds the upload limit."}, status_code=413)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response


@contextmanager
def _workspace_lock(root: Path) -> Generator[None]:
    """Keep job recovery and updates exclusive to one browser server per workspace."""
    with (root / "browser-server.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("This workspace already has a running browser workbench.") from exc
        yield  # Closing the file releases the lock on either platform.


async def _multipart(
    request: Request,
    model: type[ProjectRequest] | type[RunRequest],
) -> tuple[ProjectRequest | RunRequest, tuple[Upload, ...]]:
    async with request.form(max_files=MAX_FILES, max_fields=2, max_part_size=64_000) as form:
        fields = form.getlist("metadata")
        if len(fields) != 1 or not isinstance(fields[0], str):
            raise ValueError("The request requires one metadata field.")
        metadata = model.model_validate_json(fields[0])
        files = form.getlist("files")
        roles = metadata.files if isinstance(metadata, ProjectRequest) else [
            FileRole(role=UploadRole.CONTEXT) for _ in files
        ]
        if len(files) != len(roles):
            raise ValueError("Every uploaded file needs a role.")
        uploads: list[Upload] = []
        for item, role in zip(files, roles, strict=True):
            if not isinstance(item, UploadFile):
                raise ValueError("Expected an uploaded file.")
            filename = safe_upload_name(item.filename or "")
            content = await item.read(MAX_FILE_BYTES + 1)
            if not 1 <= len(content) <= MAX_FILE_BYTES:
                raise ValueError(f"{filename} is empty or exceeds 8 MiB.")
            uploads.append(Upload(filename, content, role.role, role.pair))
        return metadata, tuple(uploads)


def create_app(root: Path, *, backend_factory: BackendFactory | None = None) -> Starlette:
    workspace = Workspace(root, backend_factory)

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        with _workspace_lock(workspace.root):
            jobs = Jobs(workspace.root)
            app.state.jobs = jobs
            try:
                yield
            finally:
                jobs.close()

    def job_store(request: Request) -> Jobs:
        return request.app.state.jobs

    def ensure_idle(request: Request, project_id: str) -> None:
        if any(item["state"] in {"queued", "running"} for item in job_store(request).for_project(project_id)):
            raise ValueError("Wait for the active project job to finish.")

    async def home(_: Request) -> Response:
        return FileResponse(STATIC / "index.html", media_type="text/html")

    async def assets(request: Request) -> Response:
        filename = request.path_params["asset"]
        assets = {
            "app.css": (STATIC / "app.css", "text/css"),
            "app.js": (STATIC / "app.js", "text/javascript"),
            "emblem.svg": (PROJECT_ROOT / "assets" / "branding" / "hikari-emblem.svg", "image/svg+xml"),
        }
        path, media_type = assets[filename]
        return FileResponse(path, media_type=media_type)

    async def projects(request: Request) -> Response:
        if request.method == "GET":
            return JSONResponse(workspace.projects())
        metadata, uploads = await _multipart(request, ProjectRequest)
        assert isinstance(metadata, ProjectRequest)
        validate_materials(uploads, metadata.objective)
        project_id = f"project-{metadata.request_id.hex}"
        job_id = f"build-{metadata.request_id.hex}"
        try:
            workspace.create(project_id, name=metadata.name, objective=metadata.objective,
                             context=metadata.context, uploads=uploads)
        except FileExistsError:
            workspace.project(project_id)
        job = job_store(request).submit(
            project_id, job_id, "build",
            lambda progress: workspace.build(project_id, job_id, progress),
        )
        return JSONResponse({"project_id": project_id, "job": job}, status_code=202)

    async def detail(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        return JSONResponse({**workspace.details(project_id), "jobs": job_store(request).for_project(project_id)})

    async def job_status(request: Request) -> Response:
        return JSONResponse(job_store(request).get(request.path_params["project_id"], request.path_params["job_id"]))

    async def revise(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        workspace.project(project_id)
        payload = RevisionRequest.model_validate(await request.json())
        job_id = f"build-{uuid4().hex}"
        job = job_store(request).submit(
            project_id, job_id, "build",
            lambda progress: workspace.build(project_id, job_id, progress, feedback=payload.feedback),
        )
        return JSONResponse(job, status_code=202)

    async def clarify(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        payload = ClarifyRequest.model_validate(await request.json())
        ensure_idle(request, project_id)
        digest = workspace.clarify(
            project_id, payload.digest,
            ClarificationResponse(question_id=payload.question_id, response=payload.response,
                                  responder_id=payload.actor),
        )
        return JSONResponse({"digest": digest})

    async def approve(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        payload = ApprovalRequest.model_validate(await request.json())
        ensure_idle(request, project_id)
        workspace.approve(project_id, payload.digest, payload.actor, payload.rationale)
        return JSONResponse({"digest": payload.digest})

    async def run(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        metadata, uploads = await _multipart(request, RunRequest)
        assert isinstance(metadata, RunRequest)
        workspace.project(project_id)
        if metadata.mode == "local" and not uploads:
            raise ValueError("Add a source document for the local run.")
        if metadata.mode == "replay" and (
            len(uploads) != 1 or not uploads[0].filename.lower().endswith(".json")
        ):
            raise ValueError("Upload one JSON replay corpus.")
        if metadata.mode == "codex-web" and (uploads or not metadata.web_authorized):
            raise ValueError("Authorize Codex web search separately and use search terms without uploads.")
        if metadata.geocoding_contact and not metadata.geocoding_authorized:
            raise ValueError("Authorize the external geocoding transfer.")
        run_id = f"run-{metadata.request_id.hex}"
        task = ScientificTask(task_id=run_id, objective=metadata.objective, parameters=metadata.parameters)
        job = job_store(request).submit(
            project_id, run_id, "run",
            lambda progress: workspace.run(
                project_id, run_id, task=task, digest=metadata.digest,
                mode=metadata.mode, uploads=uploads, terminology=metadata.terminology,
                allowed_domains=metadata.allowed_domains, geocoding_contact=metadata.geocoding_contact,
                rounds=metadata.rounds, progress=progress,
            ),
        )
        return JSONResponse(job, status_code=202)

    async def resume(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        workspace.project(project_id)
        identifier(run_id)
        payload = ResumeRequest.model_validate(await request.json())
        if payload.geocoding_contact and not payload.geocoding_authorized:
            raise ValueError("Authorize the external geocoding transfer before continuing.")
        job = job_store(request).submit(
            project_id, f"resume-{uuid4().hex}", "resume",
            lambda progress: workspace.resume(project_id, run_id, payload.geocoding_contact),
        )
        return JSONResponse(job, status_code=202)

    async def results(request: Request) -> Response:
        return JSONResponse(workspace.results(request.path_params["project_id"], request.path_params["run_id"]))

    async def observation(request: Request) -> Response:
        arguments = [request.path_params[key] for key in ("project_id", "run_id", "observation_id")]
        if request.method == "POST":
            payload = ReviewRequest.model_validate(await request.json())
            if payload.action == "correct" and "value" not in payload.model_fields_set:
                raise ValueError("Corrections require a revised value.")
            ensure_idle(request, arguments[0])
            workspace.review(*arguments, payload.model_dump(exclude_unset=True))
        return JSONResponse(workspace.observation(*arguments))

    async def source(request: Request) -> Response:
        project_id, run_id, observation_id, artifact_id = (
            request.path_params[key] for key in ("project_id", "run_id", "observation_id", "artifact_id")
        )
        filename, content = workspace.original_source(project_id, run_id, observation_id, artifact_id)
        return Response(
            content, media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    async def export(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        root = workspace.project(project_id)
        identifier(run_id)
        ensure_idle(request, project_id)
        export_id = f"export-{uuid4().hex}"
        manifest = workspace.application(root).export(root / "browser-exports" / export_id, workflow_run_id=run_id)
        return JSONResponse({
            "counts": manifest.counts,
            "downloads": {
                name: f"/api/projects/{project_id}/exports/{export_id}/{filename}"
                for name, filename in manifest.files.items()
            },
        })

    async def download(request: Request) -> Response:
        root = workspace.project(request.path_params["project_id"])
        export_id = identifier(request.path_params["export_id"])
        name = request.path_params["filename"]
        if not re.fullmatch(r"(?:(?:draft|accepted|rejected|corrected|unresolved)\.(?:csv|json)|provenance\.json)", name):
            raise KeyError("Export not found.")
        path = root / "browser-exports" / export_id / name
        if not path.is_file() or not path.resolve().is_relative_to(root):
            raise KeyError("Export not found.")
        return FileResponse(path, filename=name, media_type="application/octet-stream")

    async def invalid(_: Request, exc: Exception) -> Response:
        if isinstance(exc, ValidationError):
            error = "; ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in exc.errors(include_input=False)[:6]
            )
        else:
            error = str(exc)
        return JSONResponse({"error": error[:1500]}, status_code=404 if isinstance(exc, KeyError) else 400)

    project = "/api/projects/{project_id}"
    workflow = project + "/runs/{run_id}"
    return Starlette(
        lifespan=lifespan,
        middleware=[Middleware(LoopbackGuard)],
        exception_handlers={ValueError: invalid, KeyError: invalid, RuntimeError: invalid},
        routes=[
            Route("/", home),
            Route("/assets/{asset}", assets),
            Route("/api/projects", projects, methods=["GET", "POST"]),
            Route(project, detail),
            Route(project + "/jobs/{job_id}", job_status),
            Route(project + "/revision", revise, methods=["POST"]),
            Route(project + "/clarify", clarify, methods=["POST"]),
            Route(project + "/approve", approve, methods=["POST"]),
            Route(project + "/runs", run, methods=["POST"]),
            Route(workflow, results),
            Route(workflow + "/resume", resume, methods=["POST"]),
            Route(workflow + "/observations/{observation_id}", observation, methods=["GET", "POST"]),
            Route(workflow + "/observations/{observation_id}/sources/{artifact_id}", source),
            Route(workflow + "/export", export, methods=["POST"]),
            Route(project + "/exports/{export_id}/{filename}", download),
        ],
    )


def main() -> None:
    import threading
    import webbrowser

    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    app = create_app(workbench_root())

    class BrowserServer(uvicorn.Server):
        async def startup(self, sockets: list | None = None) -> None:
            await super().startup(sockets=sockets)
            if self.started and not args.no_browser:
                threading.Thread(
                    target=webbrowser.open, args=(f"http://127.0.0.1:{args.port}",), daemon=True,
                ).start()

    BrowserServer(uvicorn.Config(app, host="127.0.0.1", port=args.port, proxy_headers=False)).run()


if __name__ == "__main__":
    main()
