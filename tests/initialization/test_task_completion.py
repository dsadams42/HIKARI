import json

import pytest
from pydantic import ValidationError

from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.initialization.design_replay import DesignReplayCase, rehearse_design
from hikari.initialization.elicitation import Elicitation, IntakeInput
from hikari.initialization.guided import build_guided_workflow
from hikari.initialization.workflow_feasibility import review_candidate_workflow
from hikari.coverage.models import CoverageObjective
from hikari.projects.models import ProjectPackage, TaskCompletionRule
from hikari.projects.output_design import OutputDesign
from test_reviewed_induction import FIXTURES, reviewed_case, station_extraction
from test_workflow_feasibility import assessment, plan, step


@pytest.mark.parametrize("source_layout", ["together", "split", "missing"])
def test_product_induction_demonstrates_follow_up_and_stopping(tmp_path, source_layout):
    fields = ("width", "certification")
    entity = "Aster Pump"
    spec_uri = "https://catalog.example/specification"
    registry_uri = "https://registry.example/certificate"
    corpus = tmp_path / "sources.json"
    corpus.write_text(json.dumps({
        "searches": {
            "pump official report": [{"uri": spec_uri, "title": "Pump width official specification"}],
            f"{entity} certification official report": [
                {"uri": registry_uri, "title": "Aster Pump certification"}
            ] if source_layout == "split" else [],
        },
        "documents": {
            spec_uri: {"media_type": "text/plain", "content": "Aster Pump width 30 cm."
                       + (" Aster Pump certification C7." if source_layout == "together" else "")},
            registry_uri: {"media_type": "text/plain", "content": "Aster Pump certification C7."},
        },
    }), encoding="utf-8")

    def respond(request):
        request_id = request.request_id
        if "-feasibility-" in request_id:
            return plan(
                step("discover", "information_discovery"), step("fetch", "information_acquisition", "discover"),
                step("parse", "document_parsing", "fetch"), step("read", "evidence_extraction", "parse"),
                evidence_mode="replay",
            )
        if request_id.startswith("methods-"):
            return {
                "summary": "Link specifications and registry evidence by model.",
                "domain_summary": "Certifications apply to specific models.",
                "geographic_search": "not_material",
                "modules": [{
                    "module_id": "evidence", "purpose": "Complete the cited inventory.",
                    "capabilities": ["coverage_assessment"], "inputs": ["Catalog", "Registry"],
                    "outputs": ["Cited product row"], "failure_behavior": "Report the remaining fields.",
                    "source_ids": [], "checks": [{"check_id": "complete", "scenario": "A specification is partial.",
                                                  "expected": "Search the same product for the missing field."}],
                }],
            }
        if request_id.startswith("formulation-"):
            return {
                "formulation": {
                    "project_summary": "Cited product inventory.",
                    "scientific_objectives": ["Find model dimensions and certificates."],
                    "target_entities": [{"entity_type": "product", "description": "A product model."}],
                    "attributes": [{"attribute_id": field, "description": field, "json_type": kind,
                                    "required": True} for field, kind in zip(fields, ("number", "string"), strict=True)],
                    "evidence_requirements": ["Cite both fields."],
                    "source_categories": ["Specifications", "Registries"], "search_terminology": ["pump"],
                    "validation_requirements": ["Match the document to the model."],
                    "methodology_alternatives": [
                        {"alternative_id": "catalog", "description": "Start with model specifications.",
                         "tradeoffs": ["Registry may be needed."]},
                        {"alternative_id": "registry", "description": "Start with certification.",
                         "tradeoffs": ["Dimensions may be elsewhere."]},
                    ],
                    "required_capabilities": ["evidence_extraction", "entity_resolution"],
                },
                "collection_policy": {"max_rounds": 2, "max_requests": 8, "completion_rules": [
                    {"required_fields": list(fields)},
                ]},
            }
        if request_id.startswith("critique-"):
            return {"checks": [{"check_id": "complete", "disposition": "satisfied",
                                "reason": "The controller uses the reviewed rule.",
                                "references": ["policy:collection"]}]}
        if request_id.startswith("semantic-validation-"):
            return {"supported": True, "outcome": "supported", "reasons": ["Model and value match."],
                    "qualifiers_preserved": True, "misleading": False}
        if request_id.startswith("extract-"):
            fragment = request.context["evidence_fragments"][0]
            return {"observations": [{
                "observation_id": field, "entity_id": "aster", "entity_label": entity, "entity_type": "product",
                "attribute_id": field, "value_json": value, "unit": unit,
                "missing_reason": "", "conflict_group": "", "geographic_context_json": "",
                "evidence_fragment_ids": [fragment["fragment_id"]],
            } for field, value, unit in (("width", "30", "cm"), ("certification", '"C7"', ""))
                if field in fragment["content"]]}
        return assessment()

    backend = MockReasoningBackend(respond)
    engine = Elicitation(tmp_path / "intake", backend)
    session = engine.start(IntakeInput(project_id="product-inventory", workflow_id="catalog",
                                     objective="Collect product widths and certification codes."))
    session = engine.advance(session.session_id, authorized=True)
    session = engine.confirm_output_design(session.session_id, OutputDesign.model_validate({
        "fields": [{"name": field, "data_type": kind, "required": True}
                   for field, kind in zip(fields, ("number", "string"), strict=True)],
    }), revision=session.revision)
    session = engine.set_evidence_route(session.session_id, "replay", revision=session.revision)
    engine.assess_feasibility(session.session_id, authorized=True)
    output = tmp_path / "candidate"
    stop = "maximum_rounds_reached" if source_layout == "missing" else "row_quota_reached"
    outcome, _ = build_guided_workflow(
        engine, session.session_id, project_name="Synthetic product inventory", authorized=True,
        acknowledge_pilot_assumptions=False, output=output, backend=backend,
        design_review_options={"max_revisions": 0},
        design_replay=(DesignReplayCase(terminology=("pump",), expected_stop_reason=stop), corpus),
    )
    review = review_candidate_workflow(outcome.package)
    assert review["status"] == "ready_for_review", review["blockers"]
    rule, = review["completion_rules"]
    assert rule["required_fields"] == list(fields)
    assert rule["verification"]["partial"]["next_search_fields"] == ["certification"]
    replay = review["induction_design_review"]["attempts"][0]["rehearsal"]
    assert replay["stop_reason"] == stop
    assert replay["complete_rows"] == int(source_layout != "missing")
    assert replay["rounds"][0]["complete_rows"] == int(source_layout == "together")
    if source_layout == "together":
        assert len(replay["rounds"]) == 1
    else:
        assert replay["rounds"][1]["target_entity"] == entity
        assert replay["rounds"][1]["targeted_fields"] == ["certification"]
    if source_layout == "missing":
        assert [item["attribute"] for item in replay["draft_observations"]] == ["width"]


