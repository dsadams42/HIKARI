"""Portable historical source packets for project demonstrations."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN


class HistoricalSourceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceFidelity(StrEnum):
    ORIGINAL_BYTES = "original_bytes"
    NORMALIZED_SOURCE = "normalized_source"
    MODEL_MEDIATED_PROVISIONAL = "model_mediated_provisional"


class HistoricalSourceStatus(StrEnum):
    CITED = "cited"
    ARCHIVED = "archived"
    RETRIEVAL_FAILED = "retrieval_failed"
    HUMAN_REVIEW_REQUIRED = "human_review_required"


class HistoricalClaimReviewStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    VERIFIED_IN_SNAPSHOT = "verified_in_snapshot"
    NOT_LOCATED = "not_located"
    RETRIEVAL_FAILED = "retrieval_failed"
    HUMAN_REVIEW_REQUIRED = "human_review_required"


def require_public_http_uri(uri: str) -> str:
    parsed = urlparse(uri)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("historical source requires a public HTTP(S) URI")
    hostname = parsed.hostname.casefold()
    if hostname == "localhost" or hostname.endswith(".local"):
        raise ValueError("historical source requires a public HTTP(S) URI")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return uri
    if not address.is_global:
        raise ValueError("historical source requires a public HTTP(S) URI")
    return uri


def safe_snapshot_path(value: str) -> str:
    if "\\" in value:
        raise ValueError("snapshot_path must be a safe relative path")
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError("snapshot_path must be a safe relative path")
    return path.as_posix()


class HistoricalSource(HistoricalSourceModel):
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    cited_uri: str = Field(min_length=1, max_length=4096)
    canonical_uri: str | None = Field(default=None, min_length=1, max_length=4096)
    snapshot_path: str | None = None
    content_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    media_type: str | None = Field(default=None, min_length=1, max_length=255)
    retrieved_at: datetime | None = None
    provider: str = Field(min_length=1, max_length=100)
    language: str | None = Field(default=None, min_length=2, max_length=35)
    fidelity: SourceFidelity
    status: HistoricalSourceStatus
    artifact_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("cited_uri", "canonical_uri")
    @classmethod
    def validate_public_uri(cls, value: str | None) -> str | None:
        return require_public_http_uri(value) if value is not None else None

    @field_validator("snapshot_path")
    @classmethod
    def validate_snapshot_path(cls, value: str | None) -> str | None:
        return safe_snapshot_path(value) if value is not None else None

    @model_validator(mode="after")
    def snapshot_hash_is_complete(self) -> HistoricalSource:
        if (self.snapshot_path is None) != (self.content_hash is None):
            raise ValueError("snapshot_path and content_hash must be supplied together")
        return self


class HistoricalClaimLink(HistoricalSourceModel):
    claim_id: str = Field(pattern=IDENTIFIER_PATTERN)
    observation_id: str = Field(min_length=1, max_length=300)
    field_name: str = Field(min_length=1, max_length=300)
    reported_value: Any = None
    unit: str | None = Field(default=None, max_length=300)
    supporting_quote: str | None = Field(default=None, max_length=8000)
    excerpt: str | None = Field(default=None, max_length=16000)
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    quote_located: bool | None = None
    review_status: HistoricalClaimReviewStatus = HistoricalClaimReviewStatus.UNREVIEWED
    metadata: dict[str, Any] = Field(default_factory=dict)


class HistoricalSourcePacket(HistoricalSourceModel):
    schema_version: int = Field(default=1, ge=1, le=1)
    sources: tuple[HistoricalSource, ...] = ()
    claims: tuple[HistoricalClaimLink, ...] = ()

    @model_validator(mode="after")
    def references_are_complete(self) -> HistoricalSourcePacket:
        source_ids = [item.source_id for item in self.sources]
        claim_ids = [item.claim_id for item in self.claims]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("source IDs must be unique")
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("claim IDs must be unique")
        unknown = sorted({item.source_id for item in self.claims} - set(source_ids))
        if unknown:
            raise ValueError("claim references unknown source IDs: " + ", ".join(unknown))
        return self


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"source packet JSON cannot be read: {path.name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"source packet JSON root must be an object: {path.name}")
    return value


def _snapshot_file(evidence: Path, relative: str) -> Path:
    target = (evidence / relative).resolve()
    root = evidence.resolve()
    if not target.is_relative_to(root):
        raise ValueError("snapshot_path must be a safe relative path")
    return target


def load_source_packet(folder: Path) -> HistoricalSourcePacket | None:
    evidence = folder / "evidence"
    manifest_path = evidence / "source-manifest.json"
    index_path = evidence / "source-evidence-index.json"
    if not manifest_path.exists() and not index_path.exists():
        return None
    if not manifest_path.is_file():
        raise ValueError("source-manifest.json is required when a source evidence index exists")
    manifest = _read_object(manifest_path)
    index = _read_object(index_path) if index_path.is_file() else {"schema_version": 1, "claims": []}
    packet = HistoricalSourcePacket.model_validate(
        {
            "schema_version": manifest.get("schema_version", 1),
            "sources": manifest.get("sources", []),
            "claims": index.get("claims", []),
        }
    )
    for source in packet.sources:
        if source.snapshot_path is None:
            continue
        path = _snapshot_file(evidence, source.snapshot_path)
        if not path.is_file():
            raise ValueError(f"source snapshot does not exist: {source.snapshot_path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != source.content_hash:
            raise ValueError(f"source snapshot content hash mismatch: {source.source_id}")
    return packet


def source_snapshot_path(folder: Path, source: HistoricalSource) -> Path:
    if source.snapshot_path is None:
        raise ValueError(f"source has no local snapshot: {source.source_id}")
    return _snapshot_file(folder / "evidence", source.snapshot_path)


__all__ = [
    "HistoricalClaimLink",
    "HistoricalClaimReviewStatus",
    "HistoricalSource",
    "HistoricalSourcePacket",
    "HistoricalSourceStatus",
    "SourceFidelity",
    "load_source_packet",
    "require_public_http_uri",
    "safe_snapshot_path",
    "source_snapshot_path",
]
