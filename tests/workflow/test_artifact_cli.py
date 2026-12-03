import json
from pathlib import Path

import pytest

from hikari.cli import _parser, main
from hikari.compiler.models import ScientificTask
from hikari.core.contracts import AgentDefinition
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.models import ProjectPackage
from hikari.workflow.artifact_cli import _bound_inputs


def test_cli_requires_an_explicit_artifact_review_decision():
    with pytest.raises(SystemExit):
        _parser().parse_args([
            "artifacts", "review", "--workspace", ".", "--run-id", "run-a",
            "--actor", "reviewer", "--rationale", "Example.",
        ])


def test_bindings_reject_unknown_types_duplicates_and_oversized_files(tmp_path):
    unsupported = tmp_path / "input.exe"
    unsupported.write_text("test", encoding="utf-8")
    with pytest.raises(ValueError, match="supported artifact file format"):
        _bound_inputs([f"summary={unsupported}"])
    with pytest.raises(ValueError, match="assigned more than once"):
        _bound_inputs(["summary=test.csv", "summary=other.csv"])
    with pytest.raises(ValueError, match="PORT=PATH"):
        _bound_inputs(["../unrelated=test.json"])
    oversized = tmp_path / "large.csv"
    with oversized.open("wb") as handle:
        handle.truncate(8 * 1024 * 1024 + 1)
    with pytest.raises(ValueError, match="exceeds 8 MiB"):
        _bound_inputs([f"summary={oversized}"])


def _fixture(tmp_path: Path):
    objective = "Identify a synthetic coverage gap."
    capability = "inventory_coverage_planning"
    package = ProjectPackage(
        package_version="0.1.0", project_id="cli-artifacts", name="Synthetic coverage", objective=objective,
        required_capabilities=(capability,), ontology={}, output_schema={"type": "object"},
        agents=(AgentDefinition(
            agent_id="plan", purpose=objective, instructions="Rank supplied coverage counts.",
            capabilities=(capability,), completion_criteria=("Return a plan for scientific review.",),
        ),),
        extensions={"artifact_workflow": {
            "version": "1.0", "inputs": {"summary": "coverage_summary"},
            "steps": [{
                "operation_id": "plan", "capability_id": capability,
                "bindings": {"coverage_summary": {"source": "input", "port": "summary"}},
            }],
            "deliverables": {"plan": {"source": "plan", "port": "plan"}},
        }},
    )
    workspace = tmp_path / "workspace"
    package_file = tmp_path / "package.json"
    package_file.write_text(package.model_dump_json(), encoding="utf-8")
    task = ScientificTask(task_id="plan-north", objective=objective, parameters={})
    task_file = tmp_path / "task.json"
    task_file.write_text(task.model_dump_json(), encoding="utf-8")
    coverage = tmp_path / "coverage sample.csv"
    coverage.write_text(
        "dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage\n"
        "synthetic-1,north,North,station_type,20,10,0.75\n", encoding="utf-8",
    )
    return package, workspace, package_file, task_file, coverage


def _approve(package: ProjectPackage, workspace: Path) -> None:
    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    digest = registry.register(package).package_digest
    review = {"actor": "reviewer", "rationale": "Verified synthetic workflow."}
    registry.validate(digest, **review)
    registry.mark_executable(digest, available_capabilities=set(package.required_capabilities), **review)
    registry.approve(digest, **review)
    registry.select_for_execution(digest, **review)


def test_artifact_cli_executes_under_lifecycle_approval_then_reviews_and_exports(tmp_path, capsys):
    package, workspace, package_file, task_file, coverage = _fixture(tmp_path)
    args = ["--workspace", str(workspace), "--run-id", "cli-artifact-run"]
    run_args = [
        "artifacts", "run", *args, "--package", str(package_file), "--task", str(task_file),
        "--input", f"summary={coverage}", "--max-operations", "1",
    ]
    assert main(run_args) == 1
    capsys.readouterr()

    preview = ["--package", str(package_file), "--task", str(task_file)]
    assert main(["artifacts", "preview", *preview]) == 0
    graph_digest = json.loads(capsys.readouterr().out)["graph_digest"]
    approval = ["artifacts", "approve", *preview, "--workspace", str(workspace), "--actor", "reviewer",
                "--rationale", "Reviewed the compiled scientific graph."]
    assert main([*approval, "--graph-digest", "stale-graph"]) == 1
    capsys.readouterr()
    assert main([*approval, "--graph-digest", graph_digest]) == 0
    assert json.loads(capsys.readouterr().out)["approved"] is True

    assert main(run_args) == 0, capsys.readouterr().err
    assert json.loads(capsys.readouterr().out)["state"] == "partially_completed"
    assert main(["artifacts", "status", *args]) == 0, capsys.readouterr().err
    capsys.readouterr()
    assert main(["artifacts", "resume", *args]) == 0, capsys.readouterr().err
    assert json.loads(capsys.readouterr().out)["state"] == "requires_human_input"
    destination = tmp_path / "plan.json"
    export_args = ["artifacts", "export", *args, "--deliverable", "plan", "--destination", str(destination)]
    assert main(export_args) == 1
    assert not destination.exists()
    capsys.readouterr()

    assert main(["artifacts", "review", *args, "--accept", "--actor", "reviewer",
                 "--rationale", "The fixture counts support this plan."]) == 0, capsys.readouterr().err
    capsys.readouterr()
    assert main(export_args) == 0, capsys.readouterr().err
    assert json.loads(destination.read_bytes())["targets"][0]["labels_needed"] == 5
    capsys.readouterr()
    original = destination.read_bytes()
    assert main(export_args) == 1
    assert destination.read_bytes() == original


def test_artifact_cli_replay_is_explicit_and_uses_the_workflow_tool_budget(tmp_path, capsys):
    package, workspace, package_file, task_file, coverage = _fixture(tmp_path)
    capability = "inventory_acquisition_brief"
    graph = package.extensions["artifact_workflow"]
    graph["steps"].append({
        "operation_id": "search", "capability_id": capability, "configuration": {"source_limit": 1},
        "bindings": {"plan": {"source": "plan", "port": "plan"}},
    })
    graph["deliverables"]["brief"] = {"source": "search", "port": "brief"}
    package = package.model_copy(update={"required_capabilities": (*package.required_capabilities, capability)})
    package_file.write_text(package.model_dump_json(), encoding="utf-8")
    _approve(package, workspace)

    args = ["--workspace", str(workspace), "--run-id", "cli-artifact-replay"]
    run_args = [
        "artifacts", "run", *args, "--package", str(package_file), "--task", str(task_file),
        "--input", f"summary={coverage}", "--max-acquisition-requests", "4",
    ]
    assert main(run_args) == 1
    assert "explicitly authorized acquisition provider" in capsys.readouterr().err
    source = "https://example.org/station-types"
    corpus = tmp_path / "corpus.json"
    corpus.write_text(json.dumps({
        "searches": {"station_type North official report": [{"uri": source, "title": "North station type survey"}]},
        "documents": {source: {"media_type": "text/plain", "content": "North station types are recorded."}},
    }), encoding="utf-8")
    assert main([*run_args, "--replay-corpus", str(corpus)]) == 0, capsys.readouterr().err
    run = json.loads(capsys.readouterr().out)
    assert run["state"] == "requires_human_input"
    assert run["tool_calls"] == 4
