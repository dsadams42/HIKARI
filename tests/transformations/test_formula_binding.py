from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.evidence.models import Derivation, Observation


ROOT = Path(__file__).resolve().parents[2]
CATALOG = ROOT / "benchmarks/phase_viii/oasis/scientific-formulas.json"
CASES = ROOT / "benchmarks/phase_vii/oasis/development/cases.json"


def _specification():
    from hikari.transformations import formula_models
    return formula_models.ScientificFormula.model_validate(json.loads(CATALOG.read_text())[0])


def _binding_data():
    return {
        "formula_id": "207283", "formula_version": "pdt-formula-priorities-2026-09-02",
        "arguments": [
            {"argument_id": "TotalNumberRooms", "source": "source_observation", "selector": "measure_value"},
            *[
                {"argument_id": name, "source": "analyst_assumption", "selector": f"scenario_{name}"}
                for name in ("guestsPerRoom", "percentOccupancy", "empPerRoom", "percentEmpNight")
            ],
        ],
    }


def _room(**changes):
    values = {
        "observation_id": "rooms", "entity_id": "conrad", "attribute_id": "measure_value",
        "value": 283, "unit": "rooms", "temporal_context": {"date": "2025-09-18"},
        "scientific_context": {"inventory_scope": "whole_property_guest_rooms_including_suites"},
        "evidence_fragment_ids": ["fragment-rooms"],
    }
    return Observation(**(values | changes))


def _execute(observations, parameters=None, *, formula=None, binding=None, derivations=None):
    from hikari.transformations import formula_models
    from hikari.transformations.formulas import execute_formula

    case = next(row["task"] for row in json.loads(CASES.read_text())
                if row["task"]["task_id"] == "oasis-p7-component-scenario-hamburg")
    return execute_formula(
        formula or _specification(), binding or formula_models.FormulaBinding.model_validate(_binding_data()),
        tuple(observations), entity_id="conrad", output_observation_id="estimate",
        parameters=case["parameters"] if parameters is None else parameters,
        derivations=derivations or {},
    )


def test_authorized_hypothetical_keeps_argument_and_measurement_lineage():
    outcome = _execute([_room()])
    assert outcome.applied
    draft = outcome.output_observation
    assert draft.value == pytest.approx(350.92)
    assert draft.unit == "person"
    assert draft.scientific_context["estimate_status"] == "hypothetical"
    provenance = draft.extensions["formula"]
    assert provenance["scenario_id"] == "hypothetical-hotel-night-v1"
    assert provenance["version"] == "pdt-formula-priorities-2026-09-02"
    arguments = provenance["arguments"]
    assert arguments["TotalNumberRooms"]["evidence_fragment_ids"] == ["fragment-rooms"]
    assert arguments["TotalNumberRooms"]["source"] == "source_observation"
    assert arguments["guestsPerRoom"]["source"] == "analyst_assumption"
    assert arguments["guestsPerRoom"]["value"] == 1.5
    assert outcome.derivation.input_observation_ids == ("rooms",)
    assert json.loads(outcome.derivation.computation) == provenance
    assert "guestsPerRoom" in " ".join(outcome.derivation.assumptions)


@pytest.mark.parametrize(("change", "reason"), [
    ({"value": None, "missing_reason": "No value"}, "TotalNumberRooms"),
    ({"unit": "person"}, "unit"),
    ({"temporal_context": {"date": "2024-09-18"}}, "period"),
    ({"scientific_context": {}}, "inventory_scope"),
    ({"scientific_context": {"inventory_scope": "planned_property_inventory"}}, "inventory_scope"),
    ({"entity_id": "another-hotel"}, "TotalNumberRooms"),
    ({"evidence_fragment_ids": ()}, "evidence"),
])
def test_bad_or_partial_room_observation_abstains(change, reason):
    room = _room(**change)
    outcome = _execute([room])
    assert not outcome.applied
    assert outcome.output_observation is None
    assert outcome.derivation is None
    assert reason in " ".join(outcome.warnings + outcome.missing_dependency_ids)
    assert room.value == change.get("value", 283)


def test_phase_vii_incomplete_scope_replay_retains_room_but_abstains():
    receipt = json.loads((ROOT / "benchmarks/phase_vii/oasis/receipts/hikari-development-projection.json").read_text())
    case = next(row for row in receipt["initial_frozen"]
                if row["case"] == "oasis-p7-component-scenario-hamburg")
    room = next(row for row in case["numeric_or_abstention_drafts"] if row["attribute"] == "measure_value")
    draft = _room(value=room["value"], unit=room["unit"], temporal_context=room["temporal_context_as_emitted"],
                  scientific_context={"scope_qualifier": room["scope_qualifier_as_emitted"]})
    outcome = _execute([draft])
    assert draft.value == 283
    assert not outcome.applied
    assert "inventory_scope" in " ".join(outcome.warnings)


