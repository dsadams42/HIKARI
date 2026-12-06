import hashlib
import json

import pytest

from hikari.application.artifact_runs import ArtifactResource, ArtifactReview
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.core.contracts import ExecutionBudget
from hikari.initialization.artifact_formulation import (
    ArtifactFormulationRequest,
    build_composed_candidate,
    propose_composed_workflow,
)
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage
from hikari.workflow.models import OperationContext, WorkflowState
from hikari.workflow.scientific_artifacts import ArtifactAccess, ArtifactScope

PILOT = ExecutionApproval.EXPERIMENTAL
TASK = ScientificTask(task_id="monitoring", objective="Find district readings.", parameters={})
EVIDENCE = EvidenceInput(source_uri="https://source.example/readings", media_type="text/plain",
                         content=b"On June 1, 2024, district A reported 18 C and district B reported 20 C.",
                         publisher="District monitoring office",
                         metadata={"source_locator": "2024 return, table 1", "evidence_fidelity": "excerpt"})
REFERENCE_SOURCE = "https://source.example/districts"
LAYER = {
    "type": "FeatureCollection",
    "features": [
        {"type": "Feature", "properties": {"code": code},
         "geometry": {"type": "Polygon", "coordinates": [[[x, 0], [x + 1, 0], [x + 1, 1], [x, 1], [x, 0]]]}}
        for code, x in [("A", 0), ("B", 1)]
    ],
}
POLICY = {
    "observation_id_field": "observation_id", "observation_grain_field": "grain", "expected_grain": "district",
    "observation_start_field": "reference_date", "observation_identifier_field": "reported_code",
    "reference_id_field": "code", "reference_vintage": "2024", "reference_valid_from": "2024-01-01",
    "reference_valid_through": "2024-12-31", "reference_basis": "Official district reporting register.",
}
FIELDS = {"grain": "geographic_context.grain", "reported_code": "geographic_context.code"}
REVIEW = ArtifactReview(accepted=True, actor="test-scientist", rationale="Reviewed the test evidence.")


def _resource(access=ArtifactAccess.RUNTIME):
    return ArtifactResource(content=json.dumps(LAYER).encode(), media_type="application/geo+json",
                            source_uri=REFERENCE_SOURCE, access=access)


def _package(*, composed=True, blocked=False):
    source = {
        "project_id": "monitoring", "package_version": "1.0.0", "name": "Monitoring", "objective": TASK.objective,
        "required_capabilities": ("evidence_extraction", "scientific_validation"),
        "ontology": {}, "output_schema": {"type": "object", "properties": {"temperature": {"type": "number"}}},
        "agents": [{"agent_id": "observer", "purpose": "Extract evidence.", "instructions": "Use source facts.",
                    "capabilities": ["evidence_extraction"], "completion_criteria": ["Record supported readings."]}],
        "validation_policy": {"policy_id": "monitoring", "version": "1.0.0", "semantic_validation_required": blocked},
    }
    if composed:
        source["required_capabilities"] += ("geographic_reference_resolution",)
        source["extensions"] = {
            "observation_handoff": {"version": "1.0", "datasets": {
                "measurements": {"attributes": ["temperature"], "fields": FIELDS}},
                "reference_inputs": {"boundaries": "geographic_dataset"}},
            "artifact_workflow": {"version": "1.0",
                "inputs": {"measurements": "scientific_dataset", "boundaries": "geographic_dataset"},
                "steps": [{"operation_id": "resolve", "capability_id": "geographic_reference_resolution",
                    "configuration": POLICY, "bindings": {
                        "observations": {"source": "input", "port": "measurements"},
                        "reference": {"source": "input", "port": "boundaries"},
                    }}],
                "deliverables": {"links": {"source": "resolve", "port": "relationships"}},
            },
        }
    return ProjectPackage.model_validate(source)


