from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.acquisition.base import AcquisitionProviderError
from hikari.acquisition.models import AcquisitionBudget, SearchRequest, SearchResponse
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.artifact_runs import ArtifactReview
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.models import CollectionBudget, CollectionRunState
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import AgentDefinition, ReasoningRequest
from hikari.coverage.models import CoverageObjective
from hikari.discovery.service import DiscoveryObjective, SearchProbePolicy
from hikari.geocoding.models import (
    ForwardGeocodeRequest,
    GeocodeDisposition,
    GeocodeResponse,
)
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import package_content_digest
from hikari.projects.models import CompleteRowCollectionPolicy, ProjectPackage
from hikari.validation.models import ScientificValidationPolicy
from hikari.workflow.models import WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactScope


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


def _probe_package(policy: SearchProbePolicy) -> ProjectPackage:
    package = _package()
    return ProjectPackage.model_validate(
        {
            **package.model_dump(),
            "required_capabilities": package.required_capabilities
            + ("information_discovery", "information_acquisition"),
            "search_probe_policy": policy,
        }
    )


def _location_package() -> ProjectPackage:
    package = _package()
    return ProjectPackage.model_validate(
        {
            **package.model_dump(),
            "required_capabilities": (*package.required_capabilities, "geocoding"),
            "location_resolution_policy": {
                "query_attribute": "address",
                "scope": {"country_code": "us"},
                "max_lookups": 2,
            },
        }
    )


class _RecordingGeocoder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def forward(self, request: ForwardGeocodeRequest) -> GeocodeResponse:
        self.queries.append(request.query)
        return GeocodeResponse(
            request_id=request.request_id,
            provider_id="test-geocoder",
            candidates=(),
            disposition=GeocodeDisposition.NO_MATCH,
            attribution="Synthetic provider",
            license="test",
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


def _location_backend(request: ReasoningRequest) -> dict[str, object]:
    response = _backend(request)
    observations = response["observations"]
    assert isinstance(observations, list)
    if observations and observations[0]["attribute_id"] == "nitrogen":
        for index, address in enumerate(("17 River Road", "22 Beach Road"), start=1):
            observations.append({
                **observations[0],
                "observation_id": f"obs-address-{index}",
                "entity_id": f"location-{index}",
                "attribute_id": "address",
                "value_json": json.dumps(address),
                "unit": "",
            })
    return response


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
                "content": "Station 1 reported Nitrogen 3 mg/L. Sites: 17 River Road and 22 Beach Road.",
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


@pytest.mark.parametrize(("entity_type", "label", "attributes"), (
    ("facility", "Nordpark Stadion", ("location", "attendance", "event_date")),
    ("dataset-release", "River Atlas v2", ("publisher", "license", "resolution")),
))
@pytest.mark.parametrize("follow_up", ("supported", "repeated", "wrong-entity"))
def test_table_as_search_targets_public_identity_and_stops_on_evidence_progress(
    tmp_path, entity_type, label, attributes, follow_up,
):
    first, second, third = attributes
    second_label = "Unrelated entity" if follow_up == "wrong-entity" else label
    second_result_field = first if follow_up == "repeated" else second
    package = _package().model_copy(update={
        "objective": f"Complete the {entity_type} research record.",
        "output_schema": {"type": "object", "properties": {
            "entity_id": {"type": "string"}, **{field: {"type": "string"} for field in attributes},
        }},
        "coverage_objective": CoverageObjective(required_attributes=attributes),
    })
    prefix = "https://records.example/"
    documents = {
        "seed": f"{label}. {first}=published.",
        "second": f"Follow-up report. {second_label}. {second_result_field}=published.",
        "third": f"{label}. {third}=published.",
    }
    searches = {}
    for query, key in ((f"{entity_type} official report", "seed"),
                       (f"{label} {second.replace('_', ' ')} official report", "second"),
                       (f"{label} {third.replace('_', ' ')} official report", "third")):
        searches[query] = [{"uri": prefix + key, "title": f"{query} {label}"}]
    corpus = tmp_path / "table-corpus.json"
    corpus.write_text(json.dumps({"searches": searches, "documents": {
        prefix + key: {"media_type": "text/plain", "content": content}
        for key, content in documents.items()
    }}), encoding="utf-8")

    def extract(request):
        observations = []
        for fragment in request.context["evidence_fragments"]:
            for field in attributes:
                if f"{field}=published" not in fragment["content"]:
                    continue
                observations.append({
                    "observation_id": f"obs-{field}", "entity_id": f"model-id-{field}",
                    "entity_type": entity_type, "entity_label": label if label in fragment["content"] else second_label,
                    "attribute_id": field,
                    "value_json": '"published"', "unit": "", "missing_reason": "",
                    "conflict_group": "", "geographic_context_json": "",
                    "evidence_fragment_ids": [fragment["fragment_id"]],
                })
        return {"observations": observations}

    def coordinator():
        return CollectionCoordinator(ResearchApplication(
            tmp_path / "table-workspace", extraction_backend=MockReasoningBackend(extract),
            allow_unregistered_experimental=True,
        ))

    started = coordinator().start(
        package, _task().model_copy(update={"objective": package.objective}),
        provider=_provider(corpus, tmp_path / "table-cache"),
        objective=DiscoveryObjective(scientific_need="Complete the research record.", terminology=(entity_type,)),
        collection_id="table-replay", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=6, max_follow_up_objectives=5,
                                max_reasoning_calls=6, max_tool_calls=0),
        max_rounds_per_call=1, table_as_search=True,
        row_quota=1 if follow_up == "supported" else None,
    )
    resumed = coordinator().resume("table-replay", provider=_provider(corpus, tmp_path / "table-cache"))

    assert started.state is CollectionRunState.PARTIALLY_COMPLETED
    assert resumed.rounds[1].queries[0] == f"{label} {second} official report"
    assert resumed.rounds[2].queries[0] == f"{label} {third.replace('_', ' ')} official report"
    table = resumed.rounds[-1].search_table
    assert table is not None
    (row,) = table.rows
    assert row.label == label
    assert row.entity_id == started.rounds[0].search_table.rows[0].entity_id
    cells = {cell.attribute_id: cell for cell in row.cells}
    assert cells[first].status == cells[third].status == "supported"
    assert len(cells[first].supporting_observation_ids) == (2 if follow_up == "repeated" else 1)
    assert resumed.rounds[1].table_progress is (follow_up == "supported")
    if follow_up == "wrong-entity":
        assert not resumed.rounds[1].observation_ids
    queries = [query for item in resumed.rounds for query in item.queries]
    assert len(set(queries)) == len(queries)
    if follow_up == "supported":
        assert cells[second].status == "supported"
        assert resumed.state is CollectionRunState.COMPLETED
        assert resumed.row_quota_progress.complete_rows == 1
        assert len(resumed.rounds) == 3
    else:
        assert cells[second].status == "insufficient" and cells[second].searched
        assert resumed.state is CollectionRunState.NO_NEW_INFORMATION
        assert not resumed.rounds[-1].table_progress


def test_name_only_source_creates_a_pending_row_and_searches_for_its_first_value(tmp_path):
    package = _package().model_copy(update={
        "coverage_objective": CoverageObjective(required_attributes=("nitrogen",)),
    })
    seed, report = ("https://official.synthetic/list", "https://official.synthetic/sample")
    corpus = tmp_path / "name-corpus.json"
    corpus.write_text(json.dumps({
        "searches": {
            "nitrogen official report": [{"uri": seed, "title": "Nitrogen monitoring sites"}],
            "Station 1 nitrogen official report": [{"uri": report, "title": "Station 1 nitrogen"}],
        },
        "documents": {
            seed: {"media_type": "text/plain", "content": "Station 1 is included in the regional inventory."},
            report: {"media_type": "text/plain", "content": "Station 1 Nitrogen 3 mg/L."},
        },
    }), encoding="utf-8")

    def extract(request):
        response = _backend(request)
        if not response["observations"]:
            response["observations"] = [{
                "observation_id": "pending", "entity_id": "tentative", "entity_type": "monitoring-station",
                "entity_label": "Station 1", "attribute_id": "nitrogen", "value_json": "null", "unit": "",
                "missing_reason": "The inventory only names the station.", "conflict_group": "",
                "geographic_context_json": "",
                "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
            }]
        return response

    app = ResearchApplication(tmp_path / "name-workspace", extraction_backend=MockReasoningBackend(extract),
                              allow_unregistered_experimental=True)
    result = CollectionCoordinator(app).start(
        package, _task(), provider=_provider(corpus, tmp_path / "name-cache"), objective=_objective(),
        collection_id="name-collection", approval=ExecutionApproval.EXPERIMENTAL, table_as_search=True,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=2, max_reasoning_calls=5, max_tool_calls=0),
    )
    assert result.state is CollectionRunState.COMPLETED
    first, follow_up = result.rounds
    assert first.table_progress and first.search_table.rows[0].cells[0].status == "insufficient"
    assert follow_up.search_table.rows[0].entity_id == first.search_table.rows[0].entity_id
    assert follow_up.search_table.rows[0].cells[0].status == "supported"


