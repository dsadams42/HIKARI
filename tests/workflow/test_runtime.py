from __future__ import annotations

from pathlib import Path

import pytest

from hikari.compiler.models import (
    OperationKind,
    ScientificTask,
    WorkflowDefinition,
    WorkflowOperation,
)
from hikari.core.contracts import ExecutionBudget
from hikari.persistence.database import Database
from hikari.workflow.models import OperationContext, OperationResult, WorkflowState
from hikari.workflow.registry import OperationRegistry
from hikari.workflow.runtime import WorkflowRuntime
from hikari.workflow.store import WorkflowStore


def _operation(
    operation_id: str,
    capability_id: str,
    *,
    dependencies: tuple[str, ...] = (),
    kind: OperationKind = OperationKind.CAPABILITY,
    max_retries: int = 0,
    configuration: dict[str, object] | None = None,
    expected_reasoning_calls: int = 0,
) -> WorkflowOperation:
    return WorkflowOperation(
        operation_id=operation_id,
        capability_id=capability_id,
        kind=kind,
        dependencies=dependencies,
        configuration=configuration or {},
        budget=ExecutionBudget(max_retries=max_retries),
        expected_reasoning_calls=expected_reasoning_calls,
        retryable=kind is OperationKind.CAPABILITY,
        requires_human_input=kind is OperationKind.HUMAN_GATE,
    )


def _workflow(
    *operations: WorkflowOperation,
    budget: ExecutionBudget | None = None,
) -> WorkflowDefinition:
    return WorkflowDefinition(
        workflow_id="workflow-test-001",
        project_id="synthetic-project",
        package_version="0.2.0",
        package_digest="a" * 64,
        task=ScientificTask(
            task_id="task-001",
            objective="Execute a synthetic scientific workflow.",
            parameters={"region": "north", "run_validation": False},
        ),
        operations=operations,
        requires_human_review=any(
            operation.kind is OperationKind.HUMAN_GATE for operation in operations
        ),
        completion_criteria=("Finish all operations.",),
        budget=budget or ExecutionBudget(max_reasoning_calls=10, max_tool_calls=10),
    )


def _runtime(tmp_path: Path, registry: OperationRegistry | None = None) -> WorkflowRuntime:
    store = WorkflowStore(Database(tmp_path / "hikari.sqlite3"))
    return WorkflowRuntime(store=store, registry=registry or OperationRegistry())


