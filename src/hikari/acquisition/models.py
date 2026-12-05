"""Typed acquisition requests, results, budgets, and audit events."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationInfo, field_validator, model_validator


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


_PublicPhrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
_PublicObjective = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
_PublicAttribute = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")]
_NONPUBLIC_HINT = re.compile(
    r"(?:api[_-]?key|access[_-]?token|authorization|password|passwd|secret|credential)\s*[:=]"
    r"|(?:WGS\s*84\s+bounds|(?:latitude|longitude)\s*[:=])"
    r"|(?<![\w.])[-+]?\d{1,3}\.\d{3,}\s*[,;/]\s*[-+]?\d{1,3}\.\d{3,}(?!\w)",
    re.IGNORECASE,
)


class PublicRetrievalIntent(AcquisitionModel):
    """Caller-reviewed public scientific context, suitable for a retrieval provider."""

    objective: _PublicObjective
    search_intent: _PublicObjective | None = None
    target_entity: _PublicPhrase | None = None
    period: tuple[_PublicPhrase, ...] = Field(default=(), max_length=4)
    required_attributes: tuple[_PublicAttribute, ...] = Field(default=(), max_length=12)
    unresolved_attributes: tuple[_PublicAttribute, ...] = Field(default=(), max_length=12)
    local_terms: tuple[_PublicPhrase, ...] = Field(default=(), max_length=8)
    evidence_locators: tuple[_PublicPhrase, ...] = Field(default=(), max_length=6)
    sections: tuple[_PublicPhrase, ...] = Field(default=(), max_length=6)
    representation: Literal["passage", "page_search", "table", "section", "full_source"] = "passage"

    @model_validator(mode="after")
    def check_public_scope(self) -> PublicRetrievalIntent:
        if not set(self.unresolved_attributes).issubset(self.required_attributes):
            raise ValueError("unresolved attributes must be among the reviewed public attributes")
        phrases = (
            self.objective, self.search_intent, self.target_entity, *self.period,
            *self.local_terms, *self.evidence_locators, *self.sections,
        )
        if any(_NONPUBLIC_HINT.search(phrase) for phrase in phrases if phrase):
            raise ValueError("public retrieval context appears to include credentials or precise coordinates")
        return self


class RetrievalRequest(AcquisitionModel):
    request_id: str = Field(min_length=1, max_length=128)
    uri: str = Field(min_length=1)
    formats: tuple[str, ...] = ("markdown",)
    parameters: dict[str, Any] = Field(default_factory=dict)
    intent: PublicRetrievalIntent | None = None
    targeted_follow_up: bool = False

    @model_validator(mode="after")
    def validate_follow_up(self) -> RetrievalRequest:
        if self.targeted_follow_up and (self.intent is None or not self.intent.unresolved_attributes):
            raise ValueError("targeted follow-up requires reviewed unresolved attributes")
        return self

    def cache_parameters(self) -> dict[str, Any]:
        """Keep the existing cache key for a request without scientific intent."""
        excluded = set() if self.targeted_follow_up else {"targeted_follow_up"}
        return self.model_dump(mode="json", exclude_none=True, exclude=excluded)

    def event_parameters(self) -> dict[str, Any]:
        return {
            key: value for key, value in self.cache_parameters().items()
            if key not in {"request_id", "parameters"}
        }

    @field_validator("parameters")
    @classmethod
    def protect_canonical_fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        reserved = sorted(set(value) & {"url", "formats", "intent"})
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
    "PublicRetrievalIntent",
    "RetrievalRequest",
    "RetrievedArtifact",
    "SearchCandidate",
    "SearchRequest",
    "SearchResponse",
    "SearchTerminologySuggestion",
]
