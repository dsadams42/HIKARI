"""Strict structured-output models for bounded project formulation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from hikari.adaptation.research_policies import ResearchPolicyProposal
from hikari.adaptation.induced_rules import ExecutableRuleProposal, ValidationConstraintProposal
from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.multilingual.models import LanguageTag
from hikari.coverage.models import SpatialCoveragePolicyProposal
from hikari.transformations.formula_models import FormulaBinding


class FormulationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EntityTypeProposal(FormulationModel):
    entity_type: str = Field(pattern=IDENTIFIER_PATTERN)
    description: str = Field(min_length=1)


class AttributeProposal(FormulationModel):
    attribute_id: str = Field(pattern=IDENTIFIER_PATTERN)
    description: str = Field(min_length=1)
    json_type: Literal["string", "number", "integer", "boolean", "array", "object"]
    unit: str = ""
    required: bool = False


class TaskVariableProposal(FormulationModel):
    variable_id: str | None = Field(default=None, pattern=IDENTIFIER_PATTERN)
    input_path: str = Field(min_length=1)
    description: str = Field(min_length=1)
    data_type: Literal["string", "number", "integer", "boolean", "array", "object"]
    required: bool = True


ConditionScalar = str | int | float | bool | None


class ConditionClauseProposal(FormulationModel):
    input_path: str = Field(min_length=1)
    operator: Literal[
        "exists",
        "equals",
        "eq",
        "not_equals",
        "ne",
        "in",
        "not_in",
        "contains",
        "greater_than",
        "greater_than_or_equal",
        "less_than",
        "less_than_or_equal",
    ]
    value: ConditionScalar | tuple[ConditionScalar, ...]


class ConditionalRequirementProposal(FormulationModel):
    requirement_id: str | None = Field(default=None, pattern=IDENTIFIER_PATTERN)
    condition: ConditionClauseProposal
    requirement: str = Field(min_length=1)
    executable_rule_id: str | None = None


class MethodologyAlternative(FormulationModel):
    alternative_id: str = Field(pattern=IDENTIFIER_PATTERN)
    description: str = Field(min_length=1)
    tradeoffs: tuple[str, ...] = Field(min_length=1)


class ClarificationInterpretationProposal(FormulationModel):
    scientific_interpretation: str = Field(min_length=1)
    downstream_consequence: str = Field(min_length=1)


class ClarificationQuestionProposal(FormulationModel):
    question_id: str = Field(pattern=IDENTIFIER_PATTERN)
    unresolved_requirement: str = Field(min_length=1)
    question: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)
    interpretations: tuple[ClarificationInterpretationProposal, ...] = Field(
        min_length=2
    )
    required_before_safe_execution: bool
    conservative_provisional_policy: str | None = None
    priority: int = Field(
        ge=1,
        le=100,
        description="Scientific impact priority from 1 (low) to 100 (highest).",
    )


class AdditionalCapabilityRequirement(FormulationModel):
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    requirement: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class ProposedGlossaryEntry(FormulationModel):
    source_term: str = Field(min_length=1)
    target_term: str = Field(min_length=1)


class ProposedLanguagePolicy(FormulationModel):
    """Provider-neutral language policy proposed for supervised experimentation."""

    working_language: LanguageTag
    output_language: LanguageTag | None = None
    expected_source_languages: tuple[LanguageTag, ...] = ()
    allowed_routes: tuple[tuple[LanguageTag, ...], ...] = ()
    glossary: tuple[ProposedGlossaryEntry, ...] = ()
    protected_terms: tuple[str, ...] = ()


class FormulationProposal(FormulationModel):
    project_summary: str = Field(min_length=1)
    scientific_objectives: tuple[str, ...] = Field(min_length=1)
    target_entities: tuple[EntityTypeProposal, ...] = Field(min_length=1)
    attributes: tuple[AttributeProposal, ...] = Field(min_length=1)
    task_variables: tuple[TaskVariableProposal, ...] = ()
    conditional_requirements: tuple[ConditionalRequirementProposal, ...] = ()
    source_categories: tuple[str, ...] = Field(min_length=1)
    search_terminology: tuple[str, ...] = Field(min_length=1)
    evidence_requirements: tuple[str, ...] = Field(min_length=1)
    transformation_proposals: tuple[str, ...] = ()
    derivation_proposals: tuple[str, ...] = ()
    validation_requirements: tuple[str, ...] = Field(min_length=1)
    methodology_alternatives: tuple[MethodologyAlternative, ...] = Field(min_length=2)
    clarification_questions: tuple[ClarificationQuestionProposal, ...] = ()
    required_capabilities: tuple[str, ...] = Field(min_length=1)
    language_policy: ProposedLanguagePolicy | None = None
    spatial_policy: SpatialCoveragePolicyProposal | None = None
    research_policies: ResearchPolicyProposal | None = None
    formula_bindings: tuple[FormulaBinding, ...] = Field(default=(), max_length=20)
    executable_rules: tuple[ExecutableRuleProposal, ...] = Field(default=(), max_length=20)
    scientific_constraints: tuple[ValidationConstraintProposal, ...] = Field(default=(), max_length=30)
    additional_capability_requirements: tuple[AdditionalCapabilityRequirement, ...] = ()


__all__ = [
    "AdditionalCapabilityRequirement",
    "AttributeProposal",
    "ClarificationInterpretationProposal",
    "ClarificationQuestionProposal",
    "ConditionClauseProposal",
    "ConditionalRequirementProposal",
    "EntityTypeProposal",
    "FormulationProposal",
    "MethodologyAlternative",
    "ProposedGlossaryEntry",
    "ProposedLanguagePolicy",
    "SpatialCoveragePolicyProposal",
    "TaskVariableProposal",
]
