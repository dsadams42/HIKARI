"""Typed workflow state, operation context, and handler results."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.compiler.models import WorkflowDefinition, WorkflowOperation
from hikari.core.contracts import IDENTIFIER_PATTERN


class WorkflowModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class WorkflowState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    RETRYABLE_FAILURE = "retryable_failure"
    TERMINAL_FAILURE = "terminal_failure"
    BLOCKED = "blocked"
    REQUIRES_HUMAN_INPUT = "requires_human_input"
    BUDGET_EXHAUSTED = "budget_exhausted"
    PARTIALLY_COMPLETED = "partially_completed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class OperationResult(WorkflowModel):
    state: WorkflowState
    output: dict[str, Any] | None = None
    error: str | None = None
    reasoning_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_terminal_shape(self) -> OperationResult:
        allowed = {
            WorkflowState.COMPLETED,
            WorkflowState.RETRYABLE_FAILURE,
            WorkflowState.TERMINAL_FAILURE,
            WorkflowState.BUDGET_EXHAUSTED,
        }
        if self.state not in allowed:
            raise ValueError("operation handlers may only return completed or failure states")
        if self.state is WorkflowState.COMPLETED and self.output is None:
            raise ValueError("completed operation result requires output")
        if self.state is not WorkflowState.COMPLETED and not self.error:
            raise ValueError("failed operation result requires an error")
        return self

    @classmethod
    def completed(
        cls,
        output: dict[str, Any],
        *,
        reasoning_calls: int = 0,
        tool_calls: int = 0,
        metadata: dict[str, Any] | None = None,
    ) -> OperationResult:
        return cls(
            state=WorkflowState.COMPLETED,
            output=output,
            reasoning_calls=reasoning_calls,
            tool_calls=tool_calls,
            metadata=metadata or {},
        )

    @classmethod
    def retryable_failure(cls, error: str) -> OperationResult:
        return cls(state=WorkflowState.RETRYABLE_FAILURE, error=error)

    @classmethod
    def terminal_failure(cls, error: str) -> OperationResult:
        return cls(state=WorkflowState.TERMINAL_FAILURE, error=error)


class OperationContext(WorkflowModel):
    run_id: str = Field(pattern=IDENTIFIER_PATTERN)
    workflow: WorkflowDefinition
    operation: WorkflowOperation
    attempt_number: int = Field(gt=0)
    idempotency_key: str = Field(min_length=1)
    remaining_reasoning_calls: int | None = Field(default=None, ge=0)
    remaining_tool_calls: int | None = Field(default=None, ge=0)


class OperationRecord(WorkflowModel):
    operation_id: str = Field(pattern=IDENTIFIER_PATTERN)
    state: WorkflowState = WorkflowState.PENDING
    attempts: int = Field(default=0, ge=0)
    output: dict[str, Any] | None = None
    error: str | None = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WorkflowRun(WorkflowModel):
    run_id: str = Field(pattern=IDENTIFIER_PATTERN)
    workflow: WorkflowDefinition
    state: WorkflowState
    operations: dict[str, OperationRecord]
    reasoning_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    error: str | None = None
    created_at: datetime
    updated_at: datetime


__all__ = [
    "OperationContext",
    "OperationRecord",
    "OperationResult",
    "WorkflowRun",
    "WorkflowState",
]
