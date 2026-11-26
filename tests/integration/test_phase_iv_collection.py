from __future__ import annotations

import json
from pathlib import Path

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition, ReasoningRequest
from hikari.coverage.models import CoverageObjective
from hikari.discovery.service import DiscoveryObjective
from hikari.projects.models import ProjectPackage
from hikari.validation.models import ScientificValidationPolicy


def _package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.4.0-provisional",
        project_id="synthetic-monitoring",
        name="Synthetic monitoring",
        objective="Collect supported nutrient measurements.",
        required_capabilities=(
            "evidence_extraction",
            "scientific_validation",
            "coverage_assessment",
        ),
        ontology={"entity_types": ["station"], "attributes": ["nitrogen", "phosphorus"]},
        output_schema={
            "type": "object",
            "properties": {
                "entity_id": {"type": "string"},
                "nitrogen": {"type": "number"},
                "phosphorus": {"type": "number"},
            },
            "required": ["entity_id"],
            "additionalProperties": False,
        },
        agents=(
            AgentDefinition(
                agent_id="monitoring-extractor",
                purpose="Extract directly supported monitoring measurements.",
                instructions="Use supplied evidence only.",
                capabilities=("evidence_extraction",),
                completion_criteria=("Return cited observations or abstain.",),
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
            policy_id="monitoring-policy",
            version="1.0.0",
            semantic_validation_required=False,
        ),
        coverage_objective=CoverageObjective(
            required_entities=("station-1",),
            required_attributes=("nitrogen", "phosphorus"),
        ),
    )


def _backend(request: ReasoningRequest) -> dict[str, object]:
    fragments = request.context["evidence_fragments"]
    assert isinstance(fragments, list)
    text = " ".join(str(item["content"]) for item in fragments)
    observations: list[dict[str, object]] = []
    for attribute, value, marker in (
        ("nitrogen", "3.0", "Nitrogen 3 mg/L"),
        ("phosphorus", "0.4", "Phosphorus 0.4 mg/L"),
    ):
        if marker not in text:
            continue
        fragment_id = next(
            str(item["fragment_id"])
            for item in fragments
            if marker in str(item["content"])
        )
        observations.append(
            {
                "observation_id": f"obs-{attribute}",
                "entity_id": "station-1",
                "entity_type": "monitoring-station",
                "entity_label": "Station 1",
                "attribute_id": attribute,
                "value_json": value,
                "unit": "milligram/liter",
                "evidence_fragment_ids": [fragment_id],
                "missing_reason": "",
                "conflict_group": "",
                "geographic_context_json": "",
            }
        )
    return {"observations": observations}


def _corpus(path: Path, *, follow_up_has_information: bool = True) -> Path:
    follow_up_content = (
        "Station 1 reported Phosphorus 0.4 mg/L."
        if follow_up_has_information
        else "This follow-up contains no nutrient measurement."
    )
    payload = {
        "searches": {
            "nitrogen official report": [
                {
                    "uri": "https://official.synthetic/round-one",
                    "title": "Nitrogen monitoring report",
                    "snippet": "Station 1 Nitrogen 3 mg/L.",
                    "source_category": "institutional_report",
                }
            ],
            "nitrogen phosphorus station-1 official report": [
                {
                    "uri": "https://official.synthetic/round-two",
                    "title": "Phosphorus monitoring follow-up",
                    "snippet": follow_up_content,
                    "source_category": "institutional_report",
                }
            ],
        },
        "documents": {
            "https://official.synthetic/round-one": {
                "media_type": "text/plain",
                "content": "Station 1 reported Nitrogen 3 mg/L.",
            },
            "https://official.synthetic/round-two": {
                "media_type": "text/plain",
                "content": follow_up_content,
            },
        },
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _provider(corpus: Path, cache: Path) -> ReplayAcquisitionProvider:
    return ReplayAcquisitionProvider(
        corpus,
        cache_root=cache,
        budget=AcquisitionBudget(max_requests=12, max_results=12, max_bytes=100_000),
    )


def _task() -> ScientificTask:
    return ScientificTask(
        task_id="new-monitoring-task",
        objective="Collect nitrogen and phosphorus for Station 1.",
        parameters={},
    )


def _objective() -> DiscoveryObjective:
    return DiscoveryObjective(
        scientific_need="Collect nutrient measurements for Station 1.",
        terminology=("nitrogen",),
        preferred_source_categories=("institutional_report",),
        max_selected_sources=1,
    )


def test_replay_collection_repeats_discovery_until_aggregate_coverage_is_satisfied(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    application = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(application)

    result = coordinator.start(
        _package(),
        _task(),
        provider=_provider(corpus, tmp_path / "cache"),
        objective=_objective(),
        collection_id="collection-two-rounds",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
    )

    assert result.state is CollectionRunState.COMPLETED
    assert result.stop_reason == "objective_satisfied"
    assert len(result.rounds) == 2
    assert result.rounds[0].coverage_report.satisfied is False
    assert result.rounds[1].coverage_report.satisfied is True
    assert result.rounds[1].targeted_gap_ids
    assert result.rounds[1].queries == (
        "nitrogen phosphorus station-1 official report",
    )
    assert {item.attribute_id for item in application.observations()} == {
        "nitrogen",
        "phosphorus",
    }


def test_collection_resumes_after_one_round_without_repeating_completed_work(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    first_application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    first = CollectionCoordinator(first_application).start(
        _package(),
        _task(),
        provider=_provider(corpus, tmp_path / "cache"),
        objective=_objective(),
        collection_id="collection-resumable",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
        max_rounds_per_call=1,
    )
    assert first.state is CollectionRunState.PARTIALLY_COMPLETED
    assert len(first.rounds) == 1

    reopened_application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(reopened_application)
    completed = coordinator.resume(
        "collection-resumable",
        provider=_provider(corpus, tmp_path / "cache"),
    )
    repeated_resume = coordinator.resume(
        "collection-resumable",
        provider=_provider(corpus, tmp_path / "cache"),
    )

    assert completed.state is CollectionRunState.COMPLETED
    assert [item.round_number for item in completed.rounds] == [1, 2]
    assert repeated_resume == completed
    assert len(reopened_application.observations()) == 2


def test_collection_reports_budget_and_no_new_information_stops(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "corpus.json", follow_up_has_information=False)
    application = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(application)
    budget_limited = coordinator.start(
        _package(),
        _task(),
        provider=_provider(corpus, tmp_path / "cache-budget"),
        objective=_objective(),
        collection_id="collection-budget-limited",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=1,
            max_follow_up_objectives=2,
            max_reasoning_calls=3,
            max_tool_calls=0,
        ),
    )
    no_new = coordinator.start(
        _package(),
        _task(),
        provider=_provider(corpus, tmp_path / "cache-no-new"),
        objective=_objective(),
        collection_id="collection-no-new",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
    )

    assert budget_limited.state is CollectionRunState.BUDGET_EXHAUSTED
    assert budget_limited.stop_reason == "maximum_rounds_reached"
    assert no_new.state is CollectionRunState.NO_NEW_INFORMATION
    assert no_new.stop_reason == "no_new_information"