@pytest.mark.parametrize("quota, rounds, expected_state, count, stop_reason", (
    (1, 7, CollectionRunState.COMPLETED, 1, "row_quota_reached"),
    (2, 7, CollectionRunState.COMPLETED, 2, "row_quota_reached"),
    (3, 7, CollectionRunState.NO_NEW_INFORMATION, 2, "row_quota_search_exhausted"),
    (3, 1, CollectionRunState.BUDGET_EXHAUSTED, 1, "maximum_rounds_reached"),
    (3, 7, CollectionRunState.NO_NEW_INFORMATION, 1, "row_quota_scope_exhausted"),
))
def test_row_quota_broadens_discovery_and_counts_distinct_complete_rows(tmp_path, quota, rounds, expected_state, count, stop_reason):
    fixed_scope = stop_reason == "row_quota_scope_exhausted"
    package = _package().model_copy(update={
        "coverage_objective": CoverageObjective(required_attributes=("nitrogen",),
                                                required_entities=("station-1", "station-1") if fixed_scope else ()),
    })
    documents = {
        "seed": ("Station 1", "Station 1 Nitrogen 3 mg/L."),
        "repeat": ("Station 1", "A new report repeats Station 1 Nitrogen 3 mg/L."),
        "second": ("Station 2", "An inventory records Station 2 Nitrogen 3 mg/L."),
    }
    uri = "https://stations.example/"
    searches = {
        query: [{"uri": uri + key, "title": f"Nitrogen monitoring at {documents[key][0]}"}]
        for query, key in (("nitrogen official report", "seed"), ("nitrogen", "repeat"),
                           ("nitrogen inventory", "second"))
    }
    corpus = tmp_path / "quota-corpus.json"
    corpus.write_text(json.dumps({"searches": searches, "documents": {
        uri + key: {"media_type": "text/plain", "content": content}
        for key, (_, content) in documents.items()
    }}), encoding="utf-8")

    def extract(request):
        response = _backend(request)
        for item in response["observations"]:
            content = request.context["evidence_fragments"][0]["content"]
            item.update(entity_id="station-1" if fixed_scope else f"invented-{request.request_id}",
                        entity_label="Station 2" if "Station 2" in content else "Station 1")
        return response

    def coordinator():
        return CollectionCoordinator(ResearchApplication(
            tmp_path / "quota-workspace", extraction_backend=MockReasoningBackend(extract),
            allow_unregistered_experimental=True,
        ))

    run = coordinator().start(
        package, _task(), provider=_provider(corpus, tmp_path / "quota-cache"), objective=_objective(),
        collection_id="quota-replay", approval=ExecutionApproval.EXPERIMENTAL, table_as_search=True,
        row_quota=quota, max_rounds_per_call=1,
        budget=CollectionBudget(max_rounds=rounds, max_follow_up_objectives=6, max_reasoning_calls=7, max_tool_calls=0),
    )
    run = coordinator().resume("quota-replay", provider=_provider(corpus, tmp_path / "quota-cache"))
    assert run.state is expected_state
    assert run.row_quota_progress.model_dump() == {"target": quota, "complete_rows": count, "shortfall": quota - count}
    assert run.stop_reason == stop_reason
    assert [row.label for row in run.rounds[-1].search_table.rows] == ["Station 1", "Station 2"][:count]
    queries = [query for round in run.rounds for query in round.queries]
    assert len(queries) == len(set(queries))
    if count == 1:
        assert queries == ["nitrogen official report"]
    assert all("phosphorus" not in query for query in queries)
    assert all(not row.cells[1].required for row in run.rounds[-1].search_table.rows)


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
    assert package_content_digest(first.package_content) == first.package_digest
    assert "search_probe_policy" not in first.package_content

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


def _composed_monitoring_package() -> ProjectPackage:
    package = _package()
    return ProjectPackage.model_validate({
        **package.model_dump(),
        "required_capabilities": (*package.required_capabilities, "parquet_export"),
        "extensions": {
            "observation_handoff": {"version": "1.0", "datasets": {
                "measurements": {"attributes": ["nitrogen", "phosphorus"]},
            }},
            "artifact_workflow": {"version": "1.0", "inputs": {"measurements": "scientific_dataset"},
                "steps": [{"operation_id": "publish", "capability_id": "parquet_export", "bindings": {
                    "dataset": {"source": "input", "port": "measurements"},
                }}], "deliverables": {"measurements": {"source": "publish", "port": "dataset"}},
            },
        },
    })


@pytest.mark.parametrize("max_rounds", [1, 3])
def test_composed_collection_finalizes_only_after_collection_stops(tmp_path, max_rounds):
    from pyarrow import BufferReader, parquet

    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    coordinator = CollectionCoordinator(app)
    first = coordinator.start(
        _composed_monitoring_package(), _task(), provider=provider, objective=_objective(),
        collection_id="composed", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=max_rounds, max_follow_up_objectives=3,
                                max_reasoning_calls=6, max_tool_calls=0), max_rounds_per_call=1,
    )
    complete = max_rounds > 1
    if complete:
        assert first.state is CollectionRunState.PARTIALLY_COMPLETED
        assert first.artifact_run_id is None
        # An otherwise eligible observation from a separate run cannot enter the collection handoff.
        app.execute_local(_composed_monitoring_package(), _task(), (EvidenceInput(
            source_uri="https://official.synthetic/unrelated", media_type="text/plain",
            content=b"Station 1 reported Phosphorus 0.4 mg/L.",
        ),), run_id="unrelated", approval=ExecutionApproval.EXPERIMENTAL)
        app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                                  allow_unregistered_experimental=True)
        coordinator = CollectionCoordinator(app)
    result = coordinator.resume("composed", provider=provider)
    assert result.state is (CollectionRunState.COMPLETED if complete else CollectionRunState.BUDGET_EXHAUSTED)
    assert result.artifact_run_id == "composed-artifacts"
    assert result.artifact_finalization_error is None
    rounds = [item.workflow_run_id for item in result.rounds]
    assert all("artifact-review" not in app.workflow_store.get_run(run_id).operations for run_id in rounds)
    assert result == coordinator.resume("composed", provider=provider)
    assert provider.budget.requests == (4 if complete else 2)

    service = app.artifact_workflows
    artifact_run = app.workflow_store.get_run(result.artifact_run_id)
    assert artifact_run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert artifact_run.workflow.package_digest == result.package_digest
    assert artifact_run.workflow.task == result.task
    assert artifact_run.reasoning_calls == artifact_run.tool_calls == 0
    details = service.inspect(result.artifact_run_id)
    assert details["collection"]["complete"] is complete
    assert details["collection"]["stop_reason"] == result.stop_reason
    assert details["collection"]["round_workflow_run_ids"] == rounds
    transfer = artifact_run.operations["artifact-inputs"].output
    source_ids = {identifier for item in result.rounds for identifier in item.observation_ids}
    assert set(transfer["observation_ids"]) == source_ids
    assert set(transfer["source_observation_run_ids"].values()) == set(rounds)
    assert details["deliverables"]["measurements"]["input_ids"] == [transfer["artifacts"]["measurements"]]

    decision = ArtifactReview(accepted=True, actor="reviewer", rationale="Verified the synthetic source records.")
    for identifier in source_ids:
        app.review.accept(identifier, reviewer_id="reviewer", rationale="Verified the synthetic source.")
    if complete:
        service.review(result.artifact_run_id, decision=decision)
        content = service.export(result.artifact_run_id, "measurements")
        rows = parquet.read_table(BufferReader(content)).to_pylist()
        assert {row["attribute_id"] for row in rows} == {"nitrogen", "phosphorus"}
        assert {json.loads(row["evidence_json"])[0]["source_uri"] for row in rows} == {
            "https://official.synthetic/round-one", "https://official.synthetic/round-two",
        }
    else:
        assert details["collection"]["coverage_gaps"]
        assert transfer["row_counts"] == {"measurements": 1}
        with pytest.raises(ValueError, match="incomplete collection"):
            service.review(result.artifact_run_id, decision=decision)
        with pytest.raises(ValueError, match="accepted"):
            service.export(result.artifact_run_id, "measurements")


