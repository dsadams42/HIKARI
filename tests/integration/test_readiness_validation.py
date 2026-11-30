from pathlib import Path

import pytest

from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.projects.models import ProjectPackage, TaskVariable
from hikari.review.models import InvalidReviewTransition
from hikari.validation.models import ObservationApplicability, ScientificValidationPolicy
from hikari.workflow.models import WorkflowState


def test_source_reported_scope_reaches_validation_and_blocks_ordinary_acceptance(tmp_path: Path) -> None:
    package = ProjectPackage(
        package_version="1.0.0", project_id="scope-audit", name="Scope validation",
        objective="Collect measurements for one station in one year.",
        required_capabilities=("evidence_extraction", "scientific_validation"),
        ontology={"entity_types": ["station"]},
        output_schema={"type": "object", "properties": {"temperature": {"type": "number"}}},
        agents=({
            "agent_id": "extractor", "purpose": "Extract source-stated measurements.",
            "instructions": "Keep source scope.", "capabilities": ["evidence_extraction"],
            "completion_criteria": ["Return cited values."],
        },),
        task_variables=(
            TaskVariable(variable_id="station", input_path="station", description="Station", data_type="string"),
            TaskVariable(variable_id="year", input_path="year", description="Year", data_type="integer"),
        ),
        validation_policy=ScientificValidationPolicy(
            policy_id="source-scope", version="1.0.0", semantic_validation_required=False,
            applicability_requirements=(ObservationApplicability(
                attribute_id="temperature", entity_task_path="station",
                context_from_task={"temporal_context.year": "year"},
            ),),
        ),
    )

    def reason(request):
        return {"observations": [{
            "observation_id": "measurement", "entity_id": "station-beta", "entity_type": "station",
            "entity_label": "Station beta", "attribute_id": "temperature", "value_json": "12",
            "unit": "degC", "evidence_fragment_ids": [request.context["evidence_fragments"][0]["fragment_id"]],
            "missing_reason": "", "conflict_group": "", "geographic_context_json": "{}",
            "temporal_context_json": '{"year": 2023}',
            "scientific_context_json": '{"method": "calibrated-sensor"}',
        }]}

    app = ResearchApplication(
        tmp_path, extraction_backend=MockReasoningBackend(reason), allow_unregistered_experimental=True,
    )
    run = app.execute_local(
        package, ScientificTask(task_id="scope-case", objective=package.objective,
                                parameters={"station": "station-alpha", "year": 2024}),
        (EvidenceInput(source_uri="synthetic:report", media_type="text/plain",
                       content=b"Station beta reported 12 C in 2023 using a calibrated sensor."),),
        run_id="scope-run", approval=ExecutionApproval.EXPERIMENTAL,
    ).workflow
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT
    (observation,) = app.observations()
    assert observation.temporal_context == {"year": 2023}
    assert observation.scientific_context == {"method": "calibrated-sensor"}
    (validation,) = app.repository.validations_for(observation.observation_id)
    assert not validation.technical_valid
    assert validation.scientific_outcome == "rejected_technical"
    assert any("entity_id" in reason for reason in validation.details["technical"]["errors"])
    assert any("temporal_context.year" in reason for reason in validation.details["technical"]["errors"])
    with pytest.raises(InvalidReviewTransition, match="technical validation"):
        app.review.accept(observation.observation_id, reviewer_id="reviewer", rationale="Reviewed.")
    replacement = observation.model_copy(update={
        "observation_id": "scope-corrected-observation", "value": 12.0,
    })
    app.review.correct(observation.observation_id, corrected_observation=replacement,
                       reviewer_id="reviewer", rationale="Corrected numeric representation.")
    assert not app.repository.validations_for(replacement.observation_id)
    with pytest.raises(InvalidReviewTransition, match="Applicability"):
        app.review.accept(replacement.observation_id, reviewer_id="reviewer", rationale="Reviewed.")
