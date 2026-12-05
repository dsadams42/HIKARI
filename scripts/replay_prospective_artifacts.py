"""Exercise a frozen artifact package on explicitly synthetic inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from hikari.application.artifact_runs import ArtifactResource
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import IDENTIFIER_PATTERN, ExecutionBudget
from hikari.inventory.tables import read_document
from hikari.projects.loader import load_project_package, package_digest
from hikari.workflow.scientific_artifacts import ArtifactScope

Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=120)]


class ReplayModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ReplayInput(ReplayModel):
    media_type: Literal["application/geo+json", "application/json"]
    document: JsonValue


class ReplayCase(ReplayModel):
    case_id: Identifier
    inputs: dict[Identifier, ReplayInput] = Field(min_length=1, max_length=8)


class ReplaySuite(ReplayModel):
    partition: Literal["synthetic_development"]
    cases: tuple[ReplayCase, ...] = Field(min_length=1, max_length=12)


def _write_json(path: Path, document: dict) -> None:
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _disabled_backend(_request):
    raise RuntimeError("This synthetic replay allows only deterministic execution.")


def replay(package_path: Path, expected_digest: str, fixture: Path, destination: Path) -> dict:
    package = load_project_package(package_path)
    digest = package_digest(package)
    if digest != expected_digest:
        raise ValueError("The package differs from the frozen prospective configuration.")
    raw, fixture_digest = read_document(fixture)
    suite = ReplaySuite.model_validate_json(raw)
    if len({case.case_id for case in suite.cases}) != len(suite.cases):
        raise ValueError("Use unique synthetic replay case IDs.")
    destination.mkdir(parents=True, exist_ok=False)
    cases = []
    application = ResearchApplication(destination / "execution", extraction_backend=MockReasoningBackend(_disabled_backend),
                                      allow_unregistered_experimental=True)
    service = application.artifact_workflows
    for case in suite.cases:
        resources = {
            port: ArtifactResource(content=json.dumps(source.document, sort_keys=True, allow_nan=False).encode(),
                                   media_type=source.media_type)
            for port, source in case.inputs.items()
        }
        task = ScientificTask(task_id=case.case_id, objective=package.objective, parameters={})
        attempts = []
        for replicate in (1, 2):
            run_id = f"{case.case_id}-r{replicate}"
            staged = destination / run_id
            staged.mkdir()
            started = monotonic()
            run = service.start(
                package, task, resources, run_id=run_id, approval=ExecutionApproval.EXPERIMENTAL,
                budget=ExecutionBudget(max_tool_calls=0, max_reasoning_calls=1),
            )
            elapsed = monotonic() - started
            detail = service.inspect(run_id)
            _write_json(staged / "runtime.json", detail)
            scope = ArtifactScope(project_id=package.project_id, package_digest=digest, task_id=task.task_id, run_id=run_id)
            deliverables = {}
            for name, ref in detail["deliverables"].items():
                content = service.store.read(ref["artifact_id"], scope=scope)
                filename = f"{name}.parquet" if ref["media_type"] == "application/vnd.apache.parquet" else f"{name}.bin"
                (staged / filename).write_bytes(content)
                deliverables[name] = {
                    "draft_path": f"{run_id}/{filename}", "sha256": hashlib.sha256(content).hexdigest(),
                    "artifact_type": ref["artifact_type"], "input_ids": ref["input_ids"],
                }
            attempts.append({
                "replicate": replicate, "state": run.state.value, "wall_seconds": elapsed,
                "reasoning_calls": run.reasoning_calls, "tool_calls": run.tool_calls,
                "review_decision_recorded": detail["review"] is not None, "deliverables": deliverables,
            })
        cases.append({"case_id": case.case_id, "attempts": attempts})
    report = {
        "partition": suite.partition, "fixture_sha256": fixture_digest, "package_sha256": digest,
        "recorded_at": datetime.now(UTC).isoformat(), "cases": cases,
    }
    _write_json(destination / "replay.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("cases", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--package-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(replay(args.package, args.package_sha256, args.cases, args.output), indent=2))


if __name__ == "__main__":
    main()
