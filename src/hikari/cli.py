"""Command-line operator surface for the integrated HIKARI research system."""

from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import sys
from pathlib import Path

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.backends.base import ReasoningBackend
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.collection.models import CollectionBudget
from hikari.collection.service import CollectionCoordinator
from hikari.collection.store import CollectionStore
from hikari.discovery.service import DiscoveryObjective
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import ingest_collection
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import ProjectInitializationService
from hikari.pilots.service import PilotDemonstrationExporter
from hikari.persistence.database import Database
from hikari.projects.loader import load_project_package
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.workflow.store import WorkflowStore


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run-local", help="execute a supervised local-evidence task")
    run.add_argument("--workspace", type=Path, required=True)
    run.add_argument("--package", type=Path, required=True)
    run.add_argument("--task", type=Path, required=True)
    run.add_argument("--evidence", type=Path, action="append", required=True)
    run.add_argument("--run-id", required=True)
    run.add_argument("--model")
    run.add_argument("--timeout-seconds", type=float, default=180.0)
    run.add_argument("--authorize-external-transfer", action="store_true")
    run.add_argument("--max-operations", type=int)

    resume = commands.add_parser("resume", help="resume a persisted scientific workflow")
    resume.add_argument("--workspace", type=Path, required=True)
    resume.add_argument("--run-id", required=True)
    resume.add_argument("--approve-human-gate", action="store_true")
    resume.add_argument("--model")
    resume.add_argument("--timeout-seconds", type=float, default=180.0)
    resume.add_argument("--authorize-external-transfer", action="store_true")
    resume.add_argument("--max-operations", type=int)

    status = commands.add_parser("status", help="inspect a persisted workflow")
    status.add_argument("--workspace", type=Path, required=True)
    status.add_argument("--run-id", required=True)

    review = commands.add_parser("review", help="record an immutable observation review")
    review.add_argument("--workspace", type=Path, required=True)
    review.add_argument("--observation-id", required=True)
    review.add_argument("--action", choices=("accept", "reject", "defer"), required=True)
    review.add_argument("--reviewer-id", required=True)
    review.add_argument("--rationale", required=True)

    export = commands.add_parser("export", help="export status-separated scientific data")
    export.add_argument("--workspace", type=Path, required=True)
    export.add_argument("--destination", type=Path, required=True)
    export.add_argument("--run-id", required=True)

    collection = commands.add_parser(
        "run-collection", help="execute bounded repeated discovery and acquisition"
    )
    _collection_arguments(collection, include_package=True)

    resume_collection = commands.add_parser(
        "resume-collection", help="resume a persisted repeated collection"
    )
    _collection_arguments(resume_collection, include_package=False)

    collection_status = commands.add_parser(
        "collection-status", help="inspect a persisted repeated collection"
    )
    collection_status.add_argument("--workspace", type=Path, required=True)
    collection_status.add_argument("--collection-id", required=True)

    initialize = commands.add_parser(
        "initialize-project", help="initialize a project from an objective, demonstrations, or both"
    )
    initialize.add_argument("--workspace", type=Path, required=True)
    initialize.add_argument("--request", type=Path, required=True)
    initialize.add_argument("--output", type=Path, required=True)
    initialize.add_argument("--demonstrations", type=Path)
    initialize.add_argument("--model")
    initialize.add_argument("--timeout-seconds", type=float, default=180.0)
    initialize.add_argument("--authorize-external-transfer", action="store_true")

    pilot_export = commands.add_parser(
        "export-pilot-demonstration",
        help="export reviewed pilot results through the demonstration contract",
    )
    pilot_export.add_argument("--workspace", type=Path, required=True)
    pilot_export.add_argument("--collection-id", required=True)
    pilot_export.add_argument("--destination", type=Path, required=True)
    return parser


def _collection_arguments(
    parser: argparse.ArgumentParser, *, include_package: bool
) -> None:
    parser.add_argument("--workspace", type=Path, required=True)
    if include_package:
        parser.add_argument("--package", type=Path, required=True)
        parser.add_argument("--task", type=Path, required=True)
        parser.add_argument("--terminology", action="append", required=True)
        parser.add_argument("--preferred-category", action="append", default=[])
        parser.add_argument("--preferred-domain", action="append", default=[])
    parser.add_argument(
        "--provider", choices=("replay", "codex-web"), default="replay"
    )
    parser.add_argument("--replay-corpus", type=Path)
    parser.add_argument("--authorize-codex-web", action="store_true")
    parser.add_argument("--codex-web-allowed-domain", action="append", default=[])
    parser.add_argument("--collection-id", required=True)
    parser.add_argument("--max-rounds", type=int, default=3)
    parser.add_argument("--max-rounds-per-call", type=int)
    parser.add_argument("--max-follow-up-objectives", type=int, default=5)
    parser.add_argument("--max-reasoning-calls", type=int, default=10)
    parser.add_argument("--max-tool-calls", type=int, default=0)
    parser.add_argument("--max-acquisition-requests", type=int, default=30)
    parser.add_argument("--max-acquisition-results", type=int, default=100)
    parser.add_argument("--max-acquisition-bytes", type=int, default=10_000_000)
    parser.add_argument("--model")
    parser.add_argument("--timeout-seconds", type=float, default=180.0)
    parser.add_argument("--authorize-external-transfer", action="store_true")