def test_collection_refs_persist_to_finalization_on_reopen(tmp_path):
    from hikari.application.artifact_runs import ArtifactResource

    package_document = _composed_monitoring_package().model_dump()
    extensions = package_document["extensions"]
    extensions["observation_handoff"]["reference_inputs"] = {"districts": "scientific_dataset"}
    graph = extensions["artifact_workflow"]
    graph["inputs"]["districts"] = "scientific_dataset"
    graph["steps"].insert(0, {
        "operation_id": "context", "capability_id": "dataset_integration",
        "configuration": {
            "operation": "left_join", "left_keys": ["entity_id"], "right_keys": ["entity_id"],
            "compatibility_basis": "Exact monitoring entity identity in the fixture.",
        },
        "bindings": {
            "left": {"source": "input", "port": "measurements"},
            "right": {"source": "input", "port": "districts"},
        },
    })
    graph["steps"][1]["bindings"]["dataset"] = {"source": "context", "port": "dataset"}
    package_document["required_capabilities"] = (*package_document["required_capabilities"], "dataset_integration")
    package = ProjectPackage.model_validate(package_document)
    workspace = tmp_path / "workspace"
    provider = _provider(_corpus(tmp_path / "corpus.json"), tmp_path / "cache")
    application = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                                      allow_unregistered_experimental=True)
    coordinator = CollectionCoordinator(application)
    first = coordinator.start(
        package, _task(), provider=provider, objective=_objective(), collection_id="with-references",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=6, max_tool_calls=0),
        max_rounds_per_call=1, artifact_resources={"districts": ArtifactResource(
            media_type="application/json", content=b'[{"entity_id":"station-1","district":"north"}]',
        )},
    )
    assert first.artifact_run_id is None
    assert first.reference_artifact_ids.keys() == {"districts"}
    application = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                                      allow_unregistered_experimental=True)
    stopped = CollectionCoordinator(application).resume(first.collection_id, provider=provider)
    assert stopped.artifact_finalization_error is None
    report = application.artifact_workflows.inspect(stopped.artifact_run_id)
    transfer = report["run"]["operations"]["artifact-inputs"]["output"]
    assert transfer["reference_artifact_ids"] == first.reference_artifact_ids
    assert transfer["row_counts"] == {"measurements": 2}
    run = application.workflow_store.get_run(stopped.artifact_run_id)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT


def test_collection_resumes_an_interrupted_artifact_tail_without_rediscovery(tmp_path, monkeypatch):
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    coordinator = CollectionCoordinator(app)
    start_workflow = app.runtime.start

    def interrupt_after_materialization(workflow, *, run_id, max_operations=None):
        if run_id == "interrupted-artifacts":
            start_workflow(workflow, run_id=run_id, max_operations=1)
            raise KeyboardInterrupt
        return start_workflow(workflow, run_id=run_id, max_operations=max_operations)

    monkeypatch.setattr(app.runtime, "start", interrupt_after_materialization)
    with pytest.raises(KeyboardInterrupt):
        coordinator.start(
            _composed_monitoring_package(), _task(), provider=provider, objective=_objective(),
            collection_id="interrupted", approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3,
                                    max_reasoning_calls=6, max_tool_calls=0),
        )

    checkpoint = coordinator.store.get("interrupted")
    assert checkpoint.state is CollectionRunState.COMPLETED
    assert checkpoint.artifact_run_id is None
    assert provider.budget.requests == 4
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend({}),
                              allow_unregistered_experimental=True)
    resumed = CollectionCoordinator(app).resume("interrupted")
    assert resumed.artifact_run_id == "interrupted-artifacts"
    assert resumed.rounds == checkpoint.rounds
    assert provider.budget.requests == 4
    run = app.workflow_store.get_run(resumed.artifact_run_id)
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert run.operations["artifact-inputs"].attempts == 1
    assert run.operations["publish"].attempts == 1


def test_composed_collection_keeps_the_reviewed_complete_row_quota(tmp_path):
    corpus = _corpus(tmp_path / "corpus.json")
    payload = json.loads(corpus.read_text(encoding="utf-8"))
    payload["documents"]["https://official.synthetic/round-one"]["content"] += " Station 1 Phosphorus 0.4 mg/L."
    corpus.write_text(json.dumps(payload), encoding="utf-8")
    draft = _composed_monitoring_package()
    package = ProjectPackage.model_validate({
        **draft.model_dump(),
        "required_capabilities": (*draft.required_capabilities, "information_discovery", "information_acquisition"),
        "collection_policy": CompleteRowCollectionPolicy(max_rounds=2, max_requests=6),
    })
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    result = CollectionCoordinator(app).start(
        package, _task(), provider=provider, objective=_objective(), row_quota=1,
        collection_id="reviewed-quota", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=3, max_reasoning_calls=6,
                                max_tool_calls=0, max_acquisition_requests=6),
    )
    assert result.state is CollectionRunState.COMPLETED
    assert result.stop_reason == "row_quota_reached"
    assert provider.budget.requests == 2
    assert result.artifact_run_id is not None, result.artifact_finalization_error
    details = app.artifact_workflows.inspect(result.artifact_run_id)
    assert details["collection"]["complete"] is True
    assert details["collection"]["row_quota_progress"] == {"target": 1, "complete_rows": 1, "shortfall": 0}


