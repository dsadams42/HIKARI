"""Durable state for repeated scientific discovery and acquisition."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from hikari.acquisition.models import SearchTerminologySuggestion
from hikari.collection.search_table import SearchTable
from hikari.collection.working_state import ScientificWorkingState
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.contracts import IDENTIFIER_PATTERN, ReasoningUsage
from hikari.coverage.models import CoverageReport
from hikari.coverage.pilot import PilotCountingUnit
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

FINALIZABLE_COLLECTION_STATES = TERMINAL_COLLECTION_STATES - {CollectionRunState.FAILED, CollectionRunState.CANCELLED}


class CollectionBudget(CollectionModel):
    max_rounds: int = Field(ge=1)
    max_follow_up_objectives: int = Field(ge=0)
    max_reasoning_calls: int = Field(ge=0)
    max_tool_calls: int = Field(ge=0)
    max_acquisition_requests: int = Field(default=30, ge=1)
    max_acquisition_results: int = Field(default=100, ge=1)
    max_acquisition_bytes: int = Field(default=10_000_000, ge=1)


class RowQuotaProgress(CollectionModel):
    target: int = Field(ge=1)
    complete_rows: int = Field(ge=0)
    shortfall: int = Field(ge=0)


class ReviewedPilotPlan(CollectionModel):
    workflow_review_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_route: Literal["replay", "codex-web"]
    counting_unit: PilotCountingUnit
    target: int = Field(ge=1, le=100, strict=True)


class CollectionRound(CollectionModel):
    round_number: int = Field(gt=0)
    workflow_run_id: str | None = Field(pattern=IDENTIFIER_PATTERN)
    task_id: str = Field(pattern=IDENTIFIER_PATTERN)
    objective: DiscoveryObjective
    targeted_gap_ids: tuple[str, ...] = ()
    queries: tuple[str, ...]
    search_probes: tuple[SearchProbeAttempt, ...] = ()
    terminology_suggestions: tuple[SearchTerminologySuggestion, ...] = ()
    acquired_source_uris: tuple[str, ...]
    reacquired_source_uris: tuple[str, ...] = ()
    artifact_ids: tuple[str, ...]
    observation_ids: tuple[str, ...]
    coverage_report: CoverageReport
    working_state: ScientificWorkingState | None = None
    search_table: SearchTable | None = None
    table_progress: bool = False
    pilot_count: int | None = Field(default=None, ge=0)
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
    reviewed_pilot: ReviewedPilotPlan | None = None
    strategy: CollectionStrategy = CollectionStrategy.DETERMINISTIC
    table_as_search: bool = False
    row_quota: int | None = Field(default=None, ge=1, strict=True)
    table_search_evidence_route: str | None = None
    collection_evidence_route: str | None = None
    collection_review_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    stalled_table_gap_ids: tuple[str, ...] = ()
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
    reference_artifact_ids: dict[str, str] = Field(default_factory=dict, max_length=20)
    artifact_run_id: str | None = Field(default=None, pattern=IDENTIFIER_PATTERN)
    artifact_finalization_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def row_quota_progress(self) -> RowQuotaProgress | None:
        if self.row_quota is None:
            return None
        table = self.rounds[-1].search_table if self.rounds else None
        complete = table.complete_rows if table is not None else 0
        return RowQuotaProgress(target=self.row_quota, complete_rows=complete, shortfall=max(0, self.row_quota - complete))


__all__ = [
    "CollectionBudget",
    "CollectionRound",
    "CollectionRun",
    "CollectionRunState",
    "CollectionStrategy",
    "FINALIZABLE_COLLECTION_STATES",
    "OperationalAction",
    "OperationalDecision",
    "ReviewedPilotPlan",
    "RowQuotaProgress",
    "TERMINAL_COLLECTION_STATES",
]
