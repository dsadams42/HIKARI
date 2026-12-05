from pathlib import Path

import pytest

from hikari.adaptation.ledger import KnowledgeOrigin
from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.backends.mock import MockReasoningBackend
from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import ingest_collection
from hikari.initialization.models import OnboardingMode
from hikari.initialization.service import InitializationOutcome, ProjectInitializationService
from hikari.projects.loader import package_digest
from hikari.projects.models import KnowledgeStatus


def candidate(
    tmp_path: Path, *, operator: str = "ratio", expected: object = True, alternatives: bool = True,
    cite_demonstrations: bool = True,
):
    root = tmp_path / "demonstrations"
    for index, (cases, eligible, ratio, flag) in enumerate(((2, 10, 0.2, True), (3, 5, 0.6, False))):
        folder = root / f"example_{index:03d}"
        folder.mkdir(parents=True)
        (folder / "input.json").write_text('{"include_rate": %s}' % str(flag).lower())
        (folder / "output.csv").write_text(f"cases,eligible,rate\n{cases},{eligible},{ratio}\n")
    demos = ingest_collection(root, tmp_path / "ingested")
    ids = [item.demonstration_id for item in demos.demonstrations]
    proposal = {
        "project_summary": "Collect a rate and its reported inputs.",
        "scientific_objective": "Derive an evidence-backed rate.",
        "entity_types": ["site"],
        "attribute_definitions": [
            {"name": name, "description": name} for name in ("cases", "eligible", "rate")
        ],
        "knowledge_assertions": [],
        "task_variables": [
            {"input_path": "include_rate", "description": "Whether to calculate a rate.", "data_type": "boolean"}
        ],
        "conditional_requirements": [
            {
                "condition": [{"input_path": "include_rate", "operator": "equals", "value": True}],
                "requirement": "Apply the approved rate method when requested.",
                "supporting_demonstration_ids": ids,
                "executable_rule_id": "compute-rate",
            }
        ],
        "unresolved_requirements": [],
        "required_capabilities": ["evidence_extraction"],
        "additional_capability_gaps": [],
        "executable_rules": [{
            "rule_id": "compute-rate",
            "description": "The examples are consistent with cases divided by eligible records.",
            "operator": operator,
            "input_attributes": ["cases", "eligible"],
            "output_attribute": "rate",
            "condition": {"input_path": "include_rate", "operator": "equals", "value": expected},
            "supporting_demonstration_ids": ids if cite_demonstrations else [],
            "alternative_interpretations": ["Historic values may have been reported directly."],
        }],
    }
    if not alternatives:
        proposal["executable_rules"][0].pop("alternative_interpretations")
    capabilities = default_capability_registry()
    return SinglePassAdapter(MockReasoningBackend(proposal), capabilities).adapt(
        demos, project_name="Synthetic rate"
    )


def test_induced_ratio_is_linked_to_evidence_and_restricted_to_pilot(tmp_path):
    result = candidate(tmp_path)
    package = result.package
    rule = package.declarative_rules[0]
    assert rule.condition["value"] is True
    assert rule.input_attribute_ids == ("cases", "eligible")
    record = package.induced_scientific_rules[0]
    assertion = next(item for item in result.ledger.assertions if item.assertion_id == record.assertion_id)
    assert assertion.confirmation_required and not assertion.authoritative
    assert len(assertion.supporting_demonstration_ids) == 2
    assert assertion.alternative_interpretations
    task = ScientificTask(task_id="sample", objective=package.objective, parameters={"include_rate": True})
    compiler = ProjectExecutionCompiler(default_capability_registry())
    pilot = compiler.compile(package, task, approval=ExecutionApproval.EXPERIMENTAL)
    assert pilot.workflow is not None
    assert "evidence_synthesis" in {item.capability_id for item in pilot.workflow.operations}
    assert not pilot.workflow.enforced_requirement_ids
    assert compiler.compile(package, task, approval=ExecutionApproval.APPROVED).workflow is None


