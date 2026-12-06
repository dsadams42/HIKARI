"""Connect a browser project to HIKARI's initialization and scientific services."""

from __future__ import annotations

import json
import mimetypes
import re
import shutil
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from time import time_ns
from typing import Any, Literal
from uuid import uuid4

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.application.artifact_runs import ARTIFACT_MEDIA_SUFFIX, ArtifactResource, ArtifactReview
from hikari.application.services import EvidenceInput, FrozenEvidenceCorpus, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.collection.models import TERMINAL_COLLECTION_STATES, CollectionBudget, ReviewedPilotPlan
from hikari.collection.pilot import assess_pilot_runs, reviewed_pilot_coverage
from hikari.collection.service import CollectionCoordinator
from hikari.collection.store import CollectionStore
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler
from hikari.compiler.artifact_composition import ARTIFACT_EXTENSION, MATERIALIZATION_CAPABILITY, OBSERVATION_HANDOFF
from hikari.compiler.models import ExecutionApproval, ScientificTask, WorkflowDefinition
from hikari.core.capability_registry import CapabilityRegistry, CapabilityStatus, default_capability_registry
from hikari.core.contracts import ExecutionBudget
from hikari.coverage.pilot import PilotCountingUnit
from hikari.demonstrations.products import episode_product_context
from hikari.discovery.service import DiscoveryObjective
from hikari.evidence.models import Observation
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest, _related_training_profiles, build_artifact_candidate, build_composed_candidate, propose_artifact_workflow,
    propose_composed_workflow,
)
from hikari.initialization.counterexamples import DevelopmentSuite
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeInput, IntakeSession
from hikari.initialization.guided import approve_workflow_candidate, build_guided_workflow, repair_unplanned_calculation
from hikari.initialization.historical_sources import historical_evidence_changed
from hikari.initialization.hypothesis_generation import HypothesisStrategy
from hikari.initialization.design_review import DesignReviewOptions, REVIEW_KEY, methods_web_provider
from hikari.initialization.domain_research import PublicResearchScope
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import ClarificationResponse, OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import InitializationOutcome, ProjectInitializationService
from hikari.initialization.workflow_feasibility import review_candidate_workflow, workflow_preview_parameters
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import compare_packages, package_digest
from hikari.projects.models import ProjectPackage
from hikari.review.models import ReviewStatus
from hikari.workbench.shared import codex_backend, offline_backend
from hikari.workflow.models import WorkflowRun, WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactAccess, ArtifactScope
from hikari.workflow.store import WorkflowStore
from hikari.workbench.browser.learning_review import build_learning_review

from hikari.workbench.browser.materials import (
    Upload, UploadRole, load_historical_episode_upload, prepare_historical_episode_upload, prepare_materials, upload_media_type,
)


BackendFactory = Callable[[Path], ReasoningBackend]
_RUNTIME_STATES = {
    WorkflowState.PARTIALLY_COMPLETED, WorkflowState.RUNNING,
    WorkflowState.PENDING, WorkflowState.RETRYABLE_FAILURE,
}
_ID = re.compile(r"^[a-z][a-z0-9-]{1,80}$")
_APPROVED_STATES = {PackageState.APPROVED_PILOT, PackageState.APPROVED_SUPERVISED}
PREPARING_LOCAL = "Processing supplied evidence"
ACQUIRING_EVIDENCE = "Discovering and retrieving evidence"


def _operation_graph(definition: WorkflowDefinition, run: WorkflowRun | None = None) -> list[dict[str, Any]]:
    return [
        {"operation_id": item.operation_id, "capability_id": item.capability_id,
         "kind": item.kind.value, "depends_on": item.dependencies,
         **({"state": run.operations[item.operation_id].state.value} if run is not None else {})}
        for item in definition.operations
    ]


def identifier(value: str) -> str:
    if not _ID.fullmatch(value):
        raise ValueError("Invalid project or run identifier.")
    return value


