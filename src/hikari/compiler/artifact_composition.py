"""Checked artifact bindings for versioned scientific workflow compositions."""

from __future__ import annotations

from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Any, Literal

from pydantic import Field, JsonValue, model_validator

from hikari.backends.validation import validate_structured_output
from hikari.compiler.conditions import validate_task_condition
from hikari.compiler.models import CompilerModel, OperationKind, WorkflowOperation
from hikari.core.capability_registry import CapabilityRegistry, CapabilityStatus
from hikari.core.contracts import IDENTIFIER_PATTERN, ExecutionBudget

ARTIFACT_EXTENSION = "artifact_workflow"
OBSERVATION_HANDOFF = "observation_handoff"
MATERIALIZATION_CAPABILITY = "observation_materialization"
INPUT_OPERATION = "artifact-inputs"
REVIEW_OPERATION = "artifact-review"
Name = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=80)]


class ArtifactBinding(CompilerModel):
    source: Name
    port: Name


class ArtifactStep(CompilerModel):
    operation_id: Name
    capability_id: Name
    configuration: dict[str, JsonValue] = Field(default_factory=dict, max_length=40)
    bindings: dict[Name, ArtifactBinding] = Field(default_factory=dict, max_length=16)
    depends_on: tuple[Name, ...] = Field(default=(), max_length=20)
    when: dict[str, JsonValue] | None = None


class ArtifactWorkflow(CompilerModel):
    version: Literal["1.0"]
    inputs: dict[Name, Name] = Field(max_length=20)
    steps: tuple[ArtifactStep, ...] = Field(min_length=1, max_length=30)
    deliverables: dict[Name, ArtifactBinding] = Field(min_length=1, max_length=24)


MATERIALIZED_COLUMNS = (
    "observation_id", "entity_id", "entity_label", "attribute_id", "value", "value_json", "unit",
    "reference_date", "evidence_json", "review_status", "validation_status", "derivation_json",
    "geographic_context_json", "temporal_context_json", "scientific_context_json", "metadata_json",
    "conflict_group", "missing_reason",
)
ContextPath = Annotated[str, Field(
    pattern=r"^(scientific_context|temporal_context|geographic_context)(\.[A-Za-z0-9_-]+){1,4}$", max_length=160,
)]


class ObservationDataset(CompilerModel):
    attributes: tuple[Name, ...] = Field(min_length=1, max_length=24)
    fields: dict[Name, ContextPath] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def validate_columns(self) -> ObservationDataset:
        if set(self.fields) & set(MATERIALIZED_COLUMNS):
            raise ValueError("A context projection cannot overwrite a materialized observation column.")
        if len(set(self.attributes)) != len(self.attributes):
            raise ValueError("An observation dataset requires distinct selected attributes.")
        return self


class ObservationHandoff(CompilerModel):
    version: Literal["1.0"]
    datasets: dict[Name, ObservationDataset] = Field(min_length=1, max_length=12)

    reference_inputs: dict[Name, Name] = Field(default_factory=dict, max_length=20)

    @model_validator(mode="after")
    def separate_reference_names(self) -> ObservationHandoff:
        if self.datasets.keys() & self.reference_inputs.keys():
            raise ValueError("Reference inputs cannot replace generated observation datasets.")
        return self

    def input_types(self) -> dict[str, str]:
        return {**dict.fromkeys(self.datasets, "scientific_dataset"), **self.reference_inputs}

    def configuration(self) -> dict[str, JsonValue]:
        excluded = None if self.reference_inputs else {"reference_inputs"}
        return self.model_dump(mode="json", exclude=excluded)