def test_uncited_method_is_retained_for_review_without_demonstration_status(tmp_path):
    result = candidate(tmp_path, cite_demonstrations=False)
    package = result.package
    record = package.induced_scientific_rules[0]
    assertion = next(item for item in result.ledger.assertions if item.assertion_id == record.assertion_id)
    rule = next(item for item in package.knowledge_rules if item.rule_id == record.assertion_id)
    assert assertion.origin is KnowledgeOrigin.MODEL_GENERATED_HYPOTHESIS
    assert assertion.status is KnowledgeStatus.TENTATIVELY_INFERRED
    assert assertion.confirmation_required and not assertion.authoritative
    assert not assertion.supporting_demonstration_ids
    assert rule.status is KnowledgeStatus.UNRESOLVED
    assert not rule.supporting_demonstration_ids
    assert record.confirmed_by is None

    task = ScientificTask(task_id="sample", objective=package.objective, parameters={"include_rate": True})
    compiler = ProjectExecutionCompiler(default_capability_registry())
    assert compiler.compile(package, task, approval=ExecutionApproval.EXPERIMENTAL).workflow is not None
    assert compiler.compile(package, task, approval=ExecutionApproval.APPROVED).workflow is None
    draft = InitializationOutcome(
        mode=OnboardingMode.DEMONSTRATION_DRIVEN, package=package, ledger=result.ledger,
    )
    confirmed = ProjectInitializationService().confirm_induced_rule(
        draft, record.rule_id, actor="scientist", rationale="Reviewed the calculation and its operands.",
    )
    assert confirmed.ledger.assertions[-1].status is KnowledgeStatus.HUMAN_CONFIRMED
    assert not confirmed.ledger.assertions[-1].supporting_demonstration_ids
    assert compiler.compile(confirmed.package, task, approval=ExecutionApproval.APPROVED).workflow is not None


@pytest.mark.parametrize(("operator", "expected"), [("ratio", "true"), ("arbitrary_python", True)])
def test_invalid_induced_rule_remains_visible_and_cannot_execute(tmp_path, operator, expected):
    result = candidate(tmp_path, operator=operator, expected=expected, alternatives=False)
    assert not result.package.declarative_rules
    assert not result.report.executable_with_current_capabilities
    assert any("compute-rate" in gap.requirement for gap in result.report.capability_gaps)
    assert any(item.scope.get("binding_error") for item in result.ledger.assertions)


def test_scientist_can_confirm_or_put_one_method_on_hold(tmp_path):
    result = candidate(tmp_path)
    draft = InitializationOutcome(
        mode=OnboardingMode.DEMONSTRATION_DRIVEN, package=result.package, ledger=result.ledger,
    )
    service = ProjectInitializationService()
    confirmed = service.confirm_induced_rule(
        draft, "compute-rate", actor="scientist", rationale="Supplied numerator and eligible population match.",
    )
    assert confirmed.parent_package_digest == package_digest(draft.package)
    assert confirmed.package.declarative_rules == draft.package.declarative_rules
    assert confirmed.ledger.assertions[-1].status is KnowledgeStatus.HUMAN_CONFIRMED
    task = ScientificTask(task_id="sample", objective=draft.package.objective, parameters={"include_rate": True})
    compiler = ProjectExecutionCompiler(default_capability_registry())
    executed = compiler.compile(confirmed.package, task, approval=ExecutionApproval.APPROVED)
    assert executed.workflow is not None and len(executed.workflow.enforced_requirement_ids) == 1

    withheld = service.withhold_induced_rule(
        draft, "compute-rate", actor="scientist", rationale="These counts have different denominators.",
    )
    assert withheld.parent_package_digest == package_digest(draft.package)
    assert withheld.ledger.assertions[-1].status is KnowledgeStatus.UNRESOLVED
    assert not withheld.package.declarative_rules
    assert withheld.package.capability_gaps
    assert compiler.compile(withheld.package, task, approval=ExecutionApproval.EXPERIMENTAL).workflow is None


