"""Closed, deterministic condition evaluation for project packages."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class ConditionEvaluationError(ValueError):
    """Raised when package condition syntax or operators are unsupported."""


_MISSING = object()


def value_at_path(data: Mapping[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return _MISSING
        current = current[part]
    return current


def evaluate_condition(condition: Mapping[str, Any], parameters: Mapping[str, Any]) -> bool:
    """Evaluate an allowlisted condition without executing package-supplied code."""

    if set(condition) == {"all"}:
        clauses = condition["all"]
        if not isinstance(clauses, list) or not clauses:
            raise ConditionEvaluationError("Condition 'all' requires a non-empty list.")
        return all(_evaluate_nested(item, parameters) for item in clauses)
    if set(condition) == {"any"}:
        clauses = condition["any"]
        if not isinstance(clauses, list) or not clauses:
            raise ConditionEvaluationError("Condition 'any' requires a non-empty list.")
        return any(_evaluate_nested(item, parameters) for item in clauses)
    return _evaluate_clause(condition, parameters)


def _evaluate_nested(value: Any, parameters: Mapping[str, Any]) -> bool:
    if not isinstance(value, Mapping):
        raise ConditionEvaluationError("Condition clauses must be objects.")
    return evaluate_condition(value, parameters)


def _evaluate_clause(clause: Mapping[str, Any], parameters: Mapping[str, Any]) -> bool:
    expected_keys = {"input_path", "operator", "value"}
    if set(clause) != expected_keys:
        raise ConditionEvaluationError(
            "Condition clause requires input_path, operator, and value."
        )
    path = clause["input_path"]
    operator = clause["operator"]
    expected = clause["value"]
    if not isinstance(path, str) or not path:
        raise ConditionEvaluationError("Condition input_path must be a non-empty string.")
    if not isinstance(operator, str):
        raise ConditionEvaluationError("Condition operator must be a string.")
    actual = value_at_path(parameters, path)

    if operator == "exists":
        if not isinstance(expected, bool):
            raise ConditionEvaluationError("The exists operator requires a boolean value.")
        return (actual is not _MISSING) is expected
    if actual is _MISSING:
        return False
    if operator in {"equals", "eq"}:
        return actual == expected
    if operator in {"not_equals", "ne"}:
        return actual != expected
    if operator == "in":
        if not isinstance(expected, (list, tuple, set, frozenset)):
            raise ConditionEvaluationError("The in operator requires a collection value.")
        return actual in expected
    if operator == "not_in":
        if not isinstance(expected, (list, tuple, set, frozenset)):
            raise ConditionEvaluationError("The not_in operator requires a collection value.")
        return actual not in expected
    if operator == "contains":
        if not isinstance(actual, (str, list, tuple, set, frozenset, dict)):
            return False
        return expected in actual
    if operator == "greater_than":
        return _ordered(actual, expected, operator, lambda left, right: left > right)
    if operator == "greater_than_or_equal":
        return _ordered(actual, expected, operator, lambda left, right: left >= right)
    if operator == "less_than":
        return _ordered(actual, expected, operator, lambda left, right: left < right)
    if operator == "less_than_or_equal":
        return _ordered(actual, expected, operator, lambda left, right: left <= right)
    raise ConditionEvaluationError(f"Unsupported condition operator: {operator}")


def _ordered(actual: Any, expected: Any, operator: str, comparison: Any) -> bool:
    if isinstance(actual, bool) or isinstance(expected, bool):
        raise ConditionEvaluationError(f"The {operator} operator requires comparable values.")
    try:
        return bool(comparison(actual, expected))
    except TypeError as exc:
        raise ConditionEvaluationError(
            f"The {operator} operator requires comparable values."
        ) from exc


__all__ = ["ConditionEvaluationError", "evaluate_condition", "value_at_path"]