def test_collection_cli_reviews_the_round_and_finalization_graphs(tmp_path, capsys):
    from hikari.cli import main

    package = _composed_monitoring_package()
    graph = package.extensions["artifact_workflow"]
    capability = "scientific_record_assembly"
    graph["steps"][0]["bindings"]["dataset"] = {"source": "assemble", "port": "dataset"}
    graph["steps"].insert(0, {
        "operation_id": "assemble", "capability_id": capability,
        "bindings": {"observations": {"source": "input", "port": "measurements"}},
        "configuration": {"group_keys": ["reference_date"], "fields": {
            "nitrogen": {"attributes": ["nitrogen"], "unit": "milligram/liter"},
            "phosphorus": {"attributes": ["phosphorus"], "unit": "milligram/liter"},
        }},
    })
    graph["deliverables"]["assembly"] = {"source": "assemble", "port": "report"}
    package = package.model_copy(update={"required_capabilities": (*package.required_capabilities, capability)})
    package_path = tmp_path / "package.json"
    package_path.write_text(package.model_dump_json(), encoding="utf-8")
    task_path = tmp_path / "task.json"
    task_path.write_text(_task().model_dump_json(), encoding="utf-8")
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    package_args = ["--package", str(package_path), "--task", str(task_path)]
    assert main(["artifacts", "preview", *package_args, "--collection"]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["evidence_route"] == "collection"
    assert {item["operation_id"] for item in receipt["round_operations"]} >= {"evidence-extraction", "human-review"}
    assert [item["operation_id"] for item in receipt["operations"]] == [
        "artifact-inputs", "assemble", "publish", "artifact-review",
    ]

    assert main(["artifacts", "approve", *package_args, "--collection", "--workspace", str(workspace),
                 "--graph-digest", receipt["graph_digest"], "--actor", "reviewer",
                 "--rationale", "Reviewed both synthetic execution stages."]) == 0
    capsys.readouterr()
    args = ["--workspace", str(workspace)]

    def dated_backend(request):
        response = _backend(request)
        for item in response["observations"]:
            item["temporal_context_json"] = '{"reference_date":"2025-01-31"}'
        return response

    assert main(["run-collection", *package_args, *args, "--terminology", "nitrogen",
                 "--preferred-category", "institutional_report", "--collection-id", "cli-collection",
                 "--replay-corpus", str(corpus), "--max-rounds-per-call", "1"],
                reasoning_backend=MockReasoningBackend(dated_backend)) == 0
    paused = json.loads(capsys.readouterr().out)
    assert paused["collection_review_digest"] == receipt["graph_digest"]
    assert paused["state"] == "partially_completed"
    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend({}), lifecycle_registry=registry)
    different_provider = _provider(corpus, tmp_path / "unused-cache")
    different_provider.evidence_route = "codex-web"
    coordinator = CollectionCoordinator(app)
    with pytest.raises(ValueError, match="original acquisition route"):
        coordinator.resume("cli-collection", provider=different_provider)
    assert different_provider.budget.requests == 0
    checkpoint = coordinator.store.get("cli-collection")
    coordinator.store.save(checkpoint.model_copy(update={"collection_review_digest": "f" * 64}))
    provider = _provider(corpus, tmp_path / "unused-cache")
    with pytest.raises(ValueError, match="exact composed collection"):
        coordinator.resume("cli-collection", provider=provider)
    assert provider.budget.requests == 0
    coordinator.store.save(checkpoint)
    assert main(["resume-collection", *args, "--collection-id", "cli-collection", "--replay-corpus", str(corpus)],
                reasoning_backend=MockReasoningBackend(dated_backend)) == 0
    collection = json.loads(capsys.readouterr().out)
    assert collection["state"] == "completed"
    assert main(["artifacts", "status", *args, "--run-id", collection["artifact_run_id"]]) == 0
    inspection = json.loads(capsys.readouterr().out)
    assert inspection["collection"]["complete"] is True
    assert inspection["run"]["state"] == "requires_human_input"
    assert main(["resume-collection", *args, "--collection-id", "cli-collection"]) == 0
    assert json.loads(capsys.readouterr().out)["artifact_run_id"] == collection["artifact_run_id"]
    draft = inspection["deliverables"]["assembly"]
    scope = ArtifactScope(project_id=package.project_id, package_digest=collection["package_digest"],
                          task_id=_task().task_id, run_id=collection["artifact_run_id"])
    report = json.loads(app.artifact_workflows.store.read(draft["artifact_id"], scope=scope))
    assert report["complete_record_count"] == 1
    assert report["partial_record_count"] == 0


def test_composed_collection_reviews_geocoding_and_can_finalize_offline(tmp_path, capsys, monkeypatch):
    from hikari.cli import main

    composed = _composed_monitoring_package()
    package = ProjectPackage.model_validate({
        **composed.model_dump(),
        "required_capabilities": (*composed.required_capabilities, "geocoding"),
        "location_resolution_policy": _location_package().location_resolution_policy,
    })
    task = _task()
    package_path = tmp_path / "package.json"
    package_path.write_text(package.model_dump_json(), encoding="utf-8")
    task_path = tmp_path / "task.json"
    task_path.write_text(task.model_dump_json(), encoding="utf-8")
    workspace = tmp_path / "workspace"
    args = ["--package", str(package_path), "--task", str(task_path), "--collection"]
    assert main(["artifacts", "preview", *args]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert any(item["operation_id"] == "geocoding" for item in receipt["round_operations"])
    assert all(item["operation_id"] != "geocoding" for item in receipt["operations"])
    assert main(["artifacts", "approve", *args, "--workspace", str(workspace),
                 "--graph-digest", receipt["graph_digest"], "--actor", "reviewer",
                 "--rationale", "Reviewed both graphs with scoped location resolution."]) == 0
    capsys.readouterr()

    registry = PackageLifecycleRegistry(Database(workspace / "lifecycle.sqlite3"))
    offline = ResearchApplication(workspace, extraction_backend=MockReasoningBackend({}), lifecycle_registry=registry)
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    options = {
        "provider": provider, "objective": _objective(), "collection_id": "composed-location",
        "approval": ExecutionApproval.APPROVED,
        "budget": CollectionBudget(max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=6, max_tool_calls=3),
    }
    with pytest.raises(ValueError, match="authorized geocoding provider"):
        CollectionCoordinator(offline).start(package, task, **options)
    assert provider.budget.requests == 0

    geocoder = _RecordingGeocoder()
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_location_backend),
                              geocoding_provider=geocoder, lifecycle_registry=registry)

    def interrupt_finalization(_collection_id):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(app.artifact_workflows, "_finalize_collection", interrupt_finalization)
        with pytest.raises(KeyboardInterrupt):
            CollectionCoordinator(app).start(package, task, **options)
    assert geocoder.queries
    assert provider.budget.requests == 4

    completed = CollectionCoordinator(offline).resume("composed-location")
    assert completed.state is CollectionRunState.COMPLETED
    assert completed.collection_review_digest == receipt["graph_digest"]
    assert completed.artifact_finalization_error is None
    assert completed.artifact_run_id == "composed-location-artifacts"
    assert offline.workflow_store.get_run(completed.artifact_run_id).state is WorkflowState.REQUIRES_HUMAN_INPUT


@pytest.mark.parametrize("review_route", ["local", "fixed", "different-task", "codex-web", "codex-web-direct-http"])
def test_collection_cli_requires_review_of_the_exact_collection(tmp_path, capsys, review_route):
    from hikari.cli import main

    package_path = tmp_path / "package.json"
    package_path.write_text(_composed_monitoring_package().model_dump_json(), encoding="utf-8")
    task_path = tmp_path / "task.json"
    task_path.write_text(_task().model_dump_json(), encoding="utf-8")
    review_task = tmp_path / "review-task.json"
    task = _task().model_copy(update={"task_id": "different-task"}) if review_route == "different-task" else _task()
    review_task.write_text(task.model_dump_json(), encoding="utf-8")
    review_flags = {
        "local": [], "fixed": ["--fixed-evidence"], "different-task": ["--collection"],
    }.get(review_route, ["--collection", "--collection-evidence-route", review_route])
    review_args = ["--package", str(package_path), "--task", str(review_task), *review_flags]
    assert main(["artifacts", "preview", *review_args]) == 0
    receipt = json.loads(capsys.readouterr().out)
    if review_route.startswith("codex-web"):
        assert receipt["acquisition_route"] == review_route
    workspace = tmp_path / "workspace"
    assert main(["artifacts", "approve", *review_args, "--workspace", str(workspace),
                 "--graph-digest", receipt["graph_digest"], "--actor", "reviewer",
                 "--rationale", "Reviewed the declared synthetic graph."]) == 0
    capsys.readouterr()
    corpus = _corpus(tmp_path / "corpus.json")
    assert main(["run-collection", "--package", str(package_path), "--task", str(task_path),
                 "--workspace", str(workspace), "--terminology", "nitrogen", "--collection-id", "cli-collection",
                 "--replay-corpus", str(corpus)], reasoning_backend=MockReasoningBackend(_backend)) == 1
    assert "review the exact composed collection" in capsys.readouterr().err.lower()


@pytest.mark.parametrize("reject_after_acceptance", [False, True])
def test_rejected_unprojected_coverage_support_keeps_the_collection_artifact_draft(tmp_path, reject_after_acceptance):
    package = _composed_monitoring_package()
    package.extensions["observation_handoff"]["datasets"]["measurements"]["attributes"] = ["nitrogen"]
    corpus = _corpus(tmp_path / "corpus.json")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    result = CollectionCoordinator(app).start(
        package, _task(), provider=_provider(corpus, tmp_path / "cache"), objective=_objective(),
        collection_id="coverage-review", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=6, max_tool_calls=0),
    )
    service = app.artifact_workflows
    run_id = result.artifact_run_id
    assert service.inspect(run_id)["collection"]["complete"] is True
    ids = {item.attribute_id: item.observation_id for item in app.observations()}
    app.review.accept(ids["nitrogen"], reviewer_id="reviewer", rationale="Measured nitrogen.")
    decision = ArtifactReview(accepted=True, actor="reviewer", rationale="Reviewed the synthetic artifact.")
    if reject_after_acceptance:
        service.review(run_id, decision=decision)
        assert service.export(run_id, "measurements")
    app.review.reject(ids["phosphorus"], reviewer_id="reviewer", rationale="Phosphorus evidence was incorrect.")
    with pytest.raises(ValueError, match="collection coverage"):
        if reject_after_acceptance:
            service.export(run_id, "measurements")
        else:
            service.review(run_id, decision=decision)
    details = service.inspect(run_id)
    assert details["collection"]["complete"] is False
    assert any(gap["attribute_id"] == "phosphorus" for gap in details["collection"]["coverage_gaps"])
    assert "measurements" in details["deliverables"]


