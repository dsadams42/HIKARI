"""Bind authoritative scientific formula arguments and execute restricted arithmetic."""

from __future__ import annotations

import ast
import hashlib
import json
import math
from datetime import date
from functools import lru_cache
from typing import Any

from pint import Unit
from pint.errors import PintError

from hikari.compiler.conditions import value_at_path
from hikari.evidence.applicability import is_scope_value, scope_values_match
from hikari.evidence.models import Derivation, Observation
from hikari.transformations.engine import RuleExecutionError, ScientificRuleEngine
from hikari.transformations.formula_models import (
    APPROVED_SOURCES,
    OBSERVATION_SOURCES,
    ArithmeticOperator,
    ArgumentSource,
    FormulaArgument,
    FormulaArgumentBinding,
    FormulaBinding,
    ScientificFormula,
    formula_expression,
)
from hikari.transformations.models import DeclarativeRule, RuleExecutionResult, RuleOperator


FORMULA_BINDING_GUIDANCE = (
    "Use formula_bindings to select each applicable authoritative scientific formula by exact "
    "identity/version. Map each argument to a source and selector permitted by the formula. "
    "Choose a declared output measurement attribute for an observation or derivation selector, "
    "and the exact allowed task path for a task input or analyst assumption. Approved embedded "
    "values use no selector. Bind all required arguments; missing caller values abstain at runtime. "
    "Do not duplicate a catalog formula in executable_rules, extract or require a literal source "
    "quote for its calculated result, or propose a search for any argument ineligible for search. "
    "Formula authority, arithmetic, applicability and units are supplied in scientific_formulas."
)


def restrict_formula_binding_schema(
    schema: dict[str, Any], formulas: tuple[ScientificFormula, ...],
) -> None:
    """Restrict the learner to approved formula identifiers and versions."""
    if not formulas:
        schema["properties"].pop("formula_bindings")
        return
    for formula in formulas:
        validate_formula_units(formula)
    selector = schema["$defs"]["FormulaBinding"]["properties"]
    selector["formula_id"]["enum"] = sorted({item.formula_id for item in formulas})
    selector["formula_version"]["enum"] = sorted({item.version for item in formulas})


@lru_cache(maxsize=1)
def _formula_rule_engine() -> ScientificRuleEngine:
    return ScientificRuleEngine()


def validate_formula_units(formula: ScientificFormula) -> None:
    """Check the complete declared dimensional relation before workflow execution."""
    _validate_units(formula.expression, tuple((item.argument_id, item.unit) for item in formula.arguments),
                    formula.output.unit)


@lru_cache(maxsize=128)
def _validate_units(expression: str, units: tuple[tuple[str, str], ...], output_unit: str) -> None:
    registry = _formula_rule_engine().units
    try:
        by_argument = {argument: registry.Unit(unit) for argument, unit in units}
        derived = _expression_unit(formula_expression(expression), by_argument)
        expected = registry.Unit(output_unit)
        if not derived.is_compatible_with(expected):
            raise ValueError(f"calculation produces {derived}, expected {expected}")
    except (PintError, ValueError) as exc:
        raise ValueError(f"scientific formula expression has incompatible or undefined units: {exc}") from exc


def _expression_unit(expression: ast.expr, by_argument: dict[str, Unit]) -> Unit:
    if isinstance(expression, ast.Name):
        return by_argument[expression.id]
    assert isinstance(expression, ast.BinOp)
    left = _expression_unit(expression.left, by_argument)
    right = _expression_unit(expression.right, by_argument)
    match expression.op:
        case ast.Mult():
            return left * right
        case ast.Div():
            return left / right
        case _:
            if not left.is_compatible_with(right):
                raise ValueError(f"addition or subtraction combines {left} and {right}")
            return left