def test_explicit_link_without_a_scheduled_consumer_is_rejected(tmp_path):
    result = candidate(tmp_path)
    draft = InitializationOutcome(
        mode=OnboardingMode.DEMONSTRATION_DRIVEN, package=result.package, ledger=result.ledger,
    )
    confirmed = ProjectInitializationService().confirm_induced_rule(
        draft, "compute-rate", actor="scientist", rationale="The inputs share a scope.",
    )
    package = confirmed.package
    other_capabilities = tuple(item for item in package.required_capabilities if item != "evidence_synthesis")
    package = type(package).model_validate({
        **package.model_dump(), "induced_scientific_rules": (), "required_capabilities": other_capabilities,
        "agents": (package.agents[0].model_copy(update={"capabilities": other_capabilities}),),
    })
    compiler = ProjectExecutionCompiler(default_capability_registry())
    task = ScientificTask(task_id="sample", objective=package.objective, parameters={"include_rate": True})
    assert compiler.compile(package, task, approval=ExecutionApproval.APPROVED).workflow is None


@pytest.mark.parametrize("condition_active", [True, False])
def test_computed_field_cannot_enter_as_evidence_when_rule_applies(tmp_path, condition_active):
    package = candidate(tmp_path).package

    def reason(request):
        if not request.request_id.startswith("extract-"):
            return {
                "supported": True, "outcome": "supported", "reasons": ["Synthetic fixture."],
                "qualifiers_preserved": True, "misleading": False,
            }
        source = request.context["evidence_fragments"][0]["fragment_id"]
        common = {
            "entity_id": "site", "entity_type": "site", "entity_label": "Site",
            "unit": "", "evidence_fragment_ids": [source], "missing_reason": "",
            "conflict_group": "", "geographic_context_json": "{}",
            "scientific_context_json": "{}", "temporal_context_json": "{}",
        }
        return {"observations": [
            {**common, "observation_id": "a", "attribute_id": "cases", "value_json": "2"},
            {**common, "observation_id": "b", "attribute_id": "eligible", "value_json": "5"},
            {**common, "observation_id": "c", "attribute_id": "record", "value_json": '{"rate": 0.9}'},
        ]}

    application = ResearchApplication(
        tmp_path / "workspace", extraction_backend=MockReasoningBackend(reason),
        allow_unregistered_experimental=True,
    )
    application.execute_local(
        package, ScientificTask(task_id="sample", objective=package.objective,
                                parameters={"include_rate": condition_active}),
        (EvidenceInput(source_uri="local:sample", media_type="text/plain", content=b"Site: two cases and five eligible."),),
        run_id="calculation", approval=ExecutionApproval.EXPERIMENTAL,
    )
    observations = {item.attribute_id: item for item in application.observations()}
    assert set(observations) == {"cases", "eligible", "rate"}
    assert observations["rate"].value == pytest.approx(0.4 if condition_active else 0.9)
    derivation = application.repository.derivation_for_output(observations["rate"].observation_id)
    if condition_active:
        assert derivation is not None and derivation.rule_id == "compute-rate"
        assert len(derivation.input_observation_ids) == 2
    else:
        assert derivation is None


def test_reported_count_units_bind_without_equating_persons_and_components():
    from hikari.adaptation.induced_rules import InductionSources, ValidationConstraintProposal, materialize_induced_methods
    from hikari.evidence.models import Observation
    from hikari.validation.deterministic import DeterministicObservationValidator
    from hikari.validation.models import ConstraintStatus, ScientificValidationPolicy

    induced = materialize_induced_methods(
        (), (ValidationConstraintProposal(
            rule_id="count-domain", description="Count people at the reported scope.",
            attribute="population", expected_type="integer", target_unit="person", minimum=0,
            supporting_demonstration_ids=("example-one",),
        ),), properties={"population": {"type": "integer"}}, variables=(), package_version="0.1.0",
        sources=InductionSources(demonstration_ids=frozenset({"example-one"})),
    )
    assert not induced.gaps
    constraint, = induced.constraints
    policy = ScientificValidationPolicy(policy_id="count", version="1.0.0", constraints=(
        constraint.model_copy(update={"status": ConstraintStatus.AUTHORITATIVE}),
    ))
    observation = Observation(observation_id="count", entity_id="group", attribute_id="population", value=12, unit="people")
    validator = DeterministicObservationValidator()
    assert validator.validate(observation, policy, ()).valid
    for unit in ("room", "site", "dimensionless"):
        assert not validator.validate(observation.model_copy(update={"unit": unit}), policy, ()).valid
