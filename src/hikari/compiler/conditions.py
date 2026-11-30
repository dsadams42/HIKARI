"""Closed, deterministic condition evaluation for project packages."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


class ConditionEvaluationError(ValueError):
    """Raised when package condition syntax or operators are unsupported."""


_MISSING = object()


def task_type_name(data_type: str) -> str:
    name = data_type.strip().lower().removeprefix("optional ").strip()
    return {"str": "string", "int": "integer", "float": "number", "bool": "boolean",
            "list": "array", "dict": "object"}.get(name, name)


def matches_task_type(value: Any, data_type: str) -> bool:
    normalized = task_type_name(data_type)
    if normalized == "integer":
        return type(value) is int
    if normalized == "number":
        return type(value) in (int, float)
    types = {"string": str, "boolean": bool, "array": list, "object": dict}
    return normalized in types and isinstance(value, types[normalized])


def validate_task_condition(condition: Mapping[str, Any], variable_types: Mapping[str, str]) -> None:
    """Validate every clause, including clauses a particular task never reaches."""
    if set(condition) in ({"all"}, {"any"}):
        clauses = condition[next(iter(condition))]
        if not isinstance(clauses, list) or not clauses or any(not isinstance(item, Mapping) for item in clauses):
            raise ConditionEvaluationError("Condition groups require a non-empty list of clauses.")
        for clause in clauses:
            validate_task_condition(clause, variable_types)
        return
    if set(condition) != {"input_path", "operator", "value"}:
        raise ConditionEvaluationError("A condition requires input_path, operator, and value.")
    path, operator, value = (condition[key] for key in ("input_path", "operator", "value"))
    if not isinstance(path, str) or path not in variable_types:
        raise ConditionEvaluationError(f"Condition refers to undeclared task variable {path!r}.")
    if not isinstance(operator, str):
        raise ConditionEvaluationError("Condition operator must be a string.")
    expected_type = task_type_name(variable_types[path])
    if operator == "exists":
        valid = type(value) is bool
    elif operator in {"in", "not_in"}:
        valid = isinstance(value, (tuple, list)) and bool(value) and all(
            matches_task_type(item, expected_type) for item in value
        )
    elif operator == "contains":
        valid = expected_type == "array" or (
            expected_type in {"string", "object"} and isinstance(value, str)
        )
    elif operator in {"greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal"}:
        valid = expected_type in {"integer", "number", "string"} and matches_task_type(value, expected_type)
    elif operator in {"eq", "equals", "ne", "not_equals"}:
        valid = matches_task_type(value, expected_type)
    else:
        raise ConditionEvaluationError(f"Unsupported condition operator: {operator}")
    if not valid:
        raise ConditionEvaluationError(f"The {operator} value is incompatible with {path} ({expected_type}).")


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
