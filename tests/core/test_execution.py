from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.backends.mock import MockReasoningBackend
from hikari.backends.base import ReasoningBackend
from hikari.backends.validation import validate_structured_output
from hikari.core.contracts import (
    AgentDefinition,
    ExecutionBudget,
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    ToolSpec,
    ValidationReport,
)
from hikari.core.execution import ExecutionEngine, ExecutionStatus
from hikari.core.recording import RunCollisionError, RunRecorder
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


def test_engine_turns_backend_exception_into_terminal_failed_run(tmp_path: Path) -> None:
    class ExplodingBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            raise RuntimeError("synthetic backend failure")

    engine = ExecutionEngine(
        backend=ExplodingBackend(), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        capabilities=["evidence_extraction"],
        completion_criteria=["Return output."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        output_schema={"type": "object"},
    )

    outcome = engine.execute(agent, request, run_id="run-exception")

    assert outcome.status is ExecutionStatus.FAILED
    manifest = json.loads(
        (tmp_path / "run-exception" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["status"] == "failed"
    assert (tmp_path / "run-exception" / "request.json").is_file()
    assert "synthetic backend failure" in manifest["errors"][0]


def test_engine_rejects_reusing_a_run_identifier(tmp_path: Path) -> None:
    engine = ExecutionEngine(
        backend=MockReasoningBackend({}), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        completion_criteria=["Return output."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        output_schema={"type": "object"},
    )
    engine.execute(agent, request, run_id="unique-run")

    with pytest.raises(RunCollisionError):
        engine.execute(agent, request, run_id="unique-run")


def test_engine_defensively_revalidates_against_original_request(tmp_path: Path) -> None:
    class MutatingBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            request.output_schema.clear()
            request.context["injected"] = True
            return ReasoningResult(
                status=ReasoningStatus.SUCCEEDED,
                structured_output={"value": "not-an-integer"},
                validation=ValidationReport(valid=True),
                backend_name="mutating-test-double",
            )

    engine = ExecutionEngine(
        backend=MutatingBackend(), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        completion_criteria=["Return output."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        context={"original": True},
        output_schema={
            "type": "object",
            "properties": {"value": {"type": "integer"}},
            "required": ["value"],
        },
    )

    outcome = engine.execute(agent, request, run_id="mutation-run")

    assert outcome.status is ExecutionStatus.FAILED
    recorded = json.loads(
        (tmp_path / "mutation-run" / "request.json").read_text(encoding="utf-8")
    )
    assert recorded["context"] == {"original": True}
    assert recorded["output_schema"]["properties"]["value"]["type"] == "integer"


def test_engine_applies_agent_instructions_criteria_capabilities_and_budget(
    tmp_path: Path,
) -> None:
    captured: list[ReasoningRequest] = []

    class CapturingBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            captured.append(request)
            output = {"value": 7}
            return ReasoningResult(
                status=ReasoningStatus.SUCCEEDED,
                structured_output=output,
                validation=validate_structured_output(output, request.output_schema),
                backend_name="capture",
            )

    engine = ExecutionEngine(
        backend=CapturingBackend(),
        tools=ToolRegistry(),
        runs_root=tmp_path,
        available_capabilities={"evidence_extraction"},
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract a value",
        instructions="Never infer missing values.",
        capabilities=["evidence_extraction"],
        completion_criteria=["Return one cited value."],
        budget=ExecutionBudget(timeout_seconds=10),
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Process the fragment.",
        output_schema={"type": "object"},
        budget=ExecutionBudget(timeout_seconds=90),
    )

    outcome = engine.execute(agent, request, run_id="policy-run")

    assert outcome.status is ExecutionStatus.SUCCEEDED
    assert "Never infer missing values." in captured[0].task_instructions
    assert "Return one cited value." in captured[0].constraints
    assert captured[0].budget.timeout_seconds == 10


def test_engine_preserves_backend_blocked_status(tmp_path: Path) -> None:
    class BlockedBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            return ReasoningResult(
                status=ReasoningStatus.BLOCKED,
                validation=ValidationReport(valid=False, errors=("policy block",)),
                backend_name="blocked",
                errors=("policy block",),
            )

    engine = ExecutionEngine(
        backend=BlockedBackend(), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        completion_criteria=["Return output."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        output_schema={"type": "object"},
    )

    outcome = engine.execute(agent, request, run_id="blocked-run")

    assert outcome.status is ExecutionStatus.BLOCKED


@pytest.mark.parametrize("capability", ["entity_resolution", "scientific_validation"])
def test_engine_blocks_known_but_unimplemented_capability(
    tmp_path: Path, capability: str
) -> None:
    engine = ExecutionEngine(
        backend=MockReasoningBackend({}), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="resolver",
        purpose="Resolve entities",
        instructions="Resolve only with supplied identifiers.",
        capabilities=[capability],
        completion_criteria=["Return a resolution."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Resolve.",
        output_schema={"type": "object"},
    )

    outcome = engine.execute(
        agent, request, run_id=f"capability-block-{capability.replace('_', '-')}"
    )

    assert outcome.status is ExecutionStatus.BLOCKED
    assert capability in outcome.errors[0]


def test_engine_finishes_run_when_result_cannot_be_serialized(tmp_path: Path) -> None:
    class NonSerializableBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            return ReasoningResult(
                status=ReasoningStatus.SUCCEEDED,
                structured_output={"value": object()},
                validation=ValidationReport(valid=True),
                backend_name="nonserializable",
                backend_configuration={"nonserializable": object()},
            )

    engine = ExecutionEngine(
        backend=NonSerializableBackend(), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        completion_criteria=["Return output."],
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        output_schema={"type": "object"},
    )

    outcome = engine.execute(agent, request, run_id="serialization-failure")

    assert outcome.status is ExecutionStatus.FAILED
    manifest = json.loads(
        (tmp_path / "serialization-failure" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["status"] == "failed"
    assert "serialization" in manifest["errors"][0].lower()


def test_manifest_records_effective_intersected_budget(tmp_path: Path) -> None:
    engine = ExecutionEngine(
        backend=MockReasoningBackend({}), tools=ToolRegistry(), runs_root=tmp_path
    )
    agent = AgentDefinition(
        agent_id="extractor",
        purpose="Extract",
        instructions="Use evidence.",
        completion_criteria=["Return output."],
        budget=ExecutionBudget(timeout_seconds=5),
    )
    request = ReasoningRequest(
        request_id="reason-001",
        task_instructions="Extract.",
        output_schema={"type": "object"},
        budget=ExecutionBudget(timeout_seconds=90),
    )

    engine.execute(agent, request, run_id="effective-budget")

    manifest = json.loads(
        (tmp_path / "effective-budget" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["execution_budget"]["timeout_seconds"] == 5
