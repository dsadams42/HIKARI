"""Loopback browser workbench with bounded uploads and background execution."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from http.client import HTTPConnection, HTTPException
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.artifact_runs import (
    ARTIFACT_MEDIA_SUFFIX,
    ArtifactResource,
    ArtifactReview,
)
from hikari.collection.models import ReviewedPilotPlan
from hikari.collection.pilot import reviewed_pilot_coverage
from hikari.compiler.models import ScientificTask
from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.coverage.pilot import PilotCountingUnit
from hikari.demonstrations.coverage import ScopeField, scope_errors
from hikari.initialization.artifact_formulation import ArtifactFormulationRequest
from hikari.initialization.counterexamples import (
    MAX_DEVELOPMENT_SUITE_BYTES,
    parse_development_suite,
)
from hikari.initialization.design_replay import (
    MAX_DESIGN_REPLAY_BYTES,
    validate_fixed_inputs,
    validate_replay,
    validate_replay_route,
)
from hikari.initialization.domain_research import PublicResearchScope
from hikari.initialization.elicitation_cli import session_view
from hikari.initialization.elicitation_models import (
    MAX_INTAKE_RESOURCES,
    Deliverable,
    Id,
    IntakeInput,
    IntakeResource,
    ProjectConventions,
    Role,
    ScientistResponse,
    WorkflowConnection,
    WorkflowStage,
)
from hikari.initialization.exploration import explore_intake
from hikari.initialization.guided import require_current_intake_for_approval
from hikari.initialization.historical_sources import historical_evidence_changed
from hikari.initialization.hypothesis_generation import HypothesisStrategy
from hikari.initialization.material_review import (
    review_example,
    review_materials,
    validate_learning_materials,
)
from hikari.initialization.models import ClarificationResponse
from hikari.initialization.workflow_feedback import WorkflowAssistant
from hikari.initialization.workflow_plan_models import EvidenceRoute
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage
from hikari.projects.output_design import OutputDesign
from hikari.workbench.browser.jobs import Jobs
from hikari.workbench.browser.materials import (
    MAX_FILE_BYTES,
    MAX_HISTORICAL_EPISODE_FILES,
    MAX_FILES,
    MAX_REQUEST_BYTES,
    Upload,
    UploadRole,
    safe_upload_name,
    validate_materials,
)
from hikari.workbench.browser.source_reviews import (
    empty_intake_source_review_status,
    prepare_intake_source_review,
    run_intake_source_linking,
    run_intake_source_review,
)
from hikari.workbench.browser.workspace import BackendFactory, Workspace, identifier
from hikari.workbench.shared import PROJECT_ROOT, workbench_root

STATIC = Path(__file__).with_name("static")
BUNDLED_EMBLEM = STATIC / "hikari-emblem.svg"
APP_STATUS_PATH = "/api/app/status"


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
    proposal_review_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    pilot_target_rows: int | None = Field(default=None, ge=1, strict=True)
    pilot_counting_unit: PilotCountingUnit | None = None
    pilot_acquisition_requests: int | None = Field(default=None, ge=2, le=10, strict=True)
    web_authorized: bool = False
    table_as_search: bool = False
    row_quota: int | None = Field(default=None, ge=1, strict=True)
    geocoding_contact: str = Field(default="", max_length=240)
    geocoding_authorized: bool = False


class ArtifactProposalRequest(ArtifactFormulationRequest):
    request_id: UUID
    authorized: Literal[True]
    compose_observations: bool = False
    historical_episode_id: UUID | None = None
    historical_products_authorized: bool = False


class HistoricalEpisodeUpload(WireModel):
    paths: list[str] = Field(min_length=3, max_length=MAX_HISTORICAL_EPISODE_FILES)


class SavePilotRequest(WireModel):
    authorized: Literal[True]


class ArtifactRunRequest(WireModel):
    request_id: UUID
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    reasoning_authorized: bool = Field(default=False, strict=True)
    task_parameters: dict[str, Any] | None = None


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
    pilot: bool = False
    workflow_review_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class GuidedProjectRequest(WireModel):
    name: str = Field(min_length=1, max_length=100)
    request_id: UUID
    intent: IntakeInput


class ProjectArchiveRequest(WireModel):
    archived: bool


class IntakeReasoningRequest(WireModel):
    authorized: Literal[True]
    revision: int = Field(ge=1)
    acknowledge_pilot_assumptions: bool = False
    use_suggested_fields: bool = False
    review_request: str = Field(default="", max_length=2500)
    plan_revision: str = Field(default="", max_length=2500)
    design_review: bool = True
    authorize_methods_web: bool = False
    research_scope: PublicResearchScope | None = None
    development_suite_json: str | None = Field(default=None, min_length=1, max_length=MAX_DEVELOPMENT_SUITE_BYTES)
    development_replay_json: str | None = Field(default=None, min_length=1, max_length=MAX_DESIGN_REPLAY_BYTES)
    candidate_population: Literal[2, 3] | None = None
    hypothesis_strategy: HypothesisStrategy = "predefined"


class IntakeRevisionRequest(WireModel):
    objective: str = Field(max_length=4000)
    downstream_use: str = Field(max_length=2500)
    context: str = Field(max_length=7000)
    allow_live_evidence: bool | None = None
    require_complete_rows: bool | None = None
    desired_deliverables: tuple[Deliverable, ...] | None = Field(default=None, max_length=7)
    max_resources: int | None = None
    max_reasoning_calls: int | None = None
    max_feasibility_calls: int | None = None


class IntakeOutputDesignRequest(WireModel):
    revision: int = Field(ge=1)
    design: OutputDesign
    out_of_scope_issue_ids: tuple[Id, ...] = Field(default=(), max_length=16)


class IntakeEvidenceRouteRequest(WireModel):
    revision: int = Field(ge=1)
    route: EvidenceRoute


class IntakeFeedbackRequest(WireModel):
    revision: int = Field(ge=1)
    authorized: Literal[True]
    stage: WorkflowStage
    message: str = Field(min_length=1, max_length=2500)
    step_id: Id | None = None
    edge: WorkflowConnection | None = None
    question_id: Id | None = None


class ApplyIntakeFeedbackRequest(WireModel):
    revision: int = Field(ge=1)
    turn_id: Id


class ConfirmIntakeFeedbackRequest(ApplyIntakeFeedbackRequest):
    question_id: Id
    text: str = Field(min_length=1, max_length=4000)


class IntakeExampleScopeRequest(WireModel):
    revision: int = Field(ge=1)
    fields: tuple[ScopeField, ...] | None = Field(max_length=2)


class IntakeSourceReviewRequest(WireModel):
    revision: int = Field(ge=1)
    authorized: Literal[True]
    max_requests: int = Field(default=50, ge=1, le=200, strict=True)
    max_results: int = Field(default=100, ge=1, le=500, strict=True)
    max_bytes: int = Field(default=25_000_000, ge=1_000, le=250_000_000, strict=True)
    allowed_domains: tuple[str, ...] = Field(default=(), max_length=25)
    search_for_moved_sources: bool = True


class IntakeSourceLinkRequest(WireModel):
    revision: int = Field(ge=1)
    authorized: Literal[True]


class IntakeTransferRequest(WireModel):
    revision: int = Field(ge=1)
    resource_ids: tuple[Id, ...] = Field(min_length=1, max_length=MAX_INTAKE_RESOURCES)
    transfer_allowed: bool


class IntakePartitionRequest(WireModel):
    revision: int = Field(ge=1)
    resource_ids: tuple[Id, ...] = Field(min_length=1, max_length=MAX_INTAKE_RESOURCES)
    role: Role | None


class IntakeReplacementRequest(WireModel):
    revision: int = Field(ge=1)
    resource_id: Id


class IntakePairRequest(WireModel):
    revision: int = Field(ge=1)
    input_id: Id
    output_id: Id


class IntakeExploreRequest(WireModel):
    query: str = Field(min_length=1, max_length=500)
    revision: int = Field(ge=1)
    mode: Literal["replay", "codex-web"]
    authorized: bool = False
    allowed_domains: tuple[str, ...] = Field(default=(), max_length=10)


class ClarifyRequest(WireModel):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    question_id: str = Field(min_length=1, max_length=120)
    response: str = Field(min_length=1, max_length=2000)
    actor: str = Field(min_length=1, max_length=100)

class ConfirmRuleRequest(WireModel):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    rule_id: str = Field(min_length=1, max_length=100)
    actor: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=1, max_length=2000)
    confirm: bool = True


class CompleteReviewRequest(WireModel):
    actor: str = Field(min_length=1, max_length=100)
    rationale: str = Field(min_length=1, max_length=2000)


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
            path = request.url.path
            jobs = getattr(request.app.state, "jobs", None)
            if jobs is not None and jobs.stopping and path != "/api/app/quit":
                return JSONResponse({"error": "HIKARI is shutting down."}, status_code=503)
            limit = 64_000
            if path == "/api/projects" or path.endswith(("/runs", "/artifacts/historical-episode")):
                limit = MAX_REQUEST_BYTES
            elif re.fullmatch(r"/api/projects/[^/]+/intakes/[^/]+/(?:attach|explore|replace)", path):
                # One bounded file plus the multipart metadata and envelope.
                limit += MAX_FILE_BYTES
            elif re.fullmatch(r"/api/projects/[^/]+/intakes/[^/]+/(?:prepare|build)", path):
                # JSON escapes can expand the two files. Their decoded sizes are checked separately.
                limit += 3 * (MAX_DEVELOPMENT_SUITE_BYTES + MAX_DESIGN_REPLAY_BYTES)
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


class WorkspaceInUse(RuntimeError):
    """Another process holds this workbench's workspace lock."""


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
            raise WorkspaceInUse("This workspace already has a running browser workbench.") from exc
        yield  # Closing the file releases the lock on either platform.


