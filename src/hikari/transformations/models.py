"""Closed declarative contract for deterministic scientific operations."""

from __future__ import annotations

from enum import Enum
from graphlib import CycleError, TopologicalSorter
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.evidence.applicability import ApplicabilityField, ScopeScalar
from hikari.evidence.models import Derivation, Observation


class TransformationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RuleOperator(str, Enum):
    TYPE_CONVERSION = "type_conversion"
    UNIT_CONVERSION = "unit_conversion"
    DATE_NORMALIZATION = "date_normalization"
    CATEGORICAL_MAPPING = "categorical_mapping"
    TEXT_NORMALIZATION = "text_normalization"
    IDENTIFIER_NORMALIZATION = "identifier_normalization"
    COALESCE = "coalesce"
    ADD = "add"
    SUBTRACT = "subtract"
    MULTIPLY = "multiply"
    DIVIDE = "divide"
    RATIO = "ratio"
    WEIGHTED_SUM = "weighted_sum"
    AGGREGATE_SUM = "aggregate_sum"
    AGGREGATE_MEAN = "aggregate_mean"


class RuleApplicability(TransformationModel):
    matching_fields: tuple[ApplicabilityField, ...] = ()
    required_context_by_input: dict[str, dict[ApplicabilityField, ScopeScalar]] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def nonempty_checks(self) -> RuleApplicability:
        if not self.matching_fields and not self.required_context_by_input:
            raise ValueError("rule applicability requires at least one scope check")
        if any(not selector.strip() or not scope for selector, scope in self.required_context_by_input.items()):
            raise ValueError("each applicability input requires a selector and explicit scope")
        return self


class DeclarativeRule(TransformationModel):
    rule_id: str = Field(pattern=IDENTIFIER_PATTERN)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
    operator: RuleOperator
    input_observation_ids: tuple[str, ...] = ()
    input_attribute_ids: tuple[str, ...] = ()
    output_attribute_id: str = Field(min_length=1)
    output_unit: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    condition: dict[str, Any] | None = None
    assumptions: tuple[str, ...] = ()
    applicability: RuleApplicability | None = None

    @model_validator(mode="after")
    def unique_inputs(self) -> DeclarativeRule:
        if not self.input_observation_ids and not self.input_attribute_ids:
            raise ValueError("a declarative rule requires observation or attribute inputs")
        if len(self.input_observation_ids) != len(set(self.input_observation_ids)):
            raise ValueError("declarative rule inputs must be unique")
        if len(self.input_attribute_ids) != len(set(self.input_attribute_ids)):
            raise ValueError("declarative rule attribute inputs must be unique")
        if self.applicability is not None:
            selectors = set(self.input_observation_ids) | set(self.input_attribute_ids)
            if not self.applicability.required_context_by_input.keys() <= selectors:
                raise ValueError("rule applicability names an undeclared input")
        return self


class RequirementState(str, Enum):
    AVAILABLE = "supported_and_available"
    AWAITING_VALIDATION = "available_awaiting_validation"
    EXTRACTED_NOT_ASSEMBLED = "extracted_not_assembled"
    UNBOUND = "available_unbound"
    CONFLICTING = "conflicting_evidence"
    MISSING_ACQUIRABLE = "missing_potentially_acquirable"
    ACQUISITION_SHORTFALL = "missing_after_bounded_acquisition"
    MISSING_AUTHORITY = "missing_scientific_authority"
    INAPPLICABLE = "inapplicable_requirement"
    DEFERRED = "computationally_deferred"
    TECHNICAL_FAILURE = "technically_failed"


class RuleRequirementIssue(TransformationModel):
    state: RequirementState
    reason: str = Field(min_length=1)
    argument_id: str | None = None
    observation_ids: tuple[str, ...] = ()

    @property
    def disposition(self) -> str:
        match self.state:
            case RequirementState.MISSING_AUTHORITY:
                return "authority_withholding"
            case RequirementState.CONFLICTING:
                return "scientific_abstention"
            case RequirementState.INAPPLICABLE:
                return "scientific_abstention" if self.observation_ids or self.argument_id else "inapplicable_requirement"
            case RequirementState.MISSING_ACQUIRABLE | RequirementState.ACQUISITION_SHORTFALL:
                return "evidence_acquisition_shortfall"
            case RequirementState.DEFERRED:
                return "computational_deferral"
            case RequirementState.TECHNICAL_FAILURE:
                return "technical_failure"
            case RequirementState.AVAILABLE:
                return "supported_observation"
            case _:
                return "incomplete_scientific_execution"


class RuleExecutionResult(TransformationModel):
    rule_id: str
    applied: bool
    output_observation: Observation | None = None
    derivation: Derivation | None = None
    missing_dependency_ids: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    requirement_issues: tuple[RuleRequirementIssue, ...] = Field(default=(), exclude_if=lambda issues: not issues)

    @model_validator(mode="after")
    def applied_results_have_lineage(self) -> RuleExecutionResult:
        if self.applied and (
            self.output_observation is None or self.derivation is None
        ):
            raise ValueError("an applied rule requires an observation and derivation")
        if not self.applied and (
            self.output_observation is not None or self.derivation is not None
        ):
            raise ValueError("a non-applied rule cannot emit scientific results")
        return self


def ordered_scientific_rules(rules: tuple[DeclarativeRule, ...]) -> tuple[DeclarativeRule, ...]:
    """Put attribute-producing rules before their consumers without changing their scope."""
    predecessors = {}
    for rule in rules:
        predecessors[rule.rule_id] = tuple(
            producer.rule_id for producer in rules
            if producer.rule_id != rule.rule_id
            and producer.output_attribute_id != rule.output_attribute_id
            and producer.output_attribute_id in rule.input_attribute_ids
        )
    try:
        ordered = tuple(TopologicalSorter(predecessors).static_order())
    except CycleError as exc:
        raise ValueError("Scientific derivation rules contain a cyclic attribute dependency.") from exc
    by_id = {rule.rule_id: rule for rule in rules}
    return tuple(by_id[rule_id] for rule_id in ordered)


__all__ = ["DeclarativeRule", "RuleApplicability", "RuleExecutionResult", "RuleOperator"]
