"""Exact interval arithmetic without distribution or independence assumptions."""

import json
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal, Mapping

from pydantic import Field, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.inventory.tables import read_json
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


Bound = Annotated[str, Field(pattern=r"^[+-]?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$", max_length=80)]


class Interval(OperatorConfig):
    lower: Bound
    upper: Bound
    unit: str = Field(min_length=1, max_length=80)
    basis: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def ordered(self):
        if Fraction(self.lower) > Fraction(self.upper):
            raise ValueError("Interval bounds must be ordered.")
        return self


class IntervalOperands(OperatorConfig):
    left: Interval
    right: Interval


class UncertaintyPolicy(OperatorConfig):
    operator: Literal["sum", "difference", "product", "ratio"]
    applicability_basis: str = Field(min_length=1, max_length=500)


def _fraction(value: Fraction) -> dict[str, int]:
    return {"numerator": value.numerator, "denominator": value.denominator}


def _propagate(config: UncertaintyPolicy, paths: Mapping[str, Path], *, workspace: Path,
                provider: AcquisitionProvider | None) -> dict[str, bytes]:
    data, digest = read_json(paths["intervals"])
    intervals = IntervalOperands.model_validate(data)
    left, right = intervals.left, intervals.right
    a, b, c, d = map(Fraction, (left.lower, left.upper, right.lower, right.upper))
    value, reason = None, None
    if config.operator in {"sum", "difference"}:
        if left.unit != right.unit:
            reason = "Sums or differences require intervals normalized to the same approved unit."
        else:
            endpoints = (a+c, b+d) if config.operator == "sum" else (a-d, b-c)
            value = {"lower": _fraction(endpoints[0]), "upper": _fraction(endpoints[1]), "unit": left.unit}
    elif config.operator == "ratio" and c <= 0 <= d:
        reason = "The denominator interval includes zero."
    else:
        divide = config.operator == "ratio"
        endpoints = [x/y if divide else x*y for x in (a, b) for y in (c, d)]
        unit = (f"({left.unit})/({right.unit})" if divide else f"({left.unit})*({right.unit})")
        value = {"lower": _fraction(min(endpoints)), "upper": _fraction(max(endpoints)), "unit": unit}
    report = {"input_sha256": digest, "operands": intervals.model_dump(), "bound": value, "abstention": reason,
              "method": "exact closed interval arithmetic", "operator": config.operator,
              "applicability_basis": config.applicability_basis, "review_required": True,
              "limitations": ["Bounds do not imply a confidence level or probability distribution."]}
    return {"report": json.dumps(report, sort_keys=True).encode()}


UNCERTAINTY_OPERATORS = {
    "uncertainty_propagation": OperatorDefinition(
        "uncertainty_propagation", "1.0.0", UncertaintyPolicy, {"intervals": ("interval_estimates",)},
        {"report": "uncertainty_report"}, _propagate,
    ),
}
