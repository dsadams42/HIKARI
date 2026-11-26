"""Registry of application-owned workflow operation handlers."""

from __future__ import annotations

from collections.abc import Callable

from hikari.workflow.models import OperationContext, OperationResult


OperationHandler = Callable[[OperationContext, dict[str, object]], OperationResult]


class OperationRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, OperationHandler] = {}

    def register(self, capability_id: str, handler: OperationHandler) -> None:
        if capability_id in self._handlers:
            raise ValueError(f"operation handler already registered: {capability_id}")
        self._handlers[capability_id] = handler

    def resolve(self, capability_id: str) -> OperationHandler:
        try:
            return self._handlers[capability_id]
        except KeyError as exc:
            raise KeyError(f"no operation handler registered: {capability_id}") from exc


__all__ = ["OperationHandler", "OperationRegistry"]
