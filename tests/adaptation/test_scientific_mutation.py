from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.adaptation.ledger import KnowledgeOrigin
from hikari.adaptation.scientific_mutation import (
    ScientificMutationProposal,
    apply_scientific_mutation,
    apply_scientific_mutation_with_receipt,
    mutation_context,
    scientific_configuration_digest,
)
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry
from hikari.projects.loader import package_digest
from hikari.projects.models import KnowledgeStatus, ProjectPackage

CAPABILITIES = {"evidence_extraction", "scientific_validation"}
GUIDANCE = (
    "If the source gives a lower bound, preserve the qualifier with the reported value."
)


def package() -> ProjectPackage:
    return ProjectPackage.model_validate(
        {
            "package_version": "1.2.3-experiment",
            "project_id": "river-science",
            "name": "River Science",
            "objective": "Extract reported pond measurements from supplied station reports.",
            "ontology": {
                "entity_types": ["station"],
                "attributes": ["reading", "estimated"],
            },
            "output_schema": {
                "properties": {
                    "reading": {"type": "number"},
                    "estimated": {"type": "number"},
                }
            },
            "required_capabilities": [
                "evidence_extraction",
                "scientific_validation",
                "deterministic_transformation",
            ],
            "agents": [
                {
                    "agent_id": "extractor",
                    "purpose": "Read station reports.",
                    "instructions": "Use the supplied evidence.",
                    "capabilities": ["evidence_extraction"],
                    "completion_criteria": ["Return traceable observations."],
                },
                {
                    "agent_id": "validator",
                    "purpose": "Validate measurements.",
                    "instructions": "Check units and citations.",
                    "capabilities": ["scientific_validation"],
                    "completion_criteria": ["Return a reviewable draft."],
                },
            ],
            "knowledge_rules": [
                {
                    "rule_id": "verified-method",
                    "category": "extraction",
                    "statement": "Use the reported measurement.",
                    "status": "human_confirmed",
                },
                {
                    "rule_id": "draft",
                    "category": "extraction",
                    "statement": "Find the closest measurement.",
                    "status": "tentatively_inferred",
                    "supporting_demonstration_ids": ["demo-001"],
                },
            ],
            "demonstration_ids": ["demo-001"],
            "task_variables": [
                {
                    "variable_id": "usual",
                    "input_path": "usual",
                    "description": "Primary multiplier",
                    "data_type": "number",
                },
                {
                    "variable_id": "alternate",
                    "input_path": "alternate",
                    "description": "Alternate multiplier",
                    "data_type": "number",
                },
            ],
            "scientific_formulas": [
                {
                    "formula_id": "convert-reading",
                    "version": "v1",
                    "purpose": "Convert the reported reading.",
                    "authority": "Study protocol",
                    "provenance": "Public protocol",
                    "expression": "value * multiplier",
                    "arguments": [
                        {
                            "argument_id": "value",
                            "definition": "Measured input",
                            "unit": "metre",
                            "allowed_sources": ["source_observation"],
                            "search_eligible": True,
                        },
                        {
                            "argument_id": "multiplier",
                            "definition": "Provided multiplier",
                            "unit": "dimensionless",
                            "allowed_sources": ["analyst_assumption"],
                            "allowed_task_paths": ["usual", "alternate"],
                        },
                    ],
                    "output": {
                        "attribute_id": "estimated",
                        "unit": "metre",
                        "definition": "Converted reading",
                        "interpretation": "scientific_estimate",
                    },
                }
            ],
            "formula_bindings": [
                {
                    "formula_id": "convert-reading",
                    "formula_version": "v1",
                    "arguments": [
                        {
                            "argument_id": "value",
                            "source": "source_observation",
                            "selector": "reading",
                        },
                        {
                            "argument_id": "multiplier",
                            "source": "analyst_assumption",
                            "selector": "usual",
                        },
                    ],
                }
            ],
        }
    )


def proposal(parent, operation, **updates):
    return ScientificMutationProposal.model_validate(
        {
            "parent_digest": package_digest(parent),
            "addressed_feedback_ids": ["review-01"],
            "scientific_hypothesis": "Preserving source qualifiers should reduce the loss of supported partial results.",
            "operation": operation,
            "expected_scientific_behavior": "Keep a supported bound as a partial observation.",
            "constraints_to_preserve": ["Do not change the measurement meaning."],
            "limitations": ["This is a provisional method for supervised review."],
            **updates,
        }
    )


def apply(parent, operation):
    return apply_scientific_mutation(
        parent, proposal(parent, operation), available_capabilities=CAPABILITIES
    )


