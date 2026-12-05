"""Operator commands for approved artifact workflows and reviewed deliverables."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import mkstemp
from typing import TYPE_CHECKING, Any

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.publisher_web import CodexWebDirectHttpProvider
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.artifact_runs import ARTIFACT_MEDIA_SUFFIX
from hikari.application.services import ResearchApplication
from hikari.backends.base import ReasoningBackend
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.artifact_composition import ARTIFACT_EXTENSION, OBSERVATION_HANDOFF
from hikari.compiler.artifact_review import collection_graph_review
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import IDENTIFIER_PATTERN, ExecutionBudget
from hikari.inventory.tables import read_document
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import load_project_package, package_digest

if TYPE_CHECKING:
    from hikari.application.artifact_runs import ArtifactResource


_MEDIA_TYPES = {suffix: media_type for media_type, suffix in ARTIFACT_MEDIA_SUFFIX.items()}
_MEDIA_TYPES.update({".ndjson": "application/x-ndjson", ".jpeg": "image/jpeg", ".htm": "text/html"})


def add_artifact_commands(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="artifacts_command", required=True)
    run = commands.add_parser("run", help="start a lifecycle-approved artifact workflow")
    status = commands.add_parser("status", help="inspect recorded operations and artifacts")
    resume = commands.add_parser("resume", help="resume an existing artifact workflow")
    review = commands.add_parser("review", help="record a scientific acceptance or rejection")
    export = commands.add_parser("export", help="write an accepted deliverable to a new file")
    preview = commands.add_parser("preview", help="inspect the executable graph for a specific package and task")
    approve = commands.add_parser("approve", help="approve the previewed artifact package in a local workspace")
    for command in (run, status, resume, review, export):
        command.add_argument("--workspace", required=True, type=Path)
        command.add_argument("--run-id", required=True)
    for command in (preview, approve):
        command.add_argument("--package", required=True, type=Path)
        command.add_argument("--task", required=True, type=Path)
        command.add_argument("--pilot", action="store_true", help="use bounded pilot approval")
        source = command.add_mutually_exclusive_group()
        source.add_argument("--fixed-evidence", action="store_true",
                            help="preview a composed scientific workflow against explicitly supplied frozen evidence")
        source.add_argument("--collection", action="store_true",
                            help="review the repeated observation graph and its deterministic artifact finalization")
        command.add_argument("--collection-evidence-route",
                             choices=("replay", "codex-web", CodexWebDirectHttpProvider.evidence_route),
                             help="bind collection review to this acquisition route (default replay)")
    approve.add_argument("--workspace", required=True, type=Path)
    approve.add_argument("--graph-digest", required=True)
    approve.add_argument("--actor", required=True)
    approve.add_argument("--rationale", required=True)

    run.add_argument("--package", required=True, type=Path)
    run.add_argument("--task", required=True, type=Path)
    run.add_argument("--input", action="append", default=[], metavar="PORT=PATH",
                     help="bind an authorized local artifact to a declared input")
    run.add_argument("--pilot", action="store_true", help="use a lifecycle-approved provisional pilot")

    for command in (run, resume):
        command.add_argument("--max-operations", type=int)
        command.add_argument("--authorize-external-transfer", action="store_true",
                             help="allow bounded scientific context to be sent to the reasoning backend")
        command.add_argument("--max-reasoning-calls", type=int, default=1)
        command.add_argument("--timeout-seconds", type=float, default=120)
        command.add_argument("--model")
        command.add_argument("--replay-corpus", type=Path, help="explicitly authorize offline replay acquisition")
        command.add_argument("--max-acquisition-requests", type=int, default=12)
        command.add_argument("--max-acquisition-results", type=int, default=27)
        command.add_argument("--max-acquisition-bytes", type=int, default=2 * 1024 * 1024)

    decision = review.add_mutually_exclusive_group(required=True)
    decision.add_argument("--accept", action="store_true")
    decision.add_argument("--reject", action="store_true")
    review.add_argument("--actor", required=True)
    review.add_argument("--rationale", required=True)

    export.add_argument("--deliverable", required=True)
    export.add_argument("--destination", "--output", required=True, type=Path)


def _bound_inputs(assignments: list[str]) -> dict[str, ArtifactResource]:
    bindings: dict[str, tuple[Path, str]] = {}
    for assignment in assignments:
        port, separator, filename = assignment.partition("=")
        if not separator or not filename or re.fullmatch(IDENTIFIER_PATTERN, port) is None:
            raise ValueError("Every artifact --input must be a PORT=PATH assignment with a portable port name.")
        if port in bindings:
            raise ValueError(f"Artifact input {port!r} is assigned more than once.")
        path = Path(filename)
        media_type = _MEDIA_TYPES.get(path.suffix.lower())
        if media_type is None:
            raise ValueError("Use a supported artifact file format.")
        bindings[port] = (path, media_type)

    from hikari.application.artifact_runs import ArtifactResource

    resources = {}
    for port, (path, media_type) in bindings.items():
        if not path.is_file():
            raise ValueError(f"Supply a local file for artifact input {port!r}.")
        content, _ = read_document(path)
        resources[port] = ArtifactResource(content=content, media_type=media_type)
    return resources


def _replay(args: argparse.Namespace, workspace: Path) -> ReplayAcquisitionProvider | None:
    if args.replay_corpus is None:
        return None
    if not args.replay_corpus.is_file():
        raise ValueError("Supply a local file as the replay corpus.")
    return ReplayAcquisitionProvider(
        args.replay_corpus, cache_root=workspace / "artifact-acquisition-cache" / args.run_id,
        budget=AcquisitionBudget(
            max_requests=args.max_acquisition_requests,
            max_results=args.max_acquisition_results,
            max_bytes=args.max_acquisition_bytes,
        ),
    )


def _write_export(destination: Path, content: bytes) -> None:
    descriptor, temporary = mkstemp(prefix=".hikari-export-", dir=destination.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
        # The destination becomes visible only after all bytes are written. Linking
        # also rejects a destination created by another process after validation.
        os.link(temporary, destination)
    finally:
        Path(temporary).unlink(missing_ok=True)


def run_artifact_cli(args: argparse.Namespace, reasoning_backend: ReasoningBackend | None) -> dict[str, Any]:
    command = args.artifacts_command
    if command in {"preview", "approve"}:
        return _review_package(args)
    if re.fullmatch(IDENTIFIER_PATTERN, args.run_id) is None:
        raise ValueError("The artifact run ID must be a portable HIKARI identifier.")
    workspace = args.workspace.resolve()
    if command in {"run", "resume"} and args.max_operations is not None and args.max_operations < 0:
        raise ValueError("--max-operations must be non-negative.")
    if command != "run" and not (workspace / "hikari.sqlite3").is_file():
        raise ValueError("Supply an existing HIKARI workflow workspace.")
    application = ResearchApplication(
        workspace, extraction_backend=reasoning_backend or MockReasoningBackend({}),
        lifecycle_registry=PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3")),
    )
    service = application.artifact_workflows
    if command == "run":
        package = load_project_package(args.package)
        task_content, _ = read_document(args.task)
        provider = _replay(args, workspace)
        return service.start(
            package, ScientificTask.model_validate_json(task_content), _bound_inputs(args.input),
            run_id=args.run_id, max_operations=args.max_operations,
            approval=ExecutionApproval.EXPERIMENTAL if args.pilot else ExecutionApproval.APPROVED,
            budget=ExecutionBudget(max_tool_calls=provider.budget.budget.max_requests if provider else 0,
                                   max_reasoning_calls=args.max_reasoning_calls, timeout_seconds=args.timeout_seconds),
            provider=provider, reasoning_authorized=args.authorize_external_transfer,
        ).model_dump(mode="json")
    if command == "resume":
        return service.resume(args.run_id, provider=_replay(args, workspace), reasoning_authorized=args.authorize_external_transfer,
                              max_operations=args.max_operations).model_dump(mode="json")
    if command == "review":
        from hikari.application.artifact_runs import ArtifactReview

        service.review(args.run_id, decision=ArtifactReview(accepted=args.accept, actor=args.actor, rationale=args.rationale))
    elif command == "export":
        if args.destination.exists() or args.destination.is_symlink():
            raise ValueError("Choose a new output file. Existing reports and source data are preserved.")
        content = service.export(args.run_id, args.deliverable)
        _write_export(args.destination, content)
        return {"run_id": args.run_id, "deliverable": args.deliverable, "destination": str(args.destination)}
    return service.inspect(args.run_id)


def _review_package(args: argparse.Namespace) -> dict[str, Any]:
    package = load_project_package(args.package)
    if ARTIFACT_EXTENSION not in package.extensions:
        raise ValueError("The package does not declare an artifact workflow.")
    content, _ = read_document(args.task)
    task = ScientificTask.model_validate_json(content)
    approval = ExecutionApproval.EXPERIMENTAL if args.pilot else ExecutionApproval.APPROVED
    composed = OBSERVATION_HANDOFF in package.extensions
    if args.fixed_evidence and not composed:
        raise ValueError("Frozen source evidence applies to composed observation workflows.")
    if args.collection_evidence_route and not args.collection:
        raise ValueError("Select --collection before specifying a collection evidence route.")
    if args.collection:
        receipt = collection_graph_review(
            package, task, approval, evidence_route=args.collection_evidence_route or "replay",
        )
    else:
        evidence_stages = ("information_acquisition", "document_parsing") if composed else ()
        if args.fixed_evidence:
            evidence_stages = ("information_discovery", *evidence_stages)
        compiler = ProjectExecutionCompiler(default_capability_registry())
        result = compiler.compile(package, task, approval=approval, externally_satisfied_capabilities=evidence_stages)
        if result.workflow is None:
            raise ValueError("Artifact workflow cannot be compiled. " + " ".join(
                (*result.report.errors, *(gap.reason for gap in result.report.capability_gaps))))
        receipt = {"package_digest": package_digest(package), "task": task.model_dump(mode="json"),
                   "approval": approval.value, "operations": [
                       item.model_dump(mode="json", exclude={"budget"}) for item in result.workflow.operations
                   ]}
        if composed:
            receipt["evidence_route"] = "fixed" if args.fixed_evidence else "local"
        receipt["graph_digest"] = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()
    if args.artifacts_command == "approve":
        if receipt["graph_digest"] != args.graph_digest:
            raise ValueError("Review the current compiled graph before approving it.")
        registry = PackageLifecycleRegistry(Database(args.workspace.resolve() / "lifecycle.sqlite3"))
        registered = registry.register(package)
        digest, state = registered.package_digest, registered.state
        review = {"actor": args.actor, "rationale": f"{args.rationale} (compiled graph {args.graph_digest})"}
        if state is PackageState.CANDIDATE:
            state = registry.validate(digest, **review).state
        if state is PackageState.VALIDATED:
            state = registry.mark_executable(digest, available_capabilities=set(package.required_capabilities), **review).state
        if state is PackageState.EXECUTABLE:
            (registry.approve_pilot if args.pilot else registry.approve)(digest, **review)
        elif state is PackageState.APPROVED_PILOT and not args.pilot:
            registry.approve(digest, **review)
        if args.collection:
            registry.record_collection_graph_review(digest, receipt["graph_digest"], **review)
        registry.select_for_execution(digest, actor=review["actor"], rationale=review["rationale"])
        receipt["approved"] = True
    return receipt
