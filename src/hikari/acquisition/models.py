"""Typed acquisition requests, results, budgets, and audit events."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator


class AcquisitionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AcquisitionMode(str, Enum):
    LOCAL = "local"
    REPLAY = "replay"
    LIVE = "live"


class AcquisitionBudget(AcquisitionModel):
    max_requests: int = Field(gt=0)
    max_results: int = Field(gt=0)
    max_bytes: int = Field(gt=0)


class SearchRequest(AcquisitionModel):
    request_id: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=10, ge=1, le=100)
    source_types: tuple[str, ...] = ("web",)
    parameters: dict[str, Any] = Field(default_factory=dict)
    terminology_seeds: tuple[str, ...] = Field(default=(), max_length=12)
    publisher_domains: tuple[Annotated[str, StringConstraints(max_length=253,
        pattern=r"^(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+$")], ...] = Field(default=(), max_length=16)

    def cache_parameters(self) -> dict[str, Any]:
        """Retain the cache identity of an ordinary search."""
        optional = {"terminology_seeds", "publisher_domains"}
        return self.model_dump(mode="json", exclude={field for field in optional if not getattr(self, field)})

    @field_validator("terminology_seeds")
    @classmethod
    def keep_terminology_seeds_in_query(cls, value: tuple[str, ...], info: ValidationInfo) -> tuple[str, ...]:
        query = " ".join(info.data.get("query", "").casefold().split())
        if any(not term.strip() or len(term) > 160 or " ".join(term.casefold().split()) not in query for term in value):
            raise ValueError("terminology seeds must be bounded phrases from the authorized query")
        return value

    @field_validator("parameters")
    @classmethod
    def protect_canonical_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        reserved = sorted(set(value) & {"query", "limit", "sources"})
        if reserved:
            raise ValueError(
                "provider parameters may not override reserved search fields: "
                + ", ".join(reserved)
            )
        return value


class RetrievalRequest(AcquisitionModel):
    request_id: str = Field(min_length=1, max_length=128)
    uri: str = Field(min_length=1)
    formats: tuple[str, ...] = ("markdown",)
    parameters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def protect_canonical_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        reserved = sorted(set(value) & {"url", "formats"})
        if reserved:
            raise ValueError(
                "provider parameters may not override reserved retrieval fields: "
                + ", ".join(reserved)
            )
        return value


class SearchCandidate(AcquisitionModel):
    uri: str = Field(min_length=1)
    title: str = ""
    snippet: str = ""
    source_category: str = "unknown"
    provider_metadata: dict[str, Any] = Field(default_factory=dict)


class SearchTerminologySuggestion(AcquisitionModel):
    term: str = Field(min_length=1, max_length=100)
    language: str = Field(pattern=r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8}){0,2}$")
    role: str = Field(pattern=r"^(target_concept|target_measurement|document_type|related)$")
    replaces: str = Field(default="", max_length=160)
    source_uri: str = Field(min_length=1, max_length=2048)
    excerpt: str = Field(min_length=1, max_length=300)


class SearchResponse(AcquisitionModel):
    request_id: str
    query: str
    mode: AcquisitionMode
    provider: str
    candidates: tuple[SearchCandidate, ...]
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    terminology_suggestions: tuple[SearchTerminologySuggestion, ...] = Field(default=(), max_length=12)


class RetrievedArtifact(AcquisitionModel):
    request_id: str
    uri: str
    mode: AcquisitionMode
    provider: str
    media_type: str
    content: bytes
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    duplicate_of_uri: str | None = None


class AcquisitionEvent(AcquisitionModel):
    request_id: str
    operation: str
    provider: str
    mode: AcquisitionMode
    request_parameters: dict[str, Any]
    provider_status: str
    cache_hit: bool = False
    result_count: int = Field(default=0, ge=0)
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    provider_metadata: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


__all__ = [
    "AcquisitionBudget",
    "AcquisitionEvent",
    "AcquisitionMode",
    "RetrievalRequest",
    "RetrievedArtifact",
    "SearchCandidate",
    "SearchRequest",
    "SearchResponse",
    "SearchTerminologySuggestion",
]