def test_absent_assumption_cannot_fall_back_to_contextual_catalog_value():
    parameters = next(row["task"] for row in json.loads(CASES.read_text())
                      if row["task"]["task_id"] == "oasis-p7-component-scenario-hamburg")["parameters"]
    del parameters["scenario_guestsPerRoom"]
    outcome = _execute([_room()], parameters)
    assert not outcome.applied
    assert outcome.missing_dependency_ids == ("guestsPerRoom",)


def test_formula_requires_authorized_scenario_and_applicable_measurement():
    outcome = _execute([_room()], {"facility_class": "restaurant", "scenario_id": "test"})
    assert not outcome.applied
    assert "applicability" in " ".join(outcome.warnings).lower()


def test_qualified_input_preserves_scope_and_review_boundary():
    room = _room(uncertainty={"qualifier": "approximate", "reported_interval": [270, 290]})
    outcome = _execute([room])
    assert outcome.applied
    qualified = outcome.output_observation.uncertainty
    assert qualified["argument_qualifications"]["TotalNumberRooms"]["reported_interval"] == [270, 290]
    assert qualified["review_required"] is True
    assert outcome.derivation.uncertainty == qualified


def test_model_bindings_cannot_swap_assumptions_or_make_them_searchable():
    from hikari.transformations import formula_models

    formula = _specification()
    proposed = _binding_data()
    proposed["arguments"][1]["selector"] = "scenario_empPerRoom"
    with pytest.raises(ValueError, match="selector"):
        formula_models.validate_formula_bindings((formula,), (formula_models.FormulaBinding.model_validate(proposed),),
                                                 observation_attributes={"measure_value", "conditional_expected_persons"})
    proposed["arguments"][1] = {"argument_id": "guestsPerRoom", "source": "source_observation", "selector": "measure_value"}
    with pytest.raises(ValueError, match="source"):
        formula_models.validate_formula_bindings((formula,), (formula_models.FormulaBinding.model_validate(proposed),),
                                                 observation_attributes={"measure_value", "conditional_expected_persons"})


@pytest.mark.parametrize("expression", ["__import__('os')", "TotalNumberRooms ** guestsPerRoom",
                                        "TotalNumberRooms / [guestsPerRoom]", "UnknownName"])
def test_formula_only_accepts_declared_names_and_allowlisted_arithmetic(expression):
    from hikari.transformations import formula_models

    data = json.loads(CATALOG.read_text())[0]
    with pytest.raises(ValidationError, match="expression"):
        formula_models.ScientificFormula.model_validate(data | {"expression": expression})


def test_generic_formula_combines_derived_input_task_parameter_and_authorized_default():
    from hikari.transformations import formula_models

    formula = formula_models.ScientificFormula.model_validate({
        "formula_id": "flow-volume", "version": "1.0.0",
        "authority": "Example protocol author", "provenance": "Synthetic protocol revision 1",
        "purpose": "Example constant flow volume protocol.",
        "expression": "rate * duration * scale",
        "arguments": [
            {"argument_id": "rate", "definition": "Resolved average supply rate", "unit": "liter / minute",
             "allowed_sources": ["deterministic_derivation"]},
            {"argument_id": "duration", "definition": "Duration of the task interval", "unit": "minute",
             "allowed_sources": ["task_parameter"], "allowed_task_paths": ["minutes"]},
            {"argument_id": "scale", "definition": "Documented flow correction", "unit": "dimensionless",
             "allowed_sources": ["scientific_default"], "approved_quantity":
                 {"value": 0.5, "authority": "Lab protocol 1.0", "authorization": {"input_path": "apply_correction", "value": True}}},
            {"argument_id": "sensor_precision", "definition": "Optional report qualification", "unit": "liter / minute",
             "required": False, "allowed_sources": ["approved_constant"], "approved_quantity":
                 {"value": 0.02, "authority": "Sensor calibration receipt"}},
        ],
        "output": {"attribute_id": "volume", "unit": "liter", "definition": "Adjusted volume over interval",
                   "interpretation": "scientific_estimate"},
    })
    binding = formula_models.FormulaBinding.model_validate({
        "formula_id": "flow-volume", "formula_version": "1.0.0",
        "arguments": [
            {"argument_id": "rate", "source": "deterministic_derivation", "selector": "resolved_rate"},
            {"argument_id": "duration", "source": "task_parameter", "selector": "minutes"},
            {"argument_id": "scale", "source": "scientific_default"},
            {"argument_id": "sensor_precision", "source": "approved_constant"},
        ],
    })
    upstream = _room(attribute_id="resolved_rate", value=120, unit="liter / hour")
    lineage = Derivation(derivation_id="rate-derivation", input_observation_ids=("upstream",),
                         output_observation_id=upstream.observation_id, rule_id="mean-rate")
    not_authorized = _execute([upstream], {"minutes": 10}, formula=formula, binding=binding,
                              derivations={upstream.observation_id: lineage})
    assert not not_authorized.applied
    assert "scale" in not_authorized.missing_dependency_ids
    result = _execute([upstream], {"minutes": 10, "apply_correction": True}, formula=formula, binding=binding,
                      derivations={upstream.observation_id: lineage})
    assert result.output_observation.value == pytest.approx(10)
    arguments = result.output_observation.extensions["formula"]["arguments"]
    assert arguments["rate"]["derivation_id"] == "rate-derivation"
    assert arguments["rate"]["normalized_value"] == pytest.approx(2)
    assert arguments["duration"]["source"] == "task_parameter"
    assert arguments["scale"]["source"] == "scientific_default"
    assert arguments["sensor_precision"]["source"] == "approved_constant"


