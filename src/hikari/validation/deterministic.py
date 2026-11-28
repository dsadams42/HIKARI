"""Trusted technical checks applied before semantic scientific assessment."""

from __future__ import annotations

from collections.abc import Iterable

from pint import UndefinedUnitError, UnitRegistry

from hikari.evidence.models import EvidenceFragment, Observation
from hikari.validation.quotes import verify_quote
from hikari.validation.models import (
    ConstraintStatus,
    ScientificValidationPolicy,
    TechnicalValidationReport,
    ValueConstraint,
)


class DeterministicObservationValidator:
    def __init__(self, unit_registry: UnitRegistry | None = None) -> None:
        self.units = unit_registry or UnitRegistry()

    def validate(
        self,
        observation: Observation,
        policy: ScientificValidationPolicy,
        fragments: Iterable[EvidenceFragment],
    ) -> TechnicalValidationReport:
        fragment_by_id = {fragment.fragment_id: fragment for fragment in fragments}
        errors = [
            f"Referenced evidence fragment does not exist: {identifier}"
            for identifier in observation.evidence_fragment_ids
            if identifier not in fragment_by_id
        ]
        warnings: list[str] = []
        checked: list[str] = []
        quote_check = None
        for requirement in policy.quote_requirements:
            if requirement.attribute_id != observation.attribute_id or observation.value is None:
                continue
            quote_check = verify_quote(
                observation.extensions.get("supporting_quote"),
                (
                    fragment_by_id[identifier]
                    for identifier in observation.evidence_fragment_ids
                    if identifier in fragment_by_id
                ),
                require_literal_value=requirement.require_literal_value,
                value=observation.value,
            )
            if not quote_check.quote_fragment_ids:
                errors.append("Required exact supporting quote was not found in cited fragments.")
            elif quote_check.literal_value_found is False:
                errors.append("Required literal observation value was not found in its quote.")
            break
        for constraint in policy.constraints:
            if constraint.attribute_id != observation.attribute_id:
                continue
            checked.append(constraint.constraint_id)
            violations = self._constraint_violations(observation, constraint)
            if not violations:
                continue
            if constraint.status is ConstraintStatus.AUTHORITATIVE:
                errors.extend(violations)
            else:
                warnings.extend(
                    f"Tentative constraint {constraint.constraint_id}: {violation}"
                    for violation in violations
                )
        return TechnicalValidationReport(
            valid=not errors,
            errors=tuple(errors),
            warnings=tuple(warnings),
            checked_constraint_ids=tuple(checked),
            quote_check=quote_check,
        )

    def _constraint_violations(
        self, observation: Observation, constraint: ValueConstraint
    ) -> list[str]:
        violations: list[str] = []
        value = observation.value
        if value is None:
            return violations
        if value is not None and constraint.expected_type:
            if not _matches_type(value, constraint.expected_type):
                violations.append(
                    f"Attribute {observation.attribute_id} must be {constraint.expected_type}."
                )
        if constraint.required_unit:
            if observation.unit is None:
                violations.append(
                    f"Attribute {observation.attribute_id} requires unit {constraint.required_unit}."
                )
            else:
                try:
                    compatible = self.units.Unit(observation.unit).is_compatible_with(
                        self.units.Unit(constraint.required_unit)
                    )
                except UndefinedUnitError:
                    compatible = False
                if not compatible:
                    violations.append(
                        f"Unit {observation.unit} is dimensionally incompatible with "
                        f"{constraint.required_unit}."
                    )
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if constraint.minimum is not None and value < constraint.minimum:
                violations.append(
                    f"Value {value} is below minimum {constraint.minimum}."
                )
            if constraint.maximum is not None and value > constraint.maximum:
                violations.append(
                    f"Value {value} is above maximum {constraint.maximum}."
                )
        if constraint.allowed_values and value not in constraint.allowed_values:
            violations.append(f"Value {value!r} is not an allowed category.")
        return violations


def _matches_type(value: object, expected: str) -> bool:
    expected = expected.lower()
    if expected in {"number", "float"}:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected in {"integer", "int"}:
        return isinstance(value, int) and not isinstance(value, bool)
    if expected in {"string", "str"}:
        return isinstance(value, str)
    if expected in {"boolean", "bool"}:
        return isinstance(value, bool)
    if expected in {"array", "list"}:
        return isinstance(value, list)
    if expected in {"object", "dict"}:
        return isinstance(value, dict)
    return False


__all__ = ["DeterministicObservationValidator"]
