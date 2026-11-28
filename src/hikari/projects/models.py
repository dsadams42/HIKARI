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
from hikari.discovery.service import SearchProbePolicy
from hikari.geocoding.assessment import LocationScope
from hikari.resolution.models import EntityCandidate, Polygon
from hikari.transformations.models import DeclarativeRule
from hikari.validation.models import ScientificValidationPolicy
from hikari.multilingual.models import LanguageTag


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


class TranslationScope(str, Enum):
    ALL_TEXT_FRAGMENTS = "all_text_fragments"
    RELEVANT_FRAGMENTS = "relevant_fragments"
    MANUAL = "manual"


class UnsupportedLanguageAction(str, Enum):
    ABSTAIN = "abstain"
    REQUIRE_REVIEW = "require_review"


class LanguagePolicy(ProjectModel):
    working_language: LanguageTag
    output_language: LanguageTag | None = None
    expected_source_languages: tuple[LanguageTag, ...] = ()
    auto_detect: bool = True
    preferred_detector: str | None = None
    preferred_translation_provider: str | None = None
    allowed_routes: tuple[tuple[LanguageTag, ...], ...] = ()
    translation_scope: TranslationScope = TranslationScope.ALL_TEXT_FRAGMENTS
    max_fragments: int = Field(default=100, gt=0)
    max_characters: int = Field(default=1_000_000, gt=0)
    glossary: dict[str, str] = Field(default_factory=dict)
    protected_terms: tuple[str, ...] = ()
    preserve_original_names: bool = True
    review_on_ambiguity: bool = True
    unsupported_language_action: UnsupportedLanguageAction = (
        UnsupportedLanguageAction.REQUIRE_REVIEW
    )
    knowledge_status: KnowledgeStatus = KnowledgeStatus.EXPLICITLY_PROVIDED

    @model_validator(mode="after")
    def validate_routes(self) -> LanguagePolicy:
        output = self.output_language or self.working_language
        object.__setattr__(self, "output_language", output)
        for route in self.allowed_routes:
            if len(route) != 2:
                raise ValueError("the current translation engine supports direct routes only")
            if route[-1] != self.working_language:
                raise ValueError("translation routes must end in the working language")
        if len(set(self.expected_source_languages)) != len(
            self.expected_source_languages
        ):
            raise ValueError("expected source languages must be unique")
        if not self.auto_detect:
            raise ValueError("auto_detect=false is not yet supported by supervised execution")
        if self.translation_scope is not TranslationScope.ALL_TEXT_FRAGMENTS:
            raise ValueError(
                "the current execution engine supports all_text_fragments scope only"
            )
        if not self.preserve_original_names:
            raise ValueError("preserve_original_names=false is not yet supported")
        return self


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


class LocationResolutionPolicy(ProjectModel):
    query_attribute: str = Field(min_length=1)
    scope: LocationScope
    max_lookups: int = Field(default=1, ge=1, le=10)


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
    language_policy: LanguagePolicy | None = None
    location_resolution_policy: LocationResolutionPolicy | None = None
    search_probe_policy: SearchProbePolicy | None = None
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
        if self.language_policy is not None:
            language_capabilities = {"language_identification", "evidence_translation"}
            missing_language_capabilities = language_capabilities - set(
                self.required_capabilities
            )
            if missing_language_capabilities:
                raise ValueError(
                    "language policy requires capabilities: "
                    + ", ".join(sorted(missing_language_capabilities))
                )
        declared = set(self.required_capabilities)
        if self.location_resolution_policy is not None and not {
            "geocoding", "evidence_extraction", "scientific_validation"
        } <= declared:
            raise ValueError(
                "location resolution policy requires geocoding, evidence extraction, "
                "and scientific validation"
            )
        if self.search_probe_policy is not None and not {
            "information_discovery", "information_acquisition"
        } <= declared:
            raise ValueError("search probe policy requires discovery and acquisition")
        if (
            self.validation_policy is not None
            and self.validation_policy.quote_requirements
            and "scientific_validation" not in declared
        ):
            raise ValueError("quote requirements require scientific validation")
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
            and self.coverage_objective.spatial_policy is None
            and "coverage_assessment" not in self.required_capabilities
        ):
            raise ValueError(
                "a coverage objective requires the coverage_assessment capability"
            )
        if (
            self.coverage_objective is not None
            and self.coverage_objective.spatial_policy is not None
        ):
            required_spatial_capabilities = {
                "coverage_assessment",
                "spatial_coverage_planning",
            }
            missing = required_spatial_capabilities - declared
            if missing:
                raise ValueError(
                    "a spatial policy requires capabilities: "
                    + ", ".join(sorted(missing))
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
