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
from hikari.transformations.models import (
    DeclarativeRule, RequirementState, RuleExecutionResult, RuleOperator, RuleRequirementIssue,
)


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
    diagnostic_observations: tuple[Observation, ...] = (),
    observation_issues: dict[str, RuleRequirementIssue] | None = None,
    engine: ScientificRuleEngine | None = None,
) -> RuleExecutionResult:
    """Bind one entity's arguments. Failed binding returns a reason and preserves inputs."""
    def abstain(issues: list[RuleRequirementIssue], missing: list[str] | None = None) -> RuleExecutionResult:
        return RuleExecutionResult(
            rule_id=binding.rule_id, applied=False, warnings=tuple(item.reason for item in issues),
            missing_dependency_ids=tuple(missing or ()), requirement_issues=tuple(issues),
        )

    if not formula.applies(parameters):
        return abstain([RuleRequirementIssue(
            state=RequirementState.INAPPLICABLE, reason="Scientific formula applicability requirements are unmet.",
        )])
    engine = engine or _formula_rule_engine()
    choices = {choice.argument_id: choice for choice in binding.arguments}
    values: dict[str, Observation] = {}
    arguments = {}
    anchors: list[Observation] = []
    assumptions = []
    missing = []
    issues = []
    qualifications = {}
    for argument in formula.arguments:
        name = argument.argument_id
        choice = choices.get(name)
        if choice is None:
            if argument.required:
                missing.append(name)
                issues.append(RuleRequirementIssue(
                    state=RequirementState.UNBOUND, argument_id=name,
                    reason=f"Required formula argument {name} has no authorized binding.",
                ))
            continue
        try:
            lineage, observation = _bind_argument(
                engine, argument, choice, observations, parameters, entity_id, derivations, ineligible_observation_ids,
                diagnostic_observations, observation_issues or {},
            )
        except _ArgumentRequirementError as exc:
            issues.append(exc.issue)
            continue
        if lineage is None:
            if argument.required:
                missing.append(name)
                if choice.source in OBSERVATION_SOURCES:
                    state = RequirementState.MISSING_ACQUIRABLE if argument.search_eligible else RequirementState.EXTRACTED_NOT_ASSEMBLED
                    if choice.source is ArgumentSource.DETERMINISTIC_DERIVATION:
                        state = RequirementState.EXTRACTED_NOT_ASSEMBLED
                    reason = f"No compatible observation is available for required argument {name}."
                else:
                    state = RequirementState.MISSING_AUTHORITY
                    reason = f"Required formula argument {name} needs an authorized value."
                issues.append(RuleRequirementIssue(state=state, argument_id=name, reason=reason))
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
    if issues:
        return abstain(issues, missing)
    if not anchors:
        return abstain([RuleRequirementIssue(
            state=RequirementState.EXTRACTED_NOT_ASSEMBLED,
            reason="Scientific calculation has no applicable observation anchor.",
        )])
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
        return abstain([RuleRequirementIssue(
            state=RequirementState.INAPPLICABLE, reason=reason,
            observation_ids=tuple(item.observation_id for item in anchors),
        ) for reason in scope_errors])
    if qualifications and formula.qualification_policy == "abstain":
        return abstain([RuleRequirementIssue(
            state=RequirementState.AWAITING_VALIDATION,
            reason="Qualified scientific inputs require review before applying this formula.",
            observation_ids=tuple(item.observation_id for item in anchors),
        )])
    try:
        value = _calculate_expression(engine, formula_expression(formula.expression), values, formula.output.unit,
                                      binding.rule_id)
    except (RuleExecutionError, ArithmeticError, PintError, ValueError) as exc:
        return abstain([RuleRequirementIssue(
            state=RequirementState.TECHNICAL_FAILURE, reason=f"Scientific formula calculation failed: {exc}",
        )])
    if not math.isfinite(value):
        return abstain([RuleRequirementIssue(
            state=RequirementState.TECHNICAL_FAILURE, reason="Scientific formula result is non-finite.",
        )])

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


class _ArgumentRequirementError(ValueError):
    def __init__(self, issue: RuleRequirementIssue) -> None:
        self.issue = issue
        super().__init__(issue.reason)


