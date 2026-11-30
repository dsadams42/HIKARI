from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.geocoding.models import GeocodeCandidate, GeocodeDisposition, GeocodeResponse
from hikari.projects.models import ProjectPackage
from hikari.review.models import InvalidReviewTransition
from hikari.workflow.models import WorkflowState


def _package() -> ProjectPackage:
    capabilities = ("evidence_extraction", "scientific_validation", "geocoding")
    return ProjectPackage.model_validate({
        "package_version": "1.0.0",
        "project_id": "monitoring",
        "name": "Monitoring",
        "objective": "Summarize instrument sites",
        "required_capabilities": capabilities,
        "ontology": {},
        "output_schema": {"type": "object"},
        "agents": [{
            "agent_id": "extractor", "purpose": "Extract report facts", "instructions": "Cite each fact",
            "capabilities": capabilities, "completion_criteria": ["Use report evidence"],
        }],
        "validation_policy": {
            "policy_id": "site-validation", "version": "1.0.0",
            "semantic_validation_required": False,
            "quote_requirements": [{"attribute_id": "address"}],
        },
        "location_resolution_policy": {
            "query_attribute": "address",
            "scope": {"country_code": "us", "locality": "Springfield"},
            "max_lookups": 1,
        },
    })


def _application(tmp_path: Path, *, provider=None, quote: str) -> ResearchApplication:
    def respond(request):
        fragment_id = request.context["evidence_fragments"][0]["fragment_id"]
        return {"observations": [{
            "observation_id": "obs-address",
            "entity_id": "station",
            "entity_type": "instrument-site",
            "entity_label": "Monitoring station",
            "attribute_id": "address",
            "value_json": '"17 River Road"',
            "unit": "", "evidence_fragment_ids": [fragment_id],
            "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}",
            "supporting_quote": quote,
        }]}

    return ResearchApplication(
        tmp_path, extraction_backend=MockReasoningBackend(respond),
        geocoding_provider=provider, allow_unregistered_experimental=True,
    )


def _run(app: ResearchApplication, *, max_operations: int | None = None):
    return app.execute_local(
        _package(), ScientificTask(task_id="site", objective="Identify site", parameters={}),
        (EvidenceInput(
            source_uri="https://example.org/report", media_type="text/plain",
            content=b"The monitoring station is at 17 River Road.",
        ),),
        run_id="site-run", approval=ExecutionApproval.EXPERIMENTAL,
        max_operations=max_operations,
    )


class RecordedGeocoder:
    def __init__(self) -> None:
        self.queries = []

    def forward(self, request):
        self.queries.append(request.query)
        return GeocodeResponse(
            request_id=request.request_id, provider_id="test-geocoder", disposition=GeocodeDisposition.MATCHED,
            attribution="Test source", license="test",
            candidates=(GeocodeCandidate(
                candidate_id="place", display_name="17 River Road", latitude=20, longitude=30,
                address={"country_code": "us", "city": "Springfield", "house_number": "17", "road": "River Road"},
                place_type="house",
            ),),
        )


def test_approved_workflow_geocodes_a_quoted_address_as_a_review_candidate(tmp_path: Path) -> None:
    provider = RecordedGeocoder()
    app = _application(tmp_path, provider=provider, quote="17 River Road")
    result = _run(app)
    assert result.workflow.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert result.workflow.tool_calls == 1
    assert provider.queries == ["17 River Road"]
    (resolution,) = app.repository.list_resolutions(workflow_run_id="site-run")
    assert resolution.resolution_type == "geocoding"
    assert resolution.decision["candidates"][0]["candidate"]["latitude"] == 20
    assert resolution.requires_human_review
    (observation,) = app.observations()
    assert observation.geographic_context == {}


def test_no_geocoding_transfer_for_a_fabricated_quote(tmp_path: Path) -> None:
    provider = RecordedGeocoder()
    app = _application(tmp_path, provider=provider, quote="Fabricated quote")
    result = _run(app)
    assert result.workflow.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert provider.queries == []
    (observation,) = app.observations()
    (validation,) = app.repository.validations_for(observation.observation_id)
    assert not validation.technical_valid
    with pytest.raises(InvalidReviewTransition, match="technical validation|supporting quote"):
        app.review.accept(observation.observation_id, reviewer_id="reader", rationale="Reviewed.")


def test_paused_location_resolution_can_resume_after_reauthorization(tmp_path: Path) -> None:
    provider = RecordedGeocoder()
    active = _application(tmp_path, provider=provider, quote="17 River Road")
    assert _run(active, max_operations=3).workflow.state is WorkflowState.PARTIALLY_COMPLETED
    resumed = _application(tmp_path, quote="17 River Road")
    with pytest.raises(ValueError, match="authorized geocoding provider"):
        resumed.resume("site-run")
    assert provider.queries == []
    assert active.resume("site-run").state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert provider.queries == ["17 River Road"]


def test_quote_policy_applies_to_new_records_in_the_persisted_workflow(tmp_path: Path) -> None:
    app = _application(tmp_path, provider=RecordedGeocoder(), quote="17 River Road")
    _run(app)
    (observation,) = app.observations()
    ordinary_output = observation.model_copy(
        update={"observation_id": "address-with-no-quote", "extensions": {}},
    )
    app.repository.add_observation(
        ordinary_output,
        app.repository.get_observation_context(observation.observation_id),
        idempotency_key="computed-address",
    )
    with pytest.raises(InvalidReviewTransition, match="supporting quote"):
        app.review.accept(ordinary_output.observation_id, reviewer_id="reader", rationale="Reviewed.")
