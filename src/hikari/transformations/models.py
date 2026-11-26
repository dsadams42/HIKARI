"""Closed declarative contract for deterministic scientific operations."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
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

    @model_validator(mode="after")
    def unique_inputs(self) -> DeclarativeRule:
        if not self.input_observation_ids and not self.input_attribute_ids:
            raise ValueError("a declarative rule requires observation or attribute inputs")
        if len(self.input_observation_ids) != len(set(self.input_observation_ids)):
            raise ValueError("declarative rule inputs must be unique")
        if len(self.input_attribute_ids) != len(set(self.input_attribute_ids)):
            raise ValueError("declarative rule attribute inputs must be unique")
        return self


class RuleExecutionResult(TransformationModel):
    rule_id: str
    applied: bool
    output_observation: Observation | None = None
    derivation: Derivation | None = None
    missing_dependency_ids: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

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


__all__ = ["DeclarativeRule", "RuleExecutionResult", "RuleOperator"]