def test_runtime_executes_dependencies_and_passes_prior_outputs(tmp_path: Path) -> None:
    registry = OperationRegistry()
    seen: list[tuple[str, dict[str, object]]] = []

    def extract(context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        seen.append((context.operation.operation_id, inputs))
        return OperationResult.completed({"value": 4})

    def validate(context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        seen.append((context.operation.operation_id, inputs))
        return OperationResult.completed({"supported": inputs["extract"]["value"] == 4})

    registry.register("evidence_extraction", extract)
    registry.register("scientific_validation", validate)
    workflow = _workflow(
        _operation("extract", "evidence_extraction"),
        _operation("validate", "scientific_validation", dependencies=("extract",)),
    )

    run = _runtime(tmp_path, registry).start(workflow, run_id="run-dependencies")

    assert run.state is WorkflowState.COMPLETED
    assert seen == [("extract", {}), ("validate", {"extract": {"value": 4}})]
    assert run.operations["validate"].output == {"supported": True}


def test_required_review_cannot_be_satisfied_by_a_skippable_gate(tmp_path: Path) -> None:
    workflow = _workflow(_operation(
        "review", "human_review", kind=OperationKind.HUMAN_GATE,
        configuration={"when": {"input_path": "run_validation", "operator": "equals", "value": True}},
    ))
    with pytest.raises(ValueError, match="unconditional human review"):
        _runtime(tmp_path).start(workflow, run_id="run-mandatory-review")


def test_false_operation_condition_is_skipped_without_invoking_handler(tmp_path: Path) -> None:
    registry = OperationRegistry()

    def must_not_run(context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        raise AssertionError("a false conditional operation was invoked")

    registry.register("scientific_validation", must_not_run)
    workflow = _workflow(
        _operation(
            "conditional-validation",
            "scientific_validation",
            configuration={
                "when": {
                    "input_path": "run_validation",
                    "operator": "equals",
                    "value": True,
                }
            },
        )
    )

    run = _runtime(tmp_path, registry).start(workflow, run_id="run-conditional")

    assert run.state is WorkflowState.COMPLETED
    assert run.operations["conditional-validation"].state is WorkflowState.SKIPPED
    assert run.operations["conditional-validation"].attempts == 0


def test_retryable_failure_retries_only_within_operation_budget(tmp_path: Path) -> None:
    registry = OperationRegistry()
    calls = 0

    def flaky(context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        nonlocal calls
        calls += 1
        if calls == 1:
            return OperationResult.retryable_failure("temporary parser failure")
        return OperationResult.completed({"recovered": True})

    registry.register("evidence_extraction", flaky)
    workflow = _workflow(
        _operation("extract", "evidence_extraction", max_retries=1)
    )

    runtime = _runtime(tmp_path, registry)
    run = runtime.start(workflow, run_id="run-retry")

    assert run.state is WorkflowState.COMPLETED
    assert run.operations["extract"].attempts == 2
    assert runtime.store.attempt_count("run-retry", "extract") == 2


def test_exhausted_retry_blocks_dependents_and_retains_partial_results(tmp_path: Path) -> None:
    registry = OperationRegistry()
    registry.register(
        "evidence_extraction",
        lambda context, inputs: OperationResult.completed({"value": 1}),
    )
    registry.register(
        "scientific_validation",
        lambda context, inputs: OperationResult.retryable_failure("still unavailable"),
    )
    workflow = _workflow(
        _operation("extract", "evidence_extraction"),
        _operation(
            "validate", "scientific_validation", dependencies=("extract",), max_retries=1
        ),
        _operation("publish", "evidence_extraction", dependencies=("validate",)),
    )

    run = _runtime(tmp_path, registry).start(workflow, run_id="run-failure")

    assert run.state is WorkflowState.PARTIALLY_COMPLETED
    assert run.operations["extract"].state is WorkflowState.COMPLETED
    assert run.operations["validate"].state is WorkflowState.TERMINAL_FAILURE
    assert run.operations["validate"].attempts == 2
    assert run.operations["publish"].state is WorkflowState.BLOCKED


def test_workflow_budget_exhaustion_rejects_over_budget_result(tmp_path: Path) -> None:
    registry = OperationRegistry()
    registry.register(
        "evidence_extraction",
        lambda context, inputs: OperationResult.completed(
            {"value": 1}, reasoning_calls=2
        ),
    )
    workflow = _workflow(
        _operation("extract", "evidence_extraction"),
        budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=1),
    )

    run = _runtime(tmp_path, registry).start(workflow, run_id="run-budget")

    assert run.state is WorkflowState.BUDGET_EXHAUSTED
    assert run.operations["extract"].state is WorkflowState.BUDGET_EXHAUSTED
    assert run.operations["extract"].output is None


def test_workflow_budget_preflight_prevents_over_budget_side_effect(tmp_path: Path) -> None:
    registry = OperationRegistry()
    calls = 0

    def expensive(context, inputs):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        return OperationResult.completed({"value": 1}, reasoning_calls=2)

    registry.register("evidence_extraction", expensive)
    workflow = _workflow(
        _operation(
            "extract",
            "evidence_extraction",
            expected_reasoning_calls=2,
        ),
        budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=1),
    )

    run = _runtime(tmp_path, registry).start(workflow, run_id="run-budget-preflight")

    assert calls == 0
    assert run.state is WorkflowState.BUDGET_EXHAUSTED


def test_human_gate_stops_and_resumes_with_an_explicit_decision(tmp_path: Path) -> None:
    registry = OperationRegistry()
    registry.register(
        "evidence_extraction",
        lambda context, inputs: OperationResult.completed({"draft": 7}),
    )
    workflow = _workflow(
        _operation("extract", "evidence_extraction"),
        _operation(
            "review",
            "human_review",
            dependencies=("extract",),
            kind=OperationKind.HUMAN_GATE,
        ),
    )
    runtime = _runtime(tmp_path, registry)

    waiting = runtime.start(workflow, run_id="run-review")
    resumed = runtime.resume(
        "run-review", human_input={"review": {"decision": "accepted"}}
    )

    assert waiting.state is WorkflowState.REQUIRES_HUMAN_INPUT
    assert resumed.state is WorkflowState.COMPLETED
    assert resumed.operations["review"].output == {"decision": "accepted"}


def test_interrupted_run_resumes_after_restart_without_duplicate_attempts(
    tmp_path: Path,
) -> None:
    registry = OperationRegistry()
    calls: list[str] = []

    def record(context: OperationContext, inputs: dict[str, object]) -> OperationResult:
        calls.append(context.operation.operation_id)
        return OperationResult.completed({"operation": context.operation.operation_id})

    registry.register("evidence_extraction", record)
    workflow = _workflow(
        _operation("first", "evidence_extraction"),
        _operation("second", "evidence_extraction", dependencies=("first",)),
    )
    first_runtime = _runtime(tmp_path, registry)

    interrupted = first_runtime.start(
        workflow, run_id="run-restart", max_operations=1
    )
    second_runtime = _runtime(tmp_path, registry)
    resumed = second_runtime.resume("run-restart")
    repeated = second_runtime.resume("run-restart")

    assert interrupted.state is WorkflowState.PARTIALLY_COMPLETED
    assert resumed.state is WorkflowState.COMPLETED
    assert repeated.state is WorkflowState.COMPLETED
    assert calls == ["first", "second"]
    assert second_runtime.store.attempt_count("run-restart", "first") == 1
    assert second_runtime.store.attempt_count("run-restart", "second") == 1


def test_cancelled_run_cannot_resume(tmp_path: Path) -> None:
    registry = OperationRegistry()
    registry.register(
        "evidence_extraction",
        lambda context, inputs: OperationResult.completed({"ok": True}),
    )
    workflow = _workflow(_operation("first", "evidence_extraction"))
    runtime = _runtime(tmp_path, registry)

    runtime.start(workflow, run_id="run-cancel", max_operations=0)
    cancelled = runtime.cancel("run-cancel", reason="operator requested cancellation")
    resumed = runtime.resume("run-cancel")

    assert cancelled.state is WorkflowState.CANCELLED
    assert resumed.state is WorkflowState.CANCELLED
    assert resumed.error == "operator requested cancellation"
