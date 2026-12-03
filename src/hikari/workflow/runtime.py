"""Application-owned state machine for deterministic and cognitive operations."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from hikari.compiler.conditions import ConditionEvaluationError, evaluate_condition
from hikari.compiler.models import OperationKind, WorkflowDefinition, WorkflowOperation
from hikari.workflow.models import (
    OperationContext,
    OperationResult,
    WorkflowRun,
    WorkflowState,
)
from hikari.workflow.registry import OperationRegistry
from hikari.workflow.store import WorkflowStore


_SUCCESS_STATES = {WorkflowState.COMPLETED, WorkflowState.SKIPPED}
_FAILURE_STATES = {
    WorkflowState.TERMINAL_FAILURE,
    WorkflowState.BLOCKED,
    WorkflowState.BUDGET_EXHAUSTED,
    WorkflowState.CANCELLED,
}
_RUN_TERMINAL_STATES = {
    WorkflowState.COMPLETED,
    WorkflowState.TERMINAL_FAILURE,
    WorkflowState.BUDGET_EXHAUSTED,
    WorkflowState.CANCELLED,
}


class WorkflowRuntime:
    def __init__(
        self, *, store: WorkflowStore, registry: OperationRegistry,
        has_extraction_checkpoint: Callable[[str], bool] | None = None,
    ) -> None:
        self.store = store
        self.registry = registry
        self.has_extraction_checkpoint = has_extraction_checkpoint

    def start(
        self,
        workflow: WorkflowDefinition,
        *,
        run_id: str,
        max_operations: int | None = None,
    ) -> WorkflowRun:
        _require_review_gate(workflow)
        self.store.create_run(run_id, workflow)
        return self._execute(run_id, max_operations=max_operations, human_input={})

    def resume(
        self,
        run_id: str,
        *,
        human_input: dict[str, dict[str, Any]] | None = None,
        max_operations: int | None = None,
    ) -> WorkflowRun:
        run = self.store.get_run(run_id)
        _require_review_gate(run.workflow)
        if run.state in _RUN_TERMINAL_STATES:
            return run
        return self._execute(
            run_id,
            max_operations=max_operations,
            human_input=human_input or {},
        )

    def cancel(self, run_id: str, *, reason: str) -> WorkflowRun:
        run = self.store.get_run(run_id)
        if run.state not in _RUN_TERMINAL_STATES:
            self.store.set_run_state(run_id, WorkflowState.CANCELLED, error=reason)
        return self.store.get_run(run_id)

    def _execute(
        self,
        run_id: str,
        *,
        max_operations: int | None,
        human_input: dict[str, dict[str, Any]],
    ) -> WorkflowRun:
        if max_operations is not None and max_operations < 0:
            raise ValueError("max_operations must be non-negative")
        self.store.set_run_state(run_id, WorkflowState.RUNNING)
        transitions = 0
        if max_operations == 0:
            self.store.set_run_state(run_id, WorkflowState.PARTIALLY_COMPLETED)
            return self.store.get_run(run_id)

        while True:
            run = self.store.get_run(run_id)
            if run.state in _RUN_TERMINAL_STATES:
                return run
            progressed = False
            for operation in run.workflow.operations:
                record = run.operations[operation.operation_id]
                if record.state in _SUCCESS_STATES | _FAILURE_STATES:
                    continue
                dependency_states = [
                    run.operations[dependency].state
                    for dependency in operation.dependencies
                ]
                if any(state in _FAILURE_STATES for state in dependency_states):
                    self.store.set_operation_state(
                        run_id,
                        operation.operation_id,
                        WorkflowState.BLOCKED,
                        error="A dependency did not complete successfully.",
                    )
                    progressed = True
                    transitions += 1
                    if _limit_reached(transitions, max_operations):
                        return self._pause(run_id)
                    run = self.store.get_run(run_id)
                    continue
                if not all(state in _SUCCESS_STATES for state in dependency_states):
                    continue

                if not self._condition_applies(run, operation):
                    self.store.set_operation_state(
                        run_id, operation.operation_id, WorkflowState.SKIPPED
                    )
                    progressed = True
                    transitions += 1
                    if _limit_reached(transitions, max_operations):
                        return self._pause(run_id)
                    run = self.store.get_run(run_id)
                    continue

                if operation.kind is OperationKind.HUMAN_GATE:
                    decision = human_input.get(operation.operation_id)
                    if not decision:
                        self.store.set_operation_state(
                            run_id,
                            operation.operation_id,
                            WorkflowState.REQUIRES_HUMAN_INPUT,
                        )
                        self.store.set_run_state(
                            run_id, WorkflowState.REQUIRES_HUMAN_INPUT
                        )
                        return self.store.get_run(run_id)
                    self.store.set_operation_state(
                        run_id,
                        operation.operation_id,
                        WorkflowState.COMPLETED,
                        output=decision,
                    )
                    progressed = True
                    transitions += 1
                    if _limit_reached(transitions, max_operations):
                        return self._pause(run_id)
                    run = self.store.get_run(run_id)
                    continue

                remaining_reasoning = (
                    run.workflow.budget.max_reasoning_calls - run.reasoning_calls
                )
                remaining_tools = run.workflow.budget.max_tool_calls - run.tool_calls
                # These handlers use a variable number of optional semantic calls.
                # Their estimates are upper bounds and deterministic checks still run.
                optional_reasoning = operation.capability_id in {"scientific_validation", "evidence_translation"}
                recoverable_tools = operation.capability_id == "geocoding"
                idempotency_key = _idempotency_key(run.run_id, operation.operation_id)
                recovered = (
                    operation.capability_id == "evidence_extraction"
                    and self.has_extraction_checkpoint is not None
                    and operation.expected_reasoning_calls > remaining_reasoning
                    and self.has_extraction_checkpoint(idempotency_key)
                )
                if (
                    (not optional_reasoning and not recovered and operation.expected_reasoning_calls > remaining_reasoning)
                    or (not recoverable_tools and operation.expected_tool_calls > remaining_tools)
                ):
                    error = "Workflow execution budget is insufficient for this operation."
                    self.store.set_operation_state(
                        run_id,
                        operation.operation_id,
                        WorkflowState.BUDGET_EXHAUSTED,
                        error=error,
                    )
                    self.store.set_run_state(
                        run_id, WorkflowState.BUDGET_EXHAUSTED, error=error
                    )
                    return self.store.get_run(run_id)

                context = OperationContext(
                    run_id=run.run_id, workflow=run.workflow, operation=operation,
                    attempt_number=record.attempts + 1,
                    idempotency_key=idempotency_key,
                    remaining_reasoning_calls=min(remaining_reasoning, operation.budget.max_reasoning_calls),
                    remaining_tool_calls=min(remaining_tools, operation.budget.max_tool_calls),
                )
                self.store.set_operation_state(run_id, operation.operation_id, WorkflowState.RUNNING)
                result = self._invoke(run, context)
                debited = self.store.get_run(run_id)
                reasoning, tools = self.store.dispatch_adjusted_calls(
                    context, reasoning=result.reasoning_calls, tool=result.tool_calls,
                )
                next_reasoning = debited.reasoning_calls + reasoning
                next_tools = debited.tool_calls + tools
                if (
                    next_reasoning > run.workflow.budget.max_reasoning_calls
                    or next_tools > run.workflow.budget.max_tool_calls
                ):
                    result_state = WorkflowState.BUDGET_EXHAUSTED
                    output = None
                    error = "Workflow execution budget would be exceeded."
                elif result.state is WorkflowState.RETRYABLE_FAILURE:
                    allowed_attempts = 1 + operation.budget.max_retries
                    result_state = (
                        WorkflowState.RETRYABLE_FAILURE
                        if record.attempts + 1 < allowed_attempts
                        else WorkflowState.TERMINAL_FAILURE
                    )
                    output = None
                    error = result.error
                else:
                    result_state = result.state
                    output = result.output
                    error = result.error
                self.store.record_attempt(
                    run_id,
                    operation.operation_id,
                    attempt_number=record.attempts + 1,
                    idempotency_key=idempotency_key,
                    state=result_state,
                    result=result.model_dump(mode="json"),
                    output=output,
                    error=error,
                    reasoning_calls=result.reasoning_calls,
                    tool_calls=result.tool_calls,
                )
                progressed = True
                transitions += 1
                if result_state is WorkflowState.BUDGET_EXHAUSTED:
                    self.store.set_run_state(
                        run_id, WorkflowState.BUDGET_EXHAUSTED, error=error
                    )
                    return self.store.get_run(run_id)
                if _limit_reached(transitions, max_operations):
                    return self._pause(run_id)
                run = self.store.get_run(run_id)

            if not progressed:
                return self._finalize(run_id)

    def _invoke(
        self, run: WorkflowRun, context: OperationContext
    ) -> OperationResult:
        operation = context.operation
        if operation.kind is OperationKind.SYSTEM and operation.capability_id == "task_binding":
            return OperationResult.completed(
                {"parameters": run.workflow.task.parameters}
            )
        inputs: dict[str, object] = {
            dependency: run.operations[dependency].output
            for dependency in operation.dependencies
        }
        try:
            handler = self.registry.resolve(operation.capability_id)
            return handler(context, inputs)
        except Exception as exc:
            return OperationResult.terminal_failure(
                f"{type(exc).__name__}: {exc}"
            )

    def _condition_applies(
        self, run: WorkflowRun, operation: WorkflowOperation
    ) -> bool:
        condition = operation.configuration.get("when")
        if condition is None:
            return True
        if not isinstance(condition, dict):
            return False
        try:
            return evaluate_condition(condition, run.workflow.task.parameters)
        except ConditionEvaluationError:
            return False

    def _pause(self, run_id: str) -> WorkflowRun:
        run = self.store.get_run(run_id)
        if run.state not in _RUN_TERMINAL_STATES:
            self.store.set_run_state(run_id, WorkflowState.PARTIALLY_COMPLETED)
        return self.store.get_run(run_id)

    def _finalize(self, run_id: str) -> WorkflowRun:
        run = self.store.get_run(run_id)
        states = [record.state for record in run.operations.values()]
        if all(state in _SUCCESS_STATES for state in states):
            state = WorkflowState.COMPLETED
            error = None
        elif any(state is WorkflowState.REQUIRES_HUMAN_INPUT for state in states):
            state = WorkflowState.REQUIRES_HUMAN_INPUT
            error = None
        elif any(state is WorkflowState.BUDGET_EXHAUSTED for state in states):
            state = WorkflowState.BUDGET_EXHAUSTED
            error = "Workflow execution budget exhausted."
        elif any(state in _FAILURE_STATES for state in states):
            state = (
                WorkflowState.PARTIALLY_COMPLETED
                if any(item in _SUCCESS_STATES for item in states)
                else WorkflowState.TERMINAL_FAILURE
            )
            error = "One or more workflow operations failed."
        else:
            state = WorkflowState.BLOCKED
            error = "No workflow operation can make progress."
        self.store.set_run_state(run_id, state, error=error)
        return self.store.get_run(run_id)


def _idempotency_key(run_id: str, operation_id: str) -> str:
    return hashlib.sha256(f"{run_id}:{operation_id}".encode("utf-8")).hexdigest()


def _require_review_gate(workflow: WorkflowDefinition) -> None:
    if workflow.requires_human_review and not any(
        operation.kind is OperationKind.HUMAN_GATE
        and operation.configuration.get("when") is None
        for operation in workflow.operations
    ):
        raise ValueError("A workflow requiring review needs an unconditional human review gate.")


def _limit_reached(transitions: int, limit: int | None) -> bool:
    return limit is not None and transitions >= limit


__all__ = ["WorkflowRuntime"]
