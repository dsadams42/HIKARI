"""Human-readable, machine-validated project package contract."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import AgentDefinition, IDENTIFIER_PATTERN
from hikari.core.capabilities import KNOWN_CAPABILITIES
from hikari.coverage.models import CoverageObjective
from hikari.resolution.models import EntityCandidate, Polygon
from hikari.transformations.models import DeclarativeRule
from hikari.validation.models import ScientificValidationPolicy


class ProjectModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class KnowledgeStatus(str, Enum):
    EXPLICITLY_PROVIDED = "explicitly_provided"
    HUMAN_CONFIRMED = "human_confirmed"
    SUPPORTED_BY_DEMONSTRATIONS = "supported_by_demonstrations"
    TENTATIVELY_INFERRED = "tentatively_inferred"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    EXPERIMENTALLY_SUPPORTED = "experimentally_supported"
    CONTRADICTED = "contradicted"
    UNRESOLVED = "unresolved"


class KnowledgeRule(ProjectModel):
    rule_id: str = Field(pattern=IDENTIFIER_PATTERN)
    category: str = Field(pattern=IDENTIFIER_PATTERN)
    statement: str = Field(min_length=1)
    status: KnowledgeStatus
    supporting_demonstration_ids: tuple[str, ...] = ()
    supersedes_rule_id: str | None = None
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def inferred_rules_retain_support(self) -> KnowledgeRule:
        statuses_requiring_support = {
            KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            KnowledgeStatus.TENTATIVELY_INFERRED,
            KnowledgeStatus.CONFLICTING_EVIDENCE,
        }
        if (
            self.status in statuses_requiring_support
            and not self.supporting_demonstration_ids
        ):
            raise ValueError(f"{self.status.value} rules require demonstration support")
        return self


class UnresolvedKnowledge(ProjectModel):
    issue_id: str = Field(pattern=IDENTIFIER_PATTERN)
    question: str = Field(min_length=1)
    competing_hypotheses: tuple[str, ...] = Field(min_length=1)
    requested_evidence: str | None = None


class TaskVariable(ProjectModel):
    variable_id: str = Field(pattern=IDENTIFIER_PATTERN)
    input_path: str = Field(min_length=1)
    description: str = Field(min_length=1)
    data_type: str = Field(min_length=1)
    observed_values: tuple[Any, ...] = ()
    required: bool = True


class ConditionalRequirement(ProjectModel):
    requirement_id: str = Field(pattern=IDENTIFIER_PATTERN)
    condition: dict[str, Any]
    requirement: str = Field(min_length=1)
    status: KnowledgeStatus
    supporting_demonstration_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def induced_condition_has_support(self) -> ConditionalRequirement:
        if self.status in {
            KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            KnowledgeStatus.TENTATIVELY_INFERRED,
        } and not self.supporting_demonstration_ids:
            raise ValueError("induced conditional requirement needs demonstration support")
        return self


class CapabilityGap(ProjectModel):
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    requirement: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    known_capability: bool


class ProjectPackage(ProjectModel):
    """Externalized scientific knowledge consumed by the generalized runtime."""

    contract_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    package_version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    name: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    required_capabilities: tuple[str, ...] = Field(min_length=1)
    ontology: dict[str, Any]
    output_schema: dict[str, Any]
    knowledge_rules: tuple[KnowledgeRule, ...] = ()
    agents: tuple[AgentDefinition, ...] = Field(min_length=1)
    workflow: dict[str, Any] = Field(default_factory=dict)
    unresolved: tuple[UnresolvedKnowledge, ...] = ()
    demonstration_ids: tuple[str, ...] = ()
    project_invariants: tuple[str, ...] = ()
    task_variables: tuple[TaskVariable, ...] = ()
    conditional_requirements: tuple[ConditionalRequirement, ...] = ()
    knowledge_ledger_refs: tuple[str, ...] = ()
    capability_gaps: tuple[CapabilityGap, ...] = ()
    declarative_rules: tuple[DeclarativeRule, ...] = ()
    validation_policy: ScientificValidationPolicy | None = None
    coverage_objective: CoverageObjective | None = None
    entity_resolution_candidates: tuple[EntityCandidate, ...] = ()
    spatial_regions: tuple[Polygon, ...] = ()
    extensions: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_contract(self) -> ProjectPackage:
        invalid_capabilities = [
            capability
            for capability in self.required_capabilities
            if re.fullmatch(IDENTIFIER_PATTERN, capability) is None
        ]
        if invalid_capabilities:
            raise ValueError(f"invalid capabilities: {invalid_capabilities}")
        unknown_vocabulary = set(self.required_capabilities) - KNOWN_CAPABILITIES
        if unknown_vocabulary:
            raise ValueError(
                f"unknown capability vocabulary: {sorted(unknown_vocabulary)}"
            )
        declared = set(self.required_capabilities)
        for agent in self.agents:
            unknown = set(agent.capabilities) - declared
            if unknown:
                raise ValueError(
                    f"agent {agent.agent_id} uses undeclared capabilities: {sorted(unknown)}"
                )
        try:
            Draft202012Validator.check_schema(self.output_schema)
        except SchemaError as exc:
            raise ValueError(f"invalid output schema: {exc.message}") from exc
        rule_ids = [rule.rule_id for rule in self.knowledge_rules]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("knowledge rule identifiers must be unique")
        executable_rule_ids = [rule.rule_id for rule in self.declarative_rules]
        if len(executable_rule_ids) != len(set(executable_rule_ids)):
            raise ValueError("declarative rule identifiers must be unique")
        if (
            self.coverage_objective is not None
            and "coverage_assessment" not in self.required_capabilities
        ):
            raise ValueError(
                "a coverage objective requires the coverage_assessment capability"
            )
        if self.entity_resolution_candidates and "entity_resolution" not in declared:
            raise ValueError(
                "entity resolution candidates require the entity_resolution capability"
            )
        candidate_ids = [
            item.entity.entity_id for item in self.entity_resolution_candidates
        ]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("candidate entity identifiers must be unique")
        if self.spatial_regions and "spatial_resolution" not in declared:
            raise ValueError("spatial regions require the spatial_resolution capability")
        return self