def test_extraction_mutation_is_deterministic_and_records_a_existing_ledger_entry(
    tmp_path,
):
    parent = package()
    operation = {
        "kind": "add_extraction_guidance",
        "agent_id": "extractor",
        "guidance": GUIDANCE,
    }
    change = proposal(parent, operation)
    receipt = apply_scientific_mutation_with_receipt(
        parent, change, available_capabilities=CAPABILITIES
    )
    child = receipt.package

    assert child == apply(parent, operation)
    assert receipt == apply_scientific_mutation_with_receipt(
        parent, change, available_capabilities=CAPABILITIES
    )
    assert child.agents[0].instructions.startswith(parent.agents[0].instructions)
    assert GUIDANCE in child.agents[0].instructions
    assert child.agents[1] == parent.agents[1]
    assert child.package_version.startswith("1.2.4-")
    assert child.project_id == parent.project_id
    assert child.output_schema == parent.output_schema
    assert child.scientific_formulas == parent.scientific_formulas
    assert child.demonstration_ids == parent.demonstration_ids
    assert scientific_configuration_digest(child) != scientific_configuration_digest(
        parent
    )
    assert {section.field for section in receipt.receipt.diff} == {
        "agents",
        "package_version",
        "knowledge_ledger_refs",
    }
    assertion = receipt.receipt.knowledge_ledger.assertions[-1]
    assert assertion.origin is KnowledgeOrigin.EXPERIMENTAL_REFINEMENT
    assert assertion.confirmation_required and not assertion.authoritative
    assert assertion.scope["parent_digest"] == package_digest(parent)
    assert assertion.scope["addressed_feedback_ids"] == ["review-01"]
    assert assertion.assertion_id == child.knowledge_ledger_refs[-1]
    registry = PackageLifecycleRegistry(Database(tmp_path / "packages.sqlite"))
    registry.register(parent)
    assert registry.register(
        child, parent_digest=package_digest(parent)
    ).package_digest == package_digest(child)


def test_mutation_context_and_schema_list_narrowly_editable_options():
    parent = package()
    context = mutation_context(parent, available_capabilities=CAPABILITIES)
    assert context["parent_digest"] == package_digest(parent)
    assert context["extraction_agents"] == [
        {"agent_id": "extractor", "instructions": "Use the supplied evidence."}
    ]
    assert context["literal_quote_attributes"] == ["reading"]
    assert {rule["rule_id"] for rule in context["provisional_knowledge"]} == {"draft"}
    assert "package" not in context
    schema = ScientificMutationProposal.model_json_schema()
    assert "anyOf" in schema["properties"]["operation"]
    assert all(
        value["additionalProperties"] is False for value in schema["$defs"].values()
    )


@pytest.mark.parametrize(
    "raw",
    [
        {"kind": "replace", "path": "/scientific_formulas", "value": []},
        {
            "kind": "add_extraction_guidance",
            "agent_id": "extractor",
            "guidance": GUIDANCE,
            "allowed_tools": ["network"],
        },
        {
            "kind": "add_provisional_knowledge",
            "category": "extraction",
            "statement": "Research hypothesis",
            "status": "human_confirmed",
        },
    ],
)
def test_proposal_rejects_arbitrary_paths_permissions_and_claims_of_authority(raw):
    with pytest.raises(ValidationError):
        proposal(package(), raw)


def test_mutations_reject_parent_mismatch_protected_targets_and_no_ops():
    parent = package()
    with pytest.raises(ValueError, match="parent digest"):
        apply_scientific_mutation(
            parent,
            proposal(
                parent,
                {
                    "kind": "add_extraction_guidance",
                    "agent_id": "extractor",
                    "guidance": GUIDANCE,
                },
                parent_digest="a" * 64,
            ),
            available_capabilities=CAPABILITIES,
        )
    with pytest.raises(ValueError, match="extraction agent"):
        apply(
            parent,
            {
                "kind": "add_extraction_guidance",
                "agent_id": "validator",
                "guidance": GUIDANCE,
            },
        )
    with pytest.raises(ValueError, match="provisional"):
        apply(
            parent,
            {
                "kind": "revise_provisional_knowledge",
                "rule_id": "verified-method",
                "statement": GUIDANCE,
            },
        )
    with pytest.raises(ValueError, match="already"):
        apply(
            parent,
            {
                "kind": "add_extraction_guidance",
                "agent_id": "extractor",
                "guidance": "Use the supplied evidence.",
            },
        )
    renamed = parent.model_copy(
        update={
            "name": "Other name",
            "package_version": "2.0.0",
            "knowledge_ledger_refs": ("bookkeeping-test",),
        }
    )
    assert scientific_configuration_digest(renamed) == scientific_configuration_digest(
        parent
    )


