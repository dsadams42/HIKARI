"""Typed scientific acceptance criteria shared by evaluator-owned workflows."""

from __future__ import annotations

import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

ReferenceIdentifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")]


class ReferenceAuthority(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    kind: Literal["deterministic", "authoritative_specification", "independently_verified", "expert_adjudicated"]
    reference_id: ReferenceIdentifier
    reviewer_id: ReferenceIdentifier | None = None

    @model_validator(mode="after")
    def validate_expert_identity(self) -> ReferenceAuthority:
        if self.kind == "expert_adjudicated" and self.reviewer_id is None:
            raise ValueError("An expert adjudication reference requires a reviewer ID.")
        return self


class NumericInterval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)

    minimum: int | float | None = None
    maximum: int | float | None = None

    @model_validator(mode="after")
    def validate_bounds(self) -> NumericInterval:
        if self.minimum is None and self.maximum is None:
            raise ValueError("A numeric interval requires at least one bound.")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("A numeric interval requires its minimum to be at or below its maximum.")
        return self

    def contains(self, value: object) -> bool:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        if isinstance(value, float) and not math.isfinite(value):
            return False
        return (self.minimum is None or value >= self.minimum) and (self.maximum is None or value <= self.maximum)