def test_collection_resumes_a_saved_satisfied_round_at_the_round_limit(tmp_path, monkeypatch):
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    coordinator = CollectionCoordinator(app)
    stop = coordinator._stop

    def interrupt_on_completion(run, state, reason, *, error=None):
        if state is CollectionRunState.COMPLETED:
            raise KeyboardInterrupt
        return stop(run, state, reason, error=error)

    monkeypatch.setattr(coordinator, "_stop", interrupt_on_completion)
    with pytest.raises(KeyboardInterrupt):
        coordinator.start(
            _composed_monitoring_package(), _task(), provider=provider, objective=_objective(),
            collection_id="saved-final-round", approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=3, max_reasoning_calls=6, max_tool_calls=0),
        )
    interrupted = coordinator.store.get("saved-final-round")
    assert interrupted.state is CollectionRunState.RUNNING
    assert interrupted.rounds[-1].coverage_report.satisfied
    result = CollectionCoordinator(app).resume("saved-final-round", provider=provider)
    assert result.state is CollectionRunState.COMPLETED
    assert result.stop_reason == "objective_satisfied"
    assert result.rounds == interrupted.rounds
    assert app.artifact_workflows.inspect(result.artifact_run_id)["collection"]["complete"] is True
    assert provider.budget.requests == 4


@pytest.mark.parametrize("collection_round", [False, True])
def test_automatic_observation_tail_rejects_accepted_only_record_assembly(collection_round):
    from hikari.compiler.compiler import ProjectExecutionCompiler
    from hikari.core.capability_registry import default_capability_registry

    package = _composed_monitoring_package()
    graph = package.extensions["artifact_workflow"]
    capability = "scientific_record_assembly"
    graph["steps"] = [{
        "operation_id": "assemble", "capability_id": capability,
        "bindings": {"observations": {"source": "input", "port": "measurements"}},
        "configuration": {"group_keys": [], "fields": {"nitrogen": {"attributes": ["nitrogen"]}}, "accepted_only": True},
    }]
    graph["deliverables"]["measurements"] = {"source": "assemble", "port": "dataset"}
    package = package.model_copy(update={"required_capabilities": (*package.required_capabilities[:-1], capability)})
    result = ProjectExecutionCompiler(default_capability_registry()).compile(
        package, _task(), approval=ExecutionApproval.EXPERIMENTAL, collection_round=collection_round,
    )
    assert result.workflow is None
    assert any("accepted_only" in message for message in result.report.errors)
    standalone = package.model_copy(update={
        "extensions": {"artifact_workflow": graph}, "workflow": {}, "coverage_objective": None,
        "validation_policy": None, "required_capabilities": (capability,),
    })
    result = ProjectExecutionCompiler(default_capability_registry()).compile(standalone, _task(),
                                                                             approval=ExecutionApproval.EXPERIMENTAL)
    assert result.workflow is not None


def test_guided_collection_keeps_scientific_objective_during_gap_follow_up(tmp_path):
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    task = _task()
    package = _package().model_copy(update={
        "objective": task.objective,
        "extensions": {"scientific_intent": {"evidence_modes": ["replay"]}},
    })
    backend = MockReasoningBackend(_backend)
    app = ResearchApplication(
        tmp_path / "guided", extraction_backend=backend, allow_unregistered_experimental=True,
    )
    result = CollectionCoordinator(app).start(
        package, task, provider=provider,
        objective=_objective().model_copy(update={"scientific_need": task.objective}),
        collection_id="guided-multi-round", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3,
                                max_reasoning_calls=6, max_tool_calls=0),
    )
    assert result.state is CollectionRunState.COMPLETED
    assert result.acquisition_requests == provider.budget.requests == 4
    assert len(result.rounds) == 2
    assert result.rounds[1].objective.scientific_need != task.objective
    assert result.rounds[1].queries == ("nitrogen phosphorus station-1 official report",)
    for item in result.rounds:
        run = app.workflow_store.get_run(item.workflow_run_id)
        assert run.workflow.task.objective == task.objective


def test_collection_records_provider_attempts_when_workflow_cannot_start(tmp_path):
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(
        tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    task = _task().model_copy(update={"parameters": {"unknown_parameter": True}})
    result = CollectionCoordinator(app).start(
        _package(), task, provider=provider, objective=_objective(),
        collection_id="failed-after-retrieval", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=1,
                                max_reasoning_calls=4, max_tool_calls=0),
    )
    assert result.state is CollectionRunState.FAILED
    assert result.stop_reason == "workflow_failure"
    assert result.acquisition_requests == provider.budget.requests == 2
    assert result.acquisition_results == provider.budget.results == 1
    assert result.acquisition_bytes == provider.budget.bytes > 0
    assert CollectionCoordinator(app).store.get(result.collection_id) == result


