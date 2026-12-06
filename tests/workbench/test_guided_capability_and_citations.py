from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.initialization.elicitation_models import IntakeInput, IntakeResource
from hikari.initialization.models import OnboardingMode
from hikari.initialization.workflow_feasibility import review_candidate_workflow
from hikari.projects.models import KnowledgeStatus
from hikari.projects.output_design import OutputDesign
from hikari.workbench.browser.workspace import Workspace
from test_browser_workspace import synthetic_backend


def _workspace(tmp_path: Path, amend, *, objective="Collect station readings.", materials=(), verdict="pilot_ready"):
    mock = synthetic_backend([])

    def respond(request):
        response = mock.reason(request).structured_output
        if "-feasibility-" in request.request_id:
            response["steps"].append({
                "step_id": "review", "capability_id": "human_review",
                "purpose": "Review cited readings.", "depends_on": ["read"],
            })
        amend(request, response, resources)
        return response

    workspace = Workspace(tmp_path, lambda _: MockReasoningBackend(respond))
    workspace.create("stations", name="Stations", objective=objective, context="", uploads=())
    session = workspace.start_intake(IntakeInput(
        project_id="stations", workflow_id="historic-readings", objective=objective,
        mode=OnboardingMode.HYBRID if objective else OnboardingMode.DEMONSTRATION_DRIVEN,
        evidence_route="local",
    ))
    resources = {}
    engine = workspace.intake("stations", live=True)
    for resource, content in materials:
        session = engine.attach(session.session_id, resource, content)
        resources[resource.name] = session.resources[-1].resource_id
    session = engine.advance(session.session_id, authorized=True)
    session = engine.confirm_output_design(session.session_id, OutputDesign.model_validate({
        "entity_id_column": "station_id", "fields": [{"name": "temperature", "data_type": "number"}],
    }), revision=session.revision)
    assert engine.assess_feasibility(session.session_id, authorized=True).feasibility.verdict == verdict
    return workspace, engine.load(session.session_id), resources


def _build(workspace, session, job="build"):
    result = workspace.build_intake(
        "stations", session.session_id, job, acknowledge_pilot_assumptions=False,
        progress=lambda _: None, expected_revision=session.revision, design_review=False,
    )
    child = workspace.scoped("stations", session.intent.workflow_id)
    return result, child._current(child.project("stations")), child


def test_review_is_a_single_system_gate_when_formulation_echoes_it(tmp_path):
    def amend(request, response, resources):
        if request.request_id.startswith("formulation-"):
            response["required_capabilities"].extend(["task_binding", "human_review"])

    workspace, session, _ = _workspace(tmp_path, amend)
    _, candidate, _ = _build(workspace, session)
    assert candidate.package.capability_gaps == ()
    assert candidate.package.workflow["steps"].count("human_review") == 1
    review = review_candidate_workflow(candidate.package)
    assert review["status"] == "ready_for_review"
    assert [item["capability_id"] for item in review["operations"]].count("human_review") == 1


def test_guided_feasibility_offers_supported_steps_and_system_controls(tmp_path):
    catalog = {}

    def amend(request, response, resources):
        if "-feasibility-" in request.request_id:
            catalog.update(request.project_knowledge)

    _workspace(tmp_path, amend)
    assert {"document_parsing", "evidence_extraction"} <= set(catalog["selectable_step_ids"])
    assert set(catalog["system_step_ids"]) == {"task_binding", "human_review"}
    assert not {"document_ocr", "geocoding", "custom_collection_control", "information_discovery",
                "information_acquisition"} & set(catalog["selectable_step_ids"])


@pytest.mark.parametrize("legacy_step", [True, False])
def test_missing_plan_capability_is_diagnostic_and_blocks_build(tmp_path, legacy_step):
    def amend(request, response, resources):
        if "-feasibility-" not in request.request_id:
            return
        if legacy_step:
            response["steps"].append({
                "step_id": "control", "capability_id": "custom_collection_control",
                "purpose": "Apply a scientific sampling constraint.", "depends_on": ["read"],
            })
        else:
            response["unavailable_requirements"] = [{
                "capability_id": "custom_collection_control", "requirement": "Apply a scientific sampling constraint.",
            }]

    workspace, session, _ = _workspace(tmp_path, amend, verdict="blocked")
    report = session.feasibility
    assert any(finding.kind == "missing_capability" and finding.blocking
               and "custom_collection_control" in finding.message for finding in report.findings)
    diagnostic = [item.execution for item in report.steps if item.step.capability_id == "custom_collection_control"]
    assert diagnostic == (["unavailable"] if legacy_step else [])
    with pytest.raises(ValueError, match="feasibility findings"):
        _build(workspace, session)


@pytest.mark.parametrize("capability", ["custom_scientific_tool", "document_ocr", "inventory_audit", "geocoding"])
def test_unavailable_scientific_tool_is_retained_as_a_gap_without_an_action(tmp_path, capability):
    def amend(request, response, resources):
        if request.request_id.startswith("formulation-"):
            response["required_capabilities"].append(capability)

    workspace, session, _ = _workspace(tmp_path, amend)
    _, candidate, _ = _build(workspace, session)
    assert capability in {gap.capability_id for gap in candidate.package.capability_gaps}
    assert capability not in candidate.package.required_capabilities
    assert capability not in candidate.package.workflow["steps"]
    assert all(capability not in agent.capabilities for agent in candidate.package.agents)
    assert review_candidate_workflow(candidate.package)["status"] == "blocked"