async def _multipart(
    request: Request,
    model: type[ProjectRequest | RunRequest],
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


async def _artifact_multipart(request: Request) -> tuple[ArtifactRunRequest, dict[str, ArtifactResource]]:
    formats = {suffix: media_type for media_type, suffix in ARTIFACT_MEDIA_SUFFIX.items()}
    formats.update({".ndjson": "application/x-ndjson", ".jpeg": "image/jpeg", ".htm": "text/html"})
    resources = {}
    async with request.form(max_files=20, max_fields=1, max_part_size=64_000) as form:
        fields = form.getlist("metadata")
        if len(fields) != 1 or not isinstance(fields[0], str):
            raise ValueError("Provide the artifact run metadata.")
        metadata = ArtifactRunRequest.model_validate_json(fields[0])
        for key, item in form.multi_items():
            if key == "metadata":
                continue
            if not re.fullmatch(IDENTIFIER_PATTERN, key) or key in resources or not isinstance(item, UploadFile):
                raise ValueError("Provide one file for each declared artifact input.")
            media_type = formats.get(Path(item.filename or "").suffix.lower())
            if media_type is None:
                raise ValueError("Choose a supported artifact input format.")
            resources[key] = ArtifactResource(content=await item.read(MAX_FILE_BYTES + 1), media_type=media_type)
        return metadata, resources


def _workspace_id(root: Path) -> str:
    return hashlib.sha256(os.fsencode(os.path.normcase(root.resolve()))).hexdigest()


def _running_workspace(port: int) -> str | None:
    connection = HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        connection.request("GET", APP_STATUS_PATH)
        response = connection.getresponse()
        if response.status != 200:
            return None
        status = json.loads(response.read(1024))
        if isinstance(status, dict) and status.get("application") == "hikari":
            identifier = status.get("workspace_id")
            if isinstance(identifier, str) and re.fullmatch(r"[a-f0-9]{64}", identifier):
                return identifier
        return None
    except (OSError, ValueError, HTTPException):
        return None
    finally:
        connection.close()


SourceReviewProviderFactory = Callable[
    [Path, AcquisitionBudget, tuple[str, ...]], AcquisitionProvider
]


def create_app(
    root: Path,
    *,
    backend_factory: BackendFactory | None = None,
    source_review_provider_factory: SourceReviewProviderFactory | None = None,
) -> Starlette:
    workspace = Workspace(root, backend_factory)

    def source_review_provider(
        project_root: Path,
        budget: AcquisitionBudget,
        allowed_domains: tuple[str, ...],
    ) -> AcquisitionProvider:
        if source_review_provider_factory is not None:
            return source_review_provider_factory(project_root, budget, allowed_domains)
        review_root = project_root / "historical-source-review"
        return CodexWebSearchProvider(
            CodexWebConfig(
                scratch_root=review_root / "codex-web-scratch",
                external_transfer_authorized=True,
                allowed_domains=allowed_domains,
            ),
            cache_root=review_root / "codex-web-cache",
            budget=budget,
        )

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

    def scoped(request: Request, project_id: str) -> Workspace:
        return workspace.scoped(project_id, request.query_params.get("workflow"))

    def job_scope(request: Request, project_id: str) -> str:
        return f"{project_id}:{identifier(workflow)}" if (workflow := request.query_params.get("workflow")) else project_id

    def ensure_idle(request: Request, project_id: str) -> None:
        if any(item["state"] in {"queued", "running"} for item in job_store(request).for_project(job_scope(request, project_id))):
            raise ValueError("Wait for the active project job to finish.")

    def artifact_job_scope(request: Request) -> str:
        return "artifact:" + job_scope(request, request.path_params["project_id"])

    def ensure_artifact_idle(request: Request) -> None:
        if any(item["state"] in {"queued", "running"} for item in job_store(request).for_project(artifact_job_scope(request))):
            raise ValueError("Wait for the active artifact workflow job to finish.")

    def require_current_scope(project_id: str, package: ProjectPackage) -> None:
        scope = package.extensions.get("scientific_intent", {})
        if not scope:
            return
        session = workspace.intake(project_id).load(scope["session_id"])
        if session.transfer_scope_revision > scope["revision"]:
            raise ValueError("Permissions changed after this workflow was drafted. Reassess the current files and build a new draft.")

    async def home(_: Request) -> Response:
        return FileResponse(STATIC / "index.html", media_type="text/html")

    async def app_status(request: Request) -> Response:
        if job_store(request).stopping:
            return Response(status_code=503)
        return JSONResponse({"application": "hikari", "workspace_id": _workspace_id(workspace.root)})

    async def quit_app(request: Request) -> Response:
        shutdown = getattr(request.app.state, "request_shutdown", None)
        if shutdown is None:
            return JSONResponse({"error": "Quit is available when HIKARI manages the browser server."}, status_code=409)
        interrupted = await run_in_threadpool(job_store(request).interrupt)
        return JSONResponse({"shutting_down": True, "interrupted_jobs": interrupted}, status_code=202,
                            background=BackgroundTask(shutdown))

    async def assets(request: Request) -> Response:
        filename = request.path_params["asset"]
        assets = {
            "app.css": (STATIC / "app.css", "text/css"),
            "app.js": (STATIC / "app.js", "text/javascript"),
            "artifact-workbench.mjs": (STATIC / "artifact-workbench.mjs", "text/javascript"),
            "workflow-diagram.mjs": (STATIC / "workflow-diagram.mjs", "text/javascript"),
            "mermaid.tiny.js": (STATIC / "vendor" / "mermaid.tiny.js", "text/javascript"),
            "upload-files.mjs": (STATIC / "upload-files.mjs", "text/javascript"),
            "intake-conversation.mjs": (STATIC / "intake-conversation.mjs", "text/javascript"),
            "emblem.svg": (BUNDLED_EMBLEM if BUNDLED_EMBLEM.is_file()
                           else PROJECT_ROOT / "assets" / "branding" / "hikari-emblem.svg", "image/svg+xml"),
            "workbench-traces.svg": (STATIC / "workbench-traces.svg", "image/svg+xml"),
        }
        assets.update({name: (STATIC / "fonts" / name, "font/ttf") for name in (
            "chakra-petch-medium.ttf", "chakra-petch-semibold.ttf", "chakra-petch-bold.ttf",
            "ibm-plex-sans-variable.ttf", "space-mono-regular.ttf", "space-mono-bold.ttf",
        )})
        path, media_type = assets[filename]
        return FileResponse(path, media_type=media_type)

    async def projects(request: Request) -> Response:
        if request.method == "GET":
            if request.query_params.get("saved") == "1":
                return JSONResponse(workspace.saved_projects(
                    include_archived=request.query_params.get("include_archived") == "1",
                ))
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

    async def archive_project(request: Request) -> Response:
        payload = ProjectArchiveRequest.model_validate(await request.json())
        return JSONResponse(workspace.set_project_archived(
            request.path_params["project_id"], archived=payload.archived,
        ))

    async def detail(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        engine = workspace.intake(project_id)
        sessions = engine.sessions(project_id)
        workflow_id = request.query_params.get("workflow")
        current = next((item for item in sessions if item.intent.workflow_id == workflow_id), None)
        details = scoped(request, project_id).details(project_id)
        package = (details["candidate"] or {}).get("package", {})
        intent = package.get("extensions", {}).get("scientific_intent", {})
        evidence_changed = False
        if current is not None and not current.input_changed and current.session_id == intent.get("session_id"):
            try:
                evidence_changed = await run_in_threadpool(
                    historical_evidence_changed, engine, current, intent.get("historical_evidence_sha256"),
                )
            except (OSError, ValueError):
                evidence_changed = True
        return JSONResponse({
            **details,
            "candidate_historical_evidence_changed": evidence_changed,
            "archived": workspace.project_archived(project_id),
            "root_workflow_saved": workspace.has_saved_workflow(project_id),
            "jobs": job_store(request).for_project(job_scope(request, project_id)),
            "intakes": [{"session_id": item.session_id, "workflow_id": item.intent.workflow_id,
                         "objective": item.intent.objective} for item in sessions],
            "intake": session_view(engine, current) if current else None,
            "project_conventions": engine.conventions(project_id).model_dump(mode="json"),
        })

    async def job_status(request: Request) -> Response:
        return JSONResponse(job_store(request).get(
            job_scope(request, request.path_params["project_id"]), request.path_params["job_id"],
        ))

    async def learning_review(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        job = job_store(request).get(job_scope(request, project_id), request.path_params["job_id"])
        if job["kind"] not in {"intake-build", "intake-prepare"}:
            raise KeyError("Learning review is available for guided build jobs.")
        target = scoped(request, project_id)
        return JSONResponse(await run_in_threadpool(target.learning_review, project_id, job))

    async def approved_workflows(_: Request) -> Response:
        return JSONResponse(await run_in_threadpool(workspace.approved_workflows))

    def require_current_artifact_intake(project_id: str, package: ProjectPackage) -> None:
        if package.extensions.get("scientific_intent"):
            require_current_scope(project_id, package)
            require_current_intake_for_approval(workspace.intake(project_id), package)

    async def artifact_details(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        return JSONResponse({
            **scoped(request, project_id).artifact_details(project_id),
            "jobs": job_store(request).for_project(artifact_job_scope(request)),
        })

    async def artifact_historical_episode(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        target = scoped(request, project_id)
        ensure_artifact_idle(request)
        uploads = []
        async with request.form(max_files=MAX_HISTORICAL_EPISODE_FILES, max_fields=1, max_part_size=64_000) as form:
            metadata = form.getlist("metadata")
            if len(metadata) != 1 or not isinstance(metadata[0], str):
                raise ValueError("List the paths of the uploaded historical episode files.")
            paths = HistoricalEpisodeUpload.model_validate_json(metadata[0]).paths
            files = form.getlist("files")
            if len(paths) != len(files) or set(form.keys()) != {"metadata", "files"}:
                raise ValueError("Supply one file for every declared upload path.")
            for path, file in zip(paths, files, strict=True):
                if not isinstance(file, UploadFile) or file.filename != PurePosixPath(path).name:
                    raise ValueError("Historical upload paths must match their file names.")
                uploads.append((path, await file.read(MAX_FILE_BYTES + 1)))
        preview = await run_in_threadpool(target.stage_historical_episode, project_id, tuple(uploads))
        return JSONResponse(preview, status_code=201)

    async def artifact_propose(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        target = scoped(request, project_id)
        target.project(project_id)
        payload = ArtifactProposalRequest.model_validate_json(await request.body())
        if payload.historical_episode_id is not None and not (payload.compose_observations and payload.historical_products_authorized):
            raise ValueError("Authorize using the historical product profiles in a composed workflow.")
        brief = ArtifactFormulationRequest.model_validate(
            payload.model_dump(exclude={
                "request_id", "authorized", "compose_observations", "historical_episode_id", "historical_products_authorized",
            }),
        )

        def execute(progress: Any) -> dict[str, Any]:
            progress("Planning and compiling artifact operations")
            source = target.observation_candidate(project_id) if payload.compose_observations else None
            if payload.compose_observations and source is None:
                return {"unresolved": ["Prepare an observation workflow draft for this project first."]}
            if source is not None:
                require_current_artifact_intake(project_id, source)
            return target.propose_artifact(
                project_id, brief, authorized=payload.authorized, compose_observations=payload.compose_observations,
                source_package=source,
                historical_episode_id=str(payload.historical_episode_id) if payload.historical_episode_id else None,
                historical_products_authorized=payload.historical_products_authorized,
            )

        job = job_store(request).submit(artifact_job_scope(request), f"artifact-propose-{payload.request_id.hex}",
                                        "artifact-propose", execute)
        return JSONResponse(job, status_code=202)

    async def artifact_job(request: Request) -> Response:
        return JSONResponse(job_store(request).get(artifact_job_scope(request), request.path_params["job_id"]))

    async def artifact_approve(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        payload = ApprovalRequest.model_validate(await request.json())
        ensure_artifact_idle(request)
        target = scoped(request, project_id)
        require_current_artifact_intake(project_id, target.load_artifact_package(project_id, payload.digest))
        target.approve_artifact(project_id, payload.digest, actor=payload.actor, rationale=payload.rationale, pilot=payload.pilot)
        return JSONResponse({"digest": payload.digest})

    async def artifact_run(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        target = scoped(request, project_id)
        target.project(project_id)
        payload, resources = await _artifact_multipart(request)
        run_id = f"artifact-run-{payload.request_id.hex}"

        def execute(progress: Any) -> dict[str, Any]:
            progress("Running the approved artifact workflow")
            package = target.load_artifact_package(project_id, payload.digest)
            require_current_artifact_intake(project_id, package)
            if errors := scope_errors(package.extensions, payload.task_parameters or {}):
                raise ValueError(" ".join(errors))
            return target.run_artifact(
                project_id, run_id, payload.digest, resources, reasoning_authorized=payload.reasoning_authorized,
                task_parameters=payload.task_parameters,
            )

        return JSONResponse(job_store(request).submit(artifact_job_scope(request), run_id, "artifact-run", execute), status_code=202)

    async def artifact_run_details(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        return JSONResponse(scoped(request, project_id).artifact_run_details(project_id, run_id))

    async def artifact_item(request: Request) -> Response:
        project_id, run_id, artifact_id = (request.path_params[key] for key in ("project_id", "run_id", "artifact_id"))
        return JSONResponse({"data": scoped(request, project_id).artifact_content(project_id, run_id, artifact_id)})

    async def artifact_review(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        ensure_artifact_idle(request)
        decision = ArtifactReview.model_validate(await request.json())
        return JSONResponse(scoped(request, project_id).review_artifact_run(project_id, run_id, decision))

    async def artifact_export(request: Request) -> Response:
        project_id, run_id, deliverable = (request.path_params[key] for key in ("project_id", "run_id", "deliverable"))
        if not re.fullmatch(IDENTIFIER_PATTERN, deliverable):
            raise KeyError("Artifact deliverable not found.")
        content, media_type = scoped(request, project_id).export_artifact(project_id, run_id, deliverable)
        suffix = ARTIFACT_MEDIA_SUFFIX[media_type]
        return Response(content, media_type=media_type,
                        headers={"Content-Disposition": f'attachment; filename="{deliverable}{suffix}"'})

    async def run_preview(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        target = scoped(request, project_id)
        return JSONResponse(await run_in_threadpool(target.run_preview, project_id))

    async def run_activity(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        target = scoped(request, project_id)
        job = job_store(request).get(job_scope(request, project_id), request.path_params["job_id"])
        return JSONResponse(await run_in_threadpool(target.run_activity, project_id, job))

    async def guided_project(request: Request) -> Response:
        payload = GuidedProjectRequest.model_validate(await request.json())
        project_id = f"project-{payload.request_id.hex}"
        intent = payload.intent.model_copy(update={"project_id": project_id})
        try:
            workspace.create(project_id, name=payload.name, objective=intent.objective, context="", uploads=())
        except FileExistsError:
            workspace.project(project_id)
        engine = workspace.intake(project_id)
        session = next((item for item in engine.sessions(project_id) if item.intent.workflow_id == intent.workflow_id), None)
        return JSONResponse(session_view(engine, session or workspace.start_intake(intent)), status_code=201)

    async def new_intake(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        intent = IntakeInput.model_validate({**await request.json(), "project_id": project_id})
        session = workspace.start_intake(intent)
        return JSONResponse(session_view(workspace.intake(project_id), session), status_code=201)

    async def confirm_conventions(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        engine = workspace.intake(project_id)
        proposed = ProjectConventions.model_validate(await request.json())
        return JSONResponse(engine.confirm_conventions(project_id, proposed).model_dump(mode="json"))

    async def intake_materials(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        engine = workspace.intake(project_id)
        session = engine.load(request.path_params["session_id"])
        if request.query_params.get("workflow", session.intent.workflow_id) != session.intent.workflow_id:
            raise ValueError("This intake belongs to another workflow.")
        report = await run_in_threadpool(review_materials, engine, session)
        report["source_review"] = (
            await run_in_threadpool(
                prepare_intake_source_review,
                engine,
                session,
            )
            if report["counts"]["complete_pairs"] and not report["has_blockers"]
            else empty_intake_source_review_status()
        )
        return JSONResponse(report)

    async def intake_source_review(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        engine = workspace.intake(project_id)
        session = engine.load(request.path_params["session_id"])
        if request.query_params.get("workflow", session.intent.workflow_id) != session.intent.workflow_id:
            raise ValueError("This intake belongs to another workflow.")
        payload = IntakeSourceReviewRequest.model_validate(await request.json())
        if payload.revision != session.revision:
            raise ValueError("Review the latest intake revision before authorizing historical source review.")
        budget = AcquisitionBudget(
            max_requests=payload.max_requests,
            max_results=payload.max_results,
            max_bytes=payload.max_bytes,
        )
        provider = source_review_provider(
            workspace.project(project_id), budget, payload.allowed_domains
        )

        def execute(progress: Any) -> dict[str, Any]:
            if engine.load(session.session_id).revision != payload.revision:
                raise ValueError("The intake changed before historical source review began.")
            progress("Reviewing cited historical sources through Codex web")
            return {
                "source_review": run_intake_source_review(
                    engine,
                    session,
                    workspace.project(project_id),
                    provider,
                    allow_search=payload.search_for_moved_sources,
                )
            }

        job_id = f"source-review-{uuid4().hex}"
        scope = f"{project_id}:{identifier(session.intent.workflow_id)}"
        return JSONResponse(
            job_store(request).submit(
                scope, job_id, "historical-source-review", execute
            ),
            status_code=202,
        )

    async def intake_source_link(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        engine = workspace.intake(project_id)
        session = engine.load(request.path_params["session_id"])
        if request.query_params.get("workflow", session.intent.workflow_id) != session.intent.workflow_id:
            raise ValueError("This intake belongs to another workflow.")
        payload = IntakeSourceLinkRequest.model_validate(await request.json())
        if payload.revision != session.revision:
            raise ValueError("Review the latest intake revision before authorizing historical source linking.")
        project_root = workspace.project(project_id)

        def execute(progress: Any) -> dict[str, Any]:
            if engine.load(session.session_id).revision != payload.revision:
                raise ValueError("The intake changed before historical source linking began.")
            progress("Linking historical candidate claims to reviewed evidence")
            return {
                "source_review": run_intake_source_linking(
                    engine,
                    session,
                    project_root,
                    workspace.backend_factory(project_root),
                )
            }

        job_id = f"source-link-{uuid4().hex}"
        scope = f"{project_id}:{identifier(session.intent.workflow_id)}"
        return JSONResponse(
            job_store(request).submit(
                scope, job_id, "historical-source-linking", execute
            ),
            status_code=202,
        )

    async def intake_example(request: Request) -> Response:
        engine = workspace.intake(request.path_params["project_id"])
        session = engine.load(request.path_params["session_id"])
        if request.query_params.get("workflow", session.intent.workflow_id) != session.intent.workflow_id:
            raise ValueError("This intake belongs to another workflow.")
        return JSONResponse(await run_in_threadpool(review_example, engine, session, request.path_params["input_id"]))

    async def intake_action(request: Request) -> Response:
        project_id, session_id, action = (request.path_params[key] for key in ("project_id", "session_id", "action"))
        engine = workspace.intake(project_id)
        session = engine.load(session_id)
        if request.query_params.get("workflow", session.intent.workflow_id) != session.intent.workflow_id:
            raise ValueError("This intake belongs to another workflow.")
        scope = f"{project_id}:{session.intent.workflow_id}"
        jobs = job_store(request)

        def check_idle() -> None:
            if any(job["state"] in {"running", "queued"} for job in jobs.for_project(scope)):
                raise ValueError("Wait for the workflow’s current operation to finish.")

        check_idle()
        if action == "workflow-feedback":
            feedback = IntakeFeedbackRequest.model_validate(await request.json())
            if feedback.revision != session.revision:
                raise ValueError("Review the latest workflow before sending feedback.")
            check_idle()
            def discuss(progress: Any) -> dict[str, Any]:
                progress("Reviewing your workflow feedback")
                updated = WorkflowAssistant(workspace.intake(project_id, live=True)).discuss(
                    session_id, **feedback.model_dump(exclude={"edge"}), edge=feedback.edge,
                )
                return {"revision": updated.revision}

            job_id = f"intake-{uuid4().hex}"
            return JSONResponse(jobs.submit(scope, job_id, "intake-workflow-feedback", discuss), status_code=202)
        if action in {"advance", "feasibility", "build", "prepare"}:
            payload = IntakeReasoningRequest.model_validate(await request.json())
            development = None
            if payload.development_suite_json is not None or payload.development_replay_json is not None:
                route = session.planned_evidence_route
                if (action not in {"build", "prepare"} or not payload.design_review
                        or not payload.development_suite_json or not payload.development_replay_json
                        or route is None):
                    raise ValueError("Select both development files when preparing a reviewed workflow.")
                corpus = payload.development_replay_json.encode("utf-8")
                validate_replay(corpus, strict_shape=payload.candidate_population is not None)
                suite = parse_development_suite(payload.development_suite_json.encode("utf-8"))
                cases = tuple(case.task for case in suite.cases)
                validate_replay_route(route, cases)
                validate_fixed_inputs(cases, corpus)
                development = (suite, corpus)
            if payload.candidate_population is not None and (development is None or payload.authorize_methods_web):
                raise ValueError("Candidate comparison needs a frozen development suite and replay evidence.")
            if payload.candidate_population is None and payload.hypothesis_strategy != "predefined":
                raise ValueError("A hypothesis strategy requires candidate comparison.")
            if payload.authorize_methods_web and (not payload.design_review or action not in {"build", "prepare"}):
                raise ValueError("Authorize public methods search as part of a reviewed workflow build.")
            if payload.research_scope is not None and not payload.authorize_methods_web:
                raise ValueError("Authorize searching the explicitly public research scope.")
            if payload.revision != session.revision:
                raise ValueError("Review the latest intake revision before proceeding.")
            materials = await run_in_threadpool(
                validate_learning_materials, engine, session, require_learning_source=action != "advance",
            )
            if action == "advance" and not (session.intent.objective or materials["counts"]["eligible_resources"]):
                raise ValueError("Enter a scientific objective or select files for HIKARI to assess.")
            check_idle()
            if engine.load(session_id).revision != session.revision:
                raise ValueError("The files changed during validation. Review the updated intake before proceeding.")
            if action == "prepare" and (session.assessment is None or session.input_changed):
                raise ValueError("Assess the latest materials before preparing a proposal.")
            report = engine.current_feasibility(session) if action != "advance" else None
            revising = payload.plan_revision.strip()
            if revising and (action != "prepare" or report is None or report.verdict == "pilot_ready"):
                raise ValueError("A plan revision requires a current feasibility report with unresolved findings.")
            if action == "prepare" and report is not None and report.verdict != "pilot_ready" and not revising:
                raise ValueError("This plan has unresolved findings. Review them in Chat before preparing again.")
            staged = session.output_design_draft
            suggested = (staged.design if staged else session.assessment.output_design_proposal
                         if session.assessment else None)
            accept_fields = action == "prepare" and not revising and payload.use_suggested_fields and suggested is not None
            if action != "advance" and session.needs_output_design and report is None and not accept_fields:
                raise ValueError("Confirm the output fields before checking feasibility or building.")
            if action != "advance" and session.needs_evidence_route:
                raise ValueError("Choose how runs get evidence before checking workflow feasibility or building.")
            if action == "build" and (report is None or report.verdict != "pilot_ready"):
                raise ValueError("Complete a current workflow feasibility check before building a compiled candidate.")
            job_id = f"intake-{uuid4().hex}"

            def process(progress: Any) -> dict[str, Any]:
                if action == "advance":
                    assessor = workspace.intake(project_id, live=True)
                    updated = session
                    while True:
                        remaining = len(updated.pending_resource_ids)
                        progress(f"Assessing scientific files · {remaining} remaining" if remaining else
                                 "Interpreting the scientific task")
                        updated = assessor.advance(
                            session_id, authorized=payload.authorized, expected_revision=updated.revision,
                            review_request=payload.review_request,
                        )
                        if not updated.pending_resource_ids or updated.reasoning_calls >= updated.intent.limits.max_reasoning_calls:
                            break
                    return {"revision": updated.revision, "readiness": updated.readiness}
                updated = session
                if accept_fields and session.needs_output_design:
                    assert suggested is not None
                    updated = engine.confirm_output_design(
                        session_id, suggested, revision=session.revision,
                        out_of_scope_issue_ids=staged.out_of_scope_issue_ids if staged else (),
                    )
                if action == "feasibility" or (
                    action == "prepare" and (
                        revising or getattr(engine.current_feasibility(updated), "verdict", None) != "pilot_ready"
                    )
                ):
                    progress("Checking the proposed workflow against available tools")
                    updated = workspace.intake(project_id, live=True).assess_feasibility(
                        session_id, authorized=payload.authorized, expected_revision=updated.revision,
                        plan_revision=revising,
                    )
                    if action == "feasibility" or not updated.feasibility or updated.feasibility.verdict != "pilot_ready":
                        return {"revision": updated.revision,
                                "feasibility": updated.feasibility.model_dump(mode="json") if updated.feasibility else None}
                return workspace.build_intake(
                    project_id, session_id, job_id,
                    acknowledge_pilot_assumptions=payload.acknowledge_pilot_assumptions, progress=progress,
                    expected_revision=updated.revision, design_review=payload.design_review,
                    research_web=payload.authorize_methods_web, research_scope=payload.research_scope,
                    development_suite=development, candidate_population=payload.candidate_population,
                    hypothesis_strategy=payload.hypothesis_strategy,
                )

            return JSONResponse(jobs.submit(scope, job_id, f"intake-{action}", process), status_code=202)
        if action == "explore":
            async with request.form(max_files=1, max_fields=1, max_part_size=8192) as form:
                metadata = form.get("metadata")
                if not isinstance(metadata, str):
                    raise ValueError("Specify a query and its evidence source.")
                explore = IntakeExploreRequest.model_validate_json(metadata)
                upload = form.get("files")
                if explore.revision != session.revision:
                    raise ValueError("Review the latest intake revision before proceeding.")
                live = explore.mode == "codex-web"
                if live and (upload is not None or not (
                    explore.authorized and session.intent.allow_live_evidence and explore.allowed_domains
                )):
                    raise ValueError("Authorize live exploration and choose approved public domains.")
                if not live and not isinstance(upload, UploadFile):
                    raise ValueError("Supply a JSON replay corpus.")
                content = await upload.read(MAX_FILE_BYTES + 1) if isinstance(upload, UploadFile) else None
                if content is not None and not 0 < len(content) <= MAX_FILE_BYTES:
                    raise ValueError("Replay corpus must be between 1 byte and 8 MiB.")
            check_idle()
            job_id = f"explore-{uuid4().hex}"

            def search(progress: Any) -> dict[str, Any]:
                progress("Exploring evidence availability")
                directory = engine.root / "exploration" / job_id
                directory.mkdir(parents=True, exist_ok=False)
                budget = AcquisitionBudget(max_requests=3, max_results=3, max_bytes=1_048_576)
                if content is None:
                    provider = CodexWebSearchProvider(
                        CodexWebConfig(external_transfer_authorized=True, allowed_domains=explore.allowed_domains,
                                       timeout_seconds=45),
                        cache_root=directory / "cache", budget=budget,
                    )
                else:
                    corpus = directory / "replay.json"
                    corpus.write_bytes(content)
                    provider = ReplayAcquisitionProvider(corpus, cache_root=directory / "cache", budget=budget)
                return explore_intake(
                    engine, session_id, query=explore.query, provider=provider, authorized=explore.authorized,
                )

            return JSONResponse(jobs.submit(scope, job_id, "intake-explore", search), status_code=202)
        if action == "attach":
            async with request.form(max_files=1, max_fields=1, max_part_size=16_000) as form:
                metadata = form.get("metadata")
                upload = form.get("files")
                if not isinstance(metadata, str) or not isinstance(upload, UploadFile):
                    raise ValueError("Provide a resource and its scientific role.")
                resource = IntakeResource.model_validate_json(metadata)
                if resource.name != (upload.filename or ""):
                    raise ValueError("The resource name must match the uploaded file.")
                content = await upload.read(MAX_FILE_BYTES + 1)
                check_idle()
                session = engine.attach(session_id, resource, content)
            if request.query_params.get("compact") == "1":
                return JSONResponse({"resource_id": session.resources[-1].resource_id})
        elif action == "transfer":
            transfer = IntakeTransferRequest.model_validate(await request.json())
            check_idle()
            session = engine.set_transfer(
                session_id, transfer.resource_ids, transfer_allowed=transfer.transfer_allowed, revision=transfer.revision,
            )
        elif action == "partition":
            update = IntakePartitionRequest.model_validate(await request.json())
            check_idle()
            session = engine.correct_resource_partition(
                session_id, update.resource_ids, role=update.role, revision=update.revision,
            )
        elif action == "replace":
            async with request.form(max_files=1, max_fields=1, max_part_size=8_192) as form:
                metadata, upload = form.get("metadata"), form.get("files")
                if not isinstance(metadata, str) or not isinstance(upload, UploadFile):
                    raise ValueError("Select a replacement file.")
                replacement = IntakeReplacementRequest.model_validate_json(metadata)
                content = await upload.read(MAX_FILE_BYTES + 1)
                check_idle()
                session = engine.replace_resource(
                    session_id, replacement.resource_id, content,
                    revision=replacement.revision,
                )
        elif action == "pair":
            pair = IntakePairRequest.model_validate(await request.json())
            check_idle()
            session = engine.pair_resources(session_id, pair.input_id, pair.output_id, revision=pair.revision)
        elif action == "classify":
            payload = await request.json()
            resource = IntakeResource.model_validate(payload["metadata"])
            check_idle()
            session = engine.classify(
                session_id, payload["resource_id"], resource.roles, transfer_allowed=resource.transfer_allowed,
                pair=resource.pair if "pair" in resource.model_fields_set else None, revision=payload.get("revision"),
            )
        elif action == "respond":
            response = ScientistResponse.model_validate(await request.json())
            check_idle()
            session = engine.respond(session_id, response)
        elif action == "output-design":
            update = IntakeOutputDesignRequest.model_validate(await request.json())
            check_idle()
            session = engine.confirm_output_design(session_id, **update.model_dump(exclude={"design"}), design=update.design)
        elif action == "plan-route":
            change = IntakeEvidenceRouteRequest.model_validate(await request.json())
            check_idle()
            session = engine.set_evidence_route(session_id, change.route, revision=change.revision)
        elif action == "apply-feedback":
            change = ApplyIntakeFeedbackRequest.model_validate(await request.json())
            check_idle()
            session = await run_in_threadpool(WorkflowAssistant(engine).apply, session_id, **change.model_dump())
        elif action == "confirm-feedback":
            confirmation = ConfirmIntakeFeedbackRequest.model_validate(await request.json())
            check_idle()
            session = await run_in_threadpool(WorkflowAssistant(engine).confirm, session_id, **confirmation.model_dump())
        elif action == "example-scope":
            update = IntakeExampleScopeRequest.model_validate(await request.json())
            check_idle()
            session = await run_in_threadpool(engine.set_example_scope, session_id, update.fields, revision=update.revision)
        elif action == "revise":
            update = IntakeRevisionRequest.model_validate(await request.json())
            check_idle()
            session = engine.revise(session_id, **update.model_dump())
        elif action == "recover":
            session = engine.recover(session_id)
        elif action == "adopt-conventions":
            session = engine.adopt_conventions(session_id)
        else:
            raise KeyError("Intake action not found.")
        return JSONResponse(session_view(engine, session))

    async def revise(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        if request.query_params.get("workflow"):
            raise ValueError("Revise the guided intake to change this workflow.")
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
        digest = scoped(request, project_id).clarify(
            project_id, payload.digest,
            ClarificationResponse(question_id=payload.question_id, response=payload.response,
                                  responder_id=payload.actor),
        )
        return JSONResponse({"digest": digest})

    async def approve(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        payload = ApprovalRequest.model_validate(await request.json())
        ensure_idle(request, project_id)
        target = scoped(request, project_id)
        package = target.load_package(project_id, payload.digest)
        require_current_scope(project_id, package)
        require_current_intake_for_approval(workspace.intake(project_id), package)
        target.approve(
            project_id, payload.digest, payload.actor, payload.rationale, pilot=payload.pilot,
            workflow_review_digest=payload.workflow_review_digest,
        )
        return JSONResponse({"digest": payload.digest})

    async def confirm_rule(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        payload = ConfirmRuleRequest.model_validate(await request.json())
        ensure_idle(request, project_id)
        target = scoped(request, project_id)
        require_current_scope(project_id, target.load_package(project_id, payload.digest))
        digest = target.confirm_induced_rule(
            project_id, payload.digest, payload.rule_id, payload.actor, payload.rationale,
            confirm=payload.confirm,
        )
        return JSONResponse({"digest": digest})

    async def run(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        metadata, uploads = await _multipart(request, RunRequest)
        assert isinstance(metadata, RunRequest)
        target = scoped(request, project_id)
        target.project(project_id)
        package = target.load_package(project_id, metadata.digest)
        require_current_scope(project_id, package)
        if errors := scope_errors(package.extensions, metadata.parameters):
            raise ValueError(" ".join(errors))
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
        review_digest = metadata.proposal_review_digest
        pilot_plan = None
        pilot_requests = metadata.pilot_acquisition_requests
        if metadata.pilot_target_rows is not None and (not review_digest or metadata.mode not in {"codex-web", "replay"}):
            raise ValueError("A pilot target requires a reviewed discovery proposal.")
        if (metadata.pilot_counting_unit is None) != (pilot_requests is None):
            raise ValueError("Approve both the scientific counting unit and the acquisition request limit.")
        if metadata.pilot_counting_unit is not None:
            if metadata.pilot_target_rows is None or reviewed_pilot_coverage(
                package, task.parameters, metadata.pilot_counting_unit,
            ) is None:
                raise ValueError("A repeated pilot requires reviewed measurement fields and a result target.")
            assert review_digest is not None
            assert metadata.mode in {"codex-web", "replay"}
            pilot_plan = ReviewedPilotPlan(workflow_review_digest=review_digest, evidence_route=metadata.mode,
                                           counting_unit=metadata.pilot_counting_unit, target=metadata.pilot_target_rows)
        target.validate_collection_launch(package, mode=metadata.mode, rounds=metadata.rounds, row_quota=metadata.row_quota,
                                          pilot_plan=pilot_plan, pilot_requests=pilot_requests)
        if metadata.row_quota is not None and not metadata.table_as_search and package.collection_policy is None:
            raise ValueError("A complete-row quota requires Table-as-Search.")
        coverage = package.coverage_for_task(task.parameters)
        if metadata.table_as_search and (
            review_digest or metadata.mode == "local" or metadata.rounds < 2
            or coverage is None or not (coverage.required_attributes or coverage.entity_evidence_alternatives)
        ):
            raise ValueError("Table-as-Search needs an approved collection with required fields and at least two rounds.")
        if review_digest:
            target.validate_proposal_launch(project_id, package, review_digest, metadata.mode, task)
            require_current_intake_for_approval(workspace.intake(project_id), package)
            if ((metadata.rounds != 1 and pilot_plan is None) or metadata.geocoding_contact
                    or metadata.objective != package.objective):
                raise ValueError("Approve the exact task, evidence source, and discovery limits before launching the pilot.")
            if metadata.mode != "local" and not metadata.terminology:
                raise ValueError("Provide the search terms for this proposed run.")
        def execute(progress: Any) -> dict[str, Any]:
            require_current_scope(project_id, target.load_package(project_id, metadata.digest))
            if review_digest:
                require_current_intake_for_approval(workspace.intake(project_id), package)
                progress("Approving the reviewed workflow")
                target.approve_proposal_launch(project_id, package, review_digest, metadata.mode, task)
            return target.run(
                project_id, run_id, task=task, digest=metadata.digest,
                mode=metadata.mode, uploads=uploads, terminology=metadata.terminology,
                allowed_domains=metadata.allowed_domains, geocoding_contact=metadata.geocoding_contact,
                rounds=metadata.rounds, progress=progress, reviewed_proposal=bool(review_digest),
                table_as_search=metadata.table_as_search,
                row_quota=metadata.row_quota,
                pilot_plan=pilot_plan, pilot_requests=pilot_requests,
            )

        job_metadata: dict[str, Any] = {"mode": metadata.mode, "package_digest": metadata.digest}
        if metadata.pilot_target_rows is not None:
            if any(item["id"] != run_id and item["state"] in {"queued", "running"}
                   for item in job_store(request).for_project(job_scope(request, project_id))):
                raise ValueError("Wait for the current workflow operation before starting another pilot.")
            job_metadata["pilot"] = metadata.model_dump(mode="json", include={
                "pilot_target_rows", "pilot_counting_unit", "pilot_acquisition_requests", "proposal_review_digest",
                "objective", "parameters", "terminology", "allowed_domains", "rounds", "mode",
            })
        job = job_store(request).submit(job_scope(request, project_id), run_id, "run", execute, metadata=job_metadata)
        return JSONResponse(job, status_code=202)

    async def pilot_result(request: Request) -> Response:
        project_id, job_id = (request.path_params[key] for key in ("project_id", "job_id"))
        job = job_store(request).get(job_scope(request, project_id), job_id)
        target = scoped(request, project_id)
        if request.method == "POST":
            SavePilotRequest.model_validate(await request.json())
            ensure_idle(request, project_id)
            if not (job.get("metadata") or {}).get("pilot"):
                raise KeyError("Pilot run not found.")
            package = target.load_package(project_id, job["metadata"]["package_digest"])
            require_current_scope(project_id, package)
            require_current_intake_for_approval(workspace.intake(project_id), package)
            return JSONResponse(target.save_pilot(project_id, package, job))
        return JSONResponse(await run_in_threadpool(target.pilot_result, project_id, job))

    async def resume(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        target = scoped(request, project_id)
        target.project(project_id)
        identifier(run_id)
        payload = ResumeRequest.model_validate(await request.json())
        package = target.package_for_run(project_id, run_id)
        require_current_scope(project_id, package)
        if payload.geocoding_contact and not payload.geocoding_authorized:
            raise ValueError("Authorize the external geocoding transfer before continuing.")

        def continue_run(_: Any) -> dict[str, Any]:
            require_current_scope(project_id, target.package_for_run(project_id, run_id))
            return target.resume(project_id, run_id, payload.geocoding_contact)

        job = job_store(request).submit(
            job_scope(request, project_id), f"resume-{uuid4().hex}", "resume",
            continue_run, metadata={"workflow_run_id": run_id, "package_digest": package_digest(package)},
        )
        return JSONResponse(job, status_code=202)

    async def results(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        return JSONResponse(scoped(request, project_id).results(project_id, request.path_params["run_id"]))

    async def complete_review(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        decision = CompleteReviewRequest.model_validate(await request.json())
        ensure_idle(request, project_id)
        return JSONResponse(scoped(request, project_id).complete_review(
            project_id, request.path_params["run_id"], actor=decision.actor, rationale=decision.rationale,
        ))

    async def observation(request: Request) -> Response:
        arguments = [request.path_params[key] for key in ("project_id", "run_id", "observation_id")]
        target = scoped(request, arguments[0])
        if request.method == "POST":
            payload = ReviewRequest.model_validate(await request.json())
            if payload.action == "correct" and "value" not in payload.model_fields_set:
                raise ValueError("Corrections require a revised value.")
            ensure_idle(request, arguments[0])
            target.review(*arguments, payload.model_dump(exclude_unset=True))
        return JSONResponse(target.observation(*arguments))

    async def source(request: Request) -> Response:
        project_id, run_id, observation_id, artifact_id = (
            request.path_params[key] for key in ("project_id", "run_id", "observation_id", "artifact_id")
        )
        filename, content = scoped(request, project_id).original_source(project_id, run_id, observation_id, artifact_id)
        return Response(
            content, media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    async def export(request: Request) -> Response:
        project_id, run_id = (request.path_params[key] for key in ("project_id", "run_id"))
        target = scoped(request, project_id)
        root = target.project(project_id)
        identifier(run_id)
        ensure_idle(request, project_id)
        export_id = f"export-{uuid4().hex}"
        manifest = target.application(root).export(root / "browser-exports" / export_id, workflow_run_id=run_id)
        return JSONResponse({
            "counts": manifest.counts,
            "downloads": {
                name: f"/api/projects/{project_id}/exports/{export_id}/{filename}"
                for name, filename in manifest.files.items()
            },
        })

    async def download(request: Request) -> Response:
        project_id = request.path_params["project_id"]
        root = scoped(request, project_id).project(project_id)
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
    artifacts = project + "/artifacts"
    artifact_flow = artifacts + "/runs/{run_id}"
    return Starlette(
        lifespan=lifespan,
        middleware=[Middleware(LoopbackGuard)],
        exception_handlers={ValueError: invalid, KeyError: invalid, RuntimeError: invalid},
        routes=[
            Route("/", home),
            Route("/assets/{asset}", assets),
            Route(APP_STATUS_PATH, app_status),
            Route("/api/app/quit", quit_app, methods=["POST"]),
            Route("/api/projects", projects, methods=["GET", "POST"]),
            Route("/api/workflows", approved_workflows),
            Route("/api/intake-projects", guided_project, methods=["POST"]),
            Route(project + "/archive", archive_project, methods=["POST"]),
            Route(project, detail),
            Route(project + "/intakes", new_intake, methods=["POST"]),
            Route(project + "/conventions", confirm_conventions, methods=["POST"]),
            Route(project + "/intakes/{session_id}/materials", intake_materials),
            Route(project + "/intakes/{session_id}/examples/{input_id}", intake_example),
            Route(
                project + "/intakes/{session_id}/source-review",
                intake_source_review,
                methods=["POST"],
            ),
            Route(
                project + "/intakes/{session_id}/source-link",
                intake_source_link,
                methods=["POST"],
            ),
            Route(project + "/intakes/{session_id}/{action}", intake_action, methods=["POST"]),
            Route(project + "/jobs/{job_id}", job_status),
            Route(project + "/jobs/{job_id}/learning-review", learning_review),
            Route(project + "/jobs/{job_id}/activity", run_activity),
            Route(project + "/run-preview", run_preview),
            Route(project + "/pilots/{job_id}", pilot_result),
            Route(project + "/pilots/{job_id}/save", pilot_result, methods=["POST"]),
            Route(artifacts, artifact_details),
            Route(artifacts + "/historical-episode", artifact_historical_episode, methods=["POST"]),
            Route(artifacts + "/propose", artifact_propose, methods=["POST"]),
            Route(artifacts + "/approve", artifact_approve, methods=["POST"]),
            Route(artifacts + "/jobs/{job_id}", artifact_job),
            Route(artifacts + "/runs", artifact_run, methods=["POST"]),
            Route(artifact_flow, artifact_run_details),
            Route(artifact_flow + "/items/{artifact_id}", artifact_item),
            Route(artifact_flow + "/review", artifact_review, methods=["POST"]),
            Route(artifact_flow + "/export/{deliverable}", artifact_export),
            Route(project + "/revision", revise, methods=["POST"]),
            Route(project + "/clarify", clarify, methods=["POST"]),
            Route(project + "/confirm-rule", confirm_rule, methods=["POST"]),
            Route(project + "/approve", approve, methods=["POST"]),
            Route(project + "/runs", run, methods=["POST"]),
            Route(workflow, results),
            Route(workflow + "/resume", resume, methods=["POST"]),
            Route(workflow + "/complete-review", complete_review, methods=["POST"]),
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
    root = workbench_root()
    address = f"http://127.0.0.1:{args.port}"
    expected_workspace = _workspace_id(root)

    def reopen_running_workbench() -> bool:
        running_workspace = _running_workspace(args.port)
        if running_workspace is None:
            return False
        if running_workspace != expected_workspace:
            raise SystemExit(f"{address} is already serving a different HIKARI workspace. Use a different port.")
        print(f"HIKARI is already running at {address}.")
        if not args.no_browser:
            webbrowser.open(address)
        return True

    if reopen_running_workbench():
        return
    try:
        with _workspace_lock(root):
            pass
    except WorkspaceInUse:
        if reopen_running_workbench():
            return
        raise SystemExit("This workspace is already open. Use its browser tab or choose Quit HIKARI before restarting.") from None

    app = create_app(root)

    class BrowserServer(uvicorn.Server):
        async def startup(self, sockets: list | None = None) -> None:
            await super().startup(sockets=sockets)
            if self.started and not args.no_browser:
                threading.Thread(
                    target=webbrowser.open, args=(address,), daemon=True,
                ).start()

    server = BrowserServer(uvicorn.Config(app, host="127.0.0.1", port=args.port, proxy_headers=False))

    def request_shutdown() -> None:
        if server.should_exit:
            return
        server.should_exit = True
        # A stuck worker must not keep the workspace lock after an explicit quit.
        watchdog = threading.Timer(8, os._exit, args=(0,))
        watchdog.daemon = True
        watchdog.start()

    app.state.request_shutdown = request_shutdown
    server.run()


if __name__ == "__main__":
    main()
