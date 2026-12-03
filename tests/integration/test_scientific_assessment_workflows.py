import hashlib
import json

import pytest

from hikari.application.artifact_runs import ArtifactResource, ArtifactReview
from hikari.application.services import ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import WorkflowState


def test_persisted_documentary_assessments_preserve_conflict_and_review_scope(tmp_path):
    objective = "Assess the relationships among the asserted plot counts."
    operations = {"relate": "source_relationship_assessment", "reconcile": "claim_reconciliation"}
    package = ProjectPackage.model_validate({
        "project_id": "documentary-assessment", "package_version": "1.0.0", "name": "Documentary assessment",
        "objective": objective, "required_capabilities": tuple(operations.values()), "ontology": {},
        "output_schema": {"type": "object"},
        "agents": [{
            "agent_id": "review-draft", "purpose": objective, "instructions": "Use the supplied claims.",
            "capabilities": tuple(operations.values()), "completion_criteria": ["Retain both reports for review."],
        }],
        "extensions": {"artifact_workflow": {
            "version": "1.0", "inputs": {"claims": "feasibility_evidence"},
            "steps": [{
                "operation_id": step, "capability_id": capability,
                "bindings": {"evidence": {"source": "input", "port": "claims"}},
            } for step, capability in operations.items()],
            "deliverables": {name: {"source": name, "port": "report"} for name in operations},
        }},
    })
    claims = []
    for claim_id, value, origin, repeats in (
        ("survey-a", "14", "measurement-a", None), ("digest-a", "14.0", "measurement-a", "survey-a"),
        ("survey-b", "18", "measurement-b", None),
    ):
        claims.append({
            "claim_id": claim_id, "value": value, "origin_id": origin, "reports_claim_id": repeats,
            "quantity": "plot_count", "unit": "count", "area_ids": ["invented-area"],
            "observed_from": "2025-01-01", "observed_through": "2025-01-31", "published_on": "2025-02-01",
            "citation": {
                "artifact_id": f"artifact-{claim_id}", "fragment_id": f"fragment-{claim_id}",
                "artifact_sha256": hashlib.sha256(claim_id.encode()).hexdigest(),
            },
        })
    content = json.dumps({"claims": claims}).encode()

    def unexpected_reasoning(request):
        pytest.fail("Deterministic documentary assessments dispatched a reasoning backend.")

    def open_application():
        return ResearchApplication(
            tmp_path, extraction_backend=MockReasoningBackend(unexpected_reasoning), allow_unregistered_experimental=True,
        )

    task = ScientificTask(task_id="assess-coverage-claims", objective=objective, parameters={})
    service = open_application().artifact_workflows
    paused = service.start(
        package, task, {"claims": ArtifactResource(content=content, media_type="application/json")},
        run_id="documentary-evidence", approval=ExecutionApproval.EXPERIMENTAL, max_operations=2,
    )
    assert paused.state is WorkflowState.PARTIALLY_COMPLETED

    service = open_application().artifact_workflows
    pending = service.resume(paused.run_id)
    assert pending.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert pending.reasoning_calls == pending.tool_calls == 0
    assert all(pending.operations[name].attempts == 1 for name in operations)
    inspection = service.inspect(pending.run_id)
    input_id = pending.operations["artifact-inputs"].output["artifacts"]["claims"]
    assert inspection["deliverables"]["relate"]["artifact_type"] == "source_relationship_report"
    assert inspection["deliverables"]["reconcile"]["artifact_type"] == "claim_reconciliation_report"
    assert all(item["input_ids"] == [input_id] for item in inspection["deliverables"].values())
    with pytest.raises(ValueError, match="accepted"):
        service.export(pending.run_id, "reconcile")

    reviewed = service.review(pending.run_id, decision=ArtifactReview(
        accepted=True, actor="fixture-reviewer", rationale="The draft retains the documented repetition and both claimed values.",
    ))
    assert reviewed.state is WorkflowState.COMPLETED
    relationships = json.loads(service.export(reviewed.run_id, "relate"))
    reconciliation = json.loads(service.export(reviewed.run_id, "reconcile"))
    assert relationships["relationship_counts"]["declared_repeat"] == 1
    assert relationships["relationship_counts"]["independence_unestablished"] == 2
    assert relationships["independence_verified"] is False
    assert reconciliation["findings"][0]["finding"] == "documentary_conflict"
    assert reconciliation["findings"][0]["values"] == [
        {"value": "14.0", "claim_ids": ["digest-a", "survey-a"]}, {"value": "18", "claim_ids": ["survey-b"]},
    ]
    assert reconciliation["evidence_sha256"] == relationships["evidence_sha256"] == hashlib.sha256(content).hexdigest()
