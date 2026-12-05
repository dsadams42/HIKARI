"""Provider interface, cache, and cumulative acquisition-budget enforcement."""

from __future__ import annotations

import hashlib
import json
import os
from abc import ABC, abstractmethod
from collections.abc import Callable, Generator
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
        self._caps: ContextVar[dict[str, int]] = ContextVar("acquisition_caps", default={})
        self._usage_callback: ContextVar[Callable[[str, int], None] | None] = ContextVar(
            "acquisition_usage_callback", default=None
        )

    def begin_request(self, operation: str = "request") -> None:
        if self.remaining_requests == 0:
            raise AcquisitionBudgetExceeded("acquisition request budget exhausted")
        self._record(operation, 1)
        self.requests += 1

    def add_results(self, count: int) -> None:
        if count > self.remaining_results:
            raise AcquisitionBudgetExceeded("acquisition result budget exhausted")
        self._record("results", count)
        self.results += count

    def add_bytes(self, count: int) -> None:
        if count > self.remaining_bytes:
            raise AcquisitionBudgetExceeded("acquisition byte budget exhausted")
        self._record("bytes", count)
        self.bytes += count

    def _record(self, metric: str, count: int) -> None:
        if count < 0:
            raise ValueError("acquisition usage cannot be negative")
        callback = self._usage_callback.get()
        if callback is not None and count:
            callback(metric, count)

    def _remaining(self, name: str) -> int:
        capacity = getattr(self.budget, f"max_{name}")
        maximum = min(capacity, self._caps.get().get(name, capacity))
        return max(0, maximum - getattr(self, name))

    @property
    def remaining_requests(self) -> int:
        return self._remaining("requests")

    @property
    def remaining_results(self) -> int:
        return self._remaining("results")

    @property
    def remaining_bytes(self) -> int:
        return self._remaining("bytes")

    @contextmanager
    def limit_bytes(self, remaining: int) -> Generator[None]:
        """Apply an additional bound for one caller without replacing provider policy."""
        with self.limit(bytes_=remaining):
            yield

    @contextmanager
    def limit(
        self, *, requests: int | None = None, results: int | None = None,
        bytes_: int | None = None, on_usage: Callable[[str, int], None] | None = None,
    ) -> Generator[None]:
        """Apply the caller's remaining allowance and record debits before work."""
        caps = self._caps.get().copy()
        for name, allowance in (("requests", requests), ("results", results), ("bytes", bytes_)):
            if allowance is None:
                continue
            if allowance < 0:
                raise ValueError(f"remaining acquisition {name} cannot be negative")
            caps[name] = getattr(self, name) + min(allowance, self._remaining(name))
        token = self._caps.set(caps)
        callback_token = self._usage_callback.set(on_usage or self._usage_callback.get())
        try:
            yield
        finally:
            self._usage_callback.reset(callback_token)
            self._caps.reset(token)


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
    evidence_route: str | None = None
    supports_targeted_retrieval = False

    def __init__(self, *, cache_root: Path, budget: AcquisitionBudget | BudgetTracker) -> None:
        self.cache = AcquisitionCache(cache_root)
        self.budget = budget if isinstance(budget, BudgetTracker) else BudgetTracker(budget)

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
