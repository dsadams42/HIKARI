"""Backend-neutral reasoning interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from hikari.core.contracts import ReasoningRequest, ReasoningResult


class ReasoningBackend(ABC):
    """Executes one bounded reasoning request and returns a validated result."""

    @abstractmethod
    def reason(self, request: ReasoningRequest) -> ReasoningResult:
        """Execute ``request`` without changing project or framework state."""

