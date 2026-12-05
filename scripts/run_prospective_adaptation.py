"""Capture a bounded prospective intake and unapproved objective formulation."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import hikari
from hikari.backends.base import ReasoningBackend
from hikari.compiler.compiler import (
    PRE_WORKFLOW_CAPABILITY_ORDER,
    ProjectExecutionCompiler,
)
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.evaluation.study import write_study_artifact
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    build_artifact_candidate,
    propose_artifact_workflow,
)
from hikari.initialization.brief import task_brief_context
from hikari.initialization.design_review import DesignReviewOptions
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import IntakeInput
from hikari.initialization.formulation import (
    FormulationError,
    ProjectFormulationService,
)
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.models import ProjectInitializationRequest
from hikari.projects.loader import package_digest
from hikari.workbench.shared import codex_backend


class ObservationBackend(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, root: Path) -> None:
        self.backend = backend
        self.root = root
        self.calls = 0
        root.mkdir()

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if request.available_tools or self.calls >= 8:
            raise ValueError("Prospective run exceeds its tool-free reasoning allowance.")
        self.calls += 1
        prefix = f"{self.calls:02}"
        write_study_artifact(self.root / f"{prefix}-request.json", request)
        result = self.backend.reason(request)
        trace = tuple(item.model_copy(update={"payload": {}}) for item in result.trace)
        write_study_artifact(self.root / f"{prefix}-response.json", result.model_copy(update={"trace": trace}))
        return result


def git(repository: Path, *arguments: str) -> str:
    return subprocess.run(("git", *arguments), cwd=repository, check=True, text=True, stdout=subprocess.PIPE).stdout.strip()


def check_checkpoint(commit: str) -> None:
    repository = Path(hikari.__file__).resolve().parents[2]
    if git(repository, "rev-parse", "HEAD") != commit or git(repository, "status", "--porcelain", "--", "src/hikari"):
        raise ValueError("The requested HIKARI checkpoint must match the imported, clean source tree.")


def capture(seed: Path, directory: Path, commit: str, model: str) -> dict:
    raw = seed.read_bytes()
    payload = json.loads(raw)
    intent = IntakeInput.model_validate(payload["intake"])
    task = ScientificTask.model_validate(payload["development_task"])
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "prospective-input.json").write_bytes(raw)
    backend = ObservationBackend(codex_backend(directory, authorized=True, model=model, timeout_seconds=120),
                                 directory / "reasoning")
    engine = Elicitation(directory / "intake", backend)
    session = engine.start(intent)
    registry = default_capability_registry()
    summary = {
        "checkpoint": commit, "input_sha256": hashlib.sha256(raw).hexdigest(),
        "model_requested": model, "stage_disposition": {}, "scientific_adjudication": "pending", "historical_episodes": 0,
    }
    stages = summary["stage_disposition"]
    package = None
    try:
        session = engine.advance(session.session_id, authorized=True, expected_revision=session.revision)
        write_study_artifact(directory / "intake-assessed.json", session)
        stages["intake"] = session.readiness
    except ValueError as error:
        stages["intake"] = str(error)
        session = engine.load(session.session_id)
    if session.assessment is not None:
        try:
            session = engine.assess_feasibility(session.session_id, authorized=True, expected_revision=session.revision)
            stages["feasibility"] = session.feasibility.verdict if session.feasibility else "unavailable"
            write_study_artifact(directory / "intake-planned.json", session)
        except ValueError as error:
            stages["feasibility"] = str(error)
        brief = engine.brief(session.session_id)
        write_study_artifact(directory / "scientific-task-brief.json", brief)
        try:
            outcome, _ = build_guided_workflow(
                engine, session.session_id, project_name=payload["project_name"], authorized=True,
                expected_revision=session.revision, acknowledge_pilot_assumptions=False,
                output=directory / "guided-draft", backend=backend, design_review_options=DesignReviewOptions(max_revisions=0),
            )
            stages["guided_build"] = "draft_returned"
            package = outcome.package
        except (FormulationError, ValueError) as error:
            stages["guided_build"] = str(error)

    if package is None:
        # The existing formulation service exposes lower-level, unapproved diagnostics.
        # No clarification, output scope, or scientific authority is supplied on behalf of the scientist.
        try:
            draft = ProjectFormulationService(backend, registry).formulate(
                ProjectInitializationRequest(
                    project_id=intent.project_id, project_name=payload["project_name"], mode=intent.mode,
                    objective=intent.objective, intended_downstream_use=intent.downstream_use,
                    supplementary_context=intent.context,
                ),
                scientific_task_brief=task_brief_context(engine.brief(session.session_id)) if session.assessment else None,
                output_directory=directory / "diagnostic-draft",
            )
            package = draft.package
            stages["diagnostic_formulation"] = "unapproved_draft_returned"
        except (FormulationError, ValueError) as error:
            stages["diagnostic_formulation"] = str(error)
    if package is not None:
        write_study_artifact(directory / "original-candidate.json", package)
        result = ProjectExecutionCompiler(registry).compile(
            package, task, approval=ExecutionApproval.EXPERIMENTAL,
            externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
        )
        write_study_artifact(directory / "compilation.json", result)
        summary["package_sha256"] = package_digest(package)
        summary["compiled_executable"] = result.report.executable
        summary["compiled_workflow_available"] = result.workflow is not None
    summary["reasoning_requests"] = backend.calls
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def capture_artifact_proposal(seed: Path, directory: Path, commit: str, model: str) -> dict:
    raw = seed.read_bytes()
    request = ArtifactFormulationRequest.model_validate_json(raw)
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "artifact-request.json").write_bytes(raw)
    backend = ObservationBackend(codex_backend(directory, authorized=True, model=model, timeout_seconds=120),
                                 directory / "reasoning")
    proposal = propose_artifact_workflow(request, backend=backend, external_transfer_authorized=True)
    write_study_artifact(directory / "artifact-proposal.json", proposal)
    summary = {
        "checkpoint": commit, "request_sha256": hashlib.sha256(raw).hexdigest(), "model_requested": model,
        "reasoning_requests": backend.calls, "unresolved": proposal.unresolved,
        "scientific_adjudication": "pending", "historical_episodes": 0,
    }
    if proposal.workflow is not None:
        package = build_artifact_candidate(
            request, proposal, project_id="prospective-publication", name="Prospective artifact publication",
            package_version="0.1.0-prospective",
        )
        write_study_artifact(directory / "original-candidate.json", package)
        task = ScientificTask(task_id="publication-preview", objective=request.objective, parameters={})
        compiler = ProjectExecutionCompiler(default_capability_registry())
        result = compiler.compile(package, task, approval=ExecutionApproval.EXPERIMENTAL)
        write_study_artifact(directory / "compilation.json", result)
        summary["package_sha256"] = package_digest(package)
        summary["compiled_executable"] = result.report.executable
        summary["compiled_workflow_available"] = result.workflow is not None
    (directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("run_directory", type=Path)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--authorize-public-context", action="store_true", required=True)
    parser.add_argument("--artifact", action="store_true", help="Attempt the existing typed artifact formulation path.")
    args = parser.parse_args()
    check_checkpoint(args.checkpoint)
    attempt = capture_artifact_proposal if args.artifact else capture
    print(json.dumps(attempt(args.seed, args.run_directory, args.checkpoint, args.model), indent=2))


if __name__ == "__main__":
    main()