def _codex_backend(arguments: argparse.Namespace) -> ReasoningBackend:
    if not arguments.authorize_external_transfer:
        raise ValueError(
            "execution requires --authorize-external-transfer because evidence is sent to Codex"
        )
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not on PATH")
    return CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=arguments.workspace.resolve() / "codex-scratch",
            timeout_seconds=arguments.timeout_seconds,
            external_transfer_authorized=True,
            model=arguments.model,
        )
    )


def _offline_backend() -> ReasoningBackend:
    return MockReasoningBackend({"observations": []})


def _collection_provider(
    arguments: argparse.Namespace, workspace: Path
) -> AcquisitionProvider:
    budget = AcquisitionBudget(
        max_requests=arguments.max_acquisition_requests,
        max_results=arguments.max_acquisition_results,
        max_bytes=arguments.max_acquisition_bytes,
    )
    if arguments.provider == "replay":
        if arguments.replay_corpus is None:
            raise ValueError("replay acquisition requires --replay-corpus")
        return ReplayAcquisitionProvider(
            arguments.replay_corpus,
            cache_root=workspace / "acquisition-cache",
            budget=budget,
        )
    executable = shutil.which("codex")
    if executable is None:
        raise ValueError("Codex CLI is not on PATH")
    return CodexWebSearchProvider(
        CodexWebConfig(
            executable=executable,
            scratch_root=workspace / "codex-web-scratch",
            timeout_seconds=arguments.timeout_seconds,
            external_transfer_authorized=arguments.authorize_codex_web,
            model=arguments.model,
            allowed_domains=tuple(arguments.codex_web_allowed_domain),
        ),
        cache_root=workspace / "acquisition-cache" / "codex-web",
        budget=budget,
    )


def _task(path: Path) -> ScientificTask:
    value = json.loads(path.read_text(encoding="utf-8"))
    return ScientificTask.model_validate(value)


def _evidence(path: Path) -> EvidenceInput:
    resolved = path.resolve(strict=True)
    media_type = mimetypes.guess_type(resolved.name)[0] or "text/plain"
    return EvidenceInput(
        source_uri=resolved.as_uri(),
        media_type=media_type,
        content=resolved.read_bytes(),
        metadata={"operator_supplied": True, "filename": resolved.name},
    )


