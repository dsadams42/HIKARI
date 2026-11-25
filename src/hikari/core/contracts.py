"""Typed, project-independent contracts used by every HIKARI backend."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


PortableIdentifier = str
IDENTIFIER_PATTERN = r"^[a-z][a-z0-9]*(?:[-_][a-z0-9]+)*$"


class ContractModel(BaseModel):
    """Frozen top-level base for reproducible runtime contracts."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ReasoningStatus(str, Enum):
    """Terminal state of one bounded reasoning request."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"


class ExecutionBudget(ContractModel):
    """Hard limits associated with one reasoning or execution unit."""

    max_reasoning_calls: int = Field(default=1, gt=0)
    max_tool_calls: int = Field(default=0, ge=0)
    max_retries: int = Field(default=0, ge=0)
    timeout_seconds: float = Field(default=120.0, gt=0)


class ToolSpec(ContractModel):
    """A declarative tool contract; it grants no permission by itself."""

    name: PortableIdentifier = Field(pattern=IDENTIFIER_PATTERN)
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]
    output_schema: dict[str, Any] | None = None


class ReasoningRequest(ContractModel):
    """Backend-neutral request for one bounded cognitive operation."""

    request_id: PortableIdentifier = Field(pattern=IDENTIFIER_PATTERN)
    task_instructions: str = Field(min_length=1)
    output_schema: dict[str, Any]
    context: dict[str, Any] = Field(default_factory=dict)
    project_knowledge: dict[str, Any] = Field(default_factory=dict)
    available_tools: tuple[ToolSpec, ...] = ()
    constraints: tuple[str, ...] = ()
    prior_reasoning_state: dict[str, Any] | None = None
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)


class ValidationReport(ContractModel):
    """Local validation result for a backend's structured output."""

    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @model_validator(mode="after")
    def invalid_reports_explain_failure(self) -> ValidationReport:
        if not self.valid and not self.errors:
            raise ValueError("an invalid report must contain at least one error")
        return self


class ReasoningUsage(ContractModel):
    """Observable resource usage, when the backend reports it."""

    input_tokens: int | None = Field(default=None, ge=0)
    cached_input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    reasoning_calls: int = Field(default=1, ge=0)


class TraceEvent(ContractModel):
    """One observable backend event, excluding hidden chain-of-thought."""

    event_type: str = Field(min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: dict[str, Any] = Field(default_factory=dict)


class ReasoningResult(ContractModel):
    """Backend-neutral response with validation and observable metadata."""

    status: ReasoningStatus
    structured_output: dict[str, Any] | None = None
    validation: ValidationReport
    usage: ReasoningUsage | None = None
    trace: tuple[TraceEvent, ...] = ()
    backend_name: str = Field(default="unknown", min_length=1)
    backend_version: str | None = None
    backend_configuration: dict[str, Any] = Field(default_factory=dict)
    errors: tuple[str, ...] = ()

    @model_validator(mode="after")
    def successful_results_are_locally_validated(self) -> ReasoningResult:
        if self.status is ReasoningStatus.SUCCEEDED:
            if self.structured_output is None:
                raise ValueError("a successful result requires structured output")
            if not self.validation.valid:
                raise ValueError("a successful result must pass local validation")
        return self


class TaskDefinition(ContractModel):
    """A persistent unit of work in an execution graph."""

    task_id: PortableIdentifier = Field(pattern=IDENTIFIER_PATTERN)
    objective: str = Field(min_length=1)
    dependencies: tuple[PortableIdentifier, ...] = ()
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)

    @model_validator(mode="after")
    def reject_self_dependency(self) -> TaskDefinition:
        if self.task_id in self.dependencies:
            raise ValueError("a task cannot depend on itself")
        return self


class AgentDefinition(ContractModel):
    """Configurable execution unit loaded from a project package."""

    agent_id: PortableIdentifier = Field(pattern=IDENTIFIER_PATTERN)
    purpose: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
    capabilities: tuple[PortableIdentifier, ...] = ()
    allowed_tools: tuple[PortableIdentifier, ...] = Field(
        default=(),
        min_length=0,
    )
    completion_criteria: tuple[str, ...] = Field(min_length=1)
    delegation_allowed: bool = False
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)

    @model_validator(mode="after")
    def identifiers_are_portable(self) -> AgentDefinition:
        import re

        invalid = [
            value
            for value in (*self.capabilities, *self.allowed_tools)
            if re.fullmatch(IDENTIFIER_PATTERN, value) is None
        ]
        if invalid:
            raise ValueError(f"invalid portable identifiers: {invalid}")
        return self


__all__ = [
    "AgentDefinition",
    "ExecutionBudget",
    "ReasoningRequest",
    "ReasoningResult",
    "ReasoningStatus",
    "ReasoningUsage",
    "TaskDefinition",
    "ToolSpec",
    "TraceEvent",
    "ValidationReport",
]