def execute_formula(
    formula: ScientificFormula, binding: FormulaBinding, observations: tuple[Observation, ...], *,
    entity_id: str, output_observation_id: str, parameters: dict[str, Any],
    derivations: dict[str, Derivation], ineligible_observation_ids: frozenset[str] = frozenset(),
    engine: ScientificRuleEngine | None = None,
) -> RuleExecutionResult:
    """Bind one entity's arguments. Failed binding returns a reason and preserves inputs."""
    def abstain(reasons: list[str], missing: list[str] | None = None) -> RuleExecutionResult:
        return RuleExecutionResult(rule_id=binding.rule_id, applied=False, warnings=tuple(reasons),
                                   missing_dependency_ids=tuple(missing or ()))

    if not formula.applies(parameters):
        return abstain(["Scientific formula applicability requirements are unmet."])
    engine = engine or _formula_rule_engine()
    choices = {choice.argument_id: choice for choice in binding.arguments}
    values: dict[str, Observation] = {}
    arguments = {}
    anchors: list[Observation] = []
    assumptions = []
    missing = []
    failures = []
    qualifications = {}
    for argument in formula.arguments:
        name = argument.argument_id
        choice = choices.get(name)
        if choice is None:
            if argument.required:
                missing.append(name)
            continue
        try:
            lineage, observation = _bind_argument(
                engine, argument, choice, observations, parameters, entity_id, derivations, ineligible_observation_ids,
            )
        except ValueError as exc:
            failures.append(str(exc))
            continue
        if lineage is None:
            if argument.required:
                missing.append(name)
            continue
        arguments[name] = lineage
        values[name] = Observation(observation_id=name, entity_id=entity_id, attribute_id=name,
                                   value=lineage["normalized_value"], unit=argument.unit)
        if observation is not None:
            anchors.append(observation)
            qualification = _qualifications(observation)
            if qualification:
                qualifications[name] = qualification
        elif choice.source in APPROVED_SOURCES or choice.source is ArgumentSource.ANALYST_ASSUMPTION:
            assumptions.append(f"{name}: {choice.source.value} ({lineage['authority']})")
    if missing or failures:
        return abstain(failures, missing)
    if not anchors:
        return abstain(["Scientific calculation has no applicable observation anchor."])
    scope_errors = []
    for name in formula.matching_observation_fields:
        scopes = [value_at_path(item.model_dump(), name) for item in anchors]
        if not is_scope_value(scopes[0]) or any(not scope_values_match(scopes[0], scope) for scope in scopes[1:]):
            scope_errors.append(f"Scientific formula requires matching {name} on all observation arguments.")
    # A shared explicit period still cannot be contradictory when a formula omits a match predicate.
    for name in ("period", "year", "date", "start", "end"):
        explicit_periods = [item.temporal_context[name] for item in anchors
                            if is_scope_value(item.temporal_context.get(name))]
        if explicit_periods and any(not scope_values_match(explicit_periods[0], scope) for scope in explicit_periods[1:]):
            scope_errors.append(f"Scientific formula observation reporting periods conflict ({name}).")
    if scope_errors:
        return abstain(scope_errors)
    if qualifications and formula.qualification_policy == "abstain":
        return abstain(["Qualified scientific inputs require review before applying this formula."])
    try:
        value = _calculate_expression(engine, formula_expression(formula.expression), values, formula.output.unit,
                                      binding.rule_id)
    except (RuleExecutionError, ArithmeticError, PintError, ValueError) as exc:
        return abstain([f"Scientific formula calculation abstained: {exc}"])
    if not math.isfinite(value):
        return abstain(["Scientific formula result is non-finite."])

    evidence = tuple(dict.fromkeys(fragment for item in anchors for fragment in item.evidence_fragment_ids))
    uncertainty = (
        {"argument_qualifications": qualifications, "review_required": True,
         "formula_uncertainty": "Input qualifications retained without numeric uncertainty propagation."}
        if qualifications else {}
    )
    provenance = {
        "formula_id": formula.formula_id, "version": formula.version, "purpose": formula.purpose,
        "authority": formula.authority, "provenance": formula.provenance, "expression": formula.expression,
        "measurement": formula.output.model_dump(mode="json"), "arguments": arguments,
        "applicability": [clause.model_dump(mode="json") for clause in formula.task_conditions],
        "missing_input_behavior": formula.missing_input_behavior,
        **({"scenario_id": value_at_path(parameters, formula.scenario_id_path)} if formula.scenario_id_path else {}),
    }
    scientific_context = {
        "measurement_definition": formula.output.definition, "estimate_status": formula.output.interpretation,
    }
    if formula.scenario_id_path:
        scientific_context["scenario_id"] = provenance["scenario_id"]
    output = Observation(
        observation_id=output_observation_id, entity_id=entity_id, attribute_id=formula.output.attribute_id,
        value=value, unit=formula.output.unit, evidence_fragment_ids=evidence, scientific_context=scientific_context,
        temporal_context=_common_context(anchors, "temporal_context"),
        geographic_context=_common_context(anchors, "geographic_context"),
        translation_record_ids=tuple(dict.fromkeys(identifier for item in anchors for identifier in item.translation_record_ids)),
        translation_interpretation_ids=tuple(
            dict.fromkeys(identifier for item in anchors for identifier in item.translation_interpretation_ids)),
        uncertainty=uncertainty, extensions={"formula": provenance},
    )
    digest = hashlib.sha256(f"{binding.rule_id}:{output_observation_id}".encode()).hexdigest()[:20]
    derivation = Derivation(
        derivation_id=f"derivation-{digest}", input_observation_ids=tuple(dict.fromkeys(item.observation_id for item in anchors)),
        output_observation_id=output_observation_id, rule_id=binding.rule_id, assumptions=tuple(assumptions),
        computation=json.dumps(provenance, sort_keys=True, separators=(",", ":"), allow_nan=False),
        uncertainty=uncertainty, evidence_fragment_ids=evidence,
    )
    return RuleExecutionResult(rule_id=binding.rule_id, applied=True, output_observation=output, derivation=derivation)