def main(
    argv: list[str] | None = None,
    *,
    reasoning_backend: ReasoningBackend | None = None,
) -> int:
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "initialize-project":
            backend = reasoning_backend or _codex_backend(arguments)
            request = ProjectInitializationRequest.model_validate_json(
                arguments.request.read_text(encoding="utf-8")
            )
            capabilities = default_capability_registry()
            service = ProjectInitializationService(
                formulation_service=ProjectFormulationService(backend, capabilities),
                demonstration_adapter=SinglePassAdapter(backend, capabilities),
            )
            collection = None
            if request.mode in {
                OnboardingMode.DEMONSTRATION_DRIVEN,
                OnboardingMode.HYBRID,
            }:
                if arguments.demonstrations is None:
                    raise ValueError(
                        "demonstration-driven and hybrid initialization require --demonstrations"
                    )
                collection = ingest_collection(
                    arguments.demonstrations,
                    arguments.workspace.resolve() / "demonstrations",
                    project_id=request.project_id,
                )
            outcome = service.initialize(request, collection=collection)
            destination = arguments.output.resolve()
            destination.mkdir(parents=True, exist_ok=True)
            package_path = destination / "project-package.json"
            ledger_path = destination / "knowledge-ledger.json"
            package_path.write_text(
                json.dumps(outcome.package.model_dump(mode="json"), indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            ledger_path.write_text(
                json.dumps(outcome.ledger.model_dump(mode="json"), indent=2, sort_keys=True)
                + "\n",
                encoding="utf-8",
            )
            if outcome.formulation_report is not None:
                (destination / "formulation-report.json").write_text(
                    json.dumps(
                        outcome.formulation_report.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            if outcome.adaptation_report is not None:
                (destination / "adaptation-report.json").write_text(
                    json.dumps(
                        outcome.adaptation_report.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            payload = {
                "mode": outcome.mode.value,
                "package_path": str(package_path),
                "knowledge_ledger_path": str(ledger_path),
                "unresolved_count": len(outcome.package.unresolved),
                "capability_gap_count": len(outcome.package.capability_gaps),
            }
        elif arguments.command == "export-pilot-demonstration":
            application = ResearchApplication(
                arguments.workspace.resolve(), extraction_backend=_offline_backend()
            )
            export_result = PilotDemonstrationExporter(
                application, CollectionStore(application.database)
            ).export(arguments.collection_id, arguments.destination)
            payload = export_result.model_dump(mode="json")
        elif arguments.command == "collection-status":
            payload = CollectionStore(
                Database(arguments.workspace.resolve() / "hikari.sqlite3")
            ).get(arguments.collection_id).model_dump(mode="json")
        elif arguments.command == "status":
            run = WorkflowStore(
                Database(arguments.workspace.resolve() / "hikari.sqlite3")
            ).get_run(arguments.run_id)
            payload = run.model_dump(mode="json")
        elif arguments.command == "run-local":
            backend = reasoning_backend or _codex_backend(arguments)
            lifecycle = PackageLifecycleRegistry(
                Database(arguments.workspace.resolve() / "lifecycle.sqlite3")
            )
            application = ResearchApplication(
                arguments.workspace,
                extraction_backend=backend,
                lifecycle_registry=lifecycle,
            )
            result = application.execute_local(
                load_project_package(arguments.package),
                _task(arguments.task),
                tuple(_evidence(path) for path in arguments.evidence),
                run_id=arguments.run_id,
                approval=ExecutionApproval.APPROVED,
                max_operations=arguments.max_operations,
            )
            payload = result.model_dump(mode="json")
        elif arguments.command == "resume":
            backend = reasoning_backend or _codex_backend(arguments)
            application = ResearchApplication(
                arguments.workspace, extraction_backend=backend
            )
            human_input = (
                {"human-review": {"approved_for_review": True}}
                if arguments.approve_human_gate
                else None
            )
            payload = application.resume(
                arguments.run_id,
                human_input=human_input,
                max_operations=arguments.max_operations,
            ).model_dump(mode="json")
        elif arguments.command == "review":
            application = ResearchApplication(
                arguments.workspace, extraction_backend=_offline_backend()
            )
            event = getattr(application.review, arguments.action)(
                arguments.observation_id,
                reviewer_id=arguments.reviewer_id,
                rationale=arguments.rationale,
            )
            payload = event.model_dump(mode="json")
        elif arguments.command in {"run-collection", "resume-collection"}:
            backend = reasoning_backend or _codex_backend(arguments)
            workspace = arguments.workspace.resolve()
            application = ResearchApplication(
                workspace,
                extraction_backend=backend,
                lifecycle_registry=PackageLifecycleRegistry(
                    Database(workspace / "lifecycle.sqlite3")
                ),
            )
            provider = _collection_provider(arguments, workspace)
            coordinator = CollectionCoordinator(application)
            if arguments.command == "resume-collection":
                collection_result = coordinator.resume(
                    arguments.collection_id,
                    provider=provider,
                    max_rounds_per_call=arguments.max_rounds_per_call,
                )
            else:
                package = load_project_package(arguments.package)
                coverage = package.coverage_objective
                required_attributes = (
                    coverage.required_attributes if coverage is not None else ()
                )
                collection_result = coordinator.start(
                    package,
                    _task(arguments.task),
                    provider=provider,
                    objective=DiscoveryObjective(
                        scientific_need=_task(arguments.task).objective,
                        terminology=tuple(arguments.terminology),
                        preferred_source_categories=tuple(
                            arguments.preferred_category
                        ),
                        preferred_domains=tuple(arguments.preferred_domain),
                        required_attributes=required_attributes,
                    ),
                    collection_id=arguments.collection_id,
                    approval=ExecutionApproval.APPROVED,
                    budget=CollectionBudget(
                        max_rounds=arguments.max_rounds,
                        max_follow_up_objectives=arguments.max_follow_up_objectives,
                        max_reasoning_calls=arguments.max_reasoning_calls,
                        max_tool_calls=arguments.max_tool_calls,
                        max_acquisition_requests=arguments.max_acquisition_requests,
                        max_acquisition_results=arguments.max_acquisition_results,
                        max_acquisition_bytes=arguments.max_acquisition_bytes,
                    ),
                    max_rounds_per_call=arguments.max_rounds_per_call,
                )
            payload = collection_result.model_dump(mode="json")
        else:
            application = ResearchApplication(
                arguments.workspace, extraction_backend=_offline_backend()
            )
            payload = application.export(
                arguments.destination,
                workflow_run_id=arguments.run_id,
            ).model_dump(mode="json")
    except (OSError, KeyError, RuntimeError, TypeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
