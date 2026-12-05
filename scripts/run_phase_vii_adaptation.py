"""Prepare and adapt a reviewed Phase VII corpus through HIKARI's existing learner."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic

from pydantic import Field, JsonValue, TypeAdapter
from run_phase_vi_adaptation import (
    CapturedCall,
    OneCall,
    StudyScope,
    _preview,
    summary,
    write_summary,
)

from hikari.adaptation.single_pass import AdaptationError, SinglePassAdapter
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ReasoningRequest, ReasoningResult
from hikari.demonstrations.episode_selection import (
    PreparedLearningView,
    TrainingSelection,
    select_training_episodes,
    write_episode_receipts,
)
from hikari.demonstrations.episodes import EpisodeAnnotations, prepare_episodes
from hikari.demonstrations.ingestion import ingest_collection
from hikari.evaluation.study import write_study_artifact
from hikari.evidence.store import ArtifactStore
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    build_artifact_candidate,
    build_composed_candidate,
    propose_artifact_workflow,
    propose_composed_workflow,
)
from hikari.projects.loader import load_project_package, package_digest
from hikari.transformations.formula_models import ScientificFormula
from hikari.workbench.shared import codex_backend


class SupervisedScope(StudyScope):
    training_selection: TrainingSelection = Field(default_factory=TrainingSelection)
    scientific_requirements: dict[str, JsonValue] = Field(default_factory=dict)


def prepare(
    scope: SupervisedScope, corpus: Path, output: Path,
    *, annotations: Path | None = None, annotations_root: Path | None = None,
):
    collection = ingest_collection(
        corpus, output, project_id=scope.project_id, include_optional_evidence=False, strict_paths=True,
    )
    store = ArtifactStore(output / "artifacts")
    manifest = prepare_episodes(
        collection,
        annotations=EpisodeAnnotations.model_validate_json(annotations.read_bytes()) if annotations else None,
        annotations_root=annotations_root, artifact_store=store,
    )
    selected, exposure = select_training_episodes(
        collection, manifest, scope.training_selection, store,
        isolated_intake=True, input_fields=scope.input_fields, product_fields=scope.product_fields,
    )
    if selected is None:
        raise ValueError("Select at least one adaptation episode from the reviewed corpus.")
    write_episode_receipts(manifest, output, exposure)
    return manifest, PreparedLearningView(selected, exposure)


def run(args: argparse.Namespace) -> dict:
    output = args.output.resolve()
    output.mkdir(parents=True)
    scope = SupervisedScope.model_validate_json(args.scope.read_bytes())
    manifest, view = prepare(
        scope, args.corpus, output / "prepared", annotations=args.episode_annotations,
        annotations_root=args.annotations_root,
    )
    result = summary(manifest, view)
    result.update(stage=args.stage, model_requested=args.model,
                  scope_sha256=hashlib.sha256(args.scope.read_bytes()).hexdigest())
    write_summary(output / "summary.json", result)
    if args.stage == "prepare":
        return result

    replay = args.replay_directory
    backend = CapturedCall(replay, output) if replay else OneCall(
        codex_backend(output, authorized=True, model=args.model, timeout_seconds=180), output,
    )
    registry = default_capability_registry()
    started = monotonic()
    package = None
    if args.stage == "observe":
        assert view.collection is not None
        amendment_path = args.requirements_amendment
        amendment = json.loads(amendment_path.read_bytes()) if amendment_path else None
        brief = {"intent": {
            "project_id": scope.project_id,
            "objective": scope.objective,
            "downstream_use": scope.downstream_use,
            "output_design": scope.output_design.model_dump(mode="json", exclude_none=True),
        }, "scientific_requirements": scope.scientific_requirements}
        if amendment is not None:
            brief["development_boundary"] = amendment
            result["requirements_amendment_sha256"] = hashlib.sha256(amendment_path.read_bytes()).hexdigest()
        try:
            formulas = TypeAdapter(tuple[ScientificFormula, ...]).validate_json(
                args.formula_catalog.read_bytes()
            ) if args.formula_catalog else ()
            outcome = SinglePassAdapter(backend, registry).adapt(
                view.collection, project_name=scope.project_name, scientific_task_brief=brief,
                output_directory=output / "adaptation", scientific_formulas=formulas,
            )
        except AdaptationError as exc:
            result.update(disposition="blocked", message=str(exc))
        else:
            package = outcome.package
            result["adaptation_id"] = outcome.adaptation_id
    else:
        request = ArtifactFormulationRequest.model_validate_json(args.artifact_brief.read_bytes())
        if args.stage == "compose":
            observation = load_project_package(args.package)
            if observation.project_id != scope.project_id:
                raise ValueError("The observation draft belongs to a different scientific project.")
            proposal = propose_composed_workflow(
                observation, request, backend=backend, external_transfer_authorized=True, training_view=view,
            )
            if proposal.workflow is not None:
                package = build_composed_candidate(observation, proposal, package_version="0.3.0-phase-vii-draft")
        else:
            proposal = propose_artifact_workflow(
                request, backend=backend, external_transfer_authorized=True, registry=registry,
            )
            if proposal.workflow is not None:
                package = build_artifact_candidate(
                    request, proposal, project_id=scope.project_id, name=scope.project_name,
                    package_version="0.3.0-phase-vii-artifacts",
                )
        write_study_artifact(output / "artifact-proposal.json", proposal)
        if package is None:
            result.update(disposition="blocked", unresolved=proposal.unresolved)

    if package is not None:
        write_study_artifact(output / "candidate.json", package)
        if args.stage == "artifact":
            task = ScientificTask(task_id="phase-vii-preview", objective=package.objective, parameters={})
            compiled = ProjectExecutionCompiler(registry).compile(package, task, approval=ExecutionApproval.EXPERIMENTAL)
            placeholders = ()
        else:
            compiled, placeholders = _preview(package)
        write_study_artifact(output / "compilation.json", compiled)
        result.update(
            disposition="candidate_returned", package_sha256=package_digest(package),
            required_capabilities=package.required_capabilities, compile_executable=compiled.workflow is not None,
            compilation_errors=compiled.report.errors, blocking_requirements=compiled.report.blocking_unresolved_issue_ids,
            capability_gaps=[gap.capability_id for gap in compiled.report.capability_gaps],
            preview_placeholder_parameters=placeholders,
        )

    reasoning_request = output / "reasoning-request.json"
    reasoning_result = output / "reasoning-result.json"
    if reasoning_request.is_file():
        request = ReasoningRequest.model_validate_json(reasoning_request.read_bytes())
        context = request.context
        result.update(
            learner_request_sha256=hashlib.sha256(reasoning_request.read_bytes()).hexdigest(),
            request_context_sections=sorted(context), request_external_tools=list(request.available_tools),
        )
    if reasoning_result.is_file():
        response = ReasoningResult.model_validate_json(reasoning_result.read_bytes())
        result.update(
            reasoning_result_sha256=hashlib.sha256(reasoning_result.read_bytes()).hexdigest(),
            backend_version=response.backend_version, backend_status=response.status.value,
            usage=response.usage.model_dump(mode="json") if response.usage else None,
        )
    calls = backend.calls
    result.update(
        reasoning_calls=0 if replay else calls, recorded_responses_used=calls if replay else 0,
        wall_seconds=round(monotonic() - started, 2),
    )
    write_summary(output / "summary.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--episode-annotations", type=Path)
    parser.add_argument("--annotations-root", type=Path)
    stages = parser.add_subparsers(dest="stage", required=True)
    stages.add_parser("prepare")
    for stage in ("observe", "compose", "artifact"):
        action = stages.add_parser(stage)
        auth = action.add_mutually_exclusive_group(required=True)
        auth.add_argument("--authorize-reviewed-transfer", action="store_true")
        auth.add_argument("--replay-directory", type=Path)
        if stage != "observe":
            action.add_argument("--artifact-brief", type=Path, required=True)
        if stage == "compose":
            action.add_argument("--package", type=Path, required=True)
        if stage == "observe":
            action.add_argument("--requirements-amendment", type=Path)
            action.add_argument("--formula-catalog", type=Path)
    print(json.dumps(run(parser.parse_args()), indent=2))


if __name__ == "__main__":
    main()