def test_adapter_compiles_formula_binding_and_runtime_keeps_partial_records(tmp_path):
    from hikari.adaptation.single_pass import SinglePassAdapter
    from hikari.application.services import EvidenceInput, ResearchApplication
    from hikari.backends.mock import MockReasoningBackend
    from hikari.compiler.compiler import ProjectExecutionCompiler
    from hikari.compiler.models import ExecutionApproval, ScientificTask
    from hikari.core.capability_registry import default_capability_registry
    from hikari.demonstrations.ingestion import ingest_collection
    from hikari.projects.loader import package_document

    example = tmp_path / "input" / "example_001"
    example.mkdir(parents=True)
    (example / "input.json").write_text('{"class":"hotel"}')
    (example / "output.csv").write_text("measure_value,conditional_expected_persons\n200,240.21\n")
    collection = ingest_collection(tmp_path / "input", tmp_path / "training")
    registry = default_capability_registry()
    bindings = _binding_data()

    def adapt(request):
        assert request.context["scientific_formulas"][0]["expression"] == _specification().expression
        return {
            "project_summary": "Collect dated room inventory and apply the authorized hypothetical method.",
            "scientific_objective": "Prepare room inventory drafts and conditional profiles.",
            "entity_types": ["hotel"],
            "attribute_definitions": [
                {"name": name, "description": name}
                for name in ("measure_value", "conditional_expected_persons")
            ],
            "knowledge_assertions": [], "task_variables": [], "conditional_requirements": [],
            "unresolved_requirements": [], "required_capabilities": ["evidence_extraction"],
            "additional_capability_gaps": [], "formula_bindings": [bindings],
        }

    result = SinglePassAdapter(MockReasoningBackend(adapt), registry).adapt(
        collection, project_name="Formula integration", scientific_formulas=(_specification(),),
    )
    package = result.package
    document = package_document(package)
    assert document["scientific_formulas"][0]["expression"] == _specification().expression
    assert document["formula_bindings"] == [bindings]
    assert not next(item for item in package.task_variables if item.input_path == "scenario_guestsPerRoom").required
    assert package.has_provisional_induced_rules
    assert result.ledger.assertions[-1].confirmation_required

    def extract(request):
        assert "conditional_expected_persons" in " ".join(request.constraints)
        source = request.context["evidence_fragments"][0]["fragment_id"]
        common = {
            "entity_id": "hotel-conrad", "entity_type": "hotel", "entity_label": "Conrad Hamburg",
            "unit": "rooms", "evidence_fragment_ids": [source], "missing_reason": "", "conflict_group": "",
            "geographic_context_json": "{}",
            "scientific_context_json": '{"inventory_scope":"whole_property_guest_rooms_including_suites"}',
            "temporal_context_json": '{"date":"2025-09-18"}',
        }
        return {"observations": [
            {**common, "observation_id": "inventory", "attribute_id": "measure_value", "value_json": "283"},
            {**common, "observation_id": "fabricated", "attribute_id": "conditional_expected_persons",
             "value_json": "12345", "unit": "person"},
        ]}

    params = next(row["task"]["parameters"] for row in json.loads(CASES.read_text())
                  if row["task"]["task_id"] == "oasis-p7-component-scenario-hamburg")
    params = {key: value for key, value in params.items() if key in {item.input_path for item in package.task_variables}}
    evidence = (EvidenceInput(source_uri="local:room", media_type="text/plain", content=(
        b"Conrad Hamburg opened on September 18, 2025. The property has 283 guest rooms including suites."
    )),)
    full = ScientificTask(task_id="full", objective=package.objective, parameters=params)
    missing = full.model_copy(update={"task_id": "partial", "parameters": {
        key: value for key, value in params.items() if key != "scenario_guestsPerRoom"
    }})
    compiler = ProjectExecutionCompiler(registry)
    assert compiler.compile(package, full, approval=ExecutionApproval.APPROVED).workflow is None
    pilot = compiler.compile(package, full, approval=ExecutionApproval.EXPERIMENTAL).workflow
    calculation = next(item for item in pilot.operations if item.capability_id == "evidence_synthesis")
    assert calculation.configuration["formula_bindings"] == [bindings]
    unresolved = full.model_copy(update={"task_id": "unresolved-identity"})
    unanchored = package.model_copy(update={
        "required_capabilities": (*package.required_capabilities, "entity_resolution"),
    })
    for trial, candidate in ((full, package), (missing, package), (unresolved, unanchored)):
        application = ResearchApplication(tmp_path / trial.task_id, extraction_backend=MockReasoningBackend(extract),
                                          allow_unregistered_experimental=True)
        run = application.execute_local(candidate, trial, evidence, run_id=trial.task_id,
                                        approval=ExecutionApproval.EXPERIMENTAL)
        workflow_state = run.workflow.operations["evidence-synthesis"].output
        observations = {item.attribute_id: item for item in application.observations()}
        assert observations["measure_value"].value == 283
        if trial == full:
            derived = observations["conditional_expected_persons"]
            assert derived.value == pytest.approx(350.92)
            provenance = application.repository.derivation_for_output(derived.observation_id)
            assert provenance.input_observation_ids == (observations["measure_value"].observation_id,)
            assert workflow_state["rule_diagnostics"][0]["requirements"][0]["observation_ids"] == [
                derived.observation_id
            ]
        elif trial == unresolved:
            assert set(observations) == {"measure_value"}
            assert not workflow_state["rule_abstentions"]
            issue, = workflow_state["rule_diagnostics"][0]["requirements"]
            assert issue["disposition"] == "incomplete_scientific_execution"
            assert issue["observation_ids"] == [observations["measure_value"].observation_id]
            assert "entity resolver" in issue["reason"]
        else:
            assert set(observations) == {"measure_value"}
            issue, = workflow_state["rule_abstentions"][0]["requirements"]
            assert issue["state"] == "missing_scientific_authority"
            assert issue["argument_id"] == "guestsPerRoom"


