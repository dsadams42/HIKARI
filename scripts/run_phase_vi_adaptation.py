"""Run versioned, selected scientific episodes through the existing HIKARI learner."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.adaptation.single_pass import AdaptationError, SinglePassAdapter
from hikari.backends.base import ReasoningBackend
from hikari.compiler.compiler import (
    PRE_WORKFLOW_CAPABILITY_ORDER,
    ProjectExecutionCompiler,
)
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import (
    PreparedLearningView,
    TrainingSelection,
    select_training_episodes,
    write_episode_receipts,
)
from hikari.demonstrations.episodes import EpisodeManifest, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.evaluation.study import write_study_artifact
from hikari.evidence.store import ArtifactStore
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    build_composed_candidate,
    propose_composed_workflow,
)
from hikari.initialization.workflow_feasibility import workflow_preview_parameters
from hikari.projects.loader import load_project_package, package_digest
from hikari.projects.output_design import OutputDesign
from hikari.workbench.shared import codex_backend


class StudyScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: str
    project_name: str
    objective: str
    downstream_use: str
    input_fields: tuple[str, ...]
    product_fields: frozenset[str]
    output_design: OutputDesign


class OneCall(ReasoningBackend):
    def __init__(self, backend: ReasoningBackend, directory: Path) -> None:
        self.backend = backend
        self.directory = directory
        self.calls = 0

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.calls or request.available_tools:
            raise ValueError("A Phase VI formulation stage permits one tool-free call.")
        self.calls += 1
        write_study_artifact(self.directory / "reasoning-request.json", request)
        result = self.backend.reason(request)
        trace = tuple(event.model_copy(update={"payload": {}}) for event in result.trace)
        write_study_artifact(self.directory / "reasoning-result.json", result.model_copy(update={"trace": trace}))
        return result


class CapturedCall(ReasoningBackend):
    def __init__(self, recorded: Path, directory: Path) -> None:
        self.expected = ReasoningRequest.model_validate_json((recorded / "reasoning-request.json").read_bytes())
        self.recorded_result = ReasoningResult.model_validate_json((recorded / "reasoning-result.json").read_bytes())
        self.directory = directory
        self.calls = 0

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        if self.calls:
            raise ValueError("The recorded adaptation response may be consumed once.")
        current = request.model_dump(mode="json")
        expected = self.expected.model_dump(mode="json")
        if current != expected:
            differences = ", ".join(name for name in expected if current[name] != expected[name])
            raise ValueError(f"The recorded learning request differs in: {differences}.")
        self.calls += 1
        write_study_artifact(self.directory / "reasoning-request.json", request)
        write_study_artifact(self.directory / "reasoning-result.json", self.recorded_result)
        return self.recorded_result


def write_summary(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


def prepare(scope: StudyScope, corpus: Path, directory: Path) -> tuple[EpisodeManifest, PreparedLearningView]:
    collection = ingest_collection(corpus, directory, project_id=scope.project_id, include_optional_evidence=False,
                                   strict_paths=True)
    manifest = prepare_episodes(collection)
    selected, exposure = select_training_episodes(
        collection, manifest, TrainingSelection(supervision="products"), ArtifactStore(directory / "artifacts"),
        isolated_intake=True, input_fields=scope.input_fields, product_fields=scope.product_fields,
    )
    if selected is None:
        raise ValueError("Prepare at least one adaptation episode.")
    write_episode_receipts(manifest, directory, exposure)
    return manifest, PreparedLearningView(selected, exposure)


def summary(manifest: EpisodeManifest, view: PreparedLearningView) -> dict[str, Any]:
    return {
        "dataset_sha256": manifest.digest,
        "episodes": manifest.episode_count,
        "nested_records": manifest.record_count,
        "selected_episode_count": len(view.exposure.episode_ids),
        "exposure_mode": view.exposure.selection.supervision,
        "reference_authority": [episode.product_authority.value for episode in manifest.episodes],
        "product_profile_receipt_count": len(view.exposure.product_exposures),
    }


def _preview(package):
    parameters, placeholders = workflow_preview_parameters(package)
    task = ScientificTask(task_id="phase-vi-preview", objective=package.objective, parameters=parameters)
    compiled = ProjectExecutionCompiler(default_capability_registry()).compile(
        package, task, approval=ExecutionApproval.EXPERIMENTAL,
        externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER,
    )
    return compiled, placeholders


def run(args) -> dict[str, Any]:
    scope = StudyScope.model_validate_json(args.scope.read_bytes())
    directory = args.output.resolve()
    directory.mkdir(parents=True)
    manifest, view = prepare(scope, args.corpus, directory / "prepared")
    result = summary(manifest, view)
    write_summary(directory / "summary.json", result)
    if args.stage == "prepare":
        return result
    replay = getattr(args, "replay_directory", None)
    if replay is not None:
        backend = CapturedCall(replay, directory)
    else:
        backend = OneCall(codex_backend(directory, authorized=True, model=args.model, timeout_seconds=150), directory)
    result.update({"model_requested": args.model, "stage": args.stage, "response_route": "recorded" if replay else "live"})
    started = monotonic()
    if args.stage == "observe":
        assert view.collection is not None
        brief = {"intent": {
            "project_id": scope.project_id, "objective": scope.objective, "downstream_use": scope.downstream_use,
            "output_design": scope.output_design.model_dump(mode="json", exclude_none=True),
        }}
        try:
            outcome = SinglePassAdapter(backend, default_capability_registry()).adapt(
                view.collection, project_name=scope.project_name, scientific_task_brief=brief,
                output_directory=directory / "adaptation",
            )
        except AdaptationError as exc:
            result.update({"disposition": "blocked", "message": str(exc)})
        else:
            package = outcome.package
            result.update({"disposition": "candidate_returned", "adaptation_id": outcome.adaptation_id})
    else:
        package = load_project_package(args.package)
        if package.project_id != scope.project_id:
            raise ValueError("The observation draft belongs to a different scientific project.")
        request = ArtifactFormulationRequest.model_validate_json(args.artifact_brief.read_bytes())
        proposal = propose_composed_workflow(package, request, backend=backend, external_transfer_authorized=True,
                                             training_view=view)
        write_study_artifact(directory / "artifact-proposal.json", proposal)
        if proposal.workflow is None:
            result.update({"disposition": "blocked", "unresolved": proposal.unresolved})
        else:
            package = build_composed_candidate(package, proposal, package_version="0.2.0-phase-vi-draft")
            write_study_artifact(directory / "composed-candidate.json", package)
            result["disposition"] = "candidate_returned"
    if result["disposition"] == "candidate_returned":
        compiled, placeholders = _preview(package)
        write_study_artifact(directory / "compilation.json", compiled)
        result.update(
            package_sha256=package_digest(package), required_capabilities=package.required_capabilities,
            compile_executable=compiled.workflow is not None, compilation_errors=compiled.report.errors,
            blocking_requirements=compiled.report.blocking_unresolved_issue_ids,
            capability_gaps=[gap.capability_id for gap in compiled.report.capability_gaps],
            preview_placeholder_parameters=placeholders,
        )
    request = directory / "reasoning-request.json"
    response = directory / "reasoning-result.json"
    if request.is_file() and response.is_file():
        backend_result = ReasoningResult.model_validate_json(response.read_bytes())
        result.update(
            learner_request_sha256=hashlib.sha256(request.read_bytes()).hexdigest(),
            backend_result_sha256=hashlib.sha256(response.read_bytes()).hexdigest(),
            backend_version=backend_result.backend_version, backend_status=backend_result.status.value,
            usage=backend_result.usage.model_dump(mode="json") if backend_result.usage else None,
        )
    result.update(
        reasoning_calls=0 if replay else backend.calls, recorded_responses_used=backend.calls if replay else 0,
        tool_calls=0, wall_seconds=round(monotonic() - started, 2),
    )
    write_summary(directory / "summary.json", result)
    return result


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--scope", type=Path, required=True)
    cli.add_argument("--corpus", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--model", default="gpt-6.2-sol")
    stages = cli.add_subparsers(dest="stage", required=True)
    stages.add_parser("prepare")
    observation = stages.add_parser("observe")
    authorization = observation.add_mutually_exclusive_group(required=True)
    authorization.add_argument("--authorize-reviewed-transfer", action="store_true")
    authorization.add_argument("--replay-directory", type=Path)
    compose = stages.add_parser("compose")
    compose.add_argument("--authorize-reviewed-transfer", action="store_true", required=True)
    compose.add_argument("--package", type=Path, required=True)
    compose.add_argument("--artifact-brief", type=Path, required=True)
    print(json.dumps(run(cli.parse_args()), indent=2))


if __name__ == "__main__":
    main()
