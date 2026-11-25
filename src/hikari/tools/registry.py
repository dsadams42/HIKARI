"""Least-privilege registry for deterministic and external tools."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from hikari.backends.validation import validate_structured_output
from hikari.core.contracts import ToolSpec


ToolCallable = Callable[[dict[str, Any]], Mapping[str, Any]]


class ToolRegistryError(RuntimeError):
    """Base registry error."""


class DuplicateToolError(ToolRegistryError):
    """Raised when a name is registered more than once."""


class ToolNotFoundError(ToolRegistryError):
    """Raised when a requested tool has not been registered."""


class ToolNotAllowedError(ToolRegistryError):
    """Raised when the active agent did not receive tool permission."""


class ToolValidationError(ToolRegistryError):
    """Raised when a tool input or output violates its contract."""


@dataclass(frozen=True)
class RegisteredTool:
    spec: ToolSpec
    function: ToolCallable


class ToolRegistry:
    """Maps declarative tool contracts to explicitly allowed callables."""

    def __init__(self) -> None:
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, spec: ToolSpec, function: ToolCallable) -> None:
        if spec.name in self._tools:
            raise DuplicateToolError(f"tool already registered: {spec.name}")
        self._tools[spec.name] = RegisteredTool(spec=spec, function=function)

    def get(self, name: str) -> RegisteredTool:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolNotFoundError(f"unknown tool: {name}") from exc

    def invoke(
        self,
        name: str,
        payload: dict[str, Any],
        *,
        allowed_tools: set[str],
    ) -> dict[str, Any]:
        tool = self.get(name)
        if name not in allowed_tools:
            raise ToolNotAllowedError(f"tool not allowed: {name}")
        input_validation = validate_structured_output(payload, tool.spec.input_schema)
        if not input_validation.valid:
            raise ToolValidationError("; ".join(input_validation.errors))
        output = dict(tool.function(payload))
        if tool.spec.output_schema is not None:
            output_validation = validate_structured_output(
                output, tool.spec.output_schema
            )
            if not output_validation.valid:
                raise ToolValidationError("; ".join(output_validation.errors))
        return output

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._tools))

