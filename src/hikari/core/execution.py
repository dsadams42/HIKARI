"""Minimal single-task execution path for controlled experiments."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from hikari import __version__ as hikari_version
from hikari.backends.base import ReasoningBackend
from hikari.backends.validation import validate_structured_output
from hikari.core.capabilities import DIRECT_REASONING_CAPABILITIES
from hikari.core.contracts import (
    AgentDefinition,
    ExecutionBudget,
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    ValidationReport,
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
        available_capabilities: set[str] | frozenset[str] = DIRECT_REASONING_CAPABILITIES,
    ) -> None:
        self.backend = backend
        self.tools = tools
        self.runs_root = runs_root
        self.available_capabilities = frozenset(available_capabilities)

    @staticmethod
    def _effective_request(
        agent: AgentDefinition, request: ReasoningRequest
    ) -> ReasoningRequest:
        budget = ExecutionBudget(
            max_reasoning_calls=min(
                agent.budget.max_reasoning_calls, request.budget.max_reasoning_calls
            ),
            max_tool_calls=min(
                agent.budget.max_tool_calls, request.budget.max_tool_calls
            ),
            max_retries=min(agent.budget.max_retries, request.budget.max_retries),
            timeout_seconds=min(
                agent.budget.timeout_seconds, request.budget.timeout_seconds
            ),
        )
        data = request.model_dump(mode="python")
        data.update(
            {
                "task_instructions": (
                    f"Agent purpose: {agent.purpose}\n"
                    f"Agent instructions: {agent.instructions}\n"
                    f"Task: {request.task_instructions}"
                ),
                "constraints": tuple(request.constraints)
                + tuple(agent.completion_criteria),
                "budget": budget.model_dump(mode="python"),
            }
        )
        return ReasoningRequest.model_validate(data)

    def execute(
        self,
        agent: AgentDefinition,
        request: ReasoningRequest,
        *,
        run_id: str,
    ) -> ExecutionOutcome:
        recorder = RunRecorder(self.runs_root, run_id, require_new=True)
        original_request = ReasoningRequest.model_validate(
            request.model_dump(mode="python")
        )
        effective_request = self._effective_request(agent, original_request)
        recorder.write_json("request.json", effective_request.model_dump(mode="json"))
        recorder.write_json("agent.json", agent.model_dump(mode="json"))
        unavailable = set(agent.capabilities) - set(self.available_capabilities)
        if unavailable:
            message = f"capabilities not implemented: {', '.join(sorted(unavailable))}"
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
        try:
            result = self.backend.reason(effective_request)
        except Exception as exc:  # backend boundary must always become a terminal record
            message = f"backend raised {type(exc).__name__}: {exc}"
            result = ReasoningResult(
                status=ReasoningStatus.FAILED,
                validation=ValidationReport(valid=False, errors=(message,)),
                backend_name=type(self.backend).__name__,
                errors=(message,),
            )
        try:
            if result.status is ReasoningStatus.SUCCEEDED:
                local_validation = validate_structured_output(
                    result.structured_output, original_request.output_schema
                )
                if not local_validation.valid:
                    result = ReasoningResult(
                        status=ReasoningStatus.FAILED,
                        validation=local_validation,
                        backend_name=result.backend_name,
                        backend_version=result.backend_version,
                        backend_configuration=result.backend_configuration,
                        usage=result.usage,
                        trace=result.trace,
                        errors=local_validation.errors,
                    )
            result_payload = result.model_dump(mode="json")
        except Exception as exc:
            message = f"result validation or serialization failed: {exc}"
            result = ReasoningResult(
                status=ReasoningStatus.FAILED,
                validation=ValidationReport(valid=False, errors=(message,)),
                backend_name=result.backend_name,
                backend_version=result.backend_version,
                backend_configuration={"serialization_failure": True},
                errors=(message,),
            )
            result_payload = result.model_dump(mode="json")
        status = {
            ReasoningStatus.SUCCEEDED: ExecutionStatus.SUCCEEDED,
            ReasoningStatus.FAILED: ExecutionStatus.FAILED,
            ReasoningStatus.BLOCKED: ExecutionStatus.BLOCKED,
        }[result.status]
        recorder.write_json("result.json", result_payload)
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
                "backend_configuration": result.backend_configuration,
                "hikari_version": hikari_version,
                "allowed_tools": list(agent.allowed_tools),
                "execution_budget": effective_request.budget.model_dump(mode="json"),
                "errors": list(result.errors),
            }
        )
        return ExecutionOutcome(
            run_id=run_id,
            status=status,
            result=result,
            errors=result.errors,
        )
