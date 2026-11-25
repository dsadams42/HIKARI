"""Minimal single-task execution path for controlled experiments."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from hikari import __version__ as hikari_version
from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import (
    AgentDefinition,
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
)
from hikari.core.recording import RunRecorder
from hikari.tools.registry import ToolNotFoundError, ToolRegistry


class ExecutionStatus(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class ExecutionOutcome:
    run_id: str
    status: ExecutionStatus
    result: ReasoningResult | None = None
    errors: tuple[str, ...] = ()


class ExecutionEngine:
    """Validates permissions, invokes a backend once, and records the run."""

    def __init__(
        self,
        *,
        backend: ReasoningBackend,
        tools: ToolRegistry,
        runs_root: Path,
    ) -> None:
        self.backend = backend
        self.tools = tools
        self.runs_root = runs_root

    def execute(
        self,
        agent: AgentDefinition,
        request: ReasoningRequest,
        *,
        run_id: str,
    ) -> ExecutionOutcome:
        recorder = RunRecorder(self.runs_root, run_id)
        requested_tools = {spec.name for spec in request.available_tools}
        allowed_tools = set(agent.allowed_tools)
        denied = requested_tools - allowed_tools
        missing = requested_tools - set(self.tools.names())
        if denied or missing:
            details = []
            if denied:
                details.append(f"not allowed: {', '.join(sorted(denied))}")
            if missing:
                details.append(f"not registered: {', '.join(sorted(missing))}")
            message = "; ".join(details)
            recorder.append_event("execution.blocked", {"error": message})
            recorder.write_manifest(
                {
                    "run_id": run_id,
                    "status": ExecutionStatus.BLOCKED.value,
                    "agent_id": agent.agent_id,
                    "request_id": request.request_id,
                    "errors": [message],
                }
            )
            return ExecutionOutcome(
                run_id=run_id,
                status=ExecutionStatus.BLOCKED,
                errors=(message,),
            )

        recorder.write_manifest(
            {
                "run_id": run_id,
                "status": "running",
                "agent_id": agent.agent_id,
                "request_id": request.request_id,
                "backend": "pending",
            }
        )
        recorder.append_event(
            "reasoning.started", {"request_id": request.request_id}
        )
        result = self.backend.reason(request)
        status = (
            ExecutionStatus.SUCCEEDED
            if result.status is ReasoningStatus.SUCCEEDED
            else ExecutionStatus.FAILED
        )
        recorder.write_json("request.json", request.model_dump(mode="json"))
        recorder.write_json("agent.json", agent.model_dump(mode="json"))
        recorder.write_json("result.json", result.model_dump(mode="json"))
        recorder.append_event(
            "reasoning.completed",
            {"request_id": request.request_id, "status": result.status.value},
        )
        recorder.write_manifest(
            {
                "run_id": run_id,
                "status": status.value,
                "agent_id": agent.agent_id,
                "request_id": request.request_id,
                "backend": result.backend_name,
                "backend_version": result.backend_version,
                "hikari_version": hikari_version,
                "allowed_tools": list(agent.allowed_tools),
                "execution_budget": request.budget.model_dump(mode="json"),
                "errors": list(result.errors),
            }
        )
        return ExecutionOutcome(
            run_id=run_id,
            status=status,
            result=result,
            errors=result.errors,
        )