def test_scoped_completion_rule_changes_compiled_coverage_and_rejects_incomplete_scope(tmp_path):
    package, _, trace = reviewed_case(tmp_path, scoped=True)
    assert trace["status"] == "ready_for_scientist", trace["attempts"][-1]
    assert len(package.demonstration_ids) == 2
    assert {rule.case_values for rule in package.collection_policy.completion_rules} == {("thermal",), ("chemical",)}
    compiler = ProjectExecutionCompiler(default_capability_registry())
    for survey, required, alternatives in [("thermal", ["temperature"], []),
                                            ("chemical", [], [["conductance"]])]:
        task = ScientificTask(task_id="test", objective=package.objective, parameters={"survey": survey})
        result = compiler.compile(package, task, approval=ExecutionApproval.EXPERIMENTAL,
                                  externally_satisfied_capabilities=PRE_WORKFLOW_CAPABILITY_ORDER)
        assert result.workflow is not None, result.report.errors
        operation = next(item for item in result.workflow.operations if item.capability_id == "coverage_assessment")
        assert operation.configuration["coverage_objective"]["required_attributes"] == required
        assert operation.configuration["coverage_objective"]["entity_evidence_alternatives"] == alternatives
        replay = rehearse_design(
            package, DesignReplayCase(parameters={"survey": survey}, terminology=("station",),
                                               expected_stop_reason="row_quota_reached"),
            FIXTURES / "station-replay.json", output=tmp_path / survey,
            backend=MockReasoningBackend(station_extraction),
        )
        assert replay["supports_clearance"], replay
        assert len(replay["rounds"]) == (1 if survey == "thermal" else 2)
        if survey == "chemical":
            assert replay["rounds"][1]["targeted_fields"] == ["conductance"]
    with pytest.raises(ValueError, match="demonstrated task case"):
        package.coverage_for_task({"survey": "unknown"})
    data = package.model_dump(mode="json")
    shape = data["collection_policy"]["completion_rules"]
    data["collection_policy"]["completion_rules"] = shape[:1]
    with pytest.raises(ValidationError, match="one completion rule for each"):
        ProjectPackage.model_validate(data)
    data["collection_policy"]["completion_rules"] = shape
    data["extensions"]["output_design"] = {"fields": [{"name": "temperature", "required": True}]}
    with pytest.raises(ValidationError, match="preserve confirmed"):
        ProjectPackage.model_validate(data)


def test_scoped_rule_preserves_an_explicit_observation_minimum():
    coverage = CoverageObjective(required_attributes=("temperature", "conductance"), minimum_supported_observations=2)
    rule = TaskCompletionRule(required_fields=("temperature",))
    assert rule.apply(coverage).minimum_supported_observations == 2
    assert rule.apply(coverage, derive_minimum=True).minimum_supported_observations == 1