def _bind_argument(
    engine: ScientificRuleEngine, argument: FormulaArgument, choice: FormulaArgumentBinding,
    observations: tuple[Observation, ...], parameters: dict[str, Any], entity_id: str,
    derivations: dict[str, Derivation], ineligible: frozenset[str],
) -> tuple[dict[str, Any] | None, Observation | None]:
    name = argument.argument_id
    if choice.source not in argument.allowed_sources:
        raise ValueError(f"Scientific formula argument {name} selects a source outside its authority.")
    if choice.source not in OBSERVATION_SOURCES | APPROVED_SOURCES and choice.selector not in argument.allowed_task_paths:
        raise ValueError(f"Scientific formula argument {name} selects a task path outside its authority.")
    observation = None
    lineage: dict[str, Any] = {"source": choice.source.value, "definition": argument.definition}
    if choice.source in OBSERVATION_SOURCES:
        candidates = [item for item in observations if item.entity_id == entity_id and item.attribute_id == choice.selector
                      and item.value is not None
                      and _has_numeric_derivation(derivations.get(item.observation_id))
                      == (choice.source is ArgumentSource.DETERMINISTIC_DERIVATION)]
        if not candidates:
            return None, None
        if len(candidates) != 1:
            raise ValueError(f"Scientific formula argument {name} has ambiguous observation evidence.")
        observation = candidates[0]
        if observation.conflict_group is not None or observation.observation_id in ineligible:
            raise ValueError(f"Scientific formula argument {name} has conflicting evidence or unresolved applicability.")
        if not observation.evidence_fragment_ids:
            raise ValueError(f"Scientific formula argument {name} has no source evidence.")
        document = observation.model_dump(mode="json")
        for field, expected in argument.required_context.items():
            if not scope_values_match(value_at_path(document, field), expected):
                raise ValueError(f"Scientific formula argument {name} lacks applicable {field}.")
        if argument.date_window:
            window = argument.date_window
            effective = _date(value_at_path(document, window.observation_date_field))
            start = _date(value_at_path(parameters, window.start_task_path))
            end = _date(value_at_path(parameters, window.end_task_path))
            if effective is None or start is None or end is None or not start <= effective <= end:
                raise ValueError(f"Scientific formula argument {name} lies outside the task reporting period or lacks an effective date.")
        source_derivation = derivations.get(observation.observation_id)
        lineage.update(
            observation_id=observation.observation_id, attribute_id=observation.attribute_id, entity_id=entity_id,
            evidence_fragment_ids=list(observation.evidence_fragment_ids), temporal_context=observation.temporal_context,
            scientific_context=observation.scientific_context, original_unit=observation.unit,
            geographic_context=observation.geographic_context, uncertainty=observation.uncertainty,
            **({"derivation_id": source_derivation.derivation_id} if source_derivation else {}),
        )
        value = observation.value
        unit = observation.unit
        if unit is None:
            raise ValueError(f"Scientific formula argument {name} has no stated unit.")
    elif choice.source in APPROVED_SOURCES:
        approved = argument.approved_quantity
        assert approved is not None
        if approved.authorization is not None and not approved.authorization.applies(parameters):
            return None, None
        value, unit = approved.value, argument.unit
        lineage["authority"] = approved.authority
        if approved.authorization:
            lineage["authorization"] = approved.authorization.model_dump(mode="json")
    else:
        assert choice.selector is not None
        value = value_at_path(parameters, choice.selector)
        if value is None or type(value) is object:
            return None, None
        unit = argument.unit
        lineage.update(task_parameter=choice.selector, authority="Explicit caller-supplied task input")
    if type(value) not in {int, float}:
        raise ValueError(f"Scientific formula argument {name} requires a finite numeric value.")
    try:
        normalized = float(engine.units.Quantity(value, unit).to(argument.unit).magnitude)
    except (PintError, OverflowError, ValueError) as exc:
        raise ValueError(f"Scientific formula argument {name} has an incompatible unit or value: {exc}") from exc
    if not math.isfinite(normalized) or not argument.permits_value(normalized):
        raise ValueError(f"Scientific formula argument {name} is outside its allowed scientific range.")
    return lineage | {"value": value, "unit": unit, "normalized_value": normalized, "normalized_unit": argument.unit}, observation


