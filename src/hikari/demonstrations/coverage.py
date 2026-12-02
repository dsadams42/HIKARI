"""Derive categorical coverage from paired task inputs and enforce reviewed scope."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Annotated, Any

from pydantic import Field, ValidationError, model_validator

from hikari.demonstrations.models import DemonstrationModel

FIELD_PATTERN = r"^[A-Za-z][A-Za-z0-9_-]{0,79}$"
ScopeField = Annotated[str, Field(pattern=FIELD_PATTERN)]
SCOPE_KEY = "demonstration_scope"


def categorical_fields(data: dict[str, Any]) -> dict[str, str]:
    """Keep short, portable labels from already redacted task input."""
    return {
        name: value for name, value in data.items()
        if re.fullmatch(FIELD_PATTERN, name)
        and isinstance(value, str) and value == value.strip()
        and re.fullmatch(r"[\w][\w .-]{0,119}", value)
    }


def coverage_axes(
    fields: tuple[dict[str, str], ...], selected: tuple[str, ...] | None,
) -> tuple[list[str], list[str], list[str]]:
    if not fields:
        return [], [], list(selected or ())
    common = set.intersection(*(set(example) for example in fields))
    distinct = {name: len({example[name] for example in fields}) for name in common}
    available = sorted(name for name, count in distinct.items() if count <= 24)
    if selected is not None:
        return list(selected), available, [name for name in selected if name not in available]

    def words(name: str) -> set[str]:
        return set(re.split("[-_]", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()))

    modes = [name for name in available if words(name) & {"method", "mode", "approach"}]
    groups = [name for name in available if distinct[name] > 1
              and words(name) & {"category", "class", "profile", "type", "group"} and name not in modes]
    group = min(groups, key=lambda name: (-distinct[name], name), default=None)
    mode = min(modes, key=lambda name: (-distinct[name], name), default=None)
    return [name for name in (group, mode) if name], available, []


class DemonstratedCase(DemonstrationModel):
    values: tuple[str, ...] = Field(min_length=1, max_length=2)
    demonstration_ids: tuple[str, ...] = Field(min_length=1)


class DemonstrationScope(DemonstrationModel):
    fields: tuple[ScopeField, ...] = Field(min_length=1, max_length=2)
    cases: tuple[DemonstratedCase, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_cases(self) -> DemonstrationScope:
        if len(set(self.fields)) != len(self.fields):
            raise ValueError("Example scope fields must be distinct.")
        if any(len(case.values) != len(self.fields) for case in self.cases):
            raise ValueError("Each demonstrated case must supply every scope field.")
        if len({case.values for case in self.cases}) != len(self.cases):
            raise ValueError("Demonstrated scope cases must be distinct.")
        return self


def scope_from_examples(
    fields: tuple[str, ...], examples: Iterable[tuple[str, dict[str, str]]],
) -> DemonstrationScope:
    cases: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for identifier, inputs in examples:
        if any(name not in inputs for name in fields):
            raise ValueError("Scope fields must name categorical inputs supplied by every demonstration.")
        values = tuple(inputs[name] for name in fields)
        cases[values].append(identifier)
    return DemonstrationScope(fields=fields, cases=tuple(
        DemonstratedCase(values=values, demonstration_ids=tuple(ids))
        for values, ids in cases.items()
    ))


def scope_errors(
    extensions: Mapping[str, Any], parameters: Mapping[str, Any],
) -> tuple[str, ...]:
    if SCOPE_KEY not in extensions:
        return ()
    try:
        scope = DemonstrationScope.model_validate(extensions[SCOPE_KEY])
    except ValidationError:
        return ("The project's demonstrated scope is invalid. Review and rebuild the workflow.",)
    missing = tuple(f"Missing required task variable: {name}" for name in scope.fields
                    if parameters.get(name) is None or parameters.get(name) == "")
    if missing:
        return missing
    values = tuple(parameters.get(name) for name in scope.fields)
    if any(values == case.values for case in scope.cases):
        return ()
    return ("This combination is outside the demonstrated scope for " + ", ".join(scope.fields)
            + ". Choose a demonstrated combination or add a paired example and rebuild.",)
