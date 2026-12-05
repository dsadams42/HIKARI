"""Trusted scientific method definitions and separately proposed formula bindings."""

from __future__ import annotations

import ast
import hashlib
from enum import Enum
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, model_validator

from hikari.evidence.applicability import ApplicabilityField, ScopeScalar, scope_values_match
from hikari.transformations.models import RuleOperator, TransformationModel


TaskPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*$")]
ArgumentId = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$")]
ArithmeticOperator: dict[type[ast.operator], RuleOperator] = {
    ast.Add: RuleOperator.ADD, ast.Sub: RuleOperator.SUBTRACT,
    ast.Mult: RuleOperator.MULTIPLY, ast.Div: RuleOperator.DIVIDE,
}


class ArgumentSource(str, Enum):
    SOURCE_OBSERVATION = "source_observation"
    TASK_PARAMETER = "task_parameter"
    APPROVED_CONSTANT = "approved_constant"
    ANALYST_ASSUMPTION = "analyst_assumption"
    SCIENTIFIC_DEFAULT = "scientific_default"
    DETERMINISTIC_DERIVATION = "deterministic_derivation"


OBSERVATION_SOURCES = frozenset({ArgumentSource.SOURCE_OBSERVATION, ArgumentSource.DETERMINISTIC_DERIVATION})
TASK_SOURCES = frozenset({ArgumentSource.TASK_PARAMETER, ArgumentSource.ANALYST_ASSUMPTION})
APPROVED_SOURCES = frozenset({ArgumentSource.APPROVED_CONSTANT, ArgumentSource.SCIENTIFIC_DEFAULT})


class FormulaTaskCondition(TransformationModel):
    input_path: TaskPath
    value: ScopeScalar

    def applies(self, parameters: dict[str, object]) -> bool:
        from hikari.compiler.conditions import value_at_path

        return scope_values_match(value_at_path(parameters, self.input_path), self.value)


class ApprovedFormulaQuantity(TransformationModel):
    value: FiniteFloat
    authority: str = Field(min_length=1)
    authorization: FormulaTaskCondition | None = None


class FormulaDateWindow(TransformationModel):
    observation_date_field: Annotated[str, Field(pattern=r"^temporal_context\.[A-Za-z0-9_-]+$")]
    start_task_path: TaskPath
    end_task_path: TaskPath


class FormulaArgument(TransformationModel):
    argument_id: ArgumentId
    definition: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    allowed_sources: tuple[ArgumentSource, ...] = Field(min_length=1)
    allowed_task_paths: tuple[TaskPath, ...] = ()
    approved_quantity: ApprovedFormulaQuantity | None = None
    search_eligible: bool = False
    required: bool = True
    minimum: FiniteFloat | None = None
    maximum: FiniteFloat | None = None
    required_context: dict[ApplicabilityField, ScopeScalar] = Field(default_factory=dict)
    date_window: FormulaDateWindow | None = None

    @model_validator(mode="after")
    def validate_policy(self) -> FormulaArgument:
        sources = set(self.allowed_sources)
        if len(sources) != len(self.allowed_sources):
            raise ValueError("formula argument sources must be distinct")
        if bool(sources & TASK_SOURCES) != bool(self.allowed_task_paths):
            raise ValueError("task arguments require authoritative allowed task paths")
        approved = sources & APPROVED_SOURCES
        if len(approved) > 1 or bool(approved) != (self.approved_quantity is not None):
            raise ValueError("a formula argument can declare one explicitly authorized constant or default")
        if (ArgumentSource.SCIENTIFIC_DEFAULT in approved and self.approved_quantity is not None
                and self.approved_quantity.authorization is None):
            raise ValueError("a scientific default requires explicit activation authority")
        if self.search_eligible and ArgumentSource.SOURCE_OBSERVATION not in sources:
            raise ValueError("only source-backed observation arguments are eligible for search")
        if (self.required_context or self.date_window) and not sources <= OBSERVATION_SOURCES:
            raise ValueError("observation constraints cannot be satisfied by a non-observation source")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("formula argument range is inverted")
        if self.approved_quantity is not None and not self.permits_value(self.approved_quantity.value):
            raise ValueError("an authorized value must be inside the scientific argument range")
        return self

    def permits_value(self, value: float) -> bool:
        return (self.minimum is None or value >= self.minimum) and (self.maximum is None or value <= self.maximum)


