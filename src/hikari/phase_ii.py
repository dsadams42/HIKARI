"""CLI for paired-demonstration ingestion and single-pass Phase II adaptation."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from hikari.adaptation.single_pass import AdaptationError, SinglePassAdapter
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import DemonstrationIngestionError, ingest_collection
from hikari.demonstrations.models import DatasetPartition
from hikari.projects.loader import package_digest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("ingest", "adapt"):
        command = commands.add_parser(name)
        command.add_argument("demonstrations", type=Path)
        command.add_argument("--workspace", type=Path, required=True)
        command.add_argument("--project-id")
    ingest = commands.choices["ingest"]
    ingest.add_argument(
        "--partition",
        choices=[item.value for item in DatasetPartition],
        default=DatasetPartition.ADAPTATION.value,
    )
    adapt = commands.choices["adapt"]
    adapt.add_argument("--project-name", required=True)
    adapt.add_argument("--model")
    adapt.add_argument("--timeout-seconds", type=float, default=180.0)
    adapt.add_argument("--authorize-external-transfer", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    workspace: Path = arguments.workspace.resolve()
    if arguments.command == "adapt" and not arguments.authorize_external_transfer:
        print(
            "adapt requires --authorize-external-transfer because demonstration summaries are sent to Codex",
            file=sys.stderr,
        )
        return 2
    try:
        collection = ingest_collection(
            arguments.demonstrations,
            workspace / "ingestion",
            project_id=arguments.project_id,
            partition=(
                DatasetPartition(arguments.partition)
                if arguments.command == "ingest"
                else DatasetPartition.ADAPTATION
            ),
        )
        if arguments.command == "ingest":
            payload = {
                "collection_id": collection.collection_id,
                "project_id": collection.project_id,
                "partition": collection.partition.value,
                "demonstration_count": len(collection.demonstrations),
                "manifest": str((workspace / "ingestion" / "collection-manifest.json").resolve()),
                "issues": [item.model_dump(mode="json") for item in collection.issues],
            }
        else:
            executable = shutil.which("codex")
            if executable is None:
                print("Codex CLI is not on PATH", file=sys.stderr)
                return 2
            outcome = SinglePassAdapter(
                CodexCliBackend(CodexCliConfig(
                    executable=executable,
                    scratch_root=workspace / "codex-scratch",
                    timeout_seconds=arguments.timeout_seconds,
                    external_transfer_authorized=True,
                    model=arguments.model,
                )),
                default_capability_registry(),
            ).adapt(
                collection,
                project_name=arguments.project_name,
                output_directory=workspace / "adaptation",
            )
            payload = {
                "adaptation_id": outcome.adaptation_id,
                "collection_id": collection.collection_id,
                "project_id": outcome.package.project_id,
                "project_package_digest": package_digest(outcome.package),
                "project_package": str((workspace / "adaptation" / "project-package.json").resolve()),
                "knowledge_ledger": str((workspace / "adaptation" / "knowledge-ledger.json").resolve()),
                "adaptation_report": str((workspace / "adaptation" / "adaptation-report.json").resolve()),
                "executable_with_current_capabilities": outcome.report.executable_with_current_capabilities,
            }
    except (DemonstrationIngestionError, AdaptationError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