def test_repeat_of_same_evidence_and_observation_does_not_add_coverage(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    payload = json.loads(corpus.read_text(encoding="utf-8"))
    documents = payload["documents"]
    documents["https://official.synthetic/round-two"] = documents["https://official.synthetic/round-one"]
    corpus.write_text(json.dumps(payload), encoding="utf-8")
    app = ResearchApplication(
        tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    result = CollectionCoordinator(app).start(
        _package(), _task(), provider=_provider(corpus, tmp_path / "cache"),
        objective=_objective(), collection_id="repeated-evidence",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=3,
                                max_reasoning_calls=6, max_tool_calls=0),
    )
    assert result.state is CollectionRunState.NO_NEW_INFORMATION
    assert len(result.rounds) == 2
    assert result.rounds[-1].coverage_report.draft_supported_observations == 1
    assert result.rounds[-1].coverage_report.redundant_source_count == 1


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


def test_collection_reloads_probe_history_and_skips_the_completed_query(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    payload = json.loads(corpus.read_text(encoding="utf-8"))
    (first_candidate,) = payload["searches"]["nitrogen official report"]
    follow_up_candidates = payload["searches"][
        "nitrogen phosphorus station-1 official report"
    ]
    payload["searches"]["north archive"] = [first_candidate, *follow_up_candidates]
    follow_up_candidates.insert(0, first_candidate)
    follow_up_candidates.append(
        {"uri": "https://official.synthetic/noise", "title": "Unrelated material"}
    )
    corpus.write_text(json.dumps(payload), encoding="utf-8")
    workspace = tmp_path / "workspace"
    provider = _provider(corpus, tmp_path / "cache")
    policy = SearchProbePolicy(
        query_templates=("{geography} archive", "{terminology} official report")
    )
    package = _probe_package(policy)
    first_application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    first = CollectionCoordinator(first_application).start(
        package,
        _task(),
        provider=provider,
        objective=_objective().model_copy(
            update={"geographic_constraints": ("north",), "max_queries": 1}
        ),
        collection_id="collection-probe-history",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=0,
            max_acquisition_results=4,
        ),
        max_rounds_per_call=1,
    )
    assert first.state is CollectionRunState.PARTIALLY_COMPLETED
    assert first.rounds[0].search_probes[0].query == "north archive"
    assert first.rounds[0].search_probes[0].outcome == "relevant_candidates"

    reopened_application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(reopened_application)
    assert coordinator.store.get(first.collection_id).rounds == first.rounds
    completed = coordinator.resume(
        first.collection_id,
        provider=_provider(corpus, tmp_path / "cache"),
    )

    assert completed.state is CollectionRunState.COMPLETED
    assert completed.acquisition_results == 4
    assert completed.rounds[1].queries == (
        "nitrogen phosphorus station-1 official report",
    )
    assert completed.rounds[1].search_probes[0].new_candidate_uris == (
        "https://official.synthetic/round-two",
    )
    assert completed.rounds[1].search_probes[0].duplicate_uris == (
        "https://official.synthetic/round-one",
    )
    assert completed.rounds[1].acquired_source_uris == (
        "https://official.synthetic/round-two",
    )
    assert [
        event.request_parameters["query"]
        for event in provider.cache.events()
        if event.operation == "search"
    ] == ["north archive", "nitrogen phosphorus station-1 official report"]
    assert [
        event.request_parameters["uri"]
        for event in provider.cache.events()
        if event.operation == "retrieve"
    ] == ["https://official.synthetic/round-one", "https://official.synthetic/round-two"]


def test_collection_records_probes_even_when_no_evidence_is_selected(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    application = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(application)
    policy = SearchProbePolicy(query_templates=("{terminology} archive",))
    package = _probe_package(policy)

    result = coordinator.start(
        package,
        _task(),
        provider=_provider(corpus, tmp_path / "cache"),
        objective=_objective(),
        collection_id="collection-empty-probes",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
    )

    assert result.state is CollectionRunState.NO_NEW_INFORMATION
    assert result.acquisition_requests == 1
    assert result.rounds[0].workflow_state is WorkflowState.SKIPPED
    assert result.rounds[0].search_probes[0].outcome == "empty"
    assert not result.rounds[0].acquired_source_uris
    assert coordinator.store.get(result.collection_id) == result


def test_collection_resumes_untried_variants_of_an_unproductive_objective(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    workspace = tmp_path / "workspace"
    package = _probe_package(
        SearchProbePolicy(
            query_templates=("{terminology} archive", "{terminology} official report")
        )
    )
    application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    first = CollectionCoordinator(application).start(
        package,
        _task(),
        provider=provider,
        objective=_objective().model_copy(update={"max_queries": 1}),
        collection_id="collection-untried-probes",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2,
            max_follow_up_objectives=0,
            max_reasoning_calls=6,
            max_tool_calls=0,
        ),
        max_rounds_per_call=1,
    )
    assert first.state is CollectionRunState.PARTIALLY_COMPLETED
    assert first.rounds[0].workflow_run_id is None

    reopened = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    result = CollectionCoordinator(reopened).resume(
        first.collection_id, provider=provider
    )

    assert result.rounds[1].objective == result.rounds[0].objective
    assert result.rounds[1].queries == ("nitrogen official report",)
    assert result.rounds[1].acquired_source_uris == (
        "https://official.synthetic/round-one",
    )
    assert result.follow_up_objectives_used == 0


@pytest.mark.parametrize("tool_budget", (0, 1))
def test_collection_limits_location_lookups_across_rounds(
    tmp_path: Path, tool_budget: int
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    geocoder = _RecordingGeocoder()
    app = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend(_location_backend),
        geocoding_provider=geocoder,
        allow_unregistered_experimental=True,
    )
    run = CollectionCoordinator(app).start(
        _location_package(),
        _task(),
        provider=provider,
        objective=_objective(),
        collection_id="collection-location-budget",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=tool_budget,
        ),
    )

    assert run.state is CollectionRunState.BUDGET_EXHAUSTED
    assert run.tool_calls == len(geocoder.queries) == tool_budget
    assert len(run.rounds) == tool_budget
    assert provider.budget.requests == 2 * tool_budget


def test_collection_can_resume_after_geocoding_provider_is_reauthorized(
    tmp_path: Path,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    provider = _provider(corpus, tmp_path / "cache")
    workspace = tmp_path / "workspace"
    geocoder = _RecordingGeocoder()
    unauthorized = CollectionCoordinator(
        ResearchApplication(
            workspace,
            extraction_backend=MockReasoningBackend(_location_backend),
            allow_unregistered_experimental=True,
        )
    )
    authorized = CollectionCoordinator(
        ResearchApplication(
            workspace,
            extraction_backend=MockReasoningBackend(_location_backend),
            geocoding_provider=geocoder,
            allow_unregistered_experimental=True,
        )
    )
    start_options = {
        "provider": provider,
        "objective": _objective(),
        "collection_id": "collection-location-authorization",
        "approval": ExecutionApproval.EXPERIMENTAL,
        "budget": CollectionBudget(
            max_rounds=3,
            max_follow_up_objectives=3,
            max_reasoning_calls=6,
            max_tool_calls=3,
        ),
        "max_rounds_per_call": 1,
    }

    with pytest.raises(ValueError, match="authorized geocoding provider"):
        unauthorized.start(_location_package(), _task(), **start_options)
    with pytest.raises(KeyError):
        unauthorized.store.get("collection-location-authorization")
    assert provider.budget.requests == 0

    first = authorized.start(_location_package(), _task(), **start_options)
    assert first.state is CollectionRunState.PARTIALLY_COMPLETED
    with pytest.raises(ValueError, match="authorized geocoding provider"):
        unauthorized.resume(first.collection_id, provider=provider)
    assert unauthorized.store.get(first.collection_id) == first
    assert provider.budget.requests == 2

    final = authorized.resume(first.collection_id, provider=provider)
    assert final.state is CollectionRunState.COMPLETED


@pytest.mark.parametrize("failure_operation", ("search", "retrieve"))
def test_probe_collection_records_work_before_a_provider_failure(
    tmp_path: Path, failure_operation: str,
) -> None:
    class SecondSearchFails(ReplayAcquisitionProvider):
        def search(self, request: SearchRequest) -> SearchResponse:
            if request.query == "nitrogen archive":
                self.budget.begin_request()
                raise AcquisitionProviderError("Synthetic search failure")
            return super().search(request)

    corpus = _corpus(tmp_path / "corpus.json")
    if failure_operation == "search":
        provider = SecondSearchFails(
            corpus,
            cache_root=tmp_path / "cache",
            budget=AcquisitionBudget(max_requests=12, max_results=12, max_bytes=100_000),
        )
    else:
        provider = _provider(corpus, tmp_path / "cache")
        provider.fixture["errors"] = {
            "https://official.synthetic/round-one": "Synthetic retrieval failure"
        }
    app = ResearchApplication(
        tmp_path / "workspace",
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    coordinator = CollectionCoordinator(app)
    run = coordinator.start(
        _probe_package(SearchProbePolicy(
            query_templates=("{terminology} official report", "{terminology} archive"),
        )),
        _task(),
        provider=provider,
        objective=_objective(),
        collection_id="collection-probe-failure",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2, max_follow_up_objectives=2, max_reasoning_calls=3, max_tool_calls=0,
        ),
    )

    assert run.state is CollectionRunState.FAILED
    assert run.stop_reason == "acquisition_provider_failure"
    (record,) = run.rounds
    assert record.workflow_run_id is None
    assert record.search_probes[0].outcome == "relevant_candidates"
    assert record.search_probes[1].outcome == (
        "provider_failure" if failure_operation == "search" else "empty"
    )
    assert record.acquisition_requests == run.acquisition_requests == (
        2 if failure_operation == "search" else 3
    )
    assert record.acquisition_results == run.acquisition_results == 1
    assert record.acquired_source_uris == ()
    assert coordinator.store.get(run.collection_id) == run


@pytest.mark.parametrize("use_probes", (False, True))
def test_collection_reopen_enforces_remaining_byte_budget(tmp_path: Path, use_probes: bool) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    contents = json.loads(corpus.read_text(encoding="utf-8"))["documents"]
    first_bytes = len(contents["https://official.synthetic/round-one"]["content"].encode())
    second_bytes = len(contents["https://official.synthetic/round-two"]["content"].encode())
    workspace = tmp_path / "workspace"
    application = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    first = CollectionCoordinator(application).start(
        (_probe_package(SearchProbePolicy(query_templates=("{terminology} official report",)))
         if use_probes else _package()),
        _task(),
        provider=_provider(corpus, tmp_path / "cache"),
        objective=_objective(),
        collection_id="collection-probe-bytes",
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2,
            max_follow_up_objectives=2,
            max_reasoning_calls=4,
            max_tool_calls=0,
            max_acquisition_bytes=first_bytes + second_bytes - 1,
        ),
        max_rounds_per_call=1,
    )
    assert first.state is CollectionRunState.PARTIALLY_COMPLETED

    reopened = ResearchApplication(
        workspace,
        extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    provider = _provider(corpus, tmp_path / "cache")
    stopped = CollectionCoordinator(reopened).resume(first.collection_id, provider=provider)

    assert stopped.state is CollectionRunState.BUDGET_EXHAUSTED
    assert stopped.stop_reason == "acquisition_budget_exhausted"
    assert stopped.acquisition_bytes == first_bytes
    assert stopped.acquisition_requests == 4
    record = stopped.rounds[1]
    assert record.search_probes[0].outcome == "relevant_candidates"
    assert record.workflow_run_id is None
    assert record.acquired_source_uris == ()
    assert provider.budget.bytes == 0


def test_collection_clips_request_and_result_budgets_without_probes(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    payload = json.loads(corpus.read_text(encoding="utf-8"))
    for index in range(3):
        uri = f"https://official.synthetic/other-{index}"
        payload["searches"]["nitrogen official report"].append({"uri": uri, "title": "Nitrogen source"})
        payload["documents"][uri] = {"media_type": "text/plain", "content": "Nitrogen data."}
    corpus.write_text(json.dumps(payload), encoding="utf-8")
    provider = _provider(corpus, tmp_path / "cache")
    app = ResearchApplication(
        tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )
    run = CollectionCoordinator(app).start(
        _package(), _task(), provider=provider,
        objective=_objective().model_copy(update={"max_selected_sources": 4}),
        collection_id="default-discovery-budget", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2, max_follow_up_objectives=3, max_reasoning_calls=4, max_tool_calls=0,
            max_acquisition_requests=2, max_acquisition_results=1,
        ),
    )
    assert run.acquisition_requests == provider.budget.requests == 2
    assert run.acquisition_results == provider.budget.results == 1


def test_collection_reasoning_budget_limits_semantic_calls_without_geocoding(tmp_path: Path) -> None:
    requests = []

    def reason(request: ReasoningRequest) -> dict[str, object]:
        requests.append(request.request_id)
        if request.request_id.startswith("semantic-validation-"):
            return {"supported": True, "outcome": "supported", "reasons": ["Mock support."],
                    "qualifiers_preserved": True, "misleading": False}
        return _backend(request)

    package = _package()
    package = package.model_copy(update={"validation_policy": package.validation_policy.model_copy(
        update={"semantic_validation_required": True}
    )})
    provider = _provider(_corpus(tmp_path / "corpus.json"), tmp_path / "cache")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend(reason),
                              allow_unregistered_experimental=True)
    run = CollectionCoordinator(app).start(
        package, _task(), provider=provider, objective=_objective(),
        collection_id="limited-semantic-budget", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=3, max_follow_up_objectives=3, max_reasoning_calls=1, max_tool_calls=0,
        ),
    )
    assert run.reasoning_calls == len(requests) == 1
    (observation,) = app.observations()
    (validation,) = app.repository.validations_for(observation.observation_id)
    assert validation.scientific_outcome == "requires_human_review"