class FormulaOutput(TransformationModel):
    attribute_id: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    definition: str = Field(min_length=1)
    interpretation: Literal["hypothetical", "scientific_estimate"]


class ScientificFormula(TransformationModel):
    """Supplied by the protocol owner, outside the learned proposal."""

    formula_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=128)
    purpose: str = Field(min_length=1)
    authority: str = Field(min_length=1)
    provenance: str = Field(min_length=1)
    expression: str = Field(min_length=1, max_length=512)
    arguments: tuple[FormulaArgument, ...] = Field(min_length=1, max_length=24)
    output: FormulaOutput
    task_conditions: tuple[FormulaTaskCondition, ...] = Field(default=(), max_length=24)
    matching_observation_fields: tuple[ApplicabilityField, ...] = ()
    scenario_id_path: TaskPath | None = None
    missing_input_behavior: Literal["abstain"] = "abstain"
    qualification_policy: Literal["preserve", "abstain"] = "preserve"

    @model_validator(mode="after")
    def validate_formula(self) -> ScientificFormula:
        by_id = {argument.argument_id: argument for argument in self.arguments}
        if len(by_id) != len(self.arguments):
            raise ValueError("formula argument identifiers must be unique")
        inputs = formula_expression(self.expression)
        used = {node.id for node in ast.walk(inputs) if isinstance(node, ast.Name)}
        if not used or not used <= by_id.keys() or any(not by_id[name].required for name in used):
            raise ValueError("formula expression must reference declared required arguments")
        if not any(set(by_id[name].allowed_sources) & OBSERVATION_SOURCES for name in used):
            raise ValueError("formula expression requires an observation or derivation anchor")
        if self.output.interpretation == "hypothetical" and (not self.scenario_id_path or not self.task_conditions):
            raise ValueError("a hypothetical formula requires an applicable and named scenario")
        return self

    def applies(self, parameters: dict[str, object]) -> bool:
        from hikari.compiler.conditions import value_at_path

        scenario = value_at_path(parameters, self.scenario_id_path) if self.scenario_id_path else None
        return (not self.scenario_id_path or isinstance(scenario, str) and bool(scenario.strip())) and all(
            clause.applies(parameters) for clause in self.task_conditions
        )

    def task_path_types(self, binding: FormulaBinding) -> dict[str, str]:
        result = {}
        for condition in self.task_conditions:
            result[condition.input_path] = _scalar_type(condition.value)
        if self.scenario_id_path:
            result[self.scenario_id_path] = "string"
        selected = {item.argument_id: item for item in binding.arguments}
        for argument in self.arguments:
            choice = selected.get(argument.argument_id)
            if choice is None:
                continue
            if choice.source in TASK_SOURCES and choice.selector is not None:
                result[choice.selector] = "number"
            if argument.date_window:
                result[argument.date_window.start_task_path] = "string"
                result[argument.date_window.end_task_path] = "string"
            approved = argument.approved_quantity
            if choice.source in APPROVED_SOURCES and approved and approved.authorization:
                condition = approved.authorization
                result[condition.input_path] = _scalar_type(condition.value)
        return result


class FormulaArgumentBinding(TransformationModel):
    argument_id: ArgumentId
    source: ArgumentSource
    selector: TaskPath | None = None

    @model_validator(mode="after")
    def selector_matches_source(self) -> FormulaArgumentBinding:
        if (self.source in APPROVED_SOURCES) != (self.selector is None):
            raise ValueError("only approved constants and defaults bind without an external selector")
        return self


class FormulaBinding(TransformationModel):
    """Minimal learner proposal. Formula arithmetic and source policy stay with authority."""

    formula_id: str = Field(min_length=1, max_length=128)
    formula_version: str = Field(min_length=1, max_length=128)
    arguments: tuple[FormulaArgumentBinding, ...] = Field(min_length=1, max_length=24)

    @property
    def rule_id(self) -> str:
        data = f"{self.formula_id}\0{self.formula_version}"
        return "formula-" + hashlib.sha256(data.encode()).hexdigest()[:20]


