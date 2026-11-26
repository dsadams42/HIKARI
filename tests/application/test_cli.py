from __future__ import annotations

import json
from pathlib import Path

from hikari.backends.mock import MockReasoningBackend
from hikari.cli import main
from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import CoverageObjective
from hikari.projects.models import ProjectPackage
from hikari.validation.models import ScientificValidationPolicy


def _package(path: Path) -> None:
    package = ProjectPackage(
        package_version="0.3.0",
        project_id="cli-synthetic-monitoring",
        name="CLI Synthetic Monitoring",
        objective="Extract one cited synthetic measurement.",
        required_capabilities=(
            "evidence_extraction",
            "scientific_validation",
            "coverage_assessment",
        ),
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "temperature": {"type": "number"},
            },
            "required": ["entity_id", "temperature"],
            "additionalProperties": False,
        },
        agents=(
            AgentDefinition(
                agent_id="cli-extractor",
                purpose="Extract synthetic measurements.",
                instructions="Use supplied evidence only.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return cited candidates.",),
            ),
        ),
        workflow={
            "steps": [
                "evidence_extraction",
                "scientific_validation",
                "coverage_assessment",
                "human_review",
            ]
        },
        validation_policy=ScientificValidationPolicy(
            policy_id="cli-policy",
            version="1.0.0",
            semantic_validation_required=False,
        ),
        coverage_objective=CoverageObjective(
            required_entities=("station-1",),
            required_attributes=("temperature",),
        ),
        demonstration_ids=("cli-demo-1", "cli-demo-2"),
    )
    path.write_text(package.model_dump_json(indent=2), encoding="utf-8")


def test_cli_runs_and_inspects_integrated_local_workflow(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    evidence_path = tmp_path / "evidence.txt"
    workspace = tmp_path / "workspace"
    _package(package_path)
    task_path.write_text(
        json.dumps(
            {
                "task_id": "cli-unseen-task",
                "objective": "Extract the synthetic temperature.",
                "parameters": {},
            }
        ),
        encoding="utf-8",
    )
    evidence_path.write_text(
        "Synthetic station 1 reported 12 degrees Celsius.", encoding="utf-8"
    )

    def response(request):  # type: ignore[no-untyped-def]
        fragment_id = request.context["evidence_fragments"][0]["fragment_id"]
        return {
            "observations": [
                {
                    "observation_id": "cli-observation",
                    "entity_id": "station-1",
                    "entity_type": "station",
                    "attribute_id": "temperature",
                    "value_json": "12.0",
                    "unit": "degree_Celsius",
                    "evidence_fragment_ids": [fragment_id],
                    "missing_reason": "",
                    "conflict_group": "",
                }
            ]
        }

    exit_code = main(
        [
            "run-local",
            "--workspace",
            str(workspace),
            "--package",
            str(package_path),
            "--task",
            str(task_path),
            "--evidence",
            str(evidence_path),
            "--run-id",
            "cli-integrated-run",
        ],
        reasoning_backend=MockReasoningBackend(response),
    )
    run_output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert run_output["workflow"]["state"] == "requires_human_input"
    assert main(
        [
            "status",
            "--workspace",
            str(workspace),
            "--run-id",
            "cli-integrated-run",
        ]
    ) == 0
    status_output = json.loads(capsys.readouterr().out)
    assert status_output["state"] == "requires_human_input"
