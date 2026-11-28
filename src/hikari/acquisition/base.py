"""Provider interface, cache, and cumulative acquisition-budget enforcement."""

from __future__ import annotations

import hashlib
import json
import os
from abc import ABC, abstractmethod
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionEvent,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)


class AcquisitionError(RuntimeError):
    pass


class AcquisitionDenied(AcquisitionError):
    pass


class AcquisitionNotFound(AcquisitionError):
    pass


class AcquisitionBudgetExceeded(AcquisitionError):
    pass


class AcquisitionProviderError(AcquisitionError):
    pass


class BudgetTracker:
    def __init__(self, budget: AcquisitionBudget) -> None:
        self.budget = budget
        self.requests = 0
        self.results = 0
        self.bytes = 0
        self._byte_cap: ContextVar[int | None] = ContextVar("acquisition_byte_cap", default=None)

    def begin_request(self) -> None:
        if self.requests >= self.budget.max_requests:
            raise AcquisitionBudgetExceeded("acquisition request budget exhausted")
        self.requests += 1

    def add_results(self, count: int) -> None:
        if self.results + count > self.budget.max_results:
            raise AcquisitionBudgetExceeded("acquisition result budget exhausted")
        self.results += count

    def add_bytes(self, count: int) -> None:
        if count > self.remaining_bytes:
            raise AcquisitionBudgetExceeded("acquisition byte budget exhausted")
        self.bytes += count

    @property
    def remaining_bytes(self) -> int:
        cap = self._byte_cap.get()
        maximum = self.budget.max_bytes if cap is None else min(cap, self.budget.max_bytes)
        return max(0, maximum - self.bytes)

    @contextmanager
    def limit_bytes(self, remaining: int) -> Generator[None]:
        """Apply an additional bound for one caller without replacing provider policy."""
        if remaining < 0:
            raise ValueError("remaining acquisition bytes cannot be negative")
        token = self._byte_cap.set(self.bytes + min(remaining, self.remaining_bytes))
        try:
            yield
        finally:
            self._byte_cap.reset(token)


class AcquisitionCache:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.entries = root / "entries"
        self.entries.mkdir(parents=True, exist_ok=True)
        self.events_path = root / "events.jsonl"

    @staticmethod
    def key(operation: str, payload: dict[str, Any]) -> str:
        material = json.dumps(
            {"operation": operation, "payload": payload},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        return hashlib.sha256(material).hexdigest()

    def get_json(self, key: str) -> dict[str, Any] | None:
        path = self.entries / f"{key}.json"
        if not path.exists():
            return None
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None

    def put_json(self, key: str, value: dict[str, Any]) -> None:
        path = self.entries / f"{key}.json"
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(value, sort_keys=True, ensure_ascii=False), encoding="utf-8"
        )
        os.replace(temporary, path)

    def record(self, event: AcquisitionEvent) -> None:
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(event.model_dump_json() + "\n")

    def events(self) -> tuple[AcquisitionEvent, ...]:
        if not self.events_path.exists():
            return ()
        return tuple(
            AcquisitionEvent.model_validate_json(line)
            for line in self.events_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        )


class AcquisitionProvider(ABC):
    def __init__(self, *, cache_root: Path, budget: AcquisitionBudget) -> None:
        self.cache = AcquisitionCache(cache_root)
        self.budget = BudgetTracker(budget)

    @abstractmethod
    def search(self, request: SearchRequest) -> SearchResponse:
        raise NotImplementedError

    @abstractmethod
    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        raise NotImplementedError


__all__ = [
    "AcquisitionBudgetExceeded",
    "AcquisitionCache",
    "AcquisitionDenied",
    "AcquisitionError",
    "AcquisitionNotFound",
    "AcquisitionProvider",
    "AcquisitionProviderError",
    "BudgetTracker",
]
