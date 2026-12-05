"""Bounded reasoning executor shared by comparative scientific treatments."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningStatus
from hikari.evaluation.treatments import TreatmentOutput


class ReasoningTreatmentExecutor:
    def __init__(self, backend: ReasoningBackend) -> None:
        self.backend = backend

    def __call__(self, context: dict[str, object]) -> TreatmentOutput:
        budget_value = context.get("budget", {})
        if not isinstance(budget_value, dict):
            raise ValueError("treatment budget must be an object")
        record_schema = context.get("output_schema")
        if not isinstance(record_schema, dict):
            raise ValueError("treatment output schema must be an object")
        serialized = json.dumps(context, sort_keys=True, default=str)
        request = ReasoningRequest(
            request_id="treatment-" + hashlib.sha256(serialized.encode()).hexdigest()[:16],
            task_instructions=(
                "Produce scientific records using only the supplied treatment context. "
                "Preserve evidence fragment identifiers on supported records. Abstain "
                "when evidence is missing, ambiguous, or contradictory. Do not infer or "
                "access evaluator reference outputs. When the task supplies "
                "abstention_key_fields, every abstention key must contain exactly those "
                "field values in the declared order."
            ),
            output_schema={
                "type": "object",
                "properties": {
                    "records": {"type": "array", "items": record_schema},
                    "abstention_keys": {
                        "type": "array",
                        "items": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                },
                "required": ["records", "abstention_keys"],
                "additionalProperties": False,
            },
            context={
                key: value
                for key, value in context.items()
                if key not in {"output_schema", "budget"}
            },
            constraints=(
                "No tools or filesystem access are available.",
                "Every supported record must cite supplied evidence fragment identifiers.",
                "Plausibility is not evidence.",
            ),
            budget=ExecutionBudget(
                max_reasoning_calls=int(budget_value.get("max_reasoning_calls", 1)),
                max_tool_calls=int(budget_value.get("max_tool_calls", 0)),
                max_retries=0,
                timeout_seconds=float(budget_value.get("timeout_seconds", 180)),
            ),
        )
        started = time.monotonic()
        result = self.backend.reason(request)
        runtime = time.monotonic() - started
        reasoning_calls = result.usage.reasoning_calls if result.usage is not None else 1
        if result.status is not ReasoningStatus.SUCCEEDED or result.structured_output is None:
            return TreatmentOutput(
                records=(),
                abstention_keys=(),
                reasoning_calls=reasoning_calls,
                tool_calls=0,
                runtime_seconds=runtime,
                failures=result.errors or (result.status.value,),
            )
        records_value = result.structured_output.get("records", [])
        abstentions_value = result.structured_output.get("abstention_keys", [])
        if not isinstance(records_value, list) or not isinstance(abstentions_value, list):
            raise ValueError("reasoning treatment returned invalid records or abstentions")
        records: list[dict[str, Any]] = []
        for record in records_value:
            if not isinstance(record, dict):
                raise ValueError("reasoning treatment returned a non-object record")
            records.append(record)
        abstentions: list[tuple[Any, ...]] = []
        for key in abstentions_value:
            if not isinstance(key, list):
                raise ValueError("reasoning treatment returned an invalid abstention key")
            abstentions.append(tuple(key))
        return TreatmentOutput(
            records=tuple(records),
            abstention_keys=tuple(abstentions),
            reasoning_calls=reasoning_calls,
            tool_calls=0,
            runtime_seconds=runtime,
        )


__all__ = ["ReasoningTreatmentExecutor"]
