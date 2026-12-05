"""Inspectable components and scoped scientific disagreements among candidate designs."""

from __future__ import annotations

from itertools import combinations
from typing import Any

from hikari.demonstrations.coverage import SCOPE_KEY
from hikari.initialization.active_elicitation import (
    ActiveElicitation,
    Dimension,
    derive_active_elicitation,
)
from hikari.projects.loader import package_content_digest
from hikari.projects.models import ProjectPackage

Components = dict[str, dict[str, Any]]
EvaluatedConfiguration = tuple[dict[str, Any], ProjectPackage, Components]

# Follow-up controls and budgets change how an existing requirement is pursued.
# They do not change what counts as evidence that the requirement was met.
_SCIENTIFIC_FIELDS: dict[Dimension, tuple[str, tuple[str, ...]]] = {
    "row_completion": ("V", ("coverage_objective", "completion_rules")),
    "coverage_requirements": ("V", ("coverage_objective", "completion_rules")),
    "evidence_sufficiency": ("V", ("validation_policy",)),
    "evidence_quotation": ("V", ("validation_policy",)),
    "observation_applicability": ("V", ("validation_policy",)),
    "validation_mode": ("V", ("validation_policy", "scientific_validation_enabled")),
    "value_constraints": ("V", ("validation_policy",)),
    "derivation_rule": ("R", ("declarative_rules",)),
    "conditional_requirements": ("K", ("conditional_requirements",)),
}
_OPERATIONAL_FIELDS = {("P", "collection_policy")}
_CONSEQUENTIAL_FIELDS = {
    ("K", "conditional_requirements"), ("K", "knowledge_rules"), ("R", "declarative_rules"), ("R", "induced_scientific_rules"),
    ("V", "coverage_objective"), ("V", "completion_rules"), ("V", "validation_policy"),
}


def configuration_components(package: ProjectPackage, compiled: dict[str, Any]) -> Components:
    """Capture the five configuration components without nominal package identity."""
    data = package.model_dump(mode="json")
    extensions = data["extensions"]
    collection = data["collection_policy"] or {}
    return {
        "G": {
            "workflow": data["workflow"],
            "required_capabilities": data["required_capabilities"],
            "operations": compiled.get("operations", []),
            "application_steps": compiled.get("application_steps", []),
            "evidence_mode": compiled.get("evidence_mode"),
        },
        "K": {
            **{name: data[name] for name in (
                "objective", "ontology", "output_schema", "task_variables", "conditional_requirements",
                "knowledge_rules", "project_invariants", "unresolved", "knowledge_ledger_refs",
            )},
            "demonstration_scope": extensions.get(SCOPE_KEY),
            "reasoning_context": compiled.get("reasoning_context", []),
        },
        "R": {
            "declarative_rules": data["declarative_rules"],
            "induced_scientific_rules": data["induced_scientific_rules"],
        },
        "P": {
            **{name: data[name] for name in (
                "agents", "language_policy", "location_resolution_policy", "search_probe_policy",
                "regional_discovery_policy", "entity_resolution_candidates", "spatial_regions",
            )},
            "collection_policy": {name: value for name, value in collection.items() if name != "completion_rules"} or None,
        },
        "V": {
            "validation_policy": data["validation_policy"],
            "scientific_validation_enabled": "scientific_validation" in package.required_capabilities,
            "coverage_objective": data["coverage_objective"],
            "completion_rules": collection.get("completion_rules", []),
        },
    }


def compare_configurations(representatives: list[EvaluatedConfiguration]) -> dict[str, Any]:
    """Compare distinct evaluated configurations regardless of development verdict."""
    pairwise = []
    for (left, left_package, left_values), (right, right_package, right_values) in combinations(representatives, 2):
        ids = (left["candidate_id"], right["candidate_id"])
        questions = derive_active_elicitation(((ids[0], left_package), (ids[1], right_package))).questions
        scientific_differences = []
        scientific_fields = set()
        for question in questions:
            if question.dimension not in _SCIENTIFIC_FIELDS:
                continue
            component, fields = _SCIENTIFIC_FIELDS[question.dimension]
            scientific_fields.update((component, field) for field in fields)
            scientific_differences.append({
                "component": component, **question.model_dump(mode="json", exclude_none=True),
            })
        pairwise.append({
            "candidate_ids": list(ids),
            "components": {
                component: [
                    {"field": field, "left": value, "right": right_values[component][field], "classification": (
                        "scientific" if (component, field) in scientific_fields else
                        "operational" if (component, field) in _OPERATIONAL_FIELDS else "unclassified"
                    )}
                    for field, value in left_values[component].items()
                    if value != right_values[component][field]
                ]
                for component in left_values
            },
            "scientific_differences": scientific_differences,
        })
    return {
        "representatives": [
            {"candidate_id": entry["candidate_id"], "configuration_digest": entry["configuration_digest"],
             "components": components}
            for entry, _, components in representatives
        ],
        "pairwise": pairwise,
    }


def configuration_digests(components: Components) -> tuple[str, dict[str, str]]:
    return package_content_digest(components), {key: package_content_digest(value) for key, value in components.items()}


def unclassified_scientific_differences(
    comparison: dict[str, Any], viable_ids: set[str],
) -> list[dict[str, Any]]:
    """Flag known scientific configuration slots when no typed question classified the actual difference."""
    return [
        {"candidate_ids": pair["candidate_ids"], "component": component, "field": change["field"]}
        for pair in comparison["pairwise"] if set(pair["candidate_ids"]) <= viable_ids
        for component, changes in pair["components"].items() for change in changes
        if change["classification"] == "unclassified" and (component, change["field"]) in _CONSEQUENTIAL_FIELDS
    ]


def consequential_question_ids(elicitation: ActiveElicitation) -> list[str]:
    """A shared passing replay leaves disagreements about scientific requirements unresolved."""
    return [question.question_id for question in elicitation.questions if question.dimension in _SCIENTIFIC_FIELDS]