def _bind_argument(
    engine: ScientificRuleEngine, argument: FormulaArgument, choice: FormulaArgumentBinding,
    observations: tuple[Observation, ...], parameters: dict[str, Any], entity_id: str,
    derivations: dict[str, Derivation], ineligible: frozenset[str],
    diagnostic_observations: tuple[Observation, ...],
    observation_issues: dict[str, RuleRequirementIssue],
) -> tuple[dict[str, Any] | None, Observation | None]:
    name = argument.argument_id

    def fail(state: RequirementState, detail: str, *records: Observation) -> _ArgumentRequirementError:
        return _ArgumentRequirementError(RuleRequirementIssue(
            state=state, argument_id=name, reason=f"Scientific formula argument {name} {detail}.",
            observation_ids=tuple(item.observation_id for item in records),
        ))

    if choice.source not in argument.allowed_sources:
        raise fail(RequirementState.MISSING_AUTHORITY, "selects a source outside its authority")
    if choice.source not in OBSERVATION_SOURCES | APPROVED_SOURCES and choice.selector not in argument.allowed_task_paths:
        raise fail(RequirementState.MISSING_AUTHORITY, "selects a task path outside its authority")
    observation = None
    lineage: dict[str, Any] = {"source": choice.source.value, "definition": argument.definition}
    if choice.source in OBSERVATION_SOURCES:
        def matching(records: tuple[Observation, ...]) -> list[Observation]:
            return [item for item in records if item.entity_id == entity_id and item.attribute_id == choice.selector
                    and item.value is not None
                    and _has_numeric_derivation(derivations.get(item.observation_id))
                    == (choice.source is ArgumentSource.DETERMINISTIC_DERIVATION)]

        candidates = matching(observations)
        diagnostic_only = not candidates
        if diagnostic_only:
            candidates = matching(diagnostic_observations)
        if not candidates:
            return None, None
        if len(candidates) != 1:
            if diagnostic_only and not any(item.conflict_group for item in candidates):
                raise fail(RequirementState.AWAITING_VALIDATION,
                           "has observations that require review before binding", *candidates)
            raise fail(RequirementState.CONFLICTING, "has ambiguous observation evidence", *candidates)
        observation = candidates[0]
        if observation.conflict_group is not None:
            raise fail(RequirementState.CONFLICTING, "has conflicting evidence", observation)
        if not observation.evidence_fragment_ids:
            raise fail(RequirementState.EXTRACTED_NOT_ASSEMBLED, "has no source evidence", observation)
        document = observation.model_dump(mode="json")
        for field, expected in argument.required_context.items():
            if not scope_values_match(value_at_path(document, field), expected):
                state = (RequirementState.INAPPLICABLE if is_scope_value(value_at_path(document, field))
                         else RequirementState.EXTRACTED_NOT_ASSEMBLED)
                raise fail(state, f"lacks applicable {field}", observation)
        if argument.date_window:
            window = argument.date_window
            effective = _date(value_at_path(document, window.observation_date_field))
            start = _date(value_at_path(parameters, window.start_task_path))
            end = _date(value_at_path(parameters, window.end_task_path))
            if effective is None:
                raise fail(RequirementState.EXTRACTED_NOT_ASSEMBLED,
                           f"lacks a source-supported effective date at {window.observation_date_field}", observation)
            if start is None or end is None or end < start:
                raise fail(RequirementState.MISSING_AUTHORITY, "needs a valid caller-supplied reporting period", observation)
            if not start <= effective <= end:
                raise fail(RequirementState.INAPPLICABLE, "lies outside the task reporting period", observation)
        issue = observation_issues.get(observation.observation_id)
        if issue is not None:
            raise _ArgumentRequirementError(issue.model_copy(update={"argument_id": name}))
        if diagnostic_only or observation.observation_id in ineligible:
            raise fail(RequirementState.AWAITING_VALIDATION,
                       "has a source observation awaiting validation or applicability review", observation)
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
            raise fail(RequirementState.EXTRACTED_NOT_ASSEMBLED, "has no stated unit", observation)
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
        raise fail(RequirementState.INAPPLICABLE, "requires a finite numeric value", *((observation,) if observation else ()))
    try:
        normalized = float(engine.units.Quantity(value, unit).to(argument.unit).magnitude)
    except (PintError, OverflowError, ValueError) as exc:
        raise fail(RequirementState.INAPPLICABLE, f"has an incompatible unit or value ({exc})",
                   *((observation,) if observation else ())) from exc
    if not math.isfinite(normalized) or not argument.permits_value(normalized):
        raise fail(RequirementState.INAPPLICABLE, "is outside its allowed scientific range",
                   *((observation,) if observation else ()))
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
