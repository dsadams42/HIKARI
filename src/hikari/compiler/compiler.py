"""Compile validated project knowledge into an explicit scientific workflow."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from hikari.compiler.conditions import (
    ConditionEvaluationError,
    evaluate_condition,
    value_at_path,
)
from hikari.compiler.models import (
    CompilationResult,
    ExecutabilityReport,
    ExecutionApproval,
    OperationKind,
    ScientificTask,
    WorkflowDefinition,
    WorkflowOperation,
)
from hikari.core.capability_registry import CapabilityRegistry
from hikari.core.contracts import ExecutionBudget
from hikari.projects.loader import package_digest
from hikari.projects.models import KnowledgeStatus, ProjectPackage, TaskVariable


_MISSING = object()
_SYSTEM_STEPS = {"bind_task_variables", "task_binding", "human_review"}
_AUTHORITATIVE_STATUSES = {
    KnowledgeStatus.EXPLICITLY_PROVIDED,
    KnowledgeStatus.HUMAN_CONFIRMED,
    KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
    KnowledgeStatus.EXPERIMENTALLY_SUPPORTED,
}


class ProjectExecutionCompiler:
    """Turn a package and unseen task into a bounded, inspectable workflow."""

    def __init__(self, capabilities: CapabilityRegistry) -> None:
        self.capabilities = capabilities

    def compile(
        self,
        package: ProjectPackage,
        task: ScientificTask,
        *,
        approval: ExecutionApproval = ExecutionApproval.UNAPPROVED,
        budget: ExecutionBudget | None = None,
    ) -> CompilationResult:
        errors: list[str] = []
        warnings: list[str] = []
        bound, missing, type_errors = _bind_variables(package.task_variables, task.parameters)
        errors.extend(type_errors)
        errors.extend(f"Missing required task variable: {path}" for path in missing)

        allowed_paths = {variable.input_path for variable in package.task_variables}
        unknown = tuple(sorted(_leaf_paths(task.parameters) - allowed_paths))
        errors.extend(f"Unknown task parameter: {path}" for path in unknown)

        blocking_config = package.extensions.get("blocking_unresolved_issue_ids", [])
        if not isinstance(blocking_config, list) or not all(
            isinstance(value, str) for value in blocking_config
        ):
            errors.append("blocking_unresolved_issue_ids must be a list of issue identifiers.")
            blocking_config = []
        known_issue_ids = {issue.issue_id for issue in package.unresolved}
        unknown_blocking = sorted(set(blocking_config) - known_issue_ids)
        errors.extend(
            f"Unknown blocking unresolved issue: {issue_id}"
            for issue_id in unknown_blocking
        )
        blocking = tuple(
            issue.issue_id
            for issue in package.unresolved
            if issue.issue_id in set(blocking_config)
        )
        if blocking:
            errors.append(
                "Blocking unresolved scientific requirements prevent execution: "
                + ", ".join(blocking)
            )
        elif package.unresolved:
            warnings.append(
                "Non-blocking unresolved scientific requirements require human review."
            )

        active: list[str] = []
        enforced: list[str] = []
        tentative: list[str] = []
        condition_error = False
        for requirement in package.conditional_requirements:
            try:
                applies = evaluate_condition(requirement.condition, task.parameters)
            except ConditionEvaluationError as exc:
                errors.append(
                    f"Conditional requirement {requirement.requirement_id} is invalid: {exc}"
                )
                condition_error = True
                continue
            if not applies:
                continue
            active.append(requirement.requirement_id)
            if requirement.status in _AUTHORITATIVE_STATUSES:
                enforced.append(requirement.requirement_id)
            else:
                tentative.append(requirement.requirement_id)
                warnings.append(
                    f"Conditional requirement {requirement.requirement_id} is tentative "
                    "and was not promoted to authoritative policy."
                )

        gaps = self.capabilities.gaps_for(package.required_capabilities)
        approved = approval in {ExecutionApproval.EXPERIMENTAL, ExecutionApproval.APPROVED}
        if not approved:
            errors.append("Project package is not approved for supervised execution.")

        steps, step_errors = _workflow_steps(package, self.capabilities)
        errors.extend(step_errors)
        structural_valid = not (missing or type_errors or unknown or step_errors)
        semantically_interpretable = not blocking and not condition_error and not unknown_blocking
        report = ExecutabilityReport(
            structurally_valid=structural_valid,
            semantically_interpretable=semantically_interpretable,
            capabilities_available=not gaps,
            approved_for_supervised_execution=approved,
            capability_gaps=gaps,
            missing_variable_paths=missing,
            unknown_parameter_paths=unknown,
            blocking_unresolved_issue_ids=blocking,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
        if not report.executable:
            return CompilationResult(
                report=report,
                bound_variables=bound,
                active_requirement_ids=tuple(active),
            )

        actual_budget = budget or ExecutionBudget(
            max_reasoning_calls=max(1, len(package.agents)),
            max_tool_calls=0,
            max_retries=0,
        )
        operations = _build_operations(package, steps, actual_budget)
        requires_review = bool(
            package.extensions.get("scientific_outputs_require_human_approval", True)
            or package.unresolved
            or tentative
            or approval is ExecutionApproval.EXPERIMENTAL
        )
        completion = tuple(
            dict.fromkeys(
                criterion
                for agent in package.agents
                for criterion in agent.completion_criteria
            )
        ) or ("Complete the compiled scientific task.",)
        digest = package_digest(package)
        workflow = WorkflowDefinition(
            workflow_id=_portable_identifier(
                "workflow", f"{digest}:{task.task_id}:{json.dumps(bound, sort_keys=True)}"
            ),
            project_id=package.project_id,
            package_version=package.package_version,
            package_digest=digest,
            task=task,
            operations=operations,
            project_invariants=package.project_invariants,
            enforced_requirement_ids=tuple(enforced),
            tentative_requirement_ids=tuple(tentative),
            unresolved_issue_ids=tuple(issue.issue_id for issue in package.unresolved),
            requires_human_review=requires_review,
            completion_criteria=completion,
            budget=actual_budget,
        )
        return CompilationResult(
            report=report,
            workflow=workflow,
            bound_variables=bound,
            active_requirement_ids=tuple(active),
        )


def _bind_variables(
    variables: tuple[TaskVariable, ...], parameters: Mapping[str, Any]
) -> tuple[dict[str, Any], tuple[str, ...], list[str]]:
    bound: dict[str, Any] = {}
    missing: list[str] = []
    errors: list[str] = []
    for variable in variables:
        value = value_at_path(parameters, variable.input_path)
        if value.__class__ is object:
            value = _MISSING
        if value is _MISSING or value is None:
            if variable.required:
                missing.append(variable.input_path)
            continue
        if not _matches_type(value, variable.data_type):
            errors.append(
                f"Task variable {variable.input_path} must be {variable.data_type}"
            )
            continue
        bound[variable.input_path] = value
    return bound, tuple(missing), errors


def _matches_type(value: Any, data_type: str) -> bool:
    normalized = data_type.lower()
    if normalized in {"string", "str"}:
        return isinstance(value, str)
    if normalized in {"integer", "int"}:
        return isinstance(value, int) and not isinstance(value, bool)
    if normalized in {"number", "float"}:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if normalized in {"boolean", "bool"}:
        return isinstance(value, bool)
    if normalized in {"array", "list"}:
        return isinstance(value, list)
    if normalized in {"object", "dict"}:
        return isinstance(value, dict)
    return False


def _leaf_paths(value: Mapping[str, Any], prefix: str = "") -> set[str]:
    paths: set[str] = set()
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(item, Mapping) and item:
            paths.update(_leaf_paths(item, path))
        else:
            paths.add(path)
    return paths


def _workflow_steps(
    package: ProjectPackage, capabilities: CapabilityRegistry
) -> tuple[tuple[str, ...], list[str]]:
    configured = package.workflow.get("steps", [])
    if not isinstance(configured, list) or not all(
        isinstance(step, str) for step in configured
    ):
        return (), ["Project workflow steps must be a list of identifiers."]
    ordered: list[str] = ["task_binding"]
    errors: list[str] = []
    for step in configured:
        normalized = "task_binding" if step == "bind_task_variables" else step
        if normalized not in _SYSTEM_STEPS:
            try:
                capabilities.get(normalized)
            except KeyError:
                errors.append(f"Unknown workflow step: {step}")
                continue
        if normalized not in ordered:
            ordered.append(normalized)
    insertion_index = ordered.index("human_review") if "human_review" in ordered else len(ordered)
    for capability_id in package.required_capabilities:
        if capability_id not in ordered:
            ordered.insert(insertion_index, capability_id)
            insertion_index += 1
    if package.extensions.get("scientific_outputs_require_human_approval", True):
        if "human_review" not in ordered:
            ordered.append("human_review")
    return tuple(ordered), errors


def _build_operations(
    package: ProjectPackage,
    steps: tuple[str, ...],
    workflow_budget: ExecutionBudget,
) -> tuple[WorkflowOperation, ...]:
    operations: list[WorkflowOperation] = []
    previous: str | None = None
    for step in steps:
        operation_id = step.replace("_", "-")
        if step == "task_binding":
            kind = OperationKind.SYSTEM
            capability_id = "task_binding"
            agent_id = None
        elif step == "human_review":
            kind = OperationKind.HUMAN_GATE
            capability_id = "human_review"
            agent_id = None
        else:
            kind = OperationKind.CAPABILITY
            capability_id = step
            agent = next(
                (item for item in package.agents if step in item.capabilities), None
            )
            agent_id = agent.agent_id if agent else None
        operations.append(
            WorkflowOperation(
                operation_id=operation_id,
                capability_id=capability_id,
                kind=kind,
                dependencies=(previous,) if previous else (),
                agent_id=agent_id,
                configuration={
                    "package_workflow_step": step,
                    **(
                        {
                            "coverage_objective": package.coverage_objective.model_dump(
                                mode="json"
                            )
                        }
                        if step == "coverage_assessment"
                        and package.coverage_objective is not None
                        else {}
                    ),
                },
                budget=workflow_budget if kind is OperationKind.CAPABILITY else ExecutionBudget(),
                retryable=kind is OperationKind.CAPABILITY,
                requires_human_input=kind is OperationKind.HUMAN_GATE,
            )
        )
        previous = operation_id
    return tuple(operations)


def _portable_identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    safe_prefix = re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-")
    return f"{safe_prefix}-{digest}"


__all__ = ["ProjectExecutionCompiler"]
