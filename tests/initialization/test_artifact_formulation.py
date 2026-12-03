import json

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    attach_artifact_workflow,
    build_artifact_candidate,
    propose_artifact_workflow,
    propose_artifact_workflow_from_brief,
)
from hikari.initialization.elicitation_models import ScientificTaskBrief


def _request(**changes):
    return ArtifactFormulationRequest.model_validate({
        "objective": "Prioritize gaps in the coverage summary.",
        "inputs": {"summary": "coverage_summary"},
        "deliverables": {"priorities": "coverage_plan"},
        **changes,
    })


def _response():
    return {
        "workflow": {
            "version": "1.0",
            "steps": [{
                "operation_id": "prioritize",
                "capability_id": "inventory_coverage_planning",
                "configuration_json": '{"limit": 3}',
                "bindings": [{"name": "coverage_summary", "source": "input", "port": "summary"}],
                "depends_on": [],
            }],
            "deliverables": [{"name": "priorities", "source": "prioritize", "port": "plan"}],
        },
        "unresolved": [],
    }


def test_proposes_one_typed_artifact_workflow_and_builds_a_candidate():
    requests = []

    def respond(request):
        requests.append(request)
        return _response()

    request = _request()
    result = propose_artifact_workflow(
        request, backend=MockReasoningBackend(respond), external_transfer_authorized=True,
    )
    assert result.unresolved == ()
    assert result.backend_name == "mock"
    assert len(requests) == 1
    reasoning = requests[0]
    assert reasoning.available_tools == ()
    assert reasoning.budget.max_reasoning_calls == 1
    assert reasoning.budget.max_tool_calls == 0
    assert reasoning.budget.max_retries == 0
    assert reasoning.project_knowledge == {}
    context = json.dumps(reasoning.context)
    assert "coverage_summary" in context
    assert "inventory_coverage_planning" in context
    assert "evidence_extraction" not in context
    assert reasoning.context["requested_deliverables"] == {"priorities": "coverage_plan"}
    example = reasoning.context["binding_example"]
    assert example["available_inputs"] == {"sample_table": "tabular_artifact"}
    assert example["capability"]["artifact_outputs"] == {"report": "analysis_report"}
    assert example["proposal"]["steps"][0]["bindings"] == [
        {"name": "rows", "source": "input", "port": "sample_table"},
    ]
    assert example["proposal"]["deliverables"] == [
        {"name": "scientist_summary", "source": "analyze", "port": "report"},
    ]

    candidate = build_artifact_candidate(request, result, project_id="coverage", name="Coverage", package_version="1.0.0")
    assert candidate.objective == request.objective
    assert candidate.required_capabilities == ("inventory_coverage_planning",)
    assert candidate.extensions["artifact_workflow"] == {
        "version": "1.0", "inputs": {"summary": "coverage_summary"},
        "steps": [{
            "operation_id": "prioritize", "capability_id": "inventory_coverage_planning",
            "configuration": {"limit": 3},
            "bindings": {"coverage_summary": {"source": "input", "port": "summary"}},
            "depends_on": [], "when": None,
        }],
        "deliverables": {"priorities": {"source": "prioritize", "port": "plan"}},
    }

    existing = candidate.model_copy(update={"extensions": {"scientist_note": "Keep scope"}})
    attached = attach_artifact_workflow(existing, result)
    assert attached.extensions["scientist_note"] == "Keep scope"
    assert "artifact_workflow" not in existing.extensions
    assert attached.extensions["artifact_workflow"] == candidate.extensions["artifact_workflow"]


@pytest.mark.parametrize(("authorized", "objective"), [
    (False, "Prioritize coverage gaps."),
    (True, r"Prioritize coverage gaps in C:\private\unreleased.csv"),
    (True, "Use evidence from https://private.example.org/bundle."),
])
def test_does_not_dispatch_an_unauthorized_or_path_bearing_request(authorized, objective):
    def unexpected(request):
        pytest.fail("artifact formulation dispatched a request outside reviewed metadata")

    request = _request(objective=objective)
    result = propose_artifact_workflow(
        request, backend=MockReasoningBackend(unexpected), external_transfer_authorized=authorized,
    )
    assert result.workflow is None
    assert result.unresolved


@pytest.mark.parametrize("change", [
    {"capability_id": "evidence_extraction"},
    {"bindings": [{"name": "coverage_summary", "source": "input", "port": "unprovided"}]},
    {"configuration_json": '{"limit": 21}'},
    {"configuration_json": '{"limit":3,"limit":5}'},
    {"configuration_json": '{"limit":3,"source":"/private/coverage.csv"}'},
])
def test_rejects_an_unsupported_or_incompatible_graph(change):
    response = _response()
    response["workflow"]["steps"][0].update(change)
    request = _request()
    result = propose_artifact_workflow(
        request, backend=MockReasoningBackend(response), external_transfer_authorized=True,
    )
    assert result.workflow is None
    assert result.unresolved
    with pytest.raises(ValueError, match="unresolved"):
        build_artifact_candidate(request, result, project_id="coverage", name="Coverage", package_version="1.0.0")


def test_preserves_scientific_questions_when_no_artifact_workflow_is_proposed():
    result = propose_artifact_workflow(
        _request(), external_transfer_authorized=True,
        backend=MockReasoningBackend({
            "workflow": None, "unresolved": ["What qualifies as an eligible included record?"],
        }),
    )
    assert result.workflow is None
    assert result.unresolved == ("What qualifies as an eligible included record?",)


