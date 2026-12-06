import json
from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.collection.working_state import WorkingObservationSet
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.models import ProjectPackage
from hikari.validation.models import (
    ObservationApplicability,
    ScientificValidationPolicy,
)
from hikari.workflow.models import WorkflowState


@pytest.mark.parametrize(
    ("resolve_identity", "source_entity", "temporal", "expected"),
    [
        (False, "North branch", {}, "supported_draft"),
        (True, "North branch", {}, "supported_draft"),
        (True, "North branch", {"publication_date": "2025-06-01"}, "supported_draft"),
        (True, "North branch", {"period": "early 2025"}, "supported_draft"),
        (True, "Network total", {}, "unsupported"),
    ],
)
def test_sourced_entity_evidence_does_not_depend_on_registry_match(
    tmp_path: Path, resolve_identity, source_entity, temporal, expected,
) -> None:
    package = _project(required_identity=resolve_identity)
    actual_context = []

    def reason(request):
        if request.request_id.startswith("extract-"):
            return _proposal(request, temporal=temporal, geography={"municipality": "Lakeside"})
        actual_context.append(request.context.get("entity"))
        supported = source_entity == "North branch"
        return {
            "supported": supported, "outcome": "supported" if supported else "unsupported",
            "reasons": ["The passage attributes the number to " + source_entity],
            "qualifiers_preserved": True, "misleading": not supported,
        }

    app = ResearchApplication(tmp_path, extraction_backend=MockReasoningBackend(reason),
                              allow_unregistered_experimental=True)
    run = app.execute_local(
        package, ScientificTask(task_id="inventory", objective=package.objective, parameters={}),
        (EvidenceInput(source_uri="synthetic:inventory", media_type="text/plain",
                       content=f"{source_entity} in Lakeside reports 48 available places.".encode()),),
        run_id="inventory-run", approval=ExecutionApproval.EXPERIMENTAL,
    ).workflow
    observation, = app.observations()
    validation, = app.repository.validations_for(observation.observation_id)
    assert observation.value == 48
    assert observation.temporal_context == temporal
    assert validation.scientific_outcome == expected
    assert len(actual_context) == 1
    assert actual_context[0]["labels"] == ["North branch"]
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    if resolve_identity:
        resolution, = app.repository.list_resolutions(workflow_run_id="inventory-run")
        assert resolution.decision["status"] == "no_match"
        assert resolution.requires_human_review
        assert validation.details["resolution_requires_human_review"]
        assert validation.details.get("source_supported_without_canonical_match", False) == (expected == "supported_draft")
        prior = WorkingObservationSet(app.repository, app.review, prior_run_ids=("inventory-run",),
                                      package_digest=run.workflow.package_digest)
        assert observation.observation_id in prior.observations
        assert observation.observation_id not in prior.eligible


@pytest.mark.parametrize(("period", "area", "compatible"), [
    ("2025-05", "area-north", True),
    ("2025-04", "area-north", False),
    ("2025-05", "area-south", False),
    (None, "area-north", False),
])
def test_declared_population_period_and_area_remain_strict(
    tmp_path: Path, period, area, compatible,
) -> None:
    policy = ScientificValidationPolicy(
        policy_id="population-scope", version="1.0.0", semantic_validation_required=False,
        applicability_requirements=(ObservationApplicability(
            attribute_id="count", context_from_task={
                "temporal_context.period": "period",
                "geographic_context.area_id": "area_id",
            },
        ),),
    )
    package = _project(validation_policy=policy, task_variables=tuple(
        {"variable_id": name, "input_path": name, "description": name, "data_type": "string", "required": True}
        for name in ("period", "area_id")
    ))
    app = ResearchApplication(tmp_path, extraction_backend=MockReasoningBackend(
        lambda request: _proposal(request, temporal={"period": period} if period else None, geography={"area_id": area}),
    ), allow_unregistered_experimental=True)
    app.execute_local(
        package, ScientificTask(task_id="population", objective="Measure the mobile population in a matching area and period.",
                                parameters={"period": "2025-05", "area_id": "area-north"}),
        (EvidenceInput(source_uri="synthetic:population", media_type="text/plain",
                       content=f"Survey reported 48 residents in {area} for {period or 'an unstated period'}.".encode()),),
        run_id="population-run", approval=ExecutionApproval.EXPERIMENTAL,
    )
    observation, = app.observations()
    validation, = app.repository.validations_for(observation.observation_id)
    assert observation.value == 48
    assert observation.evidence_fragment_ids
    assert validation.technical_valid == compatible
    assert validation.scientific_outcome == ("supported_draft" if compatible else "rejected_technical")


def _project(*, required_identity=False, **overrides):
    return ProjectPackage.model_validate({
        "package_version": "1.0.0", "project_id": "evidence-boundary", "name": "Evidence boundary",
        "objective": "Collect source-reported counts for a named entity.",
        "required_capabilities": [
            "evidence_extraction", "scientific_validation", *(["entity_resolution"] if required_identity else []),
        ],
        "ontology": {"entity_types": ["establishment"]},
        "output_schema": {"type": "object", "properties": {"count": {"type": "number"}}},
        "agents": [{
            "agent_id": "extractor", "purpose": "Extract source-stated measurements.",
            "instructions": "Keep source scope.", "capabilities": ["evidence_extraction"],
            "completion_criteria": ["Return cited values."],
        }],
        **overrides,
    })


def _proposal(request, *, temporal, geography):
    return {"observations": [{
        "observation_id": "count", "entity_id": "entity-id-1", "entity_type": "establishment",
        "entity_label": "North branch", "attribute_id": "count", "value_json": "48",
        "unit": "person", "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
        "missing_reason": "", "conflict_group": "", "geographic_context_json": json.dumps(geography),
        "temporal_context_json": json.dumps(temporal or {}), "scientific_context_json": "{}",
    }]}
