"""Translate bounded reasoning proposals into existing trusted scientific policies."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from tokenize import TokenError
from typing import Literal

from pint import UndefinedUnitError, UnitRegistry
from pydantic import BaseModel, ConfigDict, Field

from hikari.adaptation.ledger import KnowledgeAssertion, KnowledgeOrigin
from hikari.compiler.conditions import matches_task_type, validate_task_condition
from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.core.units import scientific_unit_conventions, scientific_unit_registry
from hikari.projects.models import CapabilityGap, InducedScientificRule, KnowledgeStatus, TaskVariable, UnresolvedKnowledge
from hikari.transformations.models import DeclarativeRule, RuleOperator
from hikari.validation.models import ConstraintStatus, ValueConstraint


ConditionScalar = str | int | float | bool | None


class ProposedTaskCondition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input_path: str = Field(min_length=1, max_length=200)
    operator: str = Field(min_length=1, max_length=40)
    value: ConditionScalar | tuple[ConditionScalar, ...]


class CategoryMapping(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str = Field(max_length=300)
    target: ConditionScalar


class _RuleProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str | None = Field(default=None, pattern=IDENTIFIER_PATTERN, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    supporting_demonstration_ids: tuple[str, ...] = Field(default=(), max_length=30)
    supporting_context_artifact_ids: tuple[str, ...] = Field(default=(), max_length=30)
    alternative_interpretations: tuple[str, ...] = Field(default=(), max_length=8)
    assumptions: tuple[str, ...] = Field(default=(), max_length=8)
    origin: Literal["demonstration", "explicit_context", "model_hypothesis"] = "demonstration"


class ExecutableRuleProposal(_RuleProposal):
    # A named but unsupported operator is retained with its scientific description.
    operator: str = Field(min_length=1, max_length=80)
    input_attributes: tuple[str, ...] = Field(min_length=1, max_length=12)
    output_attribute: str = Field(min_length=1, max_length=200)
    output_unit: str | None = Field(default=None, min_length=1, max_length=80)
    target_type: Literal["string", "integer", "number", "boolean"] | None = None
    category_mapping: tuple[CategoryMapping, ...] = Field(default=(), max_length=40)
    condition: ProposedTaskCondition | None = None
    matching_context_fields: tuple[str, ...] = Field(default=(), max_length=12)


class ValidationConstraintProposal(_RuleProposal):
    attribute: str = Field(min_length=1, max_length=200)
    expected_type: Literal["string", "integer", "number", "boolean"] | None = None
    target_unit: str | None = Field(default=None, min_length=1, max_length=80)
    minimum: float | None = Field(default=None, allow_inf_nan=False)
    maximum: float | None = Field(default=None, allow_inf_nan=False)
    allowed_values: tuple[str, ...] = Field(default=(), max_length=40)


_UNARY = {RuleOperator.TYPE_CONVERSION, RuleOperator.UNIT_CONVERSION, RuleOperator.CATEGORICAL_MAPPING}
_BINARY = {RuleOperator.SUBTRACT, RuleOperator.DIVIDE, RuleOperator.RATIO}
_VARIADIC = {RuleOperator.ADD, RuleOperator.MULTIPLY, RuleOperator.AGGREGATE_SUM, RuleOperator.AGGREGATE_MEAN}
_OPERATORS = _UNARY | _BINARY | _VARIADIC
_NUMERIC = {"integer", "number"}
UNRESOLVED_METHOD_ALTERNATIVE = "The supplied evidence does not yet establish the scientific method."

RULE_PROPOSAL_GUIDANCE = (
    "Use executable_rules for scientific calculations supported by the sample outputs or explicitly supplied method. "
    "Allowed operators: type_conversion, unit_conversion, categorical_mapping, add, subtract, multiply, "
    "divide, ratio, aggregate_sum, aggregate_mean. Use exact attribute names and ordered inputs "
    "(numerator first, denominator second). Use a single input for conversions or mappings. "
    "For type conversion supply target_type, for unit conversion supply a Pint output_unit, and for "
    "categorical mapping supply source/target entries. Include matching_context_fields only when "
    "the compared inputs must share a specific extracted context, such as temporal_context.period. "
    "For conditions name a declared task-variable path and use native JSON values, including true or false "
    "for boolean variables. Describe viable alternatives. Cite canonical demonstration IDs in "
    "supporting_demonstration_ids and supplied context artifact IDs in supporting_context_artifact_ids. "
    "Use scientific_constraints for field type, exact target unit, numeric bounds or allowed values. "
    "The runtime abstains when a required operand is unavailable. Describe unsupported requirements separately. "
    "Use deterministic_science.units for executable unit expressions. Keep population, scope and "
    "measurement meaning in scientific fields and descriptions. The runtime assigns rule identifiers "
    "unless a rule needs a named cross-reference. Do not fill derived fields by copying an apparent result from an example."
)


def deterministic_science_context() -> dict[str, object]:
    return {
        "units": scientific_unit_conventions(),
        "operation_inputs": {
            operator.value: count
            for operators, count in ((_UNARY, 1), (_BINARY, 2), (_VARIADIC, "one or more"))
            for operator in sorted(operators, key=lambda item: item.value)
        },
        "dependencies": {
            "executable_rules": ("evidence_synthesis", "scientific_validation"),
            "scientific_constraints": ("scientific_validation",),
        },
    }


class _RuleBindingError(ValueError):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def _parse_unit(registry: UnitRegistry, unit: str, field: str) -> None:
    try:
        registry.parse_units(unit)
    except (ArithmeticError, TokenError, ValueError, UndefinedUnitError) as exc:
        raise _RuleBindingError(field, str(exc)) from exc


@dataclass(frozen=True)
class InductionSources:
    """Citation targets supplied by intake and ingestion, independent of model output."""

    demonstration_ids: frozenset[str] = frozenset()
    historical_uploads: Mapping[str, str] = field(default_factory=dict)
    context_artifact_ids: frozenset[str] = frozenset()

    def reasoning_context(self) -> dict[str, object]:
        return {
            "demonstration_ids": sorted(self.demonstration_ids),
            "historical_upload_to_demonstration": dict(self.historical_uploads),
            "context_artifact_ids": sorted(self.context_artifact_ids),
        }


@dataclass(frozen=True)
class InducedMethods:
    rules: tuple[DeclarativeRule, ...]
    constraints: tuple[ValueConstraint, ...]
    records: tuple[InducedScientificRule, ...]
    assertions: tuple[KnowledgeAssertion, ...]
    unresolved: tuple[UnresolvedKnowledge, ...]
    gaps: tuple[CapabilityGap, ...]

    @property
    def required_capabilities(self) -> tuple[str, ...]:
        selected = []
        if self.rules:
            selected.append("evidence_synthesis")
        if self.rules or self.constraints:
            selected.append("scientific_validation")
        return tuple(selected)


def materialize_induced_methods(
    proposals: tuple[ExecutableRuleProposal, ...],
    constraints: tuple[ValidationConstraintProposal, ...],
    *,
    properties: Mapping[str, Mapping[str, object]],
    variables: tuple[TaskVariable, ...],
    package_version: str,
    sources: InductionSources,
    context_artifact_id: str | None = None,
) -> InducedMethods:
    rules = []
    checks = []
    records = []
    assertions = []
    unresolved = []
    gaps = []
    unit_registry = scientific_unit_registry() if any(item.output_unit for item in proposals) or any(
        item.target_unit for item in constraints
    ) else None
    types = {item.input_path: item.data_type for item in variables}
    pending = {item.output_attribute for item in proposals}
    used_ids: set[str] = set()
    producers: set[str] = set()
    allowed_context = sources.context_artifact_ids | ({context_artifact_id} if context_artifact_id else set())
    entries = (
        *((f"executable_rules.{index}", item) for index, item in enumerate(proposals)),
        *((f"scientific_constraints.{index}", item) for index, item in enumerate(constraints)),
    )
    for field_path, item in entries:
        excluded = {"supporting_context_artifact_ids"} if not item.supporting_context_artifact_ids else set()
        rule_id = item.rule_id
        if rule_id is None:
            excluded.add("rule_id")
            fingerprint = hashlib.sha256(item.model_dump_json(exclude=excluded).encode()).hexdigest()[:20]
            prefix = "rule" if isinstance(item, ExecutableRuleProposal) else "constraint"
            rule_id = f"{prefix}-{fingerprint}"
            item = item.model_copy(update={"rule_id": rule_id})
            excluded.remove("rule_id")
        material = item.model_dump_json(exclude=excluded)
        digest = hashlib.sha256(material.encode()).hexdigest()[:20]
        assertion_id = "induced-" + digest
        references = dict.fromkeys(item.supporting_demonstration_ids)
        context_refs = {ref for ref in references if ref in allowed_context}
        context_refs.update(ref for ref in item.supporting_context_artifact_ids if ref in allowed_context)
        context = tuple(sorted(context_refs)) or (
            (context_artifact_id,) if item.origin == "explicit_context" and context_artifact_id else ()
        )
        cited_demonstrations = tuple(dict.fromkeys(
            sources.historical_uploads.get(ref, ref) for ref in references if ref not in context_refs
        ))
        support = tuple(ref for ref in cited_demonstrations if ref in sources.demonstration_ids)
        origin = KnowledgeOrigin.MODEL_GENERATED_HYPOTHESIS
        if item.origin != "model_hypothesis" and context and (not support or item.origin == "explicit_context"):
            origin = KnowledgeOrigin.EXPLICIT_SUPPLEMENTARY_CONTEXT
        elif item.origin == "demonstration" and support:
            origin = KnowledgeOrigin.EVIDENCE_OUTPUT_INDUCTION
        scope: dict[str, object] = {"proposal": item.model_dump(mode="json", exclude=excluded)}
        try:
            if unknown := set(cited_demonstrations) - sources.demonstration_ids:
                raise ValueError(f"unknown demonstration references: {sorted(unknown)}")
            if unknown := set(item.supporting_context_artifact_ids) - allowed_context:
                raise ValueError(f"unknown context references: {sorted(unknown)}")
            if rule_id in used_ids:
                raise ValueError(f"duplicate rule identifier {item.rule_id}")
            used_ids.add(rule_id)
            if isinstance(item, ExecutableRuleProposal):
                if item.output_attribute in producers:
                    raise ValueError("multiple proposed producers for one field require scientific resolution")
                if set(item.input_attributes) & pending:
                    raise ValueError("self, forward or unresolved rule dependency")
                rule = _calculation(item, rule_id, properties, types, unit_registry)
                rules.append(rule)
                producers.add(item.output_attribute)
                pending.remove(item.output_attribute)
                consumer = "declarative_rule"
            else:
                checks.append(_constraint(item, rule_id, properties, unit_registry))
                consumer = "validation_constraint"
            scope.update({"consumer": consumer, "runtime_rule_id": item.rule_id})
            records.append(InducedScientificRule(
                rule_id=rule_id, assertion_id=assertion_id, consumer=consumer,
                description=item.description, origin=origin.value, supporting_demonstration_ids=support,
                alternative_interpretations=item.alternative_interpretations,
            ))
        except (ValueError, UndefinedUnitError) as exc:
            reason = str(exc)
            scope["binding_error"] = reason
            scope["binding_field"] = f"{field_path}.{exc.field}" if isinstance(exc, _RuleBindingError) else field_path
            issue_id = "unresolved-" + digest
            if not any(existing.issue_id == issue_id for existing in unresolved):
                unresolved.append(UnresolvedKnowledge(
                    issue_id=issue_id, question=item.description,
                    competing_hypotheses=item.alternative_interpretations or (UNRESOLVED_METHOD_ALTERNATIVE,),
                    requested_evidence=f"Resolve the scientific method or provide a supported operation: {reason}",
                ))
            gaps.append(CapabilityGap(
                capability_id="unsupported-scientific-rule", requirement=f"{item.rule_id}: {item.description}",
                reason=reason, known_capability=False,
            ))
        if not any(existing.assertion_id == assertion_id for existing in assertions):
            assertions.append(KnowledgeAssertion(
                assertion_id=assertion_id, description=item.description, category="scientific-method",
                scope=scope, supporting_demonstration_ids=support,
                supporting_context_artifact_ids=context,
                alternative_interpretations=item.alternative_interpretations, origin=origin,
                status=KnowledgeStatus.UNRESOLVED if "binding_error" in scope else KnowledgeStatus.TENTATIVELY_INFERRED,
                confirmation_required=True, authoritative=False, project_package_versions=(package_version,),
            ))
    return InducedMethods(tuple(rules), tuple(checks), tuple(records), tuple(assertions), tuple(unresolved), tuple(gaps))


def _calculation(
    item: ExecutableRuleProposal, rule_id: str, properties: Mapping[str, Mapping[str, object]],
    types: Mapping[str, str], unit_registry: UnitRegistry | None,
) -> DeclarativeRule:
    try:
        operator = RuleOperator(item.operator)
    except ValueError as exc:
        raise _RuleBindingError("operator", str(exc)) from exc
    if operator not in _OPERATORS:
        raise _RuleBindingError("operator", f"operator {item.operator} is outside the supported induction grammar")
    attributes = set(item.input_attributes) | {item.output_attribute}
    if missing := attributes - properties.keys():
        raise ValueError(f"unknown scientific attributes: {sorted(missing)}")
    count = len(item.input_attributes)
    if (operator in _UNARY and count != 1) or (operator in _BINARY and count != 2):
        raise _RuleBindingError("input_attributes", f"invalid number of inputs for {operator.value}")
    output_type = properties[item.output_attribute].get("type")
    if operator not in {RuleOperator.TYPE_CONVERSION, RuleOperator.CATEGORICAL_MAPPING}:
        if output_type not in _NUMERIC or any(properties[key].get("type") not in _NUMERIC for key in item.input_attributes):
            raise ValueError("arithmetic and unit conversion require numeric input and output fields")
    if item.output_unit and unit_registry is not None:
        if operator in {RuleOperator.TYPE_CONVERSION, RuleOperator.CATEGORICAL_MAPPING}:
            raise ValueError("Type conversion and category mapping cannot relabel physical units. Use unit conversion.")
        _parse_unit(unit_registry, item.output_unit, "output_unit")
    if operator is RuleOperator.UNIT_CONVERSION and not item.output_unit:
        raise _RuleBindingError("output_unit", "unit conversion requires a target output unit")
    parameters = {}
    if operator is RuleOperator.TYPE_CONVERSION:
        if not item.target_type or (output_type != item.target_type and not (output_type == "number" and item.target_type == "integer")):
            raise ValueError("type conversion requires a target type compatible with the output schema")
        parameters = {"target_type": item.target_type}
    elif operator is RuleOperator.CATEGORICAL_MAPPING:
        mapping = {entry.source: entry.target for entry in item.category_mapping}
        if not mapping or len(mapping) != len(item.category_mapping):
            raise ValueError("category mapping requires unique source categories")
        if not isinstance(output_type, str) or any(
            target is None or not matches_task_type(target, output_type) for target in mapping.values()
        ):
            raise ValueError("mapped categories must match the declared output type")
        parameters = {"mapping": mapping}
    if (item.target_type and operator is not RuleOperator.TYPE_CONVERSION) or (
        item.category_mapping and operator is not RuleOperator.CATEGORICAL_MAPPING
    ):
        raise ValueError("operator parameters do not match the selected operator")
    condition = item.condition.model_dump(mode="json") if item.condition else None
    if condition is not None:
        try:
            validate_task_condition(condition, types)
        except ValueError as exc:
            raise _RuleBindingError("condition", str(exc)) from exc
    return DeclarativeRule(
        rule_id=rule_id, version="1.0.0", operator=operator,
        input_attribute_ids=item.input_attributes, output_attribute_id=item.output_attribute,
        output_unit=item.output_unit, parameters=parameters, condition=condition,
        assumptions=item.assumptions,
        **({"applicability": {"matching_fields": item.matching_context_fields}} if item.matching_context_fields else {}),
    )


def _constraint(
    item: ValidationConstraintProposal, rule_id: str, properties: Mapping[str, Mapping[str, object]],
    unit_registry: UnitRegistry | None,
) -> ValueConstraint:
    if item.attribute not in properties:
        raise _RuleBindingError("attribute", f"unknown scientific attribute: {item.attribute}")
    if item.target_unit is not None and unit_registry is not None:
        _parse_unit(unit_registry, item.target_unit, "target_unit")
    if all(value is None for value in (item.expected_type, item.target_unit, item.minimum, item.maximum)) and not item.allowed_values:
        raise ValueError("a scientific constraint requires a validation criterion")
    return ValueConstraint(
        constraint_id=rule_id, attribute_id=item.attribute, expected_type=item.expected_type,
        minimum=item.minimum, maximum=item.maximum, allowed_values=item.allowed_values,
        status=ConstraintStatus.TENTATIVE,
        **({"target_unit": item.target_unit} if item.target_unit else {}),
    )
