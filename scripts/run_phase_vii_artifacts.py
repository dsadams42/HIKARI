"""Materialize a learned geographic draft from explicitly bound local scientific inputs."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic

from run_phase_vi_adaptation import write_summary
from run_phase_vii_collection import save_drafts

from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import ExecutionBudget
from hikari.evaluation.study import write_study_artifact
from hikari.projects.loader import load_project_package, package_digest
from hikari.workflow.artifact_cli import _bound_inputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--task", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--input", action="append", required=True, metavar="PORT=PATH")
    args = parser.parse_args()

    package = load_project_package(args.candidate)
    task = ScientificTask.model_validate_json(args.task.read_bytes())
    resources = _bound_inputs(args.input)
    output = args.output.resolve()
    output.mkdir(parents=True)
    app = ResearchApplication(
        output / "work", extraction_backend=MockReasoningBackend({}), allow_unregistered_experimental=True,
    )
    started = monotonic()
    result = {
        "case": task.task_id, "package_sha256": package_digest(package),
        "inputs": {
            port: {"sha256": hashlib.sha256(resource.content).hexdigest(), "media_type": resource.media_type}
            for port, resource in resources.items()
        },
        "reasoning_calls": 0, "acquisition_calls": 0, "review_authority": "pending",
    }
    try:
        workflow = app.artifact_workflows.start(
            package, task, resources, run_id=task.task_id, approval=ExecutionApproval.EXPERIMENTAL,
            budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0),
        )
    except ValueError as exc:
        result.update(state="blocked", error=str(exc))
    else:
        write_study_artifact(output / "run.json", workflow)
        result.update(
            state=workflow.state.value,
            operation_errors={name: operation.error for name, operation in workflow.operations.items() if operation.error},
            drafts=save_drafts(app, workflow.run_id, output),
        )
    result["wall_seconds"] = round(monotonic() - started, 2)
    write_summary(output / "summary.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