def _has_numeric_derivation(derivation: Derivation | None) -> bool:
    if derivation is None:
        return False
    if derivation.computation and derivation.rule_id.startswith("resolution-entity-"):
        try:
            record = json.loads(derivation.computation)
        except ValueError:
            return True
        if isinstance(record, dict) and record.get("operation") == "entity_resolution":
            return False
    return True


def _date(value: object) -> date | None:
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _qualifications(observation: Observation) -> dict[str, Any]:
    result = dict(observation.uncertainty)
    for key in ("qualifier", "scope_qualifier", "count_relationship"):
        if key in observation.scientific_context:
            result[key] = observation.scientific_context[key]
    return result


def _common_context(observations: list[Observation], attribute: str) -> dict[str, Any]:
    original = getattr(observations[0], attribute)
    return {key: value for key, value in original.items()
            if all(getattr(item, attribute).get(key) == value for item in observations[1:])}


def _calculate_expression(
    engine: ScientificRuleEngine, expression: ast.expr, values: dict[str, Observation],
    output_unit: str, rule_id: str,
) -> float:
    def evaluate(node: ast.expr, path: str, unit: str | None = None) -> Observation:
        if isinstance(node, ast.Name):
            item = values[node.id]
            if unit is None:
                return item
            return apply(RuleOperator.UNIT_CONVERSION, (item,), path, unit)
        assert isinstance(node, ast.BinOp)
        left = evaluate(node.left, f"{path}-l")
        right = evaluate(node.right, f"{path}-r")
        return apply(ArithmeticOperator[type(node.op)], (left, right), path, unit)

    def apply(operator: RuleOperator, inputs: tuple[Observation, ...], path: str, unit: str | None) -> Observation:
        observations = {f"{path}-{index}": item.model_copy(update={"observation_id": f"{path}-{index}"})
                        for index, item in enumerate(inputs)}
        rule = DeclarativeRule(rule_id=rule_id, version="1.0.0", operator=operator,
                               input_observation_ids=tuple(observations), output_attribute_id=path, output_unit=unit)
        result = engine.execute(rule, observations, output_observation_id=path)
        if result.output_observation is None:
            raise RuleExecutionError("Internal scientific arithmetic had an unbound operand.")
        return result.output_observation

    return float(evaluate(expression, "result", output_unit).value)
