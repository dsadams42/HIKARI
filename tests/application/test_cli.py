from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.application.services import FrozenEvidenceCorpus
from hikari.backends.mock import MockReasoningBackend
from hikari.cli import _evidence, _parser, main
from hikari.collection.models import (
    CollectionBudget,
    CollectionRound,
    CollectionRun,
    CollectionRunState,
)
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capabilities import IMPLEMENTED_CAPABILITIES
from hikari.core.contracts import AgentDefinition
from hikari.coverage.models import (
    CoverageObjective,
    CoverageRecord,
    SpatialCoveragePolicy,
)
from hikari.coverage.spatial import SpatialCoveragePlanner
from hikari.discovery.service import DiscoveryObjective
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import load_project_package
from hikari.projects.models import ProjectPackage
from hikari.resolution.models import Coordinate, Polygon
from hikari.validation.models import ScientificValidationPolicy
from hikari.workflow.models import WorkflowState


def test_discover_sources_emits_one_json_result(tmp_path: Path, capsys) -> None:
    corpus = tmp_path / "corpus.json"
    corpus.write_text('{"searches": {}, "documents": {}}', encoding="utf-8")

    assert main([
        "discover-sources", "--workspace", str(tmp_path), "--provider", "replay",
        "--replay-corpus", str(corpus), "--terminology", "stadiums", "--max-queries", "1",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["queries"] == ["stadiums official report"]
    assert result["selected"] == []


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


def _approve_package(workspace: Path, package_path: Path) -> None:
    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    descriptor = registry.register(load_project_package(package_path))
    registry.validate(descriptor.package_digest, actor="test", rationale="Validated fixture.")
    registry.mark_executable(
        descriptor.package_digest,
        available_capabilities=set(IMPLEMENTED_CAPABILITIES),
        actor="test",
        rationale="Required fixture capabilities are available.",
    )
    registry.approve(
        descriptor.package_digest, actor="test", rationale="Approved supervised fixture."
    )
    registry.select_for_execution(descriptor.package_digest, actor="test")


@pytest.mark.parametrize("evidence_kind", ["path", "archive", "frozen"])
def test_cli_runs_and_inspects_integrated_local_workflow(
    tmp_path: Path, capsys, evidence_kind: str
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    evidence_path = tmp_path / "evidence.txt"
    workspace = tmp_path / "workspace"
    _package(package_path)
    if evidence_kind == "frozen":
        package = load_project_package(package_path)
        package_path.write_text(package.model_copy(update={
            "required_capabilities": (*package.required_capabilities, "information_discovery"),
        }).model_dump_json())
    _approve_package(workspace, package_path)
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
    if evidence_kind == "archive":
        artifact = ArtifactStore(workspace / "document-store").put_bytes(
            evidence_path.read_bytes(),
            source_uri="https://example.org/measurements",
            artifact_type=ArtifactType.DOCUMENT,
            media_type="text/plain",
        )
        evidence_arguments = ["--evidence-artifact", artifact.artifact_id]
    else:
        evidence_arguments = ["--evidence", str(evidence_path)]
    if evidence_kind == "frozen":
        corpus = FrozenEvidenceCorpus.prepare(
            (_evidence(evidence_path),), preparer="assessor", scope="CLI station case",
            declaration="Supply the frozen case evidence for discovery and acquisition.",
        )
        manifest = tmp_path / "fixed-corpus.json"
        manifest.write_text(corpus.model_dump_json(), encoding="utf-8")
        evidence_arguments.extend(["--fixed-evidence-manifest", str(manifest)])

    def response(request):  # type: ignore[no-untyped-def]
        fragment_id = request.context["evidence_fragments"][0]["fragment_id"]
        return {
            "observations": [
                {
                    "observation_id": "cli-observation",
                    "entity_id": "station-1",
                    "entity_type": "station",
                    "entity_label": "",
                    "attribute_id": "temperature",
                    "value_json": "12.0",
                    "unit": "degree_Celsius",
                    "evidence_fragment_ids": [fragment_id],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": "",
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
            *evidence_arguments,
            "--run-id",
            "cli-integrated-run",
        ],
        reasoning_backend=MockReasoningBackend(response),
    )
    run_output = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert run_output["workflow"]["state"] == "requires_human_input"
    if evidence_kind == "frozen":
        fixed_evidence = run_output["fixed_evidence"]
        assert fixed_evidence["corpus"]["corpus_digest"] == corpus.corpus_digest
        assert fixed_evidence["task"]["task_id"] == "cli-unseen-task"
        assert "information_discovery" in fixed_evidence["satisfied_capabilities"]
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


def test_cli_rejects_run_identifier_that_could_escape_workspace(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    evidence_path = tmp_path / "evidence.txt"
    workspace = tmp_path / "workspace"
    escaped = tmp_path / "escaped-run"
    _package(package_path)
    _approve_package(workspace, package_path)
    task_path.write_text(
        json.dumps({"task_id": "safe-task", "objective": "Test safety.", "parameters": {}}),
        encoding="utf-8",
    )
    evidence_path.write_text("Synthetic evidence.", encoding="utf-8")

    exit_code = main(
        [
            "run-local", "--workspace", str(workspace), "--package", str(package_path),
            "--task", str(task_path), "--evidence", str(evidence_path),
            "--run-id", str(escaped.resolve()),
        ],
        reasoning_backend=MockReasoningBackend({"observations": []}),
    )

    assert exit_code == 1
    assert "portable HIKARI identifier" in capsys.readouterr().err
    assert not (escaped / "resources.json").exists()


def test_cli_refuses_unapproved_package_even_when_caller_supplies_a_file(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    evidence_path = tmp_path / "evidence.txt"
    workspace = tmp_path / "workspace"
    _package(package_path)
    task_path.write_text(
        json.dumps({"task_id": "safe-task", "objective": "Test approval.", "parameters": {}}),
        encoding="utf-8",
    )
    evidence_path.write_text("Synthetic evidence.", encoding="utf-8")

    exit_code = main(
        [
            "run-local", "--workspace", str(workspace), "--package", str(package_path),
            "--task", str(task_path), "--evidence", str(evidence_path),
            "--run-id", "unapproved-run",
        ],
        reasoning_backend=MockReasoningBackend({"observations": []}),
    )

    assert exit_code == 1
    assert "cli-synthetic-monitoring" in capsys.readouterr().err


def test_cli_refuses_package_that_became_superseded_after_selection(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    evidence_path = tmp_path / "evidence.txt"
    workspace = tmp_path / "workspace"
    _package(package_path)
    _approve_package(workspace, package_path)
    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    active = registry.active("cli-synthetic-monitoring")
    registry.supersede(
        active.package_digest,
        actor="test",
        rationale="A replacement package is being prepared.",
    )
    task_path.write_text(
        json.dumps({"task_id": "safe-task", "objective": "Test lifecycle.", "parameters": {}}),
        encoding="utf-8",
    )
    evidence_path.write_text("Synthetic evidence.", encoding="utf-8")

    exit_code = main(
        [
            "run-local", "--workspace", str(workspace), "--package", str(package_path),
            "--task", str(task_path), "--evidence", str(evidence_path),
            "--run-id", "superseded-run",
        ],
        reasoning_backend=MockReasoningBackend({"observations": []}),
    )

    assert exit_code == 1
    assert "not approved for execution" in capsys.readouterr().err


@pytest.mark.parametrize("row_quota", (None, 1))
def test_cli_runs_and_inspects_replay_collection_loop(
    tmp_path: Path, capsys, row_quota: int | None,
) -> None:  # type: ignore[no-untyped-def]
    package_path = tmp_path / "package.json"
    task_path = tmp_path / "task.json"
    corpus_path = tmp_path / "corpus.json"
    workspace = tmp_path / "workspace"
    _package(package_path)
    _approve_package(workspace, package_path)
    task_path.write_text(
        json.dumps(
            {
                "task_id": "cli-replay-task",
                "objective": "Collect synthetic temperature.",
                "parameters": {},
            }
        ),
        encoding="utf-8",
    )
    corpus_path.write_text(
        json.dumps(
            {
                "searches": {
                    "temperature official report": [
                        {
                            "uri": "https://synthetic.example/temperature",
                            "title": "Temperature report",
                            "snippet": "Station 1 temperature 12 degrees Celsius.",
                            "source_category": "institutional_report",
                        }
                    ]
                },
                "documents": {
                    "https://synthetic.example/temperature": {
                        "media_type": "text/plain",
                        "content": "Station 1 temperature 12 degrees Celsius.",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    def response(request):  # type: ignore[no-untyped-def]
        fragment_id = request.context["evidence_fragments"][0]["fragment_id"]
        return {
            "observations": [
                {
                    "observation_id": "cli-replay-observation",
                    "entity_id": "station-1",
                    "entity_type": "station",
                    "entity_label": "Station 1",
                    "attribute_id": "temperature",
                    "value_json": "12.0",
                    "unit": "degree_Celsius",
                    "evidence_fragment_ids": [fragment_id],
                    "missing_reason": "",
                    "conflict_group": "",
                    "geographic_context_json": "",
                }
            ]
        }

    assert main(
        [
            "run-collection",
            "--workspace",
            str(workspace),
            "--package",
            str(package_path),
            "--task",
            str(task_path),
            "--replay-corpus",
            str(corpus_path),
            "--collection-id",
            "cli-replay-collection",
            "--terminology",
            "temperature",
            "--preferred-category",
            "institutional_report",
            "--max-rounds",
            "2",
            *(["--table-as-search", "--row-quota", str(row_quota)] if row_quota else []),
        ],
        reasoning_backend=MockReasoningBackend(response),
    ) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["state"] == "completed"
    assert output["rounds"][0]["queries"] == ["temperature official report"]

    assert main(
        [
            "collection-status",
            "--workspace",
            str(workspace),
            "--collection-id",
            "cli-replay-collection",
        ]
    ) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["stop_reason"] == ("row_quota_reached" if row_quota else "objective_satisfied")
    if row_quota:
        assert status["row_quota_progress"] == output["row_quota_progress"] == {
            "target": 1, "complete_rows": 1, "shortfall": 0,
        }


def test_collection_cli_exposes_explicit_codex_web_provider_controls() -> None:
    arguments = _parser().parse_args(
        [
            "run-collection",
            "--workspace",
            "workspace",
            "--package",
            "package.json",
            "--task",
            "task.json",
            "--collection-id",
            "live-collection",
            "--terminology",
            "public dataset",
            "--provider",
            "codex-web",
            "--authorize-codex-web",
            "--codex-web-allowed-domain",
            "usgs.gov",
        ]
    )

    assert arguments.provider == "codex-web"
    assert arguments.replay_corpus is None
    assert arguments.authorize_codex_web is True
    assert arguments.codex_web_allowed_domain == ["usgs.gov"]


def test_source_review_cli_defaults_to_codex_web_with_explicit_authorization() -> None:
    arguments = _parser().parse_args(
        [
            "review-demonstration-sources",
            "--workspace",
            "workspace",
            "--demonstrations",
            "demonstrations",
            "--authorize-codex-web",
            "--max-acquisition-requests",
            "5",
        ]
    )

    assert arguments.provider == "codex-web"
    assert arguments.authorize_codex_web is True
    assert arguments.max_acquisition_requests == 5


def test_source_review_cli_has_no_project_specific_format_hint() -> None:
    with pytest.raises(SystemExit):
        _parser().parse_args(
            [
                "review-demonstration-sources",
                "--workspace",
                "workspace",
                "--demonstrations",
                "demonstrations",
                "--format-hint",
                "structured",
            ]
        )


def test_source_linking_cli_requires_separate_reasoning_authorization() -> None:
    arguments = _parser().parse_args(
        [
            "link-demonstration-sources",
            "--workspace",
            "workspace",
            "--demonstrations",
            "demonstrations",
            "--authorize-reasoning-transfer",
        ]
    )

    assert arguments.authorize_external_transfer is True


def test_source_linking_cli_cannot_bypass_authorization_with_injected_backend(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    demonstrations = tmp_path / "demonstrations"
    pair = demonstrations / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (pair / "output.csv").write_text(
        "item_id,value,source_url\nrow-one,12,https://example.org/report\n",
        encoding="utf-8",
    )

    assert main(
        [
            "link-demonstration-sources",
            "--workspace",
            str(tmp_path / "workspace"),
            "--demonstrations",
            str(demonstrations),
        ],
        reasoning_backend=MockReasoningBackend({"links": []}),
    ) == 1

    assert "--authorize-reasoning-transfer" in capsys.readouterr().err


def test_source_linking_cli_reports_unresolved_candidates(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    demonstrations = tmp_path / "demonstrations"
    pair = demonstrations / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (pair / "output.csv").write_text(
        "item_id,value,source_url\nrow-one,12,https://example.org/report\n",
        encoding="utf-8",
    )

    assert main(
        [
            "link-demonstration-sources",
            "--workspace",
            str(tmp_path / "workspace"),
            "--demonstrations",
            str(demonstrations),
            "--authorize-reasoning-transfer",
        ],
        reasoning_backend=MockReasoningBackend({"links": []}),
    ) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["candidate_claim_count"] == 2
    assert payload["verified_link_count"] == 0
    assert payload["unresolved_claim_count"] == 2


def test_source_review_cli_can_prepare_without_live_authorization(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    demonstrations = tmp_path / "demonstrations"
    pair = demonstrations / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (pair / "output.csv").write_text(
        "item_id,source_url\nrow-one,https://example.org/report\n", encoding="utf-8"
    )

    assert main(
        [
            "review-demonstration-sources",
            "--workspace",
            str(tmp_path / "workspace"),
            "--demonstrations",
            str(demonstrations),
            "--prepare-only",
        ]
    ) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["unique_source_count"] == 1
    assert (pair / "evidence" / "source-manifest.json").is_file()


def test_source_review_cli_rejects_live_run_without_authorization(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    demonstrations = tmp_path / "demonstrations"
    pair = demonstrations / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (pair / "output.csv").write_text(
        "item_id,source_url\nrow-one,https://example.org/report\n", encoding="utf-8"
    )

    assert main(
        [
            "review-demonstration-sources",
            "--workspace",
            str(tmp_path / "workspace"),
            "--demonstrations",
            str(demonstrations),
        ]
    ) == 1

    assert "--authorize-codex-web" in capsys.readouterr().err


def test_source_review_cli_cannot_bypass_authorization_with_injected_provider(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    demonstrations = tmp_path / "demonstrations"
    pair = demonstrations / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (pair / "output.csv").write_text(
        "item_id,source_url\nrow-one,https://example.org/report\n", encoding="utf-8"
    )

    class UnexpectedProvider:
        def retrieve(self, request):  # type: ignore[no-untyped-def]
            raise AssertionError("provider must not run without operator authorization")

    assert main(
        [
            "review-demonstration-sources",
            "--workspace",
            str(tmp_path / "workspace"),
            "--demonstrations",
            str(demonstrations),
        ],
        source_review_provider=UnexpectedProvider(),  # type: ignore[arg-type]
    ) == 1

    assert "--authorize-codex-web" in capsys.readouterr().err


def test_cli_objective_initialization_writes_shared_package_artifacts(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    request_path = tmp_path / "request.json"
    output = tmp_path / "initialization"
    request_path.write_text(
        json.dumps(
            {
                "project_id": "greenfield-sensors",
                "project_name": "Greenfield sensors",
                "mode": "objective_driven",
                "objective": "Inventory regional scientific sensor datasets.",
                "intended_downstream_use": "Plan a metadata harmonization study.",
            }
        ),
        encoding="utf-8",
    )
    formulation = {
        "project_summary": "Inventory regional scientific sensor datasets.",
        "scientific_objectives": ["Inventory documented sensor datasets."],
        "target_entities": [
            {"entity_type": "sensor-dataset", "description": "A dataset."}
        ],
        "attributes": [
            {
                "attribute_id": "dataset-name",
                "description": "Dataset name.",
                "json_type": "string",
                "unit": "",
                "required": True,
            }
        ],
        "task_variables": [],
        "conditional_requirements": [],
        "source_categories": ["institutional catalog"],
        "search_terminology": ["sensor dataset"],
        "evidence_requirements": ["Cite a catalog entry."],
        "transformation_proposals": [],
        "derivation_proposals": [],
        "validation_requirements": ["Verify documentation."],
        "methodology_alternatives": [
            {
                "alternative_id": "catalog-only",
                "description": "Use formal catalogs only.",
                "tradeoffs": ["Higher authority but lower coverage."],
            },
            {
                "alternative_id": "all-documentation",
                "description": "Use all institutional documentation.",
                "tradeoffs": ["Higher coverage but more validation burden."],
            },
        ],
        "clarification_questions": [],
        "required_capabilities": [
            "information_discovery",
            "information_acquisition",
            "evidence_extraction",
            "scientific_validation",
            "coverage_assessment",
        ],
        "additional_capability_requirements": [],
    }

    assert main(
        [
            "initialize-project",
            "--workspace",
            str(tmp_path / "workspace"),
            "--request",
            str(request_path),
            "--output",
            str(output),
        ],
        reasoning_backend=MockReasoningBackend(formulation),
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "objective_driven"
    assert Path(payload["package_path"]).exists()
    assert json.loads((output / "knowledge-ledger.json").read_text(encoding="utf-8"))[
        "project_id"
    ] == "greenfield-sensors"


def test_cli_collection_status_includes_spatial_operator_summary(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    policy = SpatialCoveragePolicy(
        policy_id="cli-spatial-grid",
        version="1.0.0",
        study_area=Polygon(
            polygon_id="study-area",
            vertices=(
                Coordinate(latitude=0, longitude=0),
                Coordinate(latitude=0, longitude=1.7),
                Coordinate(latitude=0.8, longitude=1.7),
                Coordinate(latitude=0.8, longitude=0),
            ),
        ),
        analysis_crs="EPSG:3857",
        cell_size_m=100_000,
    )
    spatial_report = SpatialCoveragePlanner().assess(
        policy,
        (
            CoverageRecord(
                observation_id="west-observation",
                entity_id="west-station",
                attribute_id="temperature",
                evidence_fragment_ids=("fragment",),
                coordinate=Coordinate(latitude=0.4, longitude=0.4),
            ),
        ),
    )
    coverage_report = CoverageObjective(spatial_policy=policy)
    objective = DiscoveryObjective(
        scientific_need="Collect temperatures.", terminology=("temperature",)
    )
    from hikari.coverage.service import CoverageService

    aggregate = CoverageService().assess(
        coverage_report,
        (
            CoverageRecord(
                observation_id="west-observation",
                entity_id="west-station",
                attribute_id="temperature",
                evidence_fragment_ids=("fragment",),
                coordinate=Coordinate(latitude=0.4, longitude=0.4),
            ),
        ),
        spatial_report=spatial_report,
    )
    run = CollectionRun(
        collection_id="cli-spatial-collection",
        project_id="cli-spatial-project",
        package_digest="a" * 64,
        package_content={"project_id": "cli-spatial-project"},
        task=ScientificTask(
            task_id="cli-spatial-task", objective="Collect temperatures.", parameters={}
        ),
        discovery_objective=objective,
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2,
            max_follow_up_objectives=1,
            max_reasoning_calls=2,
            max_tool_calls=0,
        ),
        state=CollectionRunState.PARTIALLY_COMPLETED,
        rounds=(
            CollectionRound(
                round_number=1,
                workflow_run_id="cli-spatial-round-1",
                task_id="cli-spatial-task-round-1",
                objective=objective,
                queries=("temperature official report",),
                acquired_source_uris=("https://example.test/west",),
                artifact_ids=("artifact-west",),
                observation_ids=("west-observation",),
                coverage_report=aggregate,
                workflow_state=WorkflowState.REQUIRES_HUMAN_INPUT,
                reasoning_calls=1,
                tool_calls=0,
                acquisition_requests=2,
                acquisition_results=1,
                acquisition_bytes=100,
            ),
        ),
        next_gap_ids=(spatial_report.gaps[0].gap_id,),
        stop_reason="round_limit_reached_for_call",
    )
    CollectionStore(Database(workspace / "hikari.sqlite3")).create(run)

    assert main(
        [
            "collection-status",
            "--workspace",
            str(workspace),
            "--collection-id",
            run.collection_id,
        ]
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    spatial = payload["operator_summary"]["spatial_coverage"]
    assert spatial["policy_id"] == "cli-spatial-grid"
    assert spatial["gap_cells"] == 1
    assert spatial["ranked_targets"][0]["cell_id"] == spatial_report.gaps[0].cell_id
    assert payload["operator_summary"]["selected_gap_ids"] == [
        spatial_report.gaps[0].gap_id
    ]
