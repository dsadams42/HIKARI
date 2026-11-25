from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.core.contracts import AgentDefinition, ReasoningRequest, ToolSpec
from hikari.core.execution import ExecutionEngine, ExecutionStatus
from hikari.core.recording import RunRecorder
from hikari.tools.registry import (
    DuplicateToolError,
    ToolNotAllowedError,
    ToolNotFoundError,
    ToolRegistry,
)


def tool_spec(name: str = "lookup") -> ToolSpec:
    return ToolSpec(
        name=name,
        description="Look up a value",
        input_schema={"type": "object"},
        output_schema={"type": "object"},
    )


def test_registry_rejects_duplicate_unknown_and_disallowed_tools() -> None:
    registry = ToolRegistry()
    registry.register(tool_spec(), lambda payload: {"seen": payload})

    with pytest.raises(DuplicateToolError):
        registry.register(tool_spec(), lambda payload: payload)
    with pytest.raises(ToolNotFoundError):
        registry.invoke("missing", {}, allowed_tools={"missing"})
    with pytest.raises(ToolNotAllowedError):
        registry.invoke("lookup", {}, allowed_tools=set())


def test_recorder_writes_atomic_manifest_and_append_only_events(tmp_path: Path) -> None:
    recorder = RunRecorder(tmp_path, "run-001")
    recorder.write_manifest({"status": "running", "count": 1})
    recorder.write_manifest({"status": "succeeded", "count": 2})
    recorder.append_event("task.started", {"task_id": "task-001"})
    recorder.append_event("task.completed", {"task_id": "task-001"})

    run_dir = tmp_path / "run-001"
    assert json.loads((run_dir / "manifest.json").read_text(encoding="utf-8")) == {
        "count": 2,
        "status": "succeeded",
    }
    events = [
        json.loads(line)
        for line in (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert [event["event_type"] for event in events] == [
        "task.started",
        "task.completed",
    ]
    assert not list(run_dir.glob("*.tmp"))


def test_recorder_rejects_nonportable_run_identifiers(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        RunRecorder(tmp_path, "../outside")


def test_engine_executes_one_bounded_reasoning_task_and_records_it(tmp_path: Path) -> None:
    registry = ToolRegistry()
    registry.register(tool_spec(), lambda payload: payload)
    engine = ExecutionEngine(
        backend=MockReasoningBackend({"value": 7}),
        tools=registry,
        runs_root=tmp_path,
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract a value",
        instructions="Use supplied evidence only.",
        allowed_tools=["lookup"],
        completion_criteria=["A schema-valid value is returned."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract the value.",
        available_tools=[tool_spec()],
        output_schema={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
        },
    )

    outcome = engine.execute(agent, request, run_id="run-001")

    assert outcome.status is ExecutionStatus.SUCCEEDED
    assert outcome.result is not None
    manifest = json.loads(
        (tmp_path / "run-001" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["backend"] == "mock"
    assert manifest["backend_version"] == "deterministic-v1"
    assert manifest["hikari_version"] == "0.1.0"
    assert (tmp_path / "run-001" / "agent.json").is_file()
    assert manifest["status"] == "succeeded"


def test_engine_rejects_unregistered_or_disallowed_request_tools(tmp_path: Path) -> None:
    engine = ExecutionEngine(
        backend=MockReasoningBackend({"value": 7}),
        tools=ToolRegistry(),
        runs_root=tmp_path,
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract a value",
        instructions="Use supplied evidence only.",
        allowed_tools=[],
        completion_criteria=["Return a value."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract the value.",
        available_tools=[tool_spec()],
        output_schema={"type": "object"},
    )

    outcome = engine.execute(agent, request, run_id="run-denied")

    assert outcome.status is ExecutionStatus.BLOCKED
    assert "lookup" in outcome.errors[0]
    assert not (tmp_path / "run-denied" / "result.json").exists()