def test_guided_local_evidence_omits_unrequested_external_search(tmp_path):
    def amend(request, response, resources):
        if request.request_id.startswith("formulation-"):
            response["required_capabilities"].append("information_discovery")

    workspace, session, _ = _workspace(tmp_path, amend)
    _, candidate, _ = _build(workspace, session)

    assert "information_discovery" not in candidate.package.required_capabilities
    assert "information_discovery" not in candidate.package.workflow["steps"]
    assert all(gap.capability_id != "information_discovery" for gap in candidate.package.capability_gaps)
    assert review_candidate_workflow(candidate.package)["status"] == "ready_for_review"


def test_adaptation_retains_required_known_tool_reported_as_unavailable(tmp_path):
    def amend(request, response, resources):
        if request.request_id.startswith("adapt-"):
            response["additional_capability_gaps"] = [{
                "capability_id": "document_ocr", "requirement": "Read the scanned report.",
                "reason": "No OCR service is connected to this workflow.",
            }]

    workspace, session, _ = _workspace(tmp_path, amend, objective="", materials=_materials())
    _, candidate, _ = _build(workspace, session)
    gap, = candidate.package.capability_gaps
    assert gap.capability_id == "document_ocr" and gap.known_capability
    assert "document_ocr" not in candidate.package.required_capabilities
    assert review_candidate_workflow(candidate.package)["status"] == "blocked"


def _materials():
    return (
        (IntakeResource(name="input.json", roles=("historical_input",), pair="historic", transfer_allowed=True),
         b'{"region":"north"}'),
        (IntakeResource(name="output.csv", roles=("historical_output",), pair="historic", transfer_allowed=True),
         b"temperature\n12\n"),
        (IntakeResource(name="method.txt", roles=("context",), transfer_allowed=True), b"Temperatures are numeric."),
        (IntakeResource(name="withheld.txt", roles=("context",)), b"Private evidence."),
        (IntakeResource(name="holdout.csv", roles=("holdout_reference",), transfer_allowed=True), b"temperature\n17\n"),
        (IntakeResource(name="unpaired.csv", transfer_allowed=True), b"temperature\n20\n"),
    )


def _constraint(reference, *, rule_id="numeric-reading"):
    return {
        "rule_id": rule_id, "description": "Check that the temperature is numeric.",
        "attribute": "temperature", "expected_type": "number", "supporting_demonstration_ids": [reference],
    }


@pytest.mark.parametrize("stage", ["formulation", "adapt"])
@pytest.mark.parametrize("source", ["output.csv", "method.txt"])
def test_guided_rules_resolve_trusted_citations_by_evidence_type(tmp_path, stage, source):
    def amend(request, response, resources):
        if request.request_id.startswith(stage + "-"):
            response["scientific_constraints"] = [_constraint(resources[source])]

    workspace, session, resources = _workspace(
        tmp_path, amend, objective="Collect station readings." if stage == "formulation" else "", materials=_materials(),
    )
    _, candidate, _ = _build(workspace, session)
    record, = candidate.package.induced_scientific_rules
    assertion = next(item for item in candidate.ledger.assertions if item.assertion_id == record.assertion_id)
    assert assertion.status is KnowledgeStatus.TENTATIVELY_INFERRED
    assert assertion.confirmation_required and not assertion.authoritative
    assert record.supporting_demonstration_ids == assertion.supporting_demonstration_ids == (
        candidate.package.demonstration_ids if source == "output.csv" else ()
    )
    assert assertion.supporting_context_artifact_ids == ((resources[source],) if source == "method.txt" else ())
    assert review_candidate_workflow(candidate.package)["status"] == "ready_for_review"


def test_unpaired_withheld_isolated_and_unknown_ids_cannot_support_rules(tmp_path):
    def amend(request, response, resources):
        if request.request_id.startswith("formulation-"):
            response["scientific_constraints"] = [
                _constraint(resources.get(source, source), rule_id=f"invalid-{index}")
                for index, source in enumerate(("unpaired.csv", "withheld.txt", "holdout.csv", "unrecognized-id"))
            ]

    workspace, session, _ = _workspace(tmp_path, amend, materials=_materials())
    _, candidate, _ = _build(workspace, session)
    assert candidate.package.induced_scientific_rules == ()
    rejected = [item for item in candidate.ledger.assertions if item.category == "scientific-method"]
    assert len(rejected) == 4
    assert all(item.status is KnowledgeStatus.UNRESOLVED and not item.supporting_demonstration_ids
               and not item.supporting_context_artifact_ids for item in rejected)


def test_authorized_same_revision_rebuild_preserves_failed_draft_and_lineage(tmp_path):
    citation = "unrecognized-id"

    def amend(request, response, resources):
        if request.request_id.startswith("formulation-"):
            response["scientific_constraints"] = [_constraint(citation)]

    workspace, session, resources = _workspace(tmp_path, amend, materials=_materials())
    failed, first, child = _build(workspace, session, "first-build")
    assert review_candidate_workflow(first.package)["status"] == "blocked"
    assert child.details("stations")["candidate_retryable"]
    citation = resources["output.csv"]
    repaired, second, child = _build(workspace, session, "second-build")
    assert repaired["digest"] != failed["digest"] and repaired["version"] != failed["version"]
    assert second.parent_package_digest == failed["digest"]
    assert child.load_package("stations", failed["digest"]) == first.package
    assert review_candidate_workflow(second.package)["status"] == "ready_for_review"
    assert not child.details("stations")["candidate_retryable"]
    reused, _, _ = _build(workspace, session, "third-build")
    assert reused == repaired