@lru_cache(maxsize=64)
def formula_expression(expression: str) -> ast.expr:
    """Read infix syntax as data. The AST is never compiled or executed by Python."""
    try:
        tree = ast.parse(expression, mode="eval")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("invalid formula expression") from exc
    nodes = tuple(ast.walk(tree))
    if len(nodes) > 100 or any(not isinstance(node, (ast.Expression, ast.BinOp, ast.Name, ast.Load,
                                                    *ArithmeticOperator)) for node in nodes):
        raise ValueError("formula expression uses unsupported syntax or exceeds its size limit")
    return tree.body


def _scalar_type(value: ScopeScalar) -> str:
    scalar_types: dict[type, str] = {str: "string", bool: "boolean", int: "integer", float: "number"}
    return scalar_types[type(value)]


def validate_formula_bindings(
    formulas: tuple[ScientificFormula, ...], bindings: tuple[FormulaBinding, ...], *,
    observation_attributes: set[str],
) -> tuple[tuple[ScientificFormula, FormulaBinding], ...]:
    catalog = {(item.formula_id, item.version): item for item in formulas}
    if len(catalog) != len(formulas):
        raise ValueError("authoritative formula identities and versions must be unique")
    bound = {}
    outputs = {}
    for binding in bindings:
        key = (binding.formula_id, binding.formula_version)
        formula = catalog.get(key)
        if formula is None or key in bound:
            raise ValueError(f"formula binding must select one available authoritative identity and version: {key}")
        if formula.output.attribute_id in outputs:
            raise ValueError("select only one formula producer per derived measurement")
        if formula.output.attribute_id not in observation_attributes:
            raise ValueError(f"formula output {formula.output.attribute_id} is not a declared measurement")
        by_id = {argument.argument_id: argument for argument in formula.arguments}
        selected = {argument.argument_id: argument for argument in binding.arguments}
        if (len(selected) != len(binding.arguments) or not selected.keys() <= by_id.keys()
                or any(argument.required and argument.argument_id not in selected for argument in formula.arguments)):
            raise ValueError(f"formula {formula.formula_id} requires a unique binding for each required argument")
        anchored = False
        expression_names = {node.id for node in ast.walk(formula_expression(formula.expression)) if isinstance(node, ast.Name)}
        for name, choice in selected.items():
            argument = by_id[name]
            if choice.source not in argument.allowed_sources:
                raise ValueError(f"formula argument {name} does not allow source {choice.source.value}")
            if choice.source in TASK_SOURCES and choice.selector not in argument.allowed_task_paths:
                raise ValueError(f"formula argument {name} does not allow task selector {choice.selector}")
            if choice.source in OBSERVATION_SOURCES:
                if choice.selector not in observation_attributes:
                    raise ValueError(f"formula argument {name} requires a declared observation selector")
                anchored |= name in expression_names
        if not anchored:
            raise ValueError("formula binds no scientific observation or derivation in its calculation")
        outputs[formula.output.attribute_id] = key
        bound[key] = (formula, binding)
    dependencies = {}
    for key, (_, binding) in bound.items():
        dependencies[key] = []
        for choice in binding.arguments:
            if choice.selector not in outputs:
                continue
            if choice.source is ArgumentSource.SOURCE_OBSERVATION:
                raise ValueError("a computed formula measurement cannot supply a source observation")
            if choice.source is ArgumentSource.DETERMINISTIC_DERIVATION:
                dependencies[key].append(outputs[choice.selector])
    try:
        return tuple(bound[key] for key in TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("scientific formula bindings contain a cyclic derivation dependency") from exc


def non_acquirable_formula_fields(
    formulas: tuple[ScientificFormula, ...], bindings: tuple[FormulaBinding, ...],
) -> frozenset[str]:
    """Return explicit argument and measurement IDs that cannot be search targets."""
    forbidden = {
        field for formula in formulas for field in (
            formula.output.attribute_id,
            *(name for argument in formula.arguments if not argument.search_eligible
              for name in (argument.argument_id, *argument.allowed_task_paths)),
        )
    }
    search_policy = {
        (formula.formula_id, formula.version, argument.argument_id): argument.search_eligible
        for formula in formulas for argument in formula.arguments
    }
    for binding in bindings:
        for item in binding.arguments:
            if item.selector is None:
                continue
            if item.source is not ArgumentSource.SOURCE_OBSERVATION or not search_policy.get(
                (binding.formula_id, binding.formula_version, item.argument_id), False,
            ):
                forbidden.add(item.selector)
    return frozenset(forbidden)