class _SimulatedProcessInterruption(BaseException):
    pass


def test_collection_interruption_before_acquisition_completion_keeps_debit(tmp_path: Path) -> None:
    class InterruptedProvider(ReplayAcquisitionProvider):
        def search(self, request: SearchRequest) -> SearchResponse:
            self.budget.begin_request("search")
            raise _SimulatedProcessInterruption

    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    provisioned = AcquisitionBudget(max_requests=8, max_results=10, max_bytes=100_000)
    with pytest.raises(_SimulatedProcessInterruption):
        CollectionCoordinator(app).start(
            _package(), _task(),
            provider=InterruptedProvider(corpus, cache_root=tmp_path / "cache", budget=provisioned),
            objective=_objective(), collection_id="interrupted-acquisition",
            approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                    max_reasoning_calls=3, max_tool_calls=0,
                                    max_acquisition_requests=2),
        )
    provider = _provider(corpus, tmp_path / "new-cache")
    stopped = CollectionCoordinator(app).resume("interrupted-acquisition", provider=provider)
    assert stopped.state is CollectionRunState.BUDGET_EXHAUSTED
    assert stopped.acquisition_requests == stopped.search_requests == 1
    assert stopped.retrieval_requests == provider.budget.requests == 0


def test_interrupted_collection_recovers_the_archived_round_without_retrieval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    execute_local = app.execute_local

    def interrupt_after_archiving(*args, **kwargs):
        execute_local(*args, **{**kwargs, "max_operations": 1})
        raise _SimulatedProcessInterruption

    monkeypatch.setattr(app, "execute_local", interrupt_after_archiving)
    with pytest.raises(_SimulatedProcessInterruption):
        CollectionCoordinator(app).start(
            _package(), _task(), provider=_provider(corpus, tmp_path / "cache"),
            objective=_objective(), collection_id="interrupted-archived-round",
            approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                    max_reasoning_calls=3, max_tool_calls=0,
                                    max_acquisition_requests=2),
        )
    provider = _provider(corpus, tmp_path / "reopened-cache")
    reopened = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                                   allow_unregistered_experimental=True)
    stopped = CollectionCoordinator(reopened).resume("interrupted-archived-round", provider=provider)
    (round_record,) = stopped.rounds
    assert round_record.workflow_run_id == "interrupted-archived-round-round-1"
    assert stopped.acquisition_requests == 2
    assert stopped.search_requests == stopped.retrieval_requests == stopped.reasoning_calls == 1
    assert provider.budget.requests == 0
    assert len(reopened.observations()) == 1


def test_interrupted_collection_rejects_an_unrelated_workflow_with_its_round_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)
    original_local = app.execute_local

    def interrupt_before_archiving(*args, **kwargs):
        raise _SimulatedProcessInterruption

    monkeypatch.setattr(app, "execute_local", interrupt_before_archiving)
    coordinator = CollectionCoordinator(app)
    with pytest.raises(_SimulatedProcessInterruption):
        coordinator.start(
            _package(), _task(), provider=_provider(corpus, tmp_path / "cache"), objective=_objective(),
            collection_id="archive-collision", approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                    max_reasoning_calls=3, max_tool_calls=0),
        )
    original_local(
        _package(), _task().model_copy(update={"task_id": "unrelated-task"}),
        (EvidenceInput(source_uri="local:unrelated", media_type="text/plain",
                       content=b"Station 1 reported Nitrogen 3 mg/L."),),
        run_id="archive-collision-round-1", approval=ExecutionApproval.EXPERIMENTAL,
    )
    provider = _provider(corpus, tmp_path / "reopened-cache")
    stopped = coordinator.resume("archive-collision", provider=provider)
    assert stopped.state is CollectionRunState.FAILED
    assert not stopped.rounds
    assert stopped.acquisition_requests == 2 and provider.budget.requests == 0


def test_collection_recovers_retrieved_bytes_before_workflow_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    workspace = tmp_path / "workspace"
    app = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                              allow_unregistered_experimental=True)

    def interrupt_before_archiving(*args, **kwargs):
        raise _SimulatedProcessInterruption

    monkeypatch.setattr(app, "execute_local", interrupt_before_archiving)
    with pytest.raises(_SimulatedProcessInterruption):
        CollectionCoordinator(app).start(
            _package(), _task(), provider=_provider(corpus, tmp_path / "cache"), objective=_objective(),
            collection_id="staged-retrieval", approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                    max_reasoning_calls=3, max_tool_calls=0, max_acquisition_requests=2),
        )
    reopened = ResearchApplication(workspace, extraction_backend=MockReasoningBackend(_backend),
                                   allow_unregistered_experimental=True)
    provider = _provider(corpus, tmp_path / "empty-cache")
    run = CollectionCoordinator(reopened).resume("staged-retrieval", provider=provider)
    assert len(run.rounds) == 1
    assert run.acquisition_requests == 2 and provider.budget.requests == 0
    assert {obs.attribute_id for obs in reopened.observations()} == {"nitrogen"}


