"""Run tool-free public or synthetic prospective formulation with local receipts."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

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
    build_composed_candidate,
    propose_composed_workflow,
)
from hikari.initialization.formulation import (
    FormulationError,
    ProjectFormulationService,
)
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.workflow_feasibility import workflow_preview_parameters
from hikari.projects.loader import load_project_package, package_digest
from hikari.workbench.shared import codex_backend

OBSERVATION_BOUNDARY = (
    "\nFor this first formulation pass, define the scientific observation stage from sources. "
    "The callable subsequent artifact stage will receive typed datasets made from scoped observations. "
    "Identify independent observations that can be supported and use separate attribute names for scientifically distinct "
    "measurements, geometry and scope. When a spatial geometry is expressed as an observation, bounded source-stated "
    "WKT in a string is supported for its value. Preserve relevant date, scope and identity as source attributes or "
    "observation contexts. Leave later named product publication to the artifact stage. Do not hypothesize required "
    "calculations when the supported output is a direct reported count. Keep evidence and review constraints. "
    "Modeling a proposal grants no effect or release authority."
)


class SingleCallRecorder(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, root: Path) -> None:
        self.backend = backend
        self.root = root
        self.calls = 0
        root.mkdir()

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.calls or request.available_tools:
            raise ValueError("A Phase V trial stage uses one tool-free call.")
        self.calls += 1
        write_study_artifact(self.root / "01-request.json", request)
        result = self.backend.reason(request)
        trace = tuple(item.model_copy(update={"payload": {}}) for item in result.trace)
        write_study_artifact(self.root / "01-response.json", result.model_copy(update={"trace": trace}))
        return result


def observations(seed: Path, destination: Path, backend: SingleCallRecorder) -> dict:
    data = seed.read_bytes()
    original = json.loads(data)
    intake = original["intake"]
    request = ProjectInitializationRequest(
        project_id=intake["project_id"], project_name=original["project_name"],
        mode=OnboardingMode.OBJECTIVE_DRIVEN, objective=intake["objective"],
        supplementary_context=intake["context"] + OBSERVATION_BOUNDARY,
        intended_downstream_use=intake["downstream_use"],
    )
    write_study_artifact(destination / "request.json", request)
    summary = {"input_sha256": hashlib.sha256(data).hexdigest(), "historical_episodes": 0}
    try:
        draft = ProjectFormulationService(backend, default_capability_registry()).formulate(
            request, output_directory=destination / "formulation",
        )
    except FormulationError as error:
        return {**summary, "blocked": str(error)}
    write_study_artifact(destination / "observation-package.json", draft.package)
    return {
        **summary, "package_sha256": package_digest(draft.package),
        "required_capabilities": draft.package.required_capabilities,
        "attributes": list(draft.package.output_schema["properties"]),
        "unresolved": [item.unresolved_requirement for item in draft.report.clarification_questions],
    }


def artifacts(package_path: Path, brief: Path, destination: Path, backend: SingleCallRecorder) -> dict:
    package = load_project_package(package_path)
    request = ArtifactFormulationRequest.model_validate_json(brief.read_bytes())
    write_study_artifact(destination / "request.json", request)
    proposal = propose_composed_workflow(package, request, backend=backend, external_transfer_authorized=True)
    write_study_artifact(destination / "proposal.json", proposal)
    report = {
        "observation_package_sha256": package_digest(package),
        "unresolved": proposal.unresolved,
        "compiled": False,
    }
    if proposal.workflow is None:
        return report
    candidate = build_composed_candidate(package, proposal, package_version="0.1.1-phase-v")
    write_study_artifact(destination / "candidate.json", candidate)
    parameters, placeholders = workflow_preview_parameters(candidate)
    task = ScientificTask(task_id="prospective-preview", objective=candidate.objective, parameters=parameters)
    compilation = ProjectExecutionCompiler(default_capability_registry()).compile(
        candidate, task, approval=ExecutionApproval.EXPERIMENTAL,
        externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
    )
    write_study_artifact(destination / "compilation.json", compilation)
    return {
        **report, "package_sha256": package_digest(candidate), "capabilities": candidate.required_capabilities,
        "compiled": compilation.workflow is not None, "compile_errors": compilation.report.errors,
        "preview_placeholder_parameters": placeholders,
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--authorize-public-source-transfer", action="store_true", required=True)
    cli.add_argument("--model", default="gpt-6.2-sol")
    cli.add_argument("--destination", type=Path, required=True)
    stage = cli.add_subparsers(dest="stage", required=True)
    observation = stage.add_parser("observations")
    observation.add_argument("seed", type=Path)
    artifact = stage.add_parser("artifacts")
    artifact.add_argument("observation_package", type=Path)
    artifact.add_argument("brief", type=Path)
    args = cli.parse_args()
    destination = args.destination.resolve()
    destination.mkdir(parents=True)
    backend = SingleCallRecorder(
        codex_backend(destination, authorized=args.authorize_public_source_transfer, model=args.model, timeout_seconds=120),
        destination / "reasoning",
    )
    if args.stage == "observations":
        result = observations(args.seed, destination, backend)
    else:
        result = artifacts(args.observation_package, args.brief, destination, backend)
    summary = {**result, "model_requested": args.model, "reasoning_calls": backend.calls}
    encoded = json.dumps(summary, indent=2)
    (destination / "summary.json").write_text(encoded + "\n", encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