def validate_artifact_graph(
    workflow: ArtifactWorkflow,
    registry: CapabilityRegistry,
    project_capabilities: tuple[str, ...],
    variable_types: dict[str, str] | None = None,
) -> dict[str, tuple[str, ...]]:
    from hikari.workflow.artifact_catalog import ARTIFACT_OPERATORS

    steps = {step.operation_id: step for step in workflow.steps}
    if len(steps) != len(workflow.steps) or {"input", INPUT_OPERATION, REVIEW_OPERATION} & steps.keys():
        raise ValueError("Artifact operation identifiers must be distinct and may not use reserved identifiers.")
    if {step.capability_id for step in steps.values()} != set(project_capabilities):
        raise ValueError("Declared capabilities must match the artifact workflow steps.")
    definitions = {}
    for step in steps.values():
        try:
            definition = registry.get(step.capability_id)
        except KeyError as exc:
            raise ValueError(f"Unknown artifact capability {step.capability_id}.") from exc
        if definition.status is not CapabilityStatus.IMPLEMENTED or not definition.artifact_outputs:
            raise ValueError(f"Capability {step.capability_id} has no available artifact execution contract.")
        definitions[step.operation_id] = definition

    def binding_type(binding: ArtifactBinding) -> str:
        outputs = workflow.inputs if binding.source == "input" else (
            definitions[binding.source].artifact_outputs if binding.source in steps else {}
        )
        if binding.port not in outputs:
            raise ValueError(f"Unknown artifact port {binding.source}.{binding.port}.")
        return outputs[binding.port]

    dependencies: dict[str, tuple[str, ...]] = {}
    consumed_inputs: set[str] = set()
    for step in steps.values():
        definition = definitions[step.operation_id]
        required = definition.artifact_inputs.keys() - set(definition.optional_artifact_inputs)
        if not required <= step.bindings.keys() or step.bindings.keys() - definition.artifact_inputs.keys():
            raise ValueError(f"Operation {step.operation_id} has missing or unexpected artifact bindings.")
        if definition.configuration_parameters:
            result = validate_structured_output(step.configuration, definition.configuration_parameters)
            if not result.valid:
                raise ValueError(f"Operation {step.operation_id} configuration: {'; '.join(result.errors)}")
            operator = ARTIFACT_OPERATORS.get(step.capability_id)
            if operator is not None and operator.version == definition.version:
                operator.config_model.model_validate(step.configuration)
        elif step.configuration:
            raise ValueError(f"Operation {step.operation_id} does not accept configuration.")
        if step.when is not None and variable_types is not None:
            validate_task_condition(step.when, variable_types)
        upstream = set(step.depends_on)
        for port, binding in step.bindings.items():
            if binding_type(binding) not in definition.artifact_inputs[port]:
                raise ValueError(f"Operation {step.operation_id} port {port} has an incompatible artifact type.")
            if binding.source == "input":
                consumed_inputs.add(binding.port)
                upstream.add(INPUT_OPERATION)
            else:
                upstream.add(binding.source)
                producer = steps[binding.source]
                if producer.when is not None and producer.when != step.when:
                    raise ValueError("A conditional artifact producer requires a consumer with the same condition.")
        if upstream - {INPUT_OPERATION, *steps} or INPUT_OPERATION in step.depends_on:
            raise ValueError(f"Operation {step.operation_id} has an unknown dependency.")
        dependencies[step.operation_id] = tuple(sorted(upstream or {INPUT_OPERATION}))
    if consumed_inputs != workflow.inputs.keys():
        raise ValueError("Every declared workflow input must be consumed by an operation.")
    for binding in workflow.deliverables.values():
        binding_type(binding)
        if binding.source == "input" or steps[binding.source].when is not None:
            raise ValueError("A deliverable must come from an unconditional operation.")
    try:
        tuple(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("Artifact workflow dependencies contain a cycle.") from exc
    return dependencies


def compile_artifact_graph(
    workflow: ArtifactWorkflow, *, registry: CapabilityRegistry, project_capabilities: tuple[str, ...],
    task_parameters: dict[str, Any], variable_types: dict[str, str], budget: ExecutionBudget,
    bound_artifacts: dict[str, str] | None = None,
) -> tuple[WorkflowOperation, ...]:
    dependencies = validate_artifact_graph(workflow, registry, project_capabilities, variable_types)
    if bound_artifacts is not None and bound_artifacts.keys() != workflow.inputs.keys():
        raise ValueError("Bound artifact names must match the workflow's declared inputs.")
    steps = {step.operation_id: step for step in workflow.steps}
    order = tuple(key for key in TopologicalSorter(dependencies).static_order() if key in steps)
    operations = [WorkflowOperation(
        operation_id=INPUT_OPERATION, capability_id=INPUT_OPERATION, kind=OperationKind.CAPABILITY,
        configuration={"artifact_ids": bound_artifacts or {}, "input_types": workflow.inputs}, budget=budget,
    )]
    for key in order:
        step = steps[key]
        definition = registry.get(step.capability_id)
        operations.append(WorkflowOperation(
            operation_id=key, capability_id=step.capability_id, kind=OperationKind.CAPABILITY,
            dependencies=dependencies[key], budget=budget, expected_tool_calls=int(definition.requires_provider),
            expected_reasoning_calls=int(definition.requires_reasoning),
            configuration={
                "artifact_operation": True, "version": definition.version, "policy": step.configuration,
                "bindings": {port: binding.model_dump() for port, binding in step.bindings.items()},
                **({"when": step.when} if step.when is not None else {}),
            },
        ))
    operations.append(WorkflowOperation(
        operation_id=REVIEW_OPERATION, capability_id="human_review", kind=OperationKind.HUMAN_GATE,
        dependencies=order, budget=budget, requires_human_input=True,
        configuration={"deliverables": {name: binding.model_dump() for name, binding in workflow.deliverables.items()}},
    ))
    return tuple(operations)