def test_failed_workflow_keeps_acquisition_and_reasoning_attempts(tmp_path: Path) -> None:
    provider = _provider(_corpus(tmp_path / "corpus.json"), tmp_path / "cache")
    app = ResearchApplication(tmp_path / "workspace", extraction_backend=MockReasoningBackend({}),
                              allow_unregistered_experimental=True)
    coordinator = CollectionCoordinator(app)
    run = coordinator.start(
        _package(), _task(), provider=provider, objective=_objective(),
        collection_id="failed-reasoning-attempt", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                max_reasoning_calls=1, max_tool_calls=0),
    )
    assert run.state is CollectionRunState.FAILED
    assert run.stop_reason == "workflow_failure"
    assert run.reasoning_calls == run.search_requests == run.retrieval_requests == 1
    assert run.acquisition_requests == 2
    assert coordinator.resume(run.collection_id, provider=provider) == run


def test_collection_resume_preserves_completed_validation_and_charges_interrupted_call(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path / "corpus.json")
    payload = json.loads(corpus.read_text(encoding="utf-8"))
    payload["documents"]["https://official.synthetic/round-one"]["content"] += " Phosphorus 0.4 mg/L."
    corpus.write_text(json.dumps(payload), encoding="utf-8")
    package = _package()
    assert package.validation_policy is not None
    package = package.model_copy(update={"validation_policy": package.validation_policy.model_copy(
        update={"semantic_validation_required": True}
    )})
    attempted = []

    def reason(request: ReasoningRequest) -> dict[str, object]:
        attempted.append(request.request_id)
        if not request.request_id.startswith("semantic-validation-"):
            return _backend(request)
        if len(attempted) == 3:
            raise _SimulatedProcessInterruption
        return {
            "supported": True, "outcome": "supported", "reasons": ["Mock support."],
            "qualifiers_preserved": True, "misleading": False,
        }

    workspace = tmp_path / "workspace"
    backend = MockReasoningBackend(reason)
    initial = ResearchApplication(workspace, extraction_backend=backend, allow_unregistered_experimental=True)
    with pytest.raises(_SimulatedProcessInterruption):
        CollectionCoordinator(initial).start(
            package, _task(), provider=_provider(corpus, tmp_path / "cache"),
            objective=_objective(), collection_id="interrupted-validation",
            approval=ExecutionApproval.EXPERIMENTAL,
            budget=CollectionBudget(max_rounds=2, max_follow_up_objectives=2,
                                    max_reasoning_calls=3, max_tool_calls=0),
        )
    reopened = ResearchApplication(workspace, extraction_backend=backend, allow_unregistered_experimental=True)
    provider = _provider(corpus, tmp_path / "reopened-cache")
    completed = CollectionCoordinator(reopened).resume("interrupted-validation", provider=provider)
    assert completed.reasoning_calls == len(attempted) == 3
    assert completed.acquisition_requests == 2
    assert provider.budget.requests == 0
    verdicts = {
        item.attribute_id: tuple(record.scientific_outcome for record in reopened.repository.validations_for(item.observation_id))
        for item in reopened.observations()
    }
    assert verdicts == {"nitrogen": ("supported_draft",), "phosphorus": ("requires_human_review",)}


def test_collection_resumes_with_one_targeted_retrieval_of_unresolved_public_field(tmp_path):
    import subprocess

    from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
    from hikari.acquisition.models import PublicRetrievalIntent

    uri = "https://official.synthetic/annual-nutrient-table"
    calls = []

    def run_web(args, input_text, timeout_seconds):
        request = json.loads(input_text)
        calls.append(request)
        if request["operation"] == "search":
            payload = {"candidates": [{
                "uri": uri, "title": "Nitrogen and Phosphorus annual table", "snippet": "",
                "source_category": "institutional_report", "citation_text": "Annual report",
            }]}
        else:
            focused = request["intent"]["unresolved_attributes"] == ["phosphorus"]
            payload = {
                "uri": uri, "title": "Annual nutrient table", "media_type": "text/plain",
                "completeness": "partial", "citations": [], "field_findings": [],
                "content": "Station 1 Phosphorus 0.4 mg/L." if focused else "Station 1 Nitrogen 3 mg/L.",
            }
        output_path = Path(args[args.index("--output-last-message") + 1])
        output_path.write_text(json.dumps(payload), encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, '{"type":"turn.completed"}', "")

    def provider():
        return CodexWebSearchProvider(
            CodexWebConfig(external_transfer_authorized=True, allowed_domains=("official.synthetic",)),
            cache_root=tmp_path / "cache",
            budget=AcquisitionBudget(max_requests=3, max_results=1, max_bytes=1000),
            runner=run_web,
        )

    def coordinator():
        return CollectionCoordinator(ResearchApplication(
            tmp_path / "research", extraction_backend=MockReasoningBackend(_backend),
            allow_unregistered_experimental=True,
        ))

    package = _probe_package(SearchProbePolicy(query_templates=("{terminology}",)))
    objective = _objective().model_copy(update={"public_retrieval_intent": PublicRetrievalIntent(
        objective="Collect reported station nutrients from the annual monitoring table.",
        required_attributes=("nitrogen", "phosphorus"), sections=("Annual nutrient table",),
        representation="table",
    )})
    started = coordinator().start(
        package, _task(), provider=provider(), objective=objective,
        collection_id="targeted-public-retrieval", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=3, max_follow_up_objectives=2, max_reasoning_calls=6,
                                max_tool_calls=0, max_acquisition_requests=3, max_acquisition_results=1),
        max_rounds_per_call=1,
    )

    assert started.state is CollectionRunState.PARTIALLY_COMPLETED
    resumed = coordinator().resume(started.collection_id, provider=provider())
    assert resumed.state is CollectionRunState.COMPLETED
    assert calls[-1]["intent"]["unresolved_attributes"] == ["phosphorus"]
    assert resumed.rounds[1].reacquired_source_uris == (uri,)
    assert resumed.rounds[1].queries == ()
    assert resumed.search_requests == 1
    assert resumed.retrieval_requests == 2
    assert resumed.rounds[-1].coverage_report.satisfied


@pytest.mark.parametrize("include_source_operand", (False, True))
def test_collection_does_not_search_for_formula_assumptions(tmp_path, include_source_operand):
    from hikari.transformations.formula_models import ScientificFormula

    formula = ScientificFormula.model_validate({
        "formula_id": "calibrated-reading", "version": "v1",
        "purpose": "Calibrate a source reading", "authority": "Project protocol",
        "provenance": "Documented calibration method",
        "expression": "nitrogen * calibration_factor",
        "arguments": [
            {
                "argument_id": "nitrogen", "definition": "Publisher-reported nitrogen",
                "unit": "mg/L", "allowed_sources": ["source_observation"], "search_eligible": True,
            },
            {
                "argument_id": "calibration_factor", "definition": "Authorized laboratory calibration",
                "unit": "dimensionless", "allowed_sources": ["analyst_assumption"],
                "allowed_task_paths": ["calibration_factor"],
            },
        ],
        "output": {
            "attribute_id": "adjusted_nitrogen", "unit": "mg/L",
            "definition": "Calibrated reading", "interpretation": "scientific_estimate",
        },
    })
    extra = ("phosphorus",) if include_source_operand else ()
    package = _package().model_copy(update={
        "scientific_formulas": (formula,),
        "coverage_objective": CoverageObjective(
            required_entities=("station-1",), required_attributes=("nitrogen", *extra),
            derivation_components={"adjusted_nitrogen": ("calibration_factor", *extra)},
        ),
    })
    provider = _provider(_corpus(tmp_path / "corpus.json"), tmp_path / "cache")
    app = ResearchApplication(
        tmp_path / "research", extraction_backend=MockReasoningBackend(_backend),
        allow_unregistered_experimental=True,
    )

    result = CollectionCoordinator(app).start(
        package, _task(), provider=provider, objective=_objective(),
        collection_id="formula-gap-authorization", approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(max_rounds=4, max_follow_up_objectives=2,
                                max_reasoning_calls=6, max_tool_calls=0),
    )

    queries = [event.request_parameters["query"] for event in provider.cache.events() if event.operation == "search"]
    expected = ["nitrogen official report"]
    if include_source_operand:
        expected.append("nitrogen phosphorus station-1 official report")
    assert queries == expected
    assert result.state is CollectionRunState.REQUIRES_HUMAN_INPUT
    assert result.stop_reason == "non_acquirable_scientific_requirements"
    assert any("calibration_factor" in gap.missing_attribute_ids for gap in result.rounds[-1].coverage_report.gaps)