def test_checked_artifact_workflow_can_bind_an_upstream_operation_output():
    request = _request(deliverables={"follow_up": "acquisition_brief"})
    response = _response()
    response["workflow"]["steps"].append({
        "operation_id": "follow-up",
        "capability_id": "inventory_acquisition_brief",
        "configuration_json": '{"source_limit": 2}',
        "bindings": [{"name": "plan", "source": "prioritize", "port": "plan"}],
        "depends_on": [],
    })
    response["workflow"]["deliverables"] = [{"name": "follow_up", "source": "follow-up", "port": "brief"}]
    result = propose_artifact_workflow(
        request, backend=MockReasoningBackend(response), external_transfer_authorized=True,
    )
    assert result.unresolved == ()
    assert result.workflow.steps[1].bindings["plan"].source == "prioritize"
    assert result.workflow.deliverables["follow_up"].port == "brief"


def test_a_valid_graph_must_still_produce_the_requested_artifact_deliverables():
    response = _response()
    response["workflow"]["deliverables"][0]["name"] = "different-output"
    result = propose_artifact_workflow(
        _request(), backend=MockReasoningBackend(response), external_transfer_authorized=True,
    )
    assert result.workflow is None
    assert "requested names or artifact types" in result.unresolved[0]


def test_a_proposal_cannot_be_reused_for_a_different_objective():
    result = propose_artifact_workflow(
        _request(), backend=MockReasoningBackend(_response()), external_transfer_authorized=True,
    )
    with pytest.raises(ValueError, match="different task brief"):
        build_artifact_candidate(
            _request(objective="Project coverage across years."), result,
            project_id="coverage", name="Coverage", package_version="1.0.0",
        )


def _reviewed_brief(**updates):
    return ScientificTaskBrief.model_validate({
        "session_id": "coverage-intake", "revision": 4,
        "intent": {"project_id": "coverage", "workflow_id": "prioritize", "objective": _request().objective,
                   "downstream_use": "Review priority gaps.", "context": "Unreviewed attachment excerpt withheld."},
        "assessment": {"understanding": "Raw source excerpt MARKER.", "deliverables": ["other"],
                       "operations": [], "requirements": [], "issues": [], "resource_requests": [], "acceptance_checks": []},
        "resources": [
            {"resource_id": "one", "resource": {"name": "private.csv", "source_path": "hidden/private.csv",
                                                 "roles": ["historical_output"], "transfer_allowed": True},
             "sha256": "e" * 64, "byte_count": 7},
            {"resource_id": "two", "resource": {"name": "disabled.csv", "roles": ["historical_input"]},
             "sha256": "d" * 64, "byte_count": 8},
            {"resource_id": "held", "resource": {"name": "held.csv", "roles": ["holdout_reference"],
                                                  "transfer_allowed": True}, "sha256": "b" * 64, "byte_count": 9},
        ],
        "unresolved": [], "responses": [
            {"issue_id": "eligibility", "text": "Include only reviewed denominators.", "disposition": "confirm"},
            {"issue_id": "unconfirmed", "text": "This answer was not confirmed.", "disposition": "answer"},
        ],
        "capability_gaps": [], "readiness": "ready_for_candidate",
        "feasibility": {
            "basis_sha256": "a" * 64, "verdict": "pilot_ready", "backend_name": "mock",
            "proposal": {"summary": "Prepare supervised analysis.", "evidence_mode": "local", "steps": [
                {"step_id": "bind", "capability_id": "task_binding", "purpose": "Bind inputs."},
            ]}, "steps": [], "findings": [],
        },
        **updates,
    })


def test_reviewed_brief_proposal_exports_only_approved_metadata_and_binds_provenance():
    brief = _reviewed_brief()
    sent = []

    def respond(request):
        sent.append(request.context)
        return _response()

    result = propose_artifact_workflow_from_brief(
        brief, inputs=_request().inputs, deliverables=_request().deliverables,
        backend=MockReasoningBackend(respond), external_transfer_authorized=True,
    )
    assert result.workflow is not None
    assert result.reviewed_brief.project_id == "coverage"
    assert result.reviewed_brief.revision == 4
    context = sent[0]["reviewed_scientific_metadata"]
    assert context["confirmed_requirements"] == ["Include only reviewed denominators."]
    assert context["historical_role_counts"] == {"historical_output": 1}
    encoded = json.dumps(sent)
    for secret in ("private.csv", "disabled.csv", "held.csv", "MARKER", "Unreviewed", "was not confirmed"):
        assert secret not in encoded
    with pytest.raises(ValueError, match="guided"):
        build_artifact_candidate(_request(), result, project_id="coverage", name="Coverage", package_version="1.0.0")


@pytest.mark.parametrize("failure", ["unauthorized", "unready", "private_response"])
def test_guided_proposal_stops_before_dispatch_when_scientific_scope_is_not_ready(failure):
    def unexpected(request):
        pytest.fail("a blocked guided brief reached the backend")

    brief = _reviewed_brief()
    if failure == "unready":
        brief = brief.model_copy(update={"readiness": "awaiting_scientist"})
    if failure == "private_response":
        response = brief.responses[0].model_copy(update={"text": "Use C:/private/denominators.csv"})
        brief = brief.model_copy(update={"responses": (response,)})
    result = propose_artifact_workflow_from_brief(
        brief, inputs=_request().inputs, deliverables=_request().deliverables,
        backend=MockReasoningBackend(unexpected), external_transfer_authorized=failure != "unauthorized",
    )
    assert result.workflow is None
    assert result.unresolved
