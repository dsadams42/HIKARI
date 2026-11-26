"""Command-line operator surface for the integrated HIKARI research system."""

from __future__ import annotations

import argparse
import json
import mimetypes
import shutil
import sys
from pathlib import Path

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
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
    return parser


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
        if arguments.command == "status":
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
        else:
            application = ResearchApplication(
                arguments.workspace, extraction_backend=_offline_backend()
            )
            payload = application.export(
                arguments.destination,
                workflow_run_id=arguments.run_id,
            ).model_dump(mode="json")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
