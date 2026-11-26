from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.projects.loader import compare_packages, load_project_package, package_digest
from hikari.projects.models import (
    CapabilityGap,
    ConditionalRequirement,
    KnowledgeRule,
    KnowledgeStatus,
    ProjectPackage,
    TaskVariable,
    UnresolvedKnowledge,
)


EXAMPLES = Path(__file__).parents[2] / "examples" / "projects"


def minimal_package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.1.0",
        project_id="synthetic-project",
        name="Synthetic Project",
        objective="Extract one synthetic measurement.",
        required_capabilities=["evidence_extraction"],
        ontology={"entity_types": ["station"], "attributes": ["temperature"]},
        output_schema={
            "type": "object",
            "properties": {"temperature": {"type": "number"}},
            "required": ["temperature"],
        },
        knowledge_rules=[
            KnowledgeRule(
                rule_id="temperature-is-celsius",
                category="semantics",
                statement="Temperature values use degrees Celsius.",
                status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
                supporting_demonstration_ids=["demo-001"],
            )
        ],
        agents=[
            {
                "agent_id": "extractor",
                "purpose": "Extract measurements",
                "instructions": "Use supplied evidence only.",
                "capabilities": ["evidence_extraction"],
                "completion_criteria": ["Return schema-valid output."],
            }
        ],
    )


def test_valid_package_has_stable_content_digest() -> None:
    package = minimal_package()
    reordered = ProjectPackage.model_validate(
        json.loads(json.dumps(package.model_dump(mode="json"), sort_keys=True))
    )

    assert package_digest(package) == package_digest(reordered)
    assert len(package_digest(package)) == 64


def test_invalid_schema_and_unknown_agent_capability_are_rejected() -> None:
    data = minimal_package().model_dump(mode="json")
    data["output_schema"] = {"type": "not-a-json-schema-type"}
    with pytest.raises(ValidationError):
        ProjectPackage.model_validate(data)

    data = minimal_package().model_dump(mode="json")
    data["required_capabilities"] = ["teleportation"]
    data["agents"][0]["capabilities"] = ["teleportation"]
    with pytest.raises(ValidationError):
        ProjectPackage.model_validate(data)

    data = minimal_package().model_dump(mode="json")
    data["agents"][0]["capabilities"] = ["project_specific_magic"]
    with pytest.raises(ValidationError):
        ProjectPackage.model_validate(data)


def test_demonstration_supported_rule_requires_support() -> None:
    with pytest.raises(ValidationError):
        KnowledgeRule(
            rule_id="unsupported-rule",
            category="validation",
            statement="Accept every value.",
            status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
        )


def test_unresolved_knowledge_remains_visible() -> None:
    package = minimal_package().model_copy(
        update={
            "unresolved": (
                UnresolvedKnowledge(
                    issue_id="issue-001",
                    question="Which timestamp governs conflicting reports?",
                    competing_hypotheses=["publication time", "measurement time"],
                ),
            )
        }
    )

    assert package.unresolved[0].competing_hypotheses == (
        "publication time",
        "measurement time",
    )


def test_two_different_synthetic_packages_load_and_compare() -> None:
    environmental = load_project_package(EXAMPLES / "environmental-monitoring.json")
    inventory = load_project_package(EXAMPLES / "dataset-inventory.json")
    comparison = compare_packages(environmental, inventory)

    assert environmental.project_id == "environmental-monitoring"
    assert inventory.project_id == "dataset-inventory"
    assert package_digest(environmental) != package_digest(inventory)
    assert comparison.same_project is False
    assert comparison.changed_sections


def test_phase_ii_package_extensions_are_inspectable_and_backward_compatible() -> None:
    legacy = load_project_package(EXAMPLES / "environmental-monitoring.json")
    extended = legacy.model_copy(
        update={
            "project_invariants": ("temperature-unit-celsius",),
            "task_variables": (
                TaskVariable(
                    variable_id="target-region",
                    input_path="region",
                    description="Geographic region changes by task.",
                    data_type="string",
                    observed_values=("north", "south"),
                ),
            ),
            "conditional_requirements": (
                ConditionalRequirement(
                    requirement_id="humidity-evidence",
                    condition={"attribute": "humidity"},
                    requirement="Humidity values require a directly cited fragment.",
                    status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
                    supporting_demonstration_ids=("demo-a",),
                ),
            ),
            "knowledge_ledger_refs": ("temperature-unit",),
            "capability_gaps": (
                CapabilityGap(
                    capability_id="scientific_validation",
                    requirement="Scientifically adjudicate evidence support.",
                    reason="Only structural validation is implemented.",
                    known_capability=True,
                ),
            ),
        }
    )

    payload = extended.model_dump(mode="json")

    assert legacy.task_variables == ()
    assert payload["task_variables"][0]["input_path"] == "region"
    assert payload["capability_gaps"][0]["known_capability"] is True


def test_entity_resolution_candidate_identifiers_are_unique() -> None:
    data = minimal_package().model_dump(mode="json")
    data["required_capabilities"].append("entity_resolution")
    data["entity_resolution_candidates"] = [
        {
            "entity": {
                "entity_id": "shared-entity",
                "semantic_type": "station",
                "labels": ["Station Alpha"],
                "attributes": {},
            }
        },
        {
            "entity": {
                "entity_id": "shared-entity",
                "semantic_type": "installation",
                "labels": ["Installation Alpha"],
                "attributes": {},
            }
        },
    ]

    with pytest.raises(ValidationError, match="candidate entity identifiers must be unique"):
        ProjectPackage.model_validate(data)
