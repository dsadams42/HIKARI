"""Safe interpreter for HIKARI's allowlisted transformation operators."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any

from pint import DimensionalityError, UndefinedUnitError, UnitRegistry

from hikari.compiler.conditions import ConditionEvaluationError, evaluate_condition
from hikari.evidence.models import Derivation, Observation
from hikari.transformations.models import (
    DeclarativeRule,
    RuleExecutionResult,
    RuleOperator,
)


class RuleExecutionError(ValueError):
    pass


class ScientificRuleEngine:
    def __init__(self, unit_registry: UnitRegistry | None = None) -> None:
        self.units = unit_registry or UnitRegistry(autoconvert_offset_to_baseunit=True)

    def execute(
        self,
        rule: DeclarativeRule,
        observations: dict[str, Observation],
        *,
        output_observation_id: str,
        context: dict[str, Any] | None = None,
    ) -> RuleExecutionResult:
        missing = tuple(
            identifier
            for identifier in rule.input_observation_ids
            if identifier not in observations
        )
        if missing:
            return RuleExecutionResult(
                rule_id=rule.rule_id,
                applied=False,
                missing_dependency_ids=missing,
            )
        if rule.condition is not None:
            try:
                applies = evaluate_condition(rule.condition, context or {})
            except ConditionEvaluationError as exc:
                raise RuleExecutionError(f"invalid rule condition: {exc}") from exc
            if not applies:
                return RuleExecutionResult(
                    rule_id=rule.rule_id,
                    applied=False,
                    warnings=("Rule condition did not apply.",),
                )
        inputs = [observations[identifier] for identifier in rule.input_observation_ids]
        entities = {item.entity_id for item in inputs}
        if len(entities) != 1:
            raise RuleExecutionError(
                "multi-observation derivation requires one resolved entity"
            )
        if rule.operator is not RuleOperator.COALESCE:
            unavailable = tuple(item.observation_id for item in inputs if item.value is None)
            if unavailable:
                return RuleExecutionResult(
                    rule_id=rule.rule_id,
                    applied=False,
                    missing_dependency_ids=unavailable,
                    warnings=("One or more scientific inputs are explicitly missing.",),
                )

        value, unit, extra = self._apply(rule, inputs)
        evidence = tuple(
            dict.fromkeys(
                fragment_id
                for item in inputs
                for fragment_id in item.evidence_fragment_ids
            )
        )
        extensions = {
            "rule_id": rule.rule_id,
            "rule_version": rule.version,
            "operator": rule.operator.value,
            "original_values": {item.observation_id: item.value for item in inputs},
            "input_units": {item.observation_id: item.unit for item in inputs},
            **extra,
        }
        shared_geography = all(
            item.geographic_context == inputs[0].geographic_context
            for item in inputs[1:]
        )
        output = Observation(
            observation_id=output_observation_id,
            entity_id=inputs[0].entity_id,
            attribute_id=rule.output_attribute_id,
            value=value,
            unit=unit,
            geographic_context=(
                inputs[0].geographic_context
                if shared_geography
                else {}
            ),
            uncertainty=(
                {}
                if shared_geography
                else {
                    "geographic_context_conflict": True,
                    "input_geographic_contexts": {
                        item.observation_id: item.geographic_context for item in inputs
                    },
                }
            ),
            evidence_fragment_ids=evidence,
            extensions=extensions,
        )
        derivation_id = "derivation-" + hashlib.sha256(
            f"{rule.rule_id}:{rule.version}:{output_observation_id}".encode("utf-8")
        ).hexdigest()[:20]
        derivation = Derivation(
            derivation_id=derivation_id,
            input_observation_ids=rule.input_observation_ids,
            output_observation_id=output_observation_id,
            rule_id=rule.rule_id,
            computation=json.dumps(
                {
                    "operator": rule.operator.value,
                    "rule_version": rule.version,
                    "parameters": rule.parameters,
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            assumptions=rule.assumptions,
            evidence_fragment_ids=evidence,
        )
        return RuleExecutionResult(
            rule_id=rule.rule_id,
            applied=True,
            output_observation=output,
            derivation=derivation,
        )

    def _apply(
        self, rule: DeclarativeRule, inputs: list[Observation]
    ) -> tuple[Any, str | None, dict[str, Any]]:
        operator = rule.operator
        if operator is RuleOperator.TYPE_CONVERSION:
            return self._convert_type(inputs[0].value, rule), rule.output_unit or inputs[0].unit, {}
        if operator is RuleOperator.DATE_NORMALIZATION:
            return self._normalize_date(inputs[0].value, rule), rule.output_unit, {}
        if operator is RuleOperator.CATEGORICAL_MAPPING:
            return self._map_category(inputs[0].value, rule), rule.output_unit or inputs[0].unit, {}
        if operator is RuleOperator.TEXT_NORMALIZATION:
            return self._normalize_text(inputs[0].value, rule), rule.output_unit, {}
        if operator is RuleOperator.IDENTIFIER_NORMALIZATION:
            return self._normalize_identifier(inputs[0].value, rule), rule.output_unit, {}
        if operator is RuleOperator.COALESCE:
            selected = next((item for item in inputs if item.value is not None), None)
            if selected is None:
                raise RuleExecutionError("coalesce has no available scientific value")
            return selected.value, rule.output_unit or selected.unit, {"selected_input": selected.observation_id}
        return self._calculate(rule, inputs)

    def _calculate(
        self, rule: DeclarativeRule, inputs: list[Observation]
    ) -> tuple[float, str | None, dict[str, Any]]:
        try:
            quantities = [
                self.units.Quantity(item.value, item.unit or self.units.dimensionless)
                for item in inputs
            ]
            if rule.operator is RuleOperator.UNIT_CONVERSION:
                if rule.output_unit is None:
                    raise RuleExecutionError("unit conversion requires output_unit")
                result = quantities[0].to(rule.output_unit)
            elif rule.operator in {RuleOperator.ADD, RuleOperator.AGGREGATE_SUM}:
                result = quantities[0]
                for quantity in quantities[1:]:
                    result = result + quantity
            elif rule.operator is RuleOperator.SUBTRACT:
                _require_input_count(rule, inputs, 2)
                result = quantities[0] - quantities[1]
            elif rule.operator is RuleOperator.MULTIPLY:
                result = quantities[0]
                for quantity in quantities[1:]:
                    result = result * quantity
            elif rule.operator in {RuleOperator.DIVIDE, RuleOperator.RATIO}:
                _require_input_count(rule, inputs, 2)
                if quantities[1].magnitude == 0:
                    raise RuleExecutionError("scientific division by zero is not permitted")
                result = quantities[0] / quantities[1]
            elif rule.operator is RuleOperator.AGGREGATE_MEAN:
                result = quantities[0]
                for quantity in quantities[1:]:
                    result = result + quantity
                result = result / len(quantities)
            elif rule.operator is RuleOperator.WEIGHTED_SUM:
                weights = rule.parameters.get("weights")
                if not isinstance(weights, dict) or set(weights) != set(rule.input_observation_ids):
                    raise RuleExecutionError(
                        "weighted_sum requires one numeric weight per input observation"
                    )
                result = quantities[0] * float(weights[inputs[0].observation_id])
                for item, quantity in zip(inputs[1:], quantities[1:], strict=True):
                    result = result + quantity * float(weights[item.observation_id])
            else:
                raise RuleExecutionError(f"operator is not implemented: {rule.operator.value}")
            if rule.output_unit is not None:
                result = result.to(rule.output_unit)
        except RuleExecutionError:
            raise
        except (DimensionalityError, UndefinedUnitError) as exc:
            raise RuleExecutionError(f"dimensional unit error: {exc}") from exc
        except (TypeError, ValueError) as exc:
            raise RuleExecutionError(f"invalid numeric scientific input: {exc}") from exc
        unit = (
            rule.output_unit
            if rule.output_unit is not None
            else (None if result.dimensionless else str(result.units))
        )
        return float(result.magnitude), unit, {}

    @staticmethod
    def _convert_type(value: Any, rule: DeclarativeRule) -> Any:
        target = rule.parameters.get("target_type")
        try:
            if target == "string":
                return str(value)
            if target == "integer":
                return int(value)
            if target == "number":
                return float(value)
            if target == "boolean":
                if isinstance(value, bool):
                    return value
                if isinstance(value, str) and value.lower() in {"true", "false"}:
                    return value.lower() == "true"
                raise ValueError("boolean conversion accepts true or false")
        except (TypeError, ValueError) as exc:
            raise RuleExecutionError(f"type conversion failed: {exc}") from exc
        raise RuleExecutionError("type conversion requires a supported target_type")

    @staticmethod
    def _normalize_date(value: Any, rule: DeclarativeRule) -> str:
        if not isinstance(value, str):
            raise RuleExecutionError("date normalization requires a string input")
        output_format = rule.parameters.get("output_format", "date")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise RuleExecutionError(f"date normalization failed: {exc}") from exc
        if output_format == "date":
            return parsed.date().isoformat()
        if output_format == "utc_datetime":
            if parsed.tzinfo is None:
                raise RuleExecutionError("UTC normalization requires a timezone-aware input")
            return parsed.astimezone(timezone.utc).isoformat()
        raise RuleExecutionError("unsupported date output_format")

    @staticmethod
    def _map_category(value: Any, rule: DeclarativeRule) -> Any:
        mapping = rule.parameters.get("mapping")
        if not isinstance(mapping, dict):
            raise RuleExecutionError("categorical mapping requires a mapping object")
        if value not in mapping:
            raise RuleExecutionError(f"category has no declared mapping: {value}")
        return mapping[value]

    @staticmethod
    def _normalize_text(value: Any, rule: DeclarativeRule) -> str:
        if not isinstance(value, str):
            raise RuleExecutionError("text normalization requires a string input")
        result = value
        if rule.parameters.get("collapse_whitespace", True):
            result = " ".join(result.split())
        case = rule.parameters.get("case", "preserve")
        if case == "lower":
            result = result.lower()
        elif case == "upper":
            result = result.upper()
        elif case != "preserve":
            raise RuleExecutionError("unsupported text case normalization")
        return result

    @staticmethod
    def _normalize_identifier(value: Any, rule: DeclarativeRule) -> str:
        if not isinstance(value, str):
            raise RuleExecutionError("identifier normalization requires a string input")
        separator = rule.parameters.get("separator", "-")
        if not isinstance(separator, str) or not separator:
            raise RuleExecutionError("identifier separator must be a non-empty string")
        normalized = re.sub(r"[^a-z0-9]+", separator, value.strip().lower())
        return normalized.strip(separator)


def _require_input_count(
    rule: DeclarativeRule, inputs: list[Observation], expected: int
) -> None:
    if len(inputs) != expected:
        raise RuleExecutionError(
            f"{rule.operator.value} requires exactly {expected} inputs"
        )


__all__ = ["RuleExecutionError", "ScientificRuleEngine"]
