"""Durable state for repeated scientific discovery and acquisition."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hikari.collection.working_state import ScientificWorkingState
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import IDENTIFIER_PATTERN, ReasoningUsage
from hikari.coverage.models import CoverageReport
from hikari.discovery.service import DiscoveryObjective, SearchProbeAttempt
from hikari.workflow.models import WorkflowState


class CollectionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CollectionStrategy(str, Enum):
    DETERMINISTIC = "deterministic"
    REASONING_ASSISTED = "reasoning_assisted"


class OperationalAction(str, Enum):
    SEARCH = "search"
    REQUEST_CLARIFICATION = "request_clarification"
    RECOMMEND_ABSTENTION = "recommend_abstention"
    RECOMMEND_STOP = "recommend_stop"


class OperationalDecision(CollectionModel):
    round_number: int = Field(gt=0)
    request_id: str
    request_context: dict[str, Any]
    status: Literal["admissible", "fallback"]
    action: OperationalAction | None = None
    gap_id: str | None = None
    capability: str | None = None
    search_terms: tuple[str, ...] = ()
    observation_ids: tuple[str, ...] = ()
    rationale: str | None = None
    expected_contribution: str | None = None
    authorization: Literal["configured_acquisition_provider", "none"] = "none"
    minimum_acquisition_requests: int = Field(default=0, ge=0)
    failure_reason: str | None = None
    backend_name: str
    backend_version: str | None = None
    backend_model: str | None = None
    reasoning_usage: ReasoningUsage | None = None
    elapsed_seconds: float | None = Field(default=None, ge=0)


class CollectionRunState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PARTIALLY_COMPLETED = "partially_completed"
    COMPLETED = "completed"
    NO_NEW_INFORMATION = "no_new_information"
    BUDGET_EXHAUSTED = "budget_exhausted"
    REQUIRES_HUMAN_INPUT = "requires_human_input"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_COLLECTION_STATES = {
    CollectionRunState.COMPLETED,
    CollectionRunState.NO_NEW_INFORMATION,
    CollectionRunState.BUDGET_EXHAUSTED,
    CollectionRunState.REQUIRES_HUMAN_INPUT,
    CollectionRunState.FAILED,
    CollectionRunState.CANCELLED,
}


class CollectionBudget(CollectionModel):
    max_rounds: int = Field(ge=1)
    max_follow_up_objectives: int = Field(ge=0)
    max_reasoning_calls: int = Field(ge=0)
    max_tool_calls: int = Field(ge=0)
    max_acquisition_requests: int = Field(default=30, ge=1)
    max_acquisition_results: int = Field(default=100, ge=1)
    max_acquisition_bytes: int = Field(default=10_000_000, ge=1)


class CollectionRound(CollectionModel):
    round_number: int = Field(gt=0)
    workflow_run_id: str | None = Field(pattern=IDENTIFIER_PATTERN)
    task_id: str = Field(pattern=IDENTIFIER_PATTERN)
    objective: DiscoveryObjective
    targeted_gap_ids: tuple[str, ...] = ()
    queries: tuple[str, ...]
    search_probes: tuple[SearchProbeAttempt, ...] = ()
    acquired_source_uris: tuple[str, ...]
    artifact_ids: tuple[str, ...]
    observation_ids: tuple[str, ...]
    coverage_report: CoverageReport
    working_state: ScientificWorkingState | None = None
    workflow_state: WorkflowState
    reasoning_calls: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    acquisition_requests: int = Field(ge=0)
    search_requests: int = Field(default=0, ge=0)
    retrieval_requests: int = Field(default=0, ge=0)
    acquisition_results: int = Field(ge=0)
    acquisition_bytes: int = Field(ge=0)
    completed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CollectionRun(CollectionModel):
    collection_id: str = Field(pattern=IDENTIFIER_PATTERN)
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    package_content: dict[str, Any]
    task: ScientificTask
    discovery_objective: DiscoveryObjective
    approval: ExecutionApproval
    budget: CollectionBudget
    strategy: CollectionStrategy = CollectionStrategy.DETERMINISTIC
    planning_decisions: tuple[OperationalDecision, ...] = ()
    state: CollectionRunState = CollectionRunState.PENDING
    rounds: tuple[CollectionRound, ...] = ()
    next_gap_ids: tuple[str, ...] = ()
    follow_up_objectives_used: int = Field(default=0, ge=0)
    reasoning_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    acquisition_requests: int = Field(default=0, ge=0)
    search_requests: int = Field(default=0, ge=0)
    retrieval_requests: int = Field(default=0, ge=0)
    acquisition_results: int = Field(default=0, ge=0)
    acquisition_bytes: int = Field(default=0, ge=0)
    stop_reason: str | None = None
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


__all__ = [
    "CollectionBudget",
    "CollectionRound",
    "CollectionRun",
    "CollectionRunState",
    "CollectionStrategy",
    "OperationalAction",
    "OperationalDecision",
    "TERMINAL_COLLECTION_STATES",
]