def test_provisional_knowledge_never_acquires_demonstrations_or_approval():
    parent = package()
    child = apply(
        parent,
        {
            "kind": "add_provisional_knowledge",
            "category": "extraction",
            "statement": GUIDANCE,
        },
    )
    rule = child.knowledge_rules[-1]
    assert rule.status is KnowledgeStatus.UNRESOLVED
    assert rule.supporting_demonstration_ids == ()
    revised = apply(
        child,
        {
            "kind": "revise_provisional_knowledge",
            "rule_id": rule.rule_id,
            "statement": "Preserve a source-reported interval.",
        },
    )
    assert revised.knowledge_rules[-1].rule_id == rule.rule_id
    assert revised.knowledge_rules[-1].statement != rule.statement
    assert revised.knowledge_rules[-1].status == rule.status
    assert revised.knowledge_rules[:2] == parent.knowledge_rules


def test_validation_mutation_tightens_literal_citations_without_amending_formula():
    parent = package()
    child = apply(
        parent, {"kind": "require_literal_source_quote", "attribute_id": "reading"}
    )
    assert child.validation_policy is not None
    assert (
        child.validation_policy.require_evidence
        and child.validation_policy.semantic_validation_required
    )
    assert child.validation_policy.quote_requirements[0].require_literal_value
    assert child.scientific_formulas == parent.scientific_formulas
    assert child.formula_bindings == parent.formula_bindings
    with pytest.raises(ValueError, match="source-backed measurement"):
        apply(
            parent,
            {"kind": "require_literal_source_quote", "attribute_id": "estimated"},
        )


def test_task_argument_can_change_only_with_provisional_lineage_and_frozen_authorized_path():
    parent = package()
    rule_id = parent.formula_bindings[0].rule_id
    operation = {
        "kind": "revise_provisional_task_argument",
        "formula_rule_id": rule_id,
        "argument_id": "multiplier",
        "selector": "alternate",
    }
    with pytest.raises(ValueError, match="provisional"):
        apply(parent, operation)
    data = parent.model_dump(mode="json")
    data["knowledge_ledger_refs"] = ["provisional-formula"]
    data["knowledge_rules"].append(
        {
            "rule_id": "provisional-formula",
            "category": "formula",
            "statement": "Use the supplied multiplier.",
            "status": "unresolved",
        }
    )
    data["induced_scientific_rules"] = [
        {
            "rule_id": rule_id,
            "assertion_id": "provisional-formula",
            "consumer": "scientific_formula",
            "description": "Bind the supplied input",
            "origin": "model_generated_hypothesis",
        }
    ]
    parent = ProjectPackage.model_validate(data)
    with pytest.raises(ValueError, match="authorized task path"):
        apply(parent, {**operation, "selector": "request.supplied_constant"})
    child = apply(parent, operation)
    assert child.formula_bindings[0].arguments[1].selector == "alternate"
    assert (
        child.formula_bindings[0].arguments[1].source
        == parent.formula_bindings[0].arguments[1].source
    )
    assert child.scientific_formulas == parent.scientific_formulas


def test_mutation_candidate_compiles_without_invoking_a_reasoning_backend():
    from hikari.compiler.compiler import ProjectExecutionCompiler
    from hikari.compiler.models import ExecutionApproval, ScientificTask
    from hikari.core.capability_registry import default_capability_registry

    parent = package()
    child = apply(
        parent,
        {
            "kind": "add_extraction_guidance",
            "agent_id": "extractor",
            "guidance": GUIDANCE,
        },
    )
    compilation = ProjectExecutionCompiler(default_capability_registry()).compile(
        child,
        ScientificTask(
            task_id="station-one",
            objective="Read a station report.",
            parameters={"usual": 1.5, "alternate": 2.0},
        ),
        approval=ExecutionApproval.EXPERIMENTAL,
    )

    assert compilation.report.executable, compilation.report.errors
    assert compilation.workflow is not None
    assert compilation.workflow.package_digest == package_digest(child)
    assert any(
        operation.capability_id == "evidence_extraction"
        and operation.agent_id == "extractor"
        for operation in compilation.workflow.operations
    )


def test_scientific_version_dedup_ignores_different_feedback_bookkeeping():
    parent = package()
    operation = {
        "kind": "add_extraction_guidance",
        "agent_id": "extractor",
        "guidance": GUIDANCE,
    }
    first = apply(parent, operation)
    second = apply_scientific_mutation(
        parent,
        proposal(parent, operation, addressed_feedback_ids=["other-review"]),
        available_capabilities=CAPABILITIES,
    )
    assert package_digest(first) != package_digest(second)
    assert scientific_configuration_digest(first) == scientific_configuration_digest(
        second
    )
