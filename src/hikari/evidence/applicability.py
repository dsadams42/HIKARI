"""Shared paths and equality for explicit scientific scope checks."""

from typing import Annotated

from pydantic import Field


ApplicabilityField = Annotated[str, Field(
    pattern=r"^(entity_id|attribute_id|unit|(temporal_context|geographic_context|scientific_context)(\.[A-Za-z0-9_-]+)+)$",
)]
ScopeScalar = str | bool | int | float


def is_scope_value(value: object) -> bool:
    return type(value) in {str, bool, int, float} and value != ""


def scope_values_match(left: object, right: object) -> bool:
    return (
        is_scope_value(left) and is_scope_value(right)
        and isinstance(left, bool) == isinstance(right, bool)
        and left == right
    )