def _application(path, *, blocked=False, malformed_projection=False):
    def respond(request):
        if "observation" in request.context:
            supported = request.context["observation"]["value"] == 18
            return {"supported": supported, "outcome": "supported" if supported else "requires_human_review",
                    "reasons": ["Test scientific assessment."], "qualifiers_preserved": True, "misleading": False}
        fragment = request.context["evidence_fragments"][0]["fragment_id"]
        return {"observations": [
            {"observation_id": f"reading-{code}", "entity_id": f"district-{code}", "entity_type": "district",
             "entity_label": f"District {code}", "attribute_id": "temperature", "value_json": str(value), "unit": "C",
             "evidence_fragment_ids": [fragment], "missing_reason": "", "conflict_group": "",
             "geographic_context_json": json.dumps({
                 "code": code, "grain": ["district"] if malformed_projection and code == "A" else "district",
             }),
             "temporal_context_json": '{"reference_date":"2024-06-01"}'}
            for code, value in ([("A", 18), ("B", 20)] if blocked else [("A", 18)])
        ]}
    return ResearchApplication(path, extraction_backend=MockReasoningBackend(respond), allow_unregistered_experimental=True)


def test_composed_formulation_preserves_authorized_reference_interface():
    source = _package(composed=False)
    expected = _package().extensions["artifact_workflow"]

    def propose(request):
        assert request.context["available_inputs"] == {"boundaries": "geographic_dataset"}
        return {
            "observation_views": [{"name": "measurements", "attributes": ["temperature"], "fields": [
                {"name": name, "path": path} for name, path in FIELDS.items()]}],
            "workflow": {"version": "1.0", "steps": [
                {"operation_id": "resolve", "capability_id": "geographic_reference_resolution",
                 "configuration_json": json.dumps(POLICY), "depends_on": [],
                 "bindings": [{"name": name, **binding} for name, binding in expected["steps"][0]["bindings"].items()]}],
                "deliverables": [{"name": "links", "source": "resolve", "port": "relationships"}]},
            "unresolved": [],
        }

    proposal = propose_composed_workflow(source, ArtifactFormulationRequest(
        objective=TASK.objective, inputs={"boundaries": "geographic_dataset"}, deliverables={"links": "scientific_dataset"},
    ), backend=MockReasoningBackend(propose), external_transfer_authorized=True)
    assert proposal.unresolved == ()
    candidate = build_composed_candidate(source, proposal, package_version="1.1.0")
    assert candidate.extensions["artifact_workflow"]["inputs"] == expected["inputs"]
    assert candidate.extensions["observation_handoff"]["reference_inputs"] == {"boundaries": "geographic_dataset"}
    assert "omitted_deliverables" not in proposal.model_dump(mode="json")


def test_composed_run_resumes_with_persisted_reference_and_releases_reviewed_source_lineage(tmp_path):
    application = _application(tmp_path)
    resource = _resource()
    result = application.execute_local(_package(), TASK, (EVIDENCE,), run_id="continuous", approval=PILOT,
                                       artifact_resources={"boundaries": resource}, max_operations=2)
    assert result.workflow.state is WorkflowState.PARTIALLY_COMPLETED
    application = _application(tmp_path)
    run = application.resume("continuous")
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, run.error
    service = application.artifact_workflows
    detail = service.inspect(run.run_id)
    transfer = run.operations["artifact-inputs"].output
    scope = ArtifactScope(project_id=run.workflow.project_id, package_digest=run.workflow.package_digest,
                          task_id=TASK.task_id, run_id=run.run_id)
    view = json.loads(service.store.read(transfer["artifacts"]["measurements"], scope=scope))
    ref = service.store.resolve(transfer["artifacts"]["boundaries"], scope=scope)
    assert tuple(detail["deliverables"]["links"]["input_ids"]) == (
        transfer["artifacts"]["measurements"], ref.artifact_id)
    assert ref.content_hash == hashlib.sha256(resource.content).hexdigest()
    assert ref.configuration["source_uri"] == REFERENCE_SOURCE
    observed = application.observations()[0]
    assert view[0]["observation_id"] == observed.observation_id
    assert view[0]["entity_id"] == observed.entity_id
    evidence = json.loads(view[0]["evidence_json"])[0]
    assert evidence["source_sha256"] == hashlib.sha256(EVIDENCE.content).hexdigest()
    assert evidence["artifact_id"] and evidence["locator"]
    assert evidence["publisher"] == "District monitoring office"
    assert evidence["source_locator"] == "2024 return, table 1"
    assert evidence["evidence_fidelity"] == "excerpt"
    with pytest.raises(ValueError, match="source observations individually"):
        service.review(run.run_id, decision=REVIEW)
    application.review.accept(observed.observation_id, reviewer_id="test-scientist", rationale="Checked test source.")
    assert service.review(run.run_id, decision=REVIEW).state is WorkflowState.COMPLETED
    links = json.loads(service.export(run.run_id, "links"))
    assert [(row["observation_id"], row["reference_id"], row["status"]) for row in links] == [
        (observed.observation_id, "A", "matched")]