def test_dimensional_compiler_does_not_evaluate_an_arbitrary_denominator():
    from hikari.transformations import formula_models
    from hikari.transformations.formulas import validate_formula_units

    values = {
        "formula_id": "relative-concentration", "version": "1", "purpose": "Normalize a concentration contrast",
        "authority": "Test protocol", "provenance": "Synthetic method",
        "expression": "sample / (baseline - offset)",
        "arguments": [
            {"argument_id": name, "definition": name, "unit": "gram / liter", "allowed_sources": ["source_observation"]}
            for name in ("sample", "baseline", "offset")
        ],
        "output": {"attribute_id": "contrast", "unit": "dimensionless", "definition": "Normalization",
                   "interpretation": "scientific_estimate"},
    }
    validate_formula_units(formula_models.ScientificFormula.model_validate(values))
    with pytest.raises(ValueError, match="incompatible"):
        validate_formula_units(formula_models.ScientificFormula.model_validate(
            values | {"output": values["output"] | {"unit": "person"}}
        ))


def test_search_exclusions_include_explicit_disabled_observation_selector():
    from hikari.transformations import formula_models

    data = json.loads(CATALOG.read_text())[0]
    data["arguments"][0]["search_eligible"] = False
    formula = formula_models.ScientificFormula.model_validate(data)
    binding = formula_models.FormulaBinding.model_validate(_binding_data())
    protected = formula_models.non_acquirable_formula_fields((formula,), (binding,))
    assert {"measure_value", "conditional_expected_persons", "percentOccupancy", "scenario_percentOccupancy"} <= protected