def _write_json(path: Path, payload: Any) -> None:
    temporary = path.with_name(f".{path.name}-{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _guided_candidate_needs_retry(package: ProjectPackage) -> bool:
    if report := package.extensions.get(REVIEW_KEY):
        review = review_candidate_workflow(package)
        return report["status"] == "blocked" or review is None or bool(review["blockers"])
    return bool(package.extensions.get("scientific_intent", {}).get("pre_induction_proposal")) and any(
        gap.capability_id in {"task_binding", "bind_task_variables", "human_review"}
        or (gap.capability_id == "unsupported-scientific-rule"
            and gap.reason.startswith(("unknown demonstration references:", "unknown context references:")))
        for gap in package.capability_gaps
    )


class Workspace:
    def __init__(self, root: Path, backend_factory: BackendFactory | None = None) -> None:
        self.root = root.resolve()
        self.backend_factory = backend_factory or (lambda path: codex_backend(path, authorized=True))
        (self.root / "projects").mkdir(parents=True, exist_ok=True)

    def project(self, project_id: str) -> Path:
        path = self.root / "projects" / identifier(project_id)
        if path.resolve() != path or not (path / "browser-project.json").is_file():
            raise KeyError("Project not found.")
        return path

    def projects(self) -> list[dict[str, str]]:
        output = []
        for path in sorted((self.root / "projects").glob("*/browser-project.json")):
            if path.parent.resolve() != path.parent:
                continue
            metadata = _read_json(path)
            output.append({"id": path.parent.name, "name": metadata["name"]})
        return output

    @staticmethod
    def _saved_output_time(root: Path) -> float | None:
        pointer = root / "browser-candidate.json"
        try:
            digest = _read_json(pointer)["digest"]
            if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
                if (root / "candidates" / f"{digest}.json").is_file():
                    return pointer.stat().st_mtime
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _saved_project(self, root: Path) -> dict[str, Any] | None:
        outputs = []
        own_output = self._saved_output_time(root)
        if own_output is not None:
            outputs.append((own_output, ""))
        artifact_draft = root / "browser-artifact-draft.json"
        if artifact_draft.is_file():
            outputs.append((artifact_draft.stat().st_mtime, ""))
        for child in (root / "guided-workflows").glob(f"*/projects/{root.name}"):
            workflow_id = child.parent.parent.name
            if child.resolve() != child or not _ID.fullmatch(workflow_id) or not (child / "browser-project.json").is_file():
                continue
            saved_at = self._saved_output_time(child)
            if saved_at is not None:
                outputs.append((saved_at, workflow_id))
            artifact_draft = child / "browser-artifact-draft.json"
            if artifact_draft.is_file():
                outputs.append((artifact_draft.stat().st_mtime, workflow_id))
        if not outputs:
            return None
        saved_at, workflow_id = max(outputs)
        metadata = _read_json(root / "browser-project.json")
        return {
            "id": root.name,
            "name": metadata["name"],
            "workflow_id": workflow_id,
            "saved_at": datetime.fromtimestamp(saved_at, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "archived": metadata.get("archived", False),
        }

    def has_saved_workflow(self, project_id: str) -> bool:
        return self._saved_output_time(self.project(project_id)) is not None

    def saved_projects(self, *, include_archived: bool = False) -> list[dict[str, Any]]:
        saved = []
        for path in (self.root / "projects").glob("*/browser-project.json"):
            root = path.parent
            if root.resolve() != root or not _ID.fullmatch(root.name):
                continue
            entry = self._saved_project(root)
            if entry is not None and (include_archived or not entry["archived"]):
                saved.append(entry)
        return sorted(saved, key=lambda item: (item["saved_at"], item["id"]), reverse=True)

    def approved_workflows(self) -> list[dict[str, Any]]:
        approved = []
        for project in self.projects():
            project_id = project["id"]
            root = self.project(project_id)
            if _read_json(root / "browser-project.json").get("archived"):
                continue
            workspaces = [("", root)]
            for child in sorted((root / "guided-workflows").glob(f"*/projects/{project_id}")):
                workflow_id = child.parent.parent.name
                if _ID.fullmatch(workflow_id) and child.resolve() == child and (child / "browser-project.json").is_file():
                    workspaces.append((workflow_id, child))
            for workflow_id, location in workspaces:
                if not (location / "lifecycle.sqlite3").is_file():
                    continue
                registry = self._registry(location)
                try:
                    active = registry.active(project_id)
                    if active.state not in _APPROVED_STATES:
                        continue
                    package = registry.load(active.package_digest)
                except KeyError:
                    continue
                approved.append({
                    "project_id": project_id, "project_name": project["name"], "workflow_id": workflow_id,
                    "name": package.name, "objective": package.objective, "package_version": package.package_version,
                    "package_digest": active.package_digest, "state": active.state.value,
                })
        return approved

    def run_preview(self, project_id: str) -> dict[str, Any]:
        registry = self._registry(self.project(project_id))
        active = registry.active(project_id)
        if active.state not in _APPROVED_STATES:
            raise KeyError("No approved workflow is selected.")
        package = registry.load(active.package_digest)
        capabilities = default_capability_registry()
        if package.location_resolution_policy is not None:
            capabilities = CapabilityRegistry([
                item.model_copy(update={"status": CapabilityStatus.IMPLEMENTED})
                if item.capability_id == "geocoding" else item for item in capabilities.definitions()
            ])
        parameters, _ = workflow_preview_parameters(package)
        compilation = ProjectExecutionCompiler(capabilities).compile(
            package, ScientificTask(task_id="run-preview", objective=package.objective, parameters=parameters),
            approval=(ExecutionApproval.EXPERIMENTAL if active.state is PackageState.APPROVED_PILOT else ExecutionApproval.APPROVED),
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
        )
        proposal = package.extensions.get("scientific_intent", {}).get("pre_induction_proposal") or {}
        return {"package_digest": active.package_digest, "collection_policy": package.collection_policy is not None,
                "evidence_mode": proposal.get("evidence_mode"),
                "operations": _operation_graph(compilation.workflow) if compilation.workflow is not None else [],
                "errors": compilation.report.errors}

    def run_activity(self, project_id: str, job: dict[str, Any]) -> dict[str, Any]:
        if job["kind"] not in {"run", "resume"}:
            raise KeyError("Job has no scientific run.")
        root = self.project(project_id)
        database_path = root / "execution" / "hikari.sqlite3"
        metadata = job.get("metadata") or {}
        result = job.get("result") or {}
        run_ids = result.get("workflow_run_ids", [])
        run_id = metadata.get("workflow_run_id") or job["id"]
        round_number = None
        round_limit = None
        snapshot = None
        if database_path.is_file():
            database = Database(database_path)
            if job["kind"] == "run" and metadata.get("mode") != "local":
                try:
                    collection = CollectionStore(database).get(run_id)
                except KeyError:
                    collection = None
                if collection is not None:
                    round_limit = collection.budget.max_rounds
                    advancing = job["state"] in {"queued", "running"} and collection.state not in TERMINAL_COLLECTION_STATES
                    round_number = min(len(collection.rounds) + int(advancing), round_limit)
                    if advancing:
                        run_id = f"{collection.collection_id}-round-{round_number}"
                    elif collection.rounds:
                        run_id = collection.rounds[-1].workflow_run_id
            if run_ids and round_number is None:
                run_id = run_ids[-1]
            if run_id is not None:
                try:
                    workflow = WorkflowStore(database).get_run(identifier(run_id))
                except KeyError:
                    pass
                else:
                    snapshot = {"run_id": workflow.run_id, "state": workflow.state.value,
                                "operations": _operation_graph(workflow.workflow, workflow)}
        return {"job": job, "run": snapshot, "round_number": round_number, "round_limit": round_limit,
                "preparing": job["stage"] in {PREPARING_LOCAL, ACQUIRING_EVIDENCE}}

    def project_archived(self, project_id: str) -> bool:
        return bool(_read_json(self.project(project_id) / "browser-project.json").get("archived"))

    def set_project_archived(self, project_id: str, *, archived: bool) -> dict[str, Any]:
        root = self.project(project_id)
        entry = self._saved_project(root)
        if entry is None:
            raise ValueError("Build a workflow output before archiving this project.")
        path = root / "browser-project.json"
        metadata = _read_json(path)
        if entry["archived"] != archived:
            _write_json(path, {**metadata, "archived": archived})
        return {**entry, "archived": archived}

    def scoped(self, project_id: str, workflow_id: str | None) -> Workspace:
        if not workflow_id:
            return self
        parent = self.project(project_id)
        path = parent / "guided-workflows" / identifier(workflow_id)
        if path.resolve() != path or not (path / "projects" / project_id / "browser-project.json").is_file():
            raise KeyError("Workflow not found.")
        return Workspace(path, self.backend_factory)

    def intake(self, project_id: str, *, live: bool = False) -> Elicitation:
        root = self.project(project_id)
        return Elicitation(root / "intake", self.backend_factory(root) if live else None)

    def start_intake(self, intent: IntakeInput) -> IntakeSession:
        parent = self.project(intent.project_id)
        engine = self.intake(intent.project_id)
        if any(item.intent.workflow_id == intent.workflow_id for item in engine.sessions(intent.project_id)):
            raise ValueError("A workflow with this identifier already exists.")
        path = parent / "guided-workflows" / identifier(intent.workflow_id)
        if path.resolve() != path:
            raise ValueError("Invalid workflow storage path.")
        child = Workspace(path, self.backend_factory)
        if not (path / "projects" / intent.project_id / "browser-project.json").is_file():
            name = _read_json(parent / "browser-project.json")["name"]
            child.create(intent.project_id, name=name, objective=intent.objective, context="", uploads=())
        return engine.start(intent)

    def load_package(self, project_id: str, digest: str) -> ProjectPackage:
        return self._registry(self.project(project_id)).load(digest)

    def package_for_run(self, project_id: str, run_id: str) -> ProjectPackage:
        root = self.project(project_id)
        run = self.application(root).workflow_store.get_run(identifier(run_id))
        return self._registry(root).load(run.workflow.package_digest)

    def build_intake(
        self, project_id: str, session_id: str, job_id: str, *, acknowledge_pilot_assumptions: bool,
        progress: Callable[[str], None], expected_revision: int | None = None,
        design_review: bool = True, research_web: bool = False,
        research_scope: PublicResearchScope | None = None,
        development_suite: tuple[DevelopmentSuite, bytes] | None = None,
        candidate_population: Literal[2, 3] | None = None,
        hypothesis_strategy: HypothesisStrategy = "predefined",
    ) -> dict[str, Any]:
        engine = self.intake(project_id)
        session = engine.load(session_id)
        if expected_revision is not None and session.revision != expected_revision:
            raise ValueError("The intake changed after build authorization. Review the updated materials first.")
        child = self.scoped(project_id, session.intent.workflow_id)
        root = child.project(project_id)
        previous = self._current(root)
        previous_intake = previous.package.extensions.get("scientific_intent", {}) if previous else {}
        if previous and REVIEW_KEY in previous.package.extensions:
            design_review = True
        rebuild_of = None
        if previous is not None and previous_intake.get("revision") == session.revision:
            digest = package_digest(previous.package)
            report = engine.current_feasibility(session)
            previous_scope = previous.package.extensions.get(REVIEW_KEY, {}).get("domain_research", {}).get("scope")
            changed_evidence = historical_evidence_changed(
                engine, session, previous_intake.get("historical_evidence_sha256"),
            )
            changed_scope = research_scope is not None and previous_scope != research_scope.model_dump(mode="json")
            if (report is not None and report.verdict == "pilot_ready"
                    and (changed_evidence or self._registry(root).describe(digest).state is PackageState.CANDIDATE)):
                if (_guided_candidate_needs_retry(previous.package) or changed_scope or development_suite is not None
                        or changed_evidence or (design_review and REVIEW_KEY not in previous.package.extensions)):
                    if previous.package.extensions.get(REVIEW_KEY, {}).get("development_case_count") and development_suite is None:
                        raise ValueError("Select the development suite and replay again to revise this checked draft.")
                    rebuild_of = previous.package
                repaired = repair_unplanned_calculation(previous, report)
                if rebuild_of is None and repaired is not previous:
                    progress("Correcting the draft against the verified plan")
                    engine.assert_current_transfer_scope(session)
                    return {"digest": child._save_candidate(root, repaired), "version": repaired.package.package_version}
            if rebuild_of is None:
                if development_suite is not None:
                    raise ValueError("Prepare a new workflow revision before fitting an already approved workflow.")
                if changed_evidence:
                    raise ValueError("Prepare a new workflow revision to incorporate the updated historical source evidence.")
                if changed_scope:
                    raise ValueError("Create a versioned research refresh for the approved workflow before changing its regional scope.")
                return {"digest": digest, "version": previous.package.package_version}
        progress("Formulating a candidate from the reviewed brief")
        build_path = root / "browser-builds" / identifier(job_id)
        outcome, _ = build_guided_workflow(
            engine, session_id, project_name=_read_json(root / "browser-project.json")["name"],
            authorized=True, acknowledge_pilot_assumptions=acknowledge_pilot_assumptions,
            output=build_path, backend=self.backend_factory(root), expected_revision=expected_revision, rebuild_of=rebuild_of,
            design_review_options=DesignReviewOptions() if design_review else None,
            research_provider=methods_web_provider(root / "methods-research" / identifier(job_id), research_scope)
            if research_web else None,
            research_scope=research_scope, development_suite=development_suite, progress=progress,
            candidate_population=candidate_population, hypothesis_strategy=hypothesis_strategy,
        )
        if rebuild_of is not None and outcome.package.model_copy(update={
            "package_version": rebuild_of.package_version,
        }) == rebuild_of:
            return {"digest": package_digest(rebuild_of), "version": rebuild_of.package_version}
        if previous is not None:
            outcome = outcome.model_copy(update={"parent_package_digest": package_digest(previous.package)})
        return {"digest": child._save_candidate(root, outcome), "version": outcome.package.package_version}

    def create(
        self, project_id: str, *, name: str, objective: str, context: str, uploads: tuple[Upload, ...],
    ) -> None:
        root = self.root / "projects" / identifier(project_id)
        root.mkdir(exist_ok=False)
        archive = root / "uploads"
        archive.mkdir()
        manifest = []
        for index, item in enumerate(uploads):
            (archive / f"{index:03d}.bin").write_bytes(item.content)
            manifest.append({"name": item.filename, "role": item.role.value, "pair": item.pair})
        _write_json(root / "browser-project.json", {
            "name": name, "objective": objective, "context": context, "uploads": manifest,
        })

    @staticmethod
    def _registry(root: Path) -> PackageLifecycleRegistry:
        return PackageLifecycleRegistry(Database(root / "lifecycle.sqlite3"))

    @staticmethod
    def _current(root: Path) -> InitializationOutcome | None:
        pointer = root / "browser-candidate.json"
        if not pointer.is_file():
            return None
        digest = _read_json(pointer)["digest"]
        return InitializationOutcome.model_validate_json(
            (root / "candidates" / f"{digest}.json").read_text(encoding="utf-8")
        )

    def details(self, project_id: str) -> dict[str, Any]:
        root = self.project(project_id)
        metadata = _read_json(root / "browser-project.json")
        candidate = self._current(root)
        registry = self._registry(root)
        material_report = root / "browser-materials.json"
        try:
            active = registry.active(project_id)
        except KeyError:
            active = None
        previous = (
            registry.load(candidate.parent_package_digest)
            if candidate is not None and candidate.parent_package_digest is not None else None
        )
        return {
            "id": project_id,
            "name": metadata["name"],
            "objective": metadata["objective"],
            "uploads": metadata["uploads"],
            "material_report": _read_json(material_report) if material_report.exists() else [],
            "candidate": candidate.model_dump(mode="json") if candidate is not None else None,
            "candidate_digest": package_digest(candidate.package) if candidate is not None else None,
            "candidate_workflow_review": review_candidate_workflow(candidate.package) if candidate is not None else None,
            "candidate_retryable": bool(
                candidate is not None and _guided_candidate_needs_retry(candidate.package)
                and registry.describe(package_digest(candidate.package)).state is PackageState.CANDIDATE
            ),
            "active": active.model_dump(mode="json") if active is not None else None,
            "active_package": registry.load(active.package_digest).model_dump(mode="json") if active else None,
            "previous_package": previous.model_dump(mode="json") if previous else None,
            "changed_package_sections": (
                compare_packages(previous, candidate.package).changed_sections
                if previous is not None and candidate is not None else ()
            ),
        }

    def learning_review(self, project_id: str, job: dict[str, Any]) -> dict[str, Any]:
        directory = self.project(project_id) / "browser-builds" / identifier(job["id"])
        if directory.resolve() != directory:
            raise KeyError("Build artifacts are unavailable.")
        return build_learning_review(directory, job["state"])

    def _save_candidate(self, root: Path, candidate: InitializationOutcome) -> str:
        digest = self._registry(root).register(
            candidate.package, parent_digest=candidate.parent_package_digest,
        ).package_digest
        directory = root / "candidates"
        directory.mkdir(exist_ok=True)
        _write_json(directory / f"{digest}.json", candidate.model_dump(mode="json"))
        _write_json(root / "browser-candidate.json", {"digest": digest})
        return digest

    @staticmethod
    def _artifact_registry(root: Path) -> PackageLifecycleRegistry:
        return PackageLifecycleRegistry(Database(root / "artifact-lifecycle.sqlite3"))

    def _artifact_application(self, project_id: str, *, live: bool = False) -> ResearchApplication:
        root = self.project(project_id)
        return ResearchApplication(
            root / "execution", extraction_backend=self.backend_factory(root) if live else offline_backend(),
            lifecycle_registry=self._artifact_registry(root),
        )

    def load_artifact_package(self, project_id: str, digest: str) -> ProjectPackage:
        return self._artifact_registry(self.project(project_id)).load(digest)

    def observation_candidate(self, project_id: str) -> ProjectPackage | None:
        outcome = self._current(self.project(project_id))
        if outcome is None or outcome.package.project_id != project_id:
            return None
        return outcome.package

    @staticmethod
    def _artifact_preview(package: ProjectPackage) -> dict[str, Any]:
        registry = default_capability_registry()
        handoff = package.extensions.get(OBSERVATION_HANDOFF)
        parameters, _ = workflow_preview_parameters(package) if handoff else ({}, ())
        task = ScientificTask(task_id="artifact-preview", objective=package.objective, parameters=parameters)
        compilation = ProjectExecutionCompiler(registry).compile(
            package, task, approval=ExecutionApproval.APPROVED,
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER if handoff else (),
        )
        evidence_modes = package.extensions.get("scientific_intent", {}).get("evidence_modes", ("local", "replay"))
        return {
            "digest": package_digest(package), "package_version": package.package_version,
            "objective": package.objective, "workflow": package.extensions[ARTIFACT_EXTENSION],
            "operations": _operation_graph(compilation.workflow) if compilation.workflow else [],
            "blocking": [*compilation.report.errors, *(item.reason for item in compilation.report.capability_gaps)],
            "observation_handoff": handoff,
            "required_parameters": [item.input_path for item in package.task_variables if item.required] if handoff else [],
            "requires_provider": (
                "local" not in evidence_modes or "information_discovery" in package.required_capabilities
                if handoff else any(registry.get(item).requires_provider for item in package.required_capabilities)
            ),
            "requires_reasoning": bool(compilation.workflow and any(
                item.expected_reasoning_calls for item in compilation.workflow.operations
            )),
        }

    @staticmethod
    def _historical_episode_preview(root: Path) -> dict[str, Any] | None:
        path = root / "browser-historical-episode.json"
        if path.resolve() != path:
            raise ValueError("The historical episode review leaves its managed workspace.")
        return _read_json(path) if path.is_file() else None

    def stage_historical_episode(self, project_id: str, files: tuple[tuple[str, bytes], ...]) -> dict[str, Any]:
        root = self.project(project_id)
        episode_id = str(uuid4())
        staging = root / "historical-episode-uploads" / episode_id
        if staging.resolve() != staging:
            raise ValueError("The historical episode upload leaves its managed workspace.")
        staging.mkdir(parents=True)
        try:
            manifest, view = prepare_historical_episode_upload(staging, files, project_id=project_id)
            profiles = _related_training_profiles(view, project_id)
            assert view.collection is not None
            demonstration, = view.collection.demonstrations
            local = episode_product_context(demonstration)
            profile = profiles[0] if profiles else {
                "products": [{
                    "name": product["name"], "kind": product["kind"], "primary_key": product["primary_key"],
                    "columns": [{"name": column["name"], "type": column["inferred_type"]}
                                for column in product["profile"]["columns"]],
                    "geometry_types": product["profile"].get("geometry_types", []),
                } for product in local["products"]],
                "relationships": local["product_relationships"],
                "authority": "historical_draft", "reference_semantics": "partial",
            }
            preview = {
                "id": episode_id, "dataset_sha256": manifest.digest, "record_count": manifest.record_count,
                "can_include": bool(profiles), **profile,
            }
            _write_json(root / "browser-historical-episode.json", preview)
        except (ValueError, OSError):
            shutil.rmtree(staging, ignore_errors=True)
            raise
        return preview

    def artifact_details(self, project_id: str) -> dict[str, Any]:
        root = self.project(project_id)
        definitions = tuple(item for item in default_capability_registry().definitions() if item.artifact_outputs)
        result = {
            "input_types": sorted({kind for item in definitions for types in item.artifact_inputs.values() for kind in types}),
            "output_types": sorted({kind for item in definitions for kind in item.artifact_outputs.values()}),
            "supported_formats": sorted(ARTIFACT_MEDIA_SUFFIX.values()),
            "draft": None, "active": None, "historical_episode": self._historical_episode_preview(root),
        }
        source = self._current(root)
        if source and source.package.collection_policy is None:
            result["observation_candidate_available"] = (
                {"evidence_extraction", "scientific_validation"} <= set(source.package.required_capabilities)
            )
        pointer = root / "browser-artifact-draft.json"
        if pointer.is_file():
            registry = self._artifact_registry(root)
            result["draft"] = self._artifact_preview(registry.load(_read_json(pointer)["digest"]))
            try:
                active = registry.active(project_id)
            except KeyError:
                return result
            result["active"] = {**self._artifact_preview(registry.load(active.package_digest)),
                                "pilot": active.state is PackageState.APPROVED_PILOT}
        return result

    def propose_artifact(
        self, project_id: str, request: ArtifactFormulationRequest, *, authorized: bool, compose_observations: bool = False,
        source_package: ProjectPackage | None = None, historical_episode_id: str | None = None,
        historical_products_authorized: bool = False,
    ) -> dict[str, Any]:
        if not authorized:
            raise ValueError("Authorize processing the reviewed artifact brief first.")
        if historical_episode_id is not None and not (compose_observations and historical_products_authorized):
            raise ValueError("Authorize using the historical product profiles in a composed workflow.")
        root = self.project(project_id)
        training_view = None
        if historical_episode_id is not None:
            staged = self._historical_episode_preview(root)
            if staged is None or staged["id"] != historical_episode_id or not staged["can_include"]:
                raise ValueError("Inspect the current historical episode before authorizing its profiles.")
            training_view = load_historical_episode_upload(root / "historical-episode-uploads" / historical_episode_id, project_id)
            if staged["dataset_sha256"] != training_view.exposure.dataset_sha256:
                raise ValueError("The staged historical episode changed. Inspect it again.")
        package_version = f"1.0.{time_ns()}"
        if compose_observations:
            source = source_package or self.observation_candidate(project_id)
            if source is None or source.project_id != project_id:
                return {"unresolved": ["Prepare an observation workflow draft for this project first."]}
            result = propose_composed_workflow(
                source, request, backend=self.backend_factory(root), external_transfer_authorized=True,
                training_view=training_view,
            )
            if result.workflow is None:
                return {"unresolved": result.unresolved}
            package = build_composed_candidate(source, result, package_version=package_version)
        else:
            artifact_result = propose_artifact_workflow(
                request, backend=self.backend_factory(root), external_transfer_authorized=True,
            )
            if artifact_result.workflow is None:
                return {"unresolved": artifact_result.unresolved}
            package = build_artifact_candidate(
                request, artifact_result, project_id=project_id, name=_read_json(root / "browser-project.json")["name"],
                package_version=package_version,
            )
        preview = self._artifact_preview(package)
        if preview["blocking"]:
            return {"unresolved": preview["blocking"]}
        self._artifact_registry(root).register(package)
        _write_json(root / "browser-artifact-draft.json", {"digest": preview["digest"]})
        return preview

    def approve_artifact(self, project_id: str, digest: str, *, actor: str, rationale: str, pilot: bool = False) -> None:
        root = self.project(project_id)
        pointer = root / "browser-artifact-draft.json"
        if not pointer.is_file() or _read_json(pointer)["digest"] != digest:
            raise ValueError("Review the current compiled artifact workflow before approving.")
        registry = self._artifact_registry(root)
        package = registry.load(digest)
        preview = self._artifact_preview(package)
        if preview["blocking"]:
            raise ValueError(" ".join(preview["blocking"]))
        state = registry.describe(digest).state
        if state is PackageState.CANDIDATE:
            state = registry.validate(digest, actor=actor, rationale=rationale).state
        if state is PackageState.VALIDATED:
            state = registry.mark_executable(
                digest, available_capabilities=set(package.required_capabilities), actor=actor, rationale=rationale,
            ).state
        if state is PackageState.EXECUTABLE:
            (registry.approve_pilot if pilot else registry.approve)(digest, actor=actor, rationale=rationale)
        elif state is PackageState.APPROVED_PILOT and not pilot:
            registry.approve(digest, actor=actor, rationale=rationale)
        registry.select_for_execution(digest, actor=actor, rationale=rationale)

    def run_artifact(
        self, project_id: str, run_id: str, digest: str, resources: dict[str, ArtifactResource],
        *, reasoning_authorized: bool = False, task_parameters: dict[str, Any] | None = None,
    ) -> dict[str, str]:
        root = self.project(project_id)
        registry = self._artifact_registry(root)
        active = registry.active(project_id)
        if active.package_digest != digest or active.state not in _APPROVED_STATES:
            raise ValueError("Use the approved artifact workflow version.")
        package = registry.load(digest)
        preview = self._artifact_preview(package)
        if preview["requires_provider"]:
            raise ValueError("Use the approved scientific evidence route with its configured acquisition provider.")
        live = preview["requires_reasoning"]
        if live and not reasoning_authorized:
            raise ValueError("Authorize sending bounded context from the inputs to Codex before running this workflow.")
        application = self._artifact_application(project_id, live=live)
        approval = ExecutionApproval.EXPERIMENTAL if active.state is PackageState.APPROVED_PILOT else ExecutionApproval.APPROVED
        if preview["observation_handoff"]:
            if any(item.access is not ArtifactAccess.RUNTIME for item in resources.values()):
                raise ValueError("Supply only authorized runtime evidence.")
            task = ScientificTask(task_id=run_id, objective=package.objective, parameters=task_parameters or {})
            evidence = tuple(
                EvidenceInput(source_uri=f"supplied-evidence:{key}", media_type=item.media_type, content=item.content)
                for key, item in sorted(resources.items())
            )
            result = application.execute_local(package, task, evidence, run_id=run_id, approval=approval).workflow
        else:
            if task_parameters:
                raise ValueError("This artifact workflow accepts the declared resources as its inputs.")
            task = ScientificTask(task_id=run_id, objective=package.objective, parameters={})
            result = application.artifact_workflows.start(
                package, task, resources, run_id=run_id, approval=approval, reasoning_authorized=reasoning_authorized,
            )
        return {"run_id": result.run_id, "state": result.state.value}

    def artifact_run_details(self, project_id: str, run_id: str) -> dict[str, Any]:
        details = self._artifact_application(project_id).artifact_workflows.inspect(identifier(run_id))
        transfer = next((item for item in details["run"]["workflow"]["operations"]
                         if item["capability_id"] == MATERIALIZATION_CAPABILITY), None)
        if transfer:
            details["observation_materialization"] = details["run"]["operations"][transfer["operation_id"]]["output"]
        return details

    def artifact_content(self, project_id: str, run_id: str, artifact_id: str) -> Any:
        service = self._artifact_application(project_id).artifact_workflows
        details = service.inspect(identifier(run_id))
        ref = next((item for item in details["artifacts"] if item["artifact_id"] == artifact_id
                    and item["producing_operation"] is not None), None)
        if ref is None:
            raise KeyError("Generated artifact not found in this run.")
        scope = ArtifactScope(project_id=project_id, package_digest=ref["package_digest"], task_id=ref["task_id"], run_id=run_id)
        data = service.store.read(artifact_id, scope=scope)
        if ref["media_type"] in {"application/json", "application/geo+json"}:
            return json.loads(data)
        return {"media_type": ref["media_type"], "bytes": len(data), "sha256": ref["content_hash"]}

    def review_artifact_run(self, project_id: str, run_id: str, decision: ArtifactReview) -> dict[str, Any]:
        service = self._artifact_application(project_id).artifact_workflows
        service.review(identifier(run_id), decision=decision)
        return service.inspect(run_id)

    def export_artifact(self, project_id: str, run_id: str, deliverable: str) -> tuple[bytes, str]:
        content, ref = self._artifact_application(project_id).artifact_workflows.export_ref(identifier(run_id), deliverable)
        return content, ref.media_type

    def build(
        self, project_id: str, revision_id: str, progress: Callable[[str], None], *, feedback: str = "",
    ) -> dict[str, Any]:
        root = self.project(project_id)
        metadata = _read_json(root / "browser-project.json")
        previous = self._current(root)
        progress("Reading project materials")
        uploads = tuple(
            Upload(
                item["name"], (root / "uploads" / f"{index:03d}.bin").read_bytes(),
                UploadRole(item["role"]), item["pair"],
            )
            for index, item in enumerate(metadata["uploads"])
        )
        history_path = root / "workflow-feedback.json"
        history = _read_json(history_path) if history_path.exists() else []
        if feedback:
            history.append(feedback)
        context = metadata["context"]
        if previous is not None:
            clarifications = previous.package.extensions.get("initialization", {}).get(
                "clarification_responses", [],
            )
            history_context = "\n".join(item["response"] for item in clarifications)
            context = "\n\n".join(part for part in (context, history_context, *history) if part)
        objective = metadata["objective"]
        materials = prepare_materials(
            root / "browser-builds" / identifier(revision_id), uploads,
            project_id=project_id, objective=objective, context=context[-4000:],
        )
        _write_json(root / "browser-materials.json", [
            {
                "name": item["filename"], "complete": item["complete"],
                "excerpt_included": bool(item["excerpts"]), "warnings": item["warnings"],
            }
            for item in materials.supporting_materials
        ])
        collection = materials.collection
        if collection is not None:
            mode = OnboardingMode.HYBRID if objective else OnboardingMode.DEMONSTRATION_DRIVEN
        else:
            mode = OnboardingMode.OBJECTIVE_DRIVEN
        request = ProjectInitializationRequest(
            project_id=project_id, project_name=metadata["name"], mode=mode,
            objective=objective or None, supplementary_context=context[-4000:] or None,
            supporting_artifact_ids=tuple(item["artifact_id"] for item in materials.supporting_materials),
            demonstration_collection_id=collection.collection_id if collection else None,
        )
        progress("Drafting your workflow")
        backend = self.backend_factory(root)
        capabilities = default_capability_registry()
        candidate = ProjectInitializationService(
            formulation_service=ProjectFormulationService(backend, capabilities),
            demonstration_adapter=SinglePassAdapter(backend, capabilities),
        ).initialize(request, collection=collection, supporting_materials=materials.supporting_materials)
        if previous is not None:
            base, separator, suffix = previous.package.package_version.partition("-")
            major, minor, patch = (int(item) for item in base.split("."))
            version = f"{major}.{minor}.{patch + 1}{separator}{suffix}"
            candidate = candidate.model_copy(update={
                "package": candidate.package.model_copy(update={"package_version": version}),
                "parent_package_digest": package_digest(previous.package),
                "ledger": candidate.ledger.model_copy(update={
                    "assertions": tuple(
                        item.model_copy(update={"project_package_versions": (version,)})
                        for item in candidate.ledger.assertions
                    ),
                }),
            })
        digest = self._save_candidate(root, candidate)
        if feedback:
            _write_json(history_path, history)
        return {"digest": digest, "version": candidate.package.package_version}

    def clarify(self, project_id: str, digest: str, response: ClarificationResponse) -> str:
        root = self.project(project_id)
        candidate = self._current(root)
        if candidate is None or package_digest(candidate.package) != digest:
            raise ValueError("Refresh the project and answer the current workflow draft.")
        if candidate.package.extensions.get("scientific_intent"):
            raise ValueError("Reassess the guided intake and build a linked revision to clarify this workflow.")
        revised = ProjectInitializationService().revise_with_clarifications(candidate, (response,))
        return self._save_candidate(root, revised)

    def confirm_induced_rule(
        self, project_id: str, digest: str, rule_id: str, actor: str, rationale: str, *, confirm: bool = True,
    ) -> str:
        root = self.project(project_id)
        candidate = self._current(root)
        if candidate is None or package_digest(candidate.package) != digest:
            raise ValueError("Refresh the project and select a rule from the current draft.")
        revision = ProjectInitializationService().review_induced_rule(
            candidate, rule_id, actor=actor, rationale=rationale, confirm=confirm,
        )
        return self._save_candidate(root, revision)

    def approve(
        self, project_id: str, digest: str, actor: str, rationale: str, *, pilot: bool = False,
        workflow_review_digest: str | None = None,
    ) -> None:
        if not actor.strip() or not rationale.strip():
            raise ValueError("Approval requires your reviewer name and rationale.")
        root = self.project(project_id)
        candidate = self._current(root)
        if candidate is None or package_digest(candidate.package) != digest:
            raise ValueError("Refresh the project and review the current workflow draft.")
        approve_workflow_candidate(
            self._registry(root), candidate.package, actor=actor, rationale=rationale, pilot=pilot,
            workflow_review_digest=workflow_review_digest,
        )

    def validate_proposal_launch(
        self, project_id: str, package: ProjectPackage, digest: str, mode: str, task: ScientificTask,
    ) -> None:
        current = self._current(self.project(project_id))
        if current is None or current.package != package:
            raise ValueError("Review the latest workflow proposal before launching.")
        review = review_candidate_workflow(package)
        if review is None or review["digest"] != digest or review["blockers"]:
            raise ValueError("Review the latest ready workflow proposal before launching.")
        if mode != {"live": "codex-web", "local": "local", "replay": "replay"}[review["evidence_mode"]]:
            raise ValueError("Use the evidence source shown in the reviewed proposal.")
        if mode == "codex-web" and package.extensions["scientific_intent"].get("pilot_only"):
            raise ValueError("Resolve the scientific assumptions that require supplied evidence before using web search.")
        if package.location_resolution_policy is not None:
            raise ValueError("Use an approved supervised run with an authorized geocoding provider for this workflow.")
        external = ("information_acquisition", "document_parsing") if mode == "local" else PRE_WORKFLOW_CAPABILITY_ORDER
        compilation = ProjectExecutionCompiler(default_capability_registry()).compile(
            package, task, approval=ExecutionApproval.EXPERIMENTAL, externally_satisfied_capabilities=external,
        )
        if not compilation.report.executable:
            raise ValueError(" ".join(compilation.report.errors) or "The submitted task does not compile.")

    def approve_proposal_launch(
        self, project_id: str, package: ProjectPackage, digest: str, mode: str, task: ScientificTask,
    ) -> None:
        self.validate_proposal_launch(project_id, package, digest, mode, task)
        registry = self._registry(self.project(project_id))
        try:
            if registry.active(project_id).package_digest == package_digest(package):
                return
        except KeyError:
            pass
        approve_workflow_candidate(
            registry, package, actor="workbench-operator", rationale="Reviewed the proposal and authorized one run.",
            pilot=True, workflow_review_digest=digest,
        )

    def application(self, root: Path, *, live: bool = False, geocoding_contact: str = "") -> ResearchApplication:
        geocoder = (
            NominatimProvider(
                NominatimConfig(user_agent=geocoding_contact, external_transfer_authorized=True),
                cache_root=root / "execution" / "geocoding-cache",
            )
            if geocoding_contact else None
        )
        return ResearchApplication(
            root / "execution",
            extraction_backend=self.backend_factory(root) if live else offline_backend(),
            lifecycle_registry=self._registry(root),
            geocoding_provider=geocoder,
        )

    @staticmethod
    def validate_collection_launch(
        package: ProjectPackage, *, mode: str, rounds: int, row_quota: int | None,
        pilot_plan: ReviewedPilotPlan | None, pilot_requests: int | None,
    ) -> None:
        policy = package.collection_policy
        if policy is None:
            return
        if mode == "local" or not 2 <= rounds <= policy.max_rounds:
            raise ValueError("Use discovery and the approved round limits for this complete-row workflow.")
        if pilot_plan is not None:
            if pilot_plan.counting_unit != "complete_rows" or pilot_requests is None or pilot_requests > policy.max_requests:
                raise ValueError("Use the approved complete-row pilot counting unit and request limit.")
            if row_quota is not None and row_quota != pilot_plan.target:
                raise ValueError("Use one complete-row target for the reviewed pilot.")
        elif row_quota is None:
            raise ValueError("Enter the number of complete rows to collect.")

    def run(
        self, project_id: str, run_id: str, *, task: ScientificTask, digest: str,
        mode: str, uploads: tuple[Upload, ...], terminology: tuple[str, ...],
        allowed_domains: tuple[str, ...], geocoding_contact: str, rounds: int,
        progress: Callable[[str], None],
        reviewed_proposal: bool = False,
        table_as_search: bool = False,
        row_quota: int | None = None,
        pilot_plan: ReviewedPilotPlan | None = None,
        pilot_requests: int | None = None,
    ) -> dict[str, Any]:
        root = self.project(project_id)
        registry = self._registry(root)
        package = registry.load(digest)
        active = registry.active(project_id)
        if active.package_digest != digest:
            raise ValueError("Select the approved workflow version before running.")
        if package.extensions.get("scientific_intent") and task.objective != package.objective:
            raise ValueError("Revise the guided workflow to change its scientific objective.")
        intent_config = package.extensions.get("scientific_intent", {})
        if intent_config and mode not in intent_config.get("evidence_modes", ["local", "replay"]):
            raise ValueError("This scientific workflow does not permit the requested evidence mode.")
        pilot_only = active.state is PackageState.APPROVED_PILOT or intent_config.get("pilot_only", False)
        self.validate_collection_launch(package, mode=mode, rounds=rounds, row_quota=row_quota,
                                        pilot_plan=pilot_plan, pilot_requests=pilot_requests)
        if row_quota is not None and not table_as_search and package.collection_policy is None:
            raise ValueError("A complete-row quota requires Table-as-Search.")
        if table_as_search and (pilot_only or mode == "local" or rounds < 2 or package.coverage_objective is None):
            raise ValueError("Table-as-Search needs an approved recurring collection with at least two rounds.")
        live_pilot = pilot_only and reviewed_proposal and mode == "codex-web"
        if pilot_plan is not None and (not pilot_only or not reviewed_proposal or pilot_requests is None
                                       or mode != pilot_plan.evidence_route):
            raise ValueError("A bounded discovery pilot requires an approved case with its original evidence route and limits.")
        if pilot_only and ((mode == "codex-web" and not live_pilot)
                           or (rounds > 1 and pilot_plan is None) or geocoding_contact):
            raise ValueError("This provisional pilot uses local or replay evidence and at most one collection round.")
        approval = ExecutionApproval.EXPERIMENTAL if pilot_only else ExecutionApproval.APPROVED
        app = self.application(root, live=True, geocoding_contact=geocoding_contact)
        lookups = package.location_resolution_policy.max_lookups if package.location_resolution_policy else 0
        if mode == "local":
            progress(PREPARING_LOCAL)
            evidence = tuple(
                EvidenceInput(
                    source_uri=f"upload:{item.filename}", media_type=upload_media_type(item.filename),
                    content=item.content, metadata={"operator_uploaded": True, "filename": item.filename},
                ) for item in uploads
            )
            corpus = FrozenEvidenceCorpus.prepare(
                evidence, preparer="workbench operator", scope=f"Supplied files for task {task.task_id}",
                declaration="The operator selected local evidence in place of discovery and acquisition.",
            )
            result = app.execute_fixed_evidence(
                package, task, evidence, corpus=corpus, run_id=run_id, approval=approval,
                budget=ExecutionBudget(max_reasoning_calls=12, max_tool_calls=lookups),
            )
            return {"state": result.workflow.state.value, "workflow_run_ids": [run_id]}

        progress(ACQUIRING_EVIDENCE)
        budget = AcquisitionBudget(max_requests=pilot_requests or (package.collection_policy.max_requests
                                   if package.collection_policy else 10), max_results=20, max_bytes=2_000_000)
        cache = root / "execution" / "acquisition-cache" / run_id
        if mode == "replay":
            corpus = root / "browser-builds" / f"{run_id}-replay.json"
            corpus.parent.mkdir(exist_ok=True)
            corpus.write_bytes(uploads[0].content)
            provider = ReplayAcquisitionProvider(corpus, cache_root=cache, budget=budget)
        else:
            executable = shutil.which("codex")
            if executable is None:
                raise ValueError("Codex CLI is unavailable.")
            provider = CodexWebSearchProvider(
                CodexWebConfig(
                    executable=executable, scratch_root=root / "codex-web-scratch",
                    external_transfer_authorized=True, allowed_domains=allowed_domains,
                ), cache_root=cache, budget=budget,
            )
        objective = DiscoveryObjective(
            scientific_need=task.objective, terminology=terminology,
            required_attributes=(package.coverage_objective.required_attributes if package.coverage_objective
                                 else tuple(package.output_schema.get("required", ()))),
            scout_local_terminology=mode == "codex-web",
        )
        if pilot_plan is None and (package.coverage_objective is None or live_pilot):
            result = app.execute_discovery(
                package, task, provider=provider, objective=objective, run_id=run_id,
                approval=approval,
                budget=ExecutionBudget(max_reasoning_calls=12, max_tool_calls=lookups),
                allow_live_pilot=live_pilot,
            )
            return {"state": result.execution.workflow.state.value, "workflow_run_ids": [run_id]}
        collection = CollectionCoordinator(app).start(
            package, task, provider=provider, objective=objective, collection_id=run_id,
            approval=approval, table_as_search=table_as_search,
            row_quota=row_quota,
            reviewed_pilot=pilot_plan,
            budget=CollectionBudget(max_rounds=rounds, max_follow_up_objectives=4,
                                    max_reasoning_calls=12, max_tool_calls=rounds * lookups,
                                    max_acquisition_requests=budget.max_requests, max_acquisition_results=20,
                                    max_acquisition_bytes=2_000_000),
        )
        progress_summary = collection.row_quota_progress
        return {
            "state": collection.state.value, "collection_id": collection.collection_id,
            "stop_reason": collection.stop_reason,
            **({"rounds_completed": len(collection.rounds)} if pilot_plan else {}),
            **({"row_quota_progress": progress_summary.model_dump(mode="json")} if progress_summary else {}),
            "workflow_run_ids": [item.workflow_run_id for item in collection.rounds if item.workflow_run_id],
            **({"search_table": collection.rounds[-1].search_table.model_dump(mode="json")}
               if collection.rounds and collection.rounds[-1].search_table is not None else {}),
        }

    def resume(self, project_id: str, run_id: str, geocoding_contact: str) -> dict[str, Any]:
        root = self.project(project_id)
        app = self.application(root, live=True, geocoding_contact=geocoding_contact)
        current = app.workflow_store.get_run(identifier(run_id))
        if current.state not in _RUNTIME_STATES:
            raise ValueError("This workflow has no resumable operations.")
        result = app.resume(run_id)
        return {"state": result.state.value, "workflow_run_ids": [run_id]}

    def complete_review(self, project_id: str, run_id: str, *, actor: str, rationale: str) -> dict[str, Any]:
        if not actor.strip() or not rationale.strip():
            raise ValueError("Record the reviewer and rationale for completing scientific review.")
        app = self.application(self.project(project_id))
        current = app.workflow_store.get_run(identifier(run_id))
        review = current.operations.get("human-review")
        if review is None or review.state is not WorkflowState.REQUIRES_HUMAN_INPUT:
            raise ValueError("This workflow is not waiting for scientific review.")
        result = app.resume(run_id, human_input={"human-review": {
            "approved_for_review": True, "actor": actor, "rationale": rationale,
        }})
        return {"state": result.state.value, "workflow_run_ids": [run_id]}

    def pilot_result(self, project_id: str, job: dict[str, Any]) -> dict[str, Any]:
        metadata = job.get("metadata") or {}
        if job["kind"] != "run" or not (pilot := metadata.get("pilot")):
            raise KeyError("Pilot run not found.")
        root = self.project(project_id)
        target = pilot["pilot_target_rows"]
        counting_unit = PilotCountingUnit(pilot.get("pilot_counting_unit") or "complete_rows")
        package = self.load_package(project_id, metadata["package_digest"])
        receipt = root / "execution" / "runs" / identifier(job["id"]) / "discovery.json"
        selected_sources = len(_read_json(receipt)["selected"]) if receipt.is_file() else None
        job_result = job.get("result") or {}
        run_ids = tuple(identifier(item) for item in job_result.get("workflow_run_ids", []))
        accepted = 0
        cited = 0
        entity_count = 0
        rejected = 0
        remaining = 0
        awaiting_review = False
        review_complete = False
        verified_policy = False
        coverage_gaps = ()
        if run_ids:
            app = self.application(root)
            runs = tuple(app.workflow_store.get_run(run_id) for run_id in run_ids)
            if any(run.workflow.package_digest != metadata["package_digest"] for run in runs):
                raise ValueError("The pilot run used a different package version.")
            observations = tuple(item for run_id in run_ids for item in app.review.reviewable_observations(run_id))
            statuses = {item.observation_id: app.review.status(item.observation_id) for item in observations}
            rejected = sum(status is ReviewStatus.REJECTED for status in statuses.values())
            candidates = [item for item in observations
                          if statuses[item.observation_id] not in {ReviewStatus.REJECTED, ReviewStatus.CORRECTED}]
            require_compatible_scope = bool(package.collection_policy and package.collection_policy.completion_rules)
            coverage = reviewed_pilot_coverage(package, runs[0].workflow.task.parameters, counting_unit)
            verified = assess_pilot_runs(
                app, coverage, run_ids, counting_unit=counting_unit, target=target,
                accepted_only=True, require_compatible_scope=require_compatible_scope,
            )
            accepted = verified.count
            verified_policy = verified.policy_satisfied
            coverage_gaps = tuple(item.description for item in verified.gaps)
            cited = assess_pilot_runs(
                app, coverage, run_ids, counting_unit=counting_unit, target=target,
                require_compatible_scope=require_compatible_scope,
            ).count
            entity_count = len({item.entity_id for item in candidates})
            remaining = sum(len(app.review.unreviewed_observation_ids(run_id)) for run_id in run_ids)
            pending = tuple(run.run_id for run in runs if (review := run.operations.get("human-review"))
                            and review.state is WorkflowState.REQUIRES_HUMAN_INPUT)
            awaiting_review = bool(pending)
            review_complete = all(run.state is WorkflowState.COMPLETED or run.run_id in pending for run in runs)
        else:
            pending = ()
        if collection_id := job_result.get("collection_id"):
            collection = CollectionStore(self.application(root).database).get(identifier(collection_id))
            selected_sources = len({uri for stage in collection.rounds for uri in stage.acquired_source_uris})
        try:
            active = self._registry(root).active(project_id)
        except KeyError:
            active = None
        same_package = active is not None and active.package_digest == metadata["package_digest"]
        return {
            "run_id": run_ids[0] if run_ids else None, "workflow_run_ids": run_ids,
            "pending_review_run_ids": pending, "counting_unit": counting_unit.value,
            "rounds_completed": job_result.get("rounds_completed", 1 if run_ids else 0),
            "stop_reason": job_result.get("stop_reason"),
            "target_rows": target, "verified_rows": accepted,
            "shortfall": max(0, target - accepted), "cited_rows": cited,
            "verified_coverage_policy": verified_policy, "coverage_gaps": coverage_gaps,
            "candidate_entities": entity_count, "selected_sources": selected_sources,
            "rejected_observation_count": rejected,
            "unreviewed_observation_count": remaining, "awaiting_scientific_review": awaiting_review,
            "saved": same_package and active.state is PackageState.APPROVED_SUPERVISED,
            "can_save": (same_package and active.state is PackageState.APPROVED_PILOT and job["state"] == "finished"
                         and not package.extensions.get("scientific_intent", {}).get("pilot_only")
                         and not package.has_provisional_induced_rules
                         and accepted > 0 and remaining == 0 and verified_policy and review_complete
                         and job_result.get("state") != "failed"),
        }

    def save_pilot(self, project_id: str, package: ProjectPackage, job: dict[str, Any]) -> dict[str, Any]:
        digest = package_digest(package)
        current = self._current(self.project(project_id))
        if current is None or current.package != package:
            raise ValueError("Review the latest workflow before saving this pilot.")
        result = self.pilot_result(project_id, job)
        if result["saved"]:
            return result
        if not result["can_save"]:
            raise ValueError("Review the pilot's observations and verify at least one complete, cited result before saving.")
        actor = "workbench-operator"
        rationale = (f"Reviewed pilot {job['id']} with {result['verified_rows']} of {result['target_rows']} "
                     f"verified {result['counting_unit'].replace('_', ' ')} and accepted the result for supervised reuse.")
        for run_id in result["pending_review_run_ids"]:
            finished = self.complete_review(project_id, run_id, actor=actor, rationale=rationale)
            if finished["state"] != WorkflowState.COMPLETED.value:
                raise ValueError("The pilot review needs to finish before saving this workflow.")
        self.approve(project_id, digest, actor, rationale,
                     workflow_review_digest=job["metadata"]["pilot"]["proposal_review_digest"])
        return self.pilot_result(project_id, job)

    def results(self, project_id: str, run_id: str) -> dict[str, Any]:
        root = self.project(project_id)
        app = self.application(root)
        workflow = app.workflow_store.get_run(identifier(run_id))
        package = self._registry(root).load(workflow.workflow.package_digest)
        observations = app.repository.list_observations(workflow_run_id=run_id)
        review = workflow.operations.get("human-review")
        awaiting_review = review is not None and review.state is WorkflowState.REQUIRES_HUMAN_INPUT
        derived = set()
        checked = set()
        if package.induced_scientific_rules:
            for observation in observations:
                derivation = app.repository.derivation_for_output(observation.observation_id)
                if derivation is not None:
                    derived.add(derivation.rule_id)
                for validation in app.repository.validations_for(observation.observation_id):
                    checked.update(validation.details.get("technical", {}).get("checked_constraint_ids", ()))
        field_labels = {
            name: schema["title"]
            for name, schema in package.output_schema.get("properties", {}).items()
            if isinstance(schema, dict) and isinstance(schema.get("title"), str)
        }
        return {
            "state": workflow.state.value,
            "awaiting_scientific_review": awaiting_review,
            "unreviewed_observation_count": len(app.review.unreviewed_observation_ids(run_id)) if awaiting_review else 0,
            "resumable": workflow.state in _RUNTIME_STATES,
            "geocoding_required": (
                (location := workflow.operations.get("geocoding")) is not None
                and location.state in _RUNTIME_STATES
            ),
            "package_digest": workflow.workflow.package_digest,
            "package_version": workflow.workflow.package_version,
            "field_labels": field_labels,
            "executed_scientific_rules": [
                {
                    "rule_id": item.rule_id,
                    "description": item.description,
                    "evidence": "computed_observation" if item.rule_id in derived else "checked_constraint",
                }
                for item in package.induced_scientific_rules if item.rule_id in derived or item.rule_id in checked
            ],
            "operations": [
                {"name": item.operation_id, "state": item.state.value, "error": item.error}
                for item in workflow.operations.values()
            ],
            "observations": [
                {**item.model_dump(mode="json"), "review_status": app.review.status(item.observation_id).value}
                for item in observations
            ],
        }

    def observation(self, project_id: str, run_id: str, observation_id: str) -> dict[str, Any]:
        app = self.application(self.project(project_id))
        context = app.repository.get_observation_context(observation_id)
        if context.workflow_run_id != identifier(run_id):
            raise KeyError("Observation is not in this run.")
        item = app.repository.get_observation(observation_id)
        lineage = app.repository.reconstruct_lineage(observation_id)
        evidence = []
        for fragment_id in lineage.evidence_fragment_ids:
            fragment = app.repository.get_fragment(fragment_id)
            artifact = app.repository.get_artifact(fragment.artifact_id)
            evidence.append({
                **fragment.model_dump(mode="json"), "source_uri": artifact.source_uri,
                "media_type": artifact.media_type,
            })
        return {
            "observation": item.model_dump(mode="json"),
            "quote_required": app.review.quote_requirement(item) is not None,
            "status": app.review.status(observation_id).value,
            "history": [event.model_dump(mode="json") for event in app.review.history(observation_id)],
            "lineage": asdict(lineage),
            "evidence": evidence,
            "validation": [record.model_dump(mode="json") for record in app.repository.validations_for(observation_id)],
        }

    def original_source(
        self, project_id: str, run_id: str, observation_id: str, artifact_id: str,
    ) -> tuple[str, bytes]:
        record = self.observation(project_id, run_id, observation_id)
        if artifact_id not in record["lineage"]["artifact_ids"]:
            raise KeyError("Source not linked to this observation.")
        app = self.application(self.project(project_id))
        artifact = app.repository.get_artifact(artifact_id)
        media = (artifact.media_type or "").partition(";")[0]
        extension = mimetypes.guess_extension(media) or ".bin"
        return artifact_id + extension, app.artifacts.read_bytes(artifact_id)

    def review(self, project_id: str, run_id: str, observation_id: str, payload: dict[str, Any]) -> None:
        app = self.application(self.project(project_id))
        context = app.repository.get_observation_context(observation_id)
        if context.workflow_run_id != identifier(run_id):
            raise KeyError("Observation is not in this run.")
        action = payload["action"]
        reviewer = {"reviewer_id": payload["actor"], "rationale": payload["rationale"]}
        actions = {"accept": app.review.accept, "reject": app.review.reject, "defer": app.review.defer}
        if action in actions:
            actions[action](observation_id, **reviewer)
        elif action == "correct":
            original = app.repository.get_observation(observation_id)
            data = original.model_dump()
            data.update(observation_id=f"correction-{uuid4().hex}", value=payload["value"])
            if "unit" in payload:
                data["unit"] = payload["unit"] or None
            if "quote" in payload:
                data["extensions"]["supporting_quote"] = payload["quote"]
            app.review.correct(observation_id, corrected_observation=Observation.model_validate(data), **reviewer)
        else:
            raise ValueError("Choose a valid review decision.")