def test_non_scalar_context_projection_retains_supported_evidence_and_withholds_link(tmp_path):
    application = _application(tmp_path, malformed_projection=True)
    run = application.execute_local(
        _package(), TASK, (EVIDENCE,), run_id="projection", approval=PILOT,
        artifact_resources={"boundaries": _resource()},
    ).workflow
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, {
        name: operation.error for name, operation in run.operations.items() if operation.error
    }
    scope = ArtifactScope(project_id=run.workflow.project_id, package_digest=run.workflow.package_digest,
                          task_id=TASK.task_id, run_id=run.run_id)
    service = application.artifact_workflows
    transfer = run.operations["artifact-inputs"].output
    observation, = application.observations()
    row, = json.loads(service.store.read(transfer["artifacts"]["measurements"], scope=scope))
    assert row["observation_id"] == observation.observation_id
    assert row["grain"] is None and json.loads(row["geographic_context_json"])["grain"] == ["district"]
    assert transfer["context_projection_issues"] == [{
        "dataset": "measurements", "observation_id": observation.observation_id,
        "field": "grain", "path": "geographic_context.grain", "reason": "non_scalar_context",
    }]
    link_ref = service.inspect(run.run_id)["deliverables"]["links"]
    link, = json.loads(service.store.read(link_ref["artifact_id"], scope=scope))
    assert link["reference_id"] is None and link["reason"] == "missing_grain"


def test_composed_run_keeps_scientifically_unresolved_rows_in_review(tmp_path):
    application = _application(tmp_path, blocked=True)
    run = application.execute_local(_package(blocked=True), TASK, (EVIDENCE,), run_id="partial", approval=PILOT,
                                   artifact_resources={"boundaries": _resource()}).workflow
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, run.error
    service = application.artifact_workflows
    transfer = run.operations["artifact-inputs"].output
    blocked = next(item for item in application.observations() if item.value == 20)
    admitted = next(item for item in application.observations() if item.value == 18)
    assert transfer["observation_ids"] == [admitted.observation_id]
    assert transfer["excluded_observations"] == [{"observation_id": blocked.observation_id,
        "attribute_id": "temperature", "disposition": "requires_human_review"}]
    application.review.accept(admitted.observation_id, reviewer_id="test-scientist", rationale="Checked test source.")
    with pytest.raises(ValueError, match="unresolved source observations"):
        service.review(run.run_id, decision=REVIEW)
    with pytest.raises(ValueError, match="accepted"):
        service.export(run.run_id, "links")