def test_discovery_projection_retains_source_and_filters_non_searchable_formula_attributes():
    from hikari.acquisition.models import PublicRetrievalIntent
    from hikari.application.services import _formula_discovery_objective
    from hikari.core.contracts import AgentDefinition
    from hikari.coverage.models import CoverageObjective
    from hikari.discovery.service import DerivationComponentNeed, DiscoveryObjective
    from hikari.projects.models import ProjectPackage
    from hikari.transformations import formula_models

    package = ProjectPackage(
        package_version="0.1.0", project_id="formula-search", name="Fixture", objective="Preserve discovery goals.",
        required_capabilities=("evidence_synthesis", "coverage_assessment"), ontology={},
        coverage_objective=CoverageObjective(required_attributes=("measure_value",)),
        output_schema={"type": "object", "properties": {
            "measure_value": {"type": "integer"}, "conditional_expected_persons": {"type": "number"},
        }},
        agents=(AgentDefinition(agent_id="fixture", purpose="Support scoped measurements", instructions="Draft evidence.",
                                capabilities=("evidence_synthesis",), completion_criteria=("Draft useful evidence.",)),),
        scientific_formulas=(_specification(),), formula_bindings=(formula_models.FormulaBinding.model_validate(_binding_data()),),
    )
    full = next(row["task"]["parameters"] for row in json.loads(CASES.read_text())
                if row["task"]["task_id"] == "oasis-p7-component-scenario-hamburg")
    assert package.coverage_for_task(full).required_attributes == ("measure_value", "conditional_expected_persons")
    assert package.coverage_for_task({}).required_attributes == ("measure_value",)
    published = PublicRetrievalIntent(
        objective="Find the dated whole-property inventory.", required_attributes=("measure_value", "guestsPerRoom"),
        unresolved_attributes=("measure_value", "guestsPerRoom"),
    )
    objective = DiscoveryObjective(
        scientific_need="Find a source for formula inputs.", terminology=("hotel rooms",),
        required_attributes=("conditional_expected_persons", "scenario_percentOccupancy"),
        derivation_needs=(DerivationComponentNeed(
            derived_attribute_id="conditional_expected_persons", missing_attribute_ids=("measure_value", "guestsPerRoom"),
        ),),
        public_retrieval_intent=published,
    )
    projected = _formula_discovery_objective(package, objective)
    assert projected.required_attributes == ("measure_value",)
    assert projected.derivation_needs[0].missing_attribute_ids == ("measure_value",)
    assert projected.public_retrieval_intent.required_attributes == ("measure_value",)
    assert projected.public_retrieval_intent.unresolved_attributes == ("measure_value",)
    assert objective.public_retrieval_intent == published


def test_identity_normalization_preserves_source_observation_authority():
    rooms = _room()
    identity = Derivation(
        derivation_id="normalize-entity", input_observation_ids=("source-rooms",),
        output_observation_id=rooms.observation_id, rule_id="resolution-entity-conrad",
        computation='{"operation":"entity_resolution","chosen_entity_id":"conrad"}',
    )
    outcome = _execute([rooms], derivations={rooms.observation_id: identity})
    assert outcome.output_observation.value == pytest.approx(350.92)
    argument = outcome.output_observation.extensions["formula"]["arguments"]["TotalNumberRooms"]
    assert argument["source"] == "source_observation"
    assert argument["derivation_id"] == identity.derivation_id


def test_room_present_but_ineligible_is_not_reported_as_absent():
    from hikari.transformations.formula_models import FormulaBinding
    from hikari.transformations.formulas import execute_formula

    task = next(row["task"] for row in json.loads(CASES.read_text())
                if row["task"]["task_id"] == "oasis-p7-component-scenario-hamburg")
    parameters = {key: value for key, value in task["parameters"].items() if key != "scenario_guestsPerRoom"}
    room = _room()
    result = execute_formula(
        _specification(), FormulaBinding.model_validate(_binding_data()), (),
        entity_id="conrad", output_observation_id="estimate", parameters=parameters,
        derivations={}, diagnostic_observations=(room,),
    )
    assert not result.applied
    assert result.missing_dependency_ids == ("guestsPerRoom",)
    requirements = {item.argument_id: item for item in result.requirement_issues}
    assert requirements["TotalNumberRooms"].state.value == "available_awaiting_validation"
    assert requirements["TotalNumberRooms"].observation_ids == ("rooms",)
    assert requirements["guestsPerRoom"].state.value == "missing_scientific_authority"


def test_existing_room_value_without_effective_date_is_incomplete_execution():
    result = _execute([_room(temporal_context={"event": "opening"})])
    assert not result.applied
    assert result.missing_dependency_ids == ()
    issue, = result.requirement_issues
    assert issue.argument_id == "TotalNumberRooms"
    assert issue.state.value == "extracted_not_assembled"
    assert issue.observation_ids == ("rooms",)
