"""Typed contracts emitted by the project execution compiler."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field

from hikari.core.capability_registry import CapabilityGapDefinition
from hikari.core.contracts import ExecutionBudget, IDENTIFIER_PATTERN


class CompilerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExecutionApproval(str, Enum):
    UNAPPROVED = "unapproved"
    EXPERIMENTAL = "experimental"
    APPROVED = "approved"


class OperationKind(str, Enum):
    SYSTEM = "system"
    CAPABILITY = "capability"
    HUMAN_GATE = "human_gate"


class ScientificTask(CompilerModel):
    task_id: str = Field(pattern=IDENTIFIER_PATTERN)
    objective: str = Field(min_length=1)
    parameters: dict[str, Any]
    evidence_artifact_ids: tuple[str, ...] = ()


class WorkflowOperation(CompilerModel):
    operation_id: str = Field(pattern=IDENTIFIER_PATTERN)
    capability_id: str = Field(pattern=IDENTIFIER_PATTERN)
    kind: OperationKind
    dependencies: tuple[str, ...] = ()
    agent_id: str | None = None
    configuration: dict[str, Any] = Field(default_factory=dict)
    budget: ExecutionBudget = Field(default_factory=ExecutionBudget)
    expected_reasoning_calls: int = Field(default=0, ge=0)
    expected_tool_calls: int = Field(default=0, ge=0)
    retryable: bool = False
    requires_human_input: bool = False


class WorkflowDefinition(CompilerModel):
    workflow_id: str = Field(pattern=IDENTIFIER_PATTERN)
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    package_version: str
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    task: ScientificTask
    operations: tuple[WorkflowOperation, ...] = Field(min_length=1)
    project_invariants: tuple[str, ...] = ()
    enforced_requirement_ids: tuple[str, ...] = ()
    tentative_requirement_ids: tuple[str, ...] = ()
    unresolved_issue_ids: tuple[str, ...] = ()
    requires_human_review: bool
    completion_criteria: tuple[str, ...] = Field(min_length=1)
    budget: ExecutionBudget


class ExecutabilityReport(CompilerModel):
    structurally_valid: bool
    semantically_interpretable: bool
    capabilities_available: bool
    approved_for_supervised_execution: bool
    capability_gaps: tuple[CapabilityGapDefinition, ...] = ()
    missing_variable_paths: tuple[str, ...] = ()
    unknown_parameter_paths: tuple[str, ...] = ()
    blocking_unresolved_issue_ids: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @computed_field
    @property
    def executable(self) -> bool:
        return (
            self.structurally_valid
            and self.semantically_interpretable
            and self.capabilities_available
            and self.approved_for_supervised_execution
            and not self.errors
        )


class CompilationResult(CompilerModel):
    report: ExecutabilityReport
    workflow: WorkflowDefinition | None = None
    bound_variables: dict[str, Any] = Field(default_factory=dict)
    active_requirement_ids: tuple[str, ...] = ()


__all__ = [
    "CompilationResult",
    "ExecutabilityReport",
    "ExecutionApproval",
    "OperationKind",
    "ScientificTask",
    "WorkflowDefinition",
    "WorkflowOperation",
]