@pytest.mark.parametrize(("max_calls", "deferred"), [(2, True), (3, False)])
def test_composed_run_records_why_semantic_validation_requires_review(tmp_path, max_calls, deferred):
    application = _application(tmp_path, blocked=True)
    # Two entities yield two observations of the same declared attribute.
    package = _package(blocked=True)
    run = application.execute_local(
        package, TASK, (EVIDENCE,), run_id="semantic-budget", approval=PILOT,
        budget=ExecutionBudget(max_reasoning_calls=max_calls, max_tool_calls=0),
        artifact_resources={"boundaries": _resource()},
    ).workflow
    assert run.state is WorkflowState.REQUIRES_HUMAN_INPUT, run.error
    assert run.reasoning_calls == max_calls

    reopened = _application(tmp_path, blocked=True)
    observations = {row.value: row.observation_id for row in reopened.observations()}
    (retained,) = reopened.repository.validations_for(observations[18])
    (held,) = reopened.repository.validations_for(observations[20])
    assert retained.scientific_outcome == "supported_draft"
    assert "semantic_validation_deferred_reason" not in retained.details
    assert held.technical_valid is True
    assert held.scientific_outcome == held.details["scientific"]["disposition"] == "requires_human_review"
    assert held.details["requires_human_review"] is True
    assert held.details["authoritative"] is False
    if deferred:
        assert held.details["semantic_validation_deferred_reason"] == "reasoning_budget_exhausted"
        assert held.details["scientific_requirement_state"] == "computationally_deferred"
        assert held.details["scientific"]["semantic_backend_used"] is False
        assert "budget" in held.details["scientific"]["reasons"][0]
    else:
        assert "semantic_validation_deferred_reason" not in held.details
        assert held.details["scientific"]["semantic_backend_used"] is True
        assert "failed" in held.details["scientific"]["reasons"][0]

    transfer = run.operations["artifact-inputs"].output
    assert transfer["observation_ids"] == [observations[18]]
    assert transfer["excluded_observations"] == [{
        "observation_id": observations[20], "attribute_id": "temperature", "disposition": "requires_human_review",
    }]


@pytest.mark.parametrize("mode", ["missing", "generated_override", "evaluation_only"])
def test_composed_run_rejects_missing_or_unauthorized_resource_before_extraction(tmp_path, mode):
    resources, reason = {
        "missing": ({}, "declared reference"),
        "generated_override": ({"measurements": _resource(), "boundaries": _resource()}, "declared reference"),
        "evaluation_only": ({"boundaries": _resource(ArtifactAccess.EVALUATION_ONLY)}, "authorized runtime resources"),
    }[mode]
    application = _application(tmp_path)
    with pytest.raises(ValueError, match=reason):
        application.execute_local(_package(), TASK, (EVIDENCE,), run_id="invalid", approval=PILOT,
                                  artifact_resources=resources)
    assert application.observations() == ()


def test_materialization_rejects_a_foreign_run_reference(tmp_path):
    application = _application(tmp_path)
    package = _package()
    scope = ArtifactScope(project_id=package.project_id, package_digest=package_digest(package),
                          task_id=TASK.task_id, run_id="foreign")
    ref = application.artifact_workflows.store.put(_resource().content, artifact_type="geographic_dataset",
                                                   media_type="application/geo+json", **scope.model_dump())
    result = ProjectExecutionCompiler(default_capability_registry()).compile(
        package, TASK, approval=PILOT, artifact_inputs={"boundaries": ref.artifact_id},
    )
    assert result.report.executable, result.report.errors
    initial = application.execute_local(package, TASK, (EVIDENCE,), run_id="target", approval=PILOT,
                                        artifact_resources={"boundaries": _resource()}, max_operations=3).workflow
    # Exercise the registered handler at its trust boundary using an otherwise valid compiled graph.
    operation = next(item for item in result.workflow.operations if item.operation_id == "artifact-inputs")
    upstream = {key: initial.operations[key].output for key in operation.dependencies}
    context = OperationContext(run_id="target", workflow=result.workflow, operation=operation,
                               attempt_number=1, idempotency_key="target-materialization",
                               remaining_reasoning_calls=0, remaining_tool_calls=0)
    with pytest.raises(ValueError, match="reference resource.*scope"):
        application.artifact_workflows._materialize(context, upstream)


