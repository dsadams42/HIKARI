"""Deterministic backend for offline tests and reproducible experiments."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from hikari.backends.base import ReasoningBackend
from hikari.backends.validation import validate_structured_output
from hikari.core.contracts import (
    ReasoningRequest,
    ReasoningResult,
    ReasoningStatus,
    ReasoningUsage,
    TraceEvent,
)


MockResponse = Mapping[str, Any] | Callable[[ReasoningRequest], Mapping[str, Any]]


class MockReasoningBackend(ReasoningBackend):
    """Returns a configured payload through the production validation path."""

    def __init__(self, response: MockResponse) -> None:
        self._response = response

    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        output_schema = deepcopy(request.output_schema)
        if isinstance(self._response, Mapping):
            raw = self._response
        else:
            raw = self._response(request)
        output = deepcopy({key: value for key, value in raw.items()})
        validation = validate_structured_output(output, output_schema)
        trace = (
            TraceEvent(
                event_type="mock.response",
                payload={"request_id": request.request_id},
            ),
        )
        if not validation.valid:
            return ReasoningResult(
                status=ReasoningStatus.FAILED,
                structured_output=output if request.context.get("retain_rejected_proposal") is True else None,
                validation=validation,
                backend_name="mock",
                backend_version="deterministic-v1",
                backend_configuration={"deterministic": True},
                usage=ReasoningUsage(reasoning_calls=1),
                trace=trace,
                errors=validation.errors,
            )
        return ReasoningResult(
            status=ReasoningStatus.SUCCEEDED,
            structured_output=output,
            validation=validation,
            backend_name="mock",
            backend_version="deterministic-v1",
            backend_configuration={"deterministic": True},
            usage=ReasoningUsage(reasoning_calls=1),
            trace=trace,
        )
