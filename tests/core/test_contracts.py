from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.core.contracts import (
    AgentDefinition,
    ExecutionBudget,
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    TaskDefinition,
    ToolSpec,
    ValidationReport,
)


def test_execution_budget_rejects_non_positive_limits() -> None:
    with pytest.raises(ValidationError):
        ExecutionBudget(max_reasoning_calls=0)


def test_contract_identifiers_are_portable_slugs() -> None:
    with pytest.raises(ValidationError):
        ToolSpec(name="Web Search", description="Search approved sources", input_schema={})


def test_reasoning_request_is_immutable() -> None:
    request = ReasoningRequest(
        request_id="request-001",
        task_instructions="Return one structured observation.",
        output_schema={"type": "object"},
    )

    with pytest.raises(ValidationError):
        request.task_instructions = "mutated"  # type: ignore[misc]


def test_task_cannot_depend_on_itself() -> None:
    with pytest.raises(ValidationError):
        TaskDefinition(
            task_id="task-001",
            objective="Extract a synthetic observation",
            dependencies=["task-001"],
        )


def test_agent_requires_completion_criteria_and_valid_tool_names() -> None:
    with pytest.raises(ValidationError):
        AgentDefinition(
            agent_id="extractor",
            purpose="Extract structured observations",
            instructions="Use only supplied evidence.",
            capabilities=["evidence_extraction"],
            allowed_tools=["Bad Tool"],
            completion_criteria=[],
        )


def test_successful_result_requires_validated_structured_output() -> None:
    with pytest.raises(ValidationError):
        ReasoningResult(
            status=ReasoningStatus.SUCCEEDED,
            validation=ValidationReport(valid=False, errors=["missing value"]),
        )


def test_contracts_export_json_schema() -> None:
    schema = ReasoningRequest.model_json_schema()

    assert schema["title"] == "ReasoningRequest"
    assert {"request_id", "task_instructions", "output_schema"}.issubset(
        schema["properties"]
    )