@pytest.mark.parametrize(("omitted_names", "publish_measurements", "expected"), [
    (["links"], True, True),
    ([], True, False),
    (["measurements"], True, False),
    (["links", "links"], True, False),
    (["links", "measurements"], False, False),
])
def test_partial_composition_requires_outputs_and_a_reason_for_every_omission(
    omitted_names, publish_measurements, expected,
):
    package = _package(composed=False)
    artifact_request = ArtifactFormulationRequest(
        objective=TASK.objective, inputs={"boundaries": "geographic_dataset"},
        deliverables={"measurements": "parquet_table", "links": "scientific_dataset"},
    )

    def respond(request):
        assert request.context["allow_partial_deliverables"] is True
        return {
            "observation_views": [{"name": "source_measurements", "attributes": ["temperature"], "fields": []}],
            "workflow": {"version": "1.0", "steps": [{
                "operation_id": "write-measurements", "capability_id": "parquet_export",
                "configuration_json": "{}", "depends_on": [],
                "bindings": [{"name": "dataset", "source": "input", "port": "source_measurements"}],
            }], "deliverables": [
                {"name": "measurements", "source": "write-measurements", "port": "dataset"},
            ] if publish_measurements else []},
            "omitted_deliverables": [
                {"name": name, "reason": "The source lacks scientific correspondence."} for name in omitted_names
            ],
            "unresolved": [],
        }

    result = propose_composed_workflow(
        package, artifact_request, backend=MockReasoningBackend(respond),
        external_transfer_authorized=True, allow_partial_deliverables=True,
    )
    if not expected:
        assert result.workflow is None
        assert result.unresolved
        return
    assert result.unresolved == ()
    assert result.omitted_deliverables == {"links": "The source lacks scientific correspondence."}
    candidate = build_composed_candidate(package, result, package_version="1.1.0")
    assert candidate.extensions["artifact_workflow"]["inputs"] == {"source_measurements": "scientific_dataset"}
    assert candidate.extensions["artifact_formulation_omissions"] == result.omitted_deliverables
    assert not result.observation_handoff.reference_inputs


def test_artifact_readback_advertises_input_port_keys_in_model_configuration():
    configuration = default_capability_registry().get("artifact_readback").configuration_parameters
    products = configuration["properties"]["products"]
    assert products["required"] == ["dataset"]
    assert set(products["propertyNames"]["enum"]) == {"dataset", "related_dataset"}


@pytest.mark.parametrize(("configured_names", "duplicate_target", "expected"), [
    (["population"], False, True),
    (["unknown"], False, False),
    (["population", "dataset"], False, False),
    (["population"], True, False),
])
def test_composed_readback_alias_requires_one_exact_input_binding(configured_names, duplicate_target, expected):
    package = _package(composed=False)
    request = ArtifactFormulationRequest(
        objective=TASK.objective, inputs={},
        deliverables={"population": "parquet_table", "readback": "artifact_readback_report"},
    )
    readback_bindings = [{"name": "dataset", "source": "render", "port": "dataset"}]
    if duplicate_target:
        readback_bindings.append({"name": "related_dataset", "source": "render", "port": "dataset"})
    response = {
        "observation_views": [{"name": "measurements", "attributes": ["temperature"], "fields": []}],
        "workflow": {"version": "1.0", "steps": [
            {"operation_id": "render", "capability_id": "parquet_export", "configuration_json": "{}",
             "depends_on": [], "bindings": [{"name": "dataset", "source": "input", "port": "measurements"}]},
            {"operation_id": "check", "capability_id": "artifact_readback", "depends_on": [],
             "configuration_json": json.dumps({"products": {
                 name: {"format": "parquet", "primary_key": ["observation_id"]} for name in configured_names
             }}), "bindings": readback_bindings},
        ], "deliverables": [
            {"name": "population", "source": "render", "port": "dataset"},
            {"name": "readback", "source": "check", "port": "report"},
        ]},
        "unresolved": [],
    }
    result = propose_composed_workflow(
        package, request, backend=MockReasoningBackend(response), external_transfer_authorized=True,
    )
    if not expected:
        assert result.workflow is None
        assert "configuration.products" in result.unresolved[0]
        return
    config = result.workflow.steps[1].configuration
    assert config == {"products": {"dataset": {"format": "parquet", "primary_key": ["observation_id"]}}}
    assert result.workflow.steps[1].bindings["dataset"] == result.workflow.deliverables["population"]
