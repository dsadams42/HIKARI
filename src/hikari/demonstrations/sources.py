"""Portable historical source packets for project demonstrations."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from datetime import datetime
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, Self
from urllib.parse import parse_qsl, urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.core.redaction import is_sensitive_key, redact_text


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


class EvidenceRelationshipStatus(StrEnum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    AMBIGUOUS = "ambiguous"
    UNSUPPORTED = "unsupported"


class EvidenceVerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REJECTED = "rejected"


def require_public_http_uri(uri: str) -> str:
    parsed = urlparse(uri)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("historical source requires a public HTTP(S) URI")
    if (parsed.username is not None or redact_text(uri) != uri
            or any(is_sensitive_key(key) for key, _ in parse_qsl(parsed.query))):
        raise ValueError("historical source URL must not contain credentials")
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


class HistoricalCandidateClaim(HistoricalSourceModel):
    claim_id: str = Field(pattern=IDENTIFIER_PATTERN)
    observation_id: str = Field(min_length=1, max_length=300)
    row_index: int = Field(ge=0)
    field_name: str = Field(min_length=1, max_length=300)
    reported_value: Any = None
    unit: str | None = Field(default=None, max_length=300)
    value_type: str | None = Field(default=None, min_length=1, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)


class HistoricalCitationScope(HistoricalSourceModel):
    scope_id: str = Field(pattern=IDENTIFIER_PATTERN)
    observation_id: str = Field(min_length=1, max_length=300)
    claim_ids: tuple[str, ...] = Field(min_length=1)
    source_ids: tuple[str, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def references_are_unique(self) -> Self:
        if len(self.claim_ids) != len(set(self.claim_ids)):
            raise ValueError("citation scope claim IDs must be unique")
        if len(self.source_ids) != len(set(self.source_ids)):
            raise ValueError("citation scope source IDs must be unique")
        return self


class HistoricalEvidenceLink(HistoricalSourceModel):
    link_id: str = Field(pattern=IDENTIFIER_PATTERN)
    claim_id: str = Field(pattern=IDENTIFIER_PATTERN)
    source_id: str = Field(pattern=IDENTIFIER_PATTERN)
    segment_id: str | None = Field(default=None, pattern=IDENTIFIER_PATTERN)
    supporting_quote: str | None = Field(default=None, max_length=8000)
    excerpt: str | None = Field(default=None, max_length=16000)
    relationship_status: EvidenceRelationshipStatus
    verification_status: EvidenceVerificationStatus = EvidenceVerificationStatus.UNVERIFIED
    character_start: int | None = Field(default=None, ge=0)
    character_end: int | None = Field(default=None, ge=0)
    value_match: bool | None = None
    unit_match: bool | None = None
    provider: str | None = Field(default=None, min_length=1, max_length=100)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def verified_links_are_complete(self) -> Self:
        if (self.character_start is None) != (self.character_end is None):
            raise ValueError("character_start and character_end must be supplied together")
        if (
            self.character_start is not None
            and self.character_end is not None
            and self.character_end < self.character_start
        ):
            raise ValueError("character_end must not precede character_start")
        if self.verification_status is EvidenceVerificationStatus.VERIFIED:
            if not self.supporting_quote or not self.supporting_quote.strip():
                raise ValueError("verified evidence link requires a supporting quote")
            if self.segment_id is None:
                raise ValueError("verified evidence link requires a segment ID")
            if self.character_start is None:
                raise ValueError("verified evidence link requires character offsets")
            if self.relationship_status not in {
                EvidenceRelationshipStatus.SUPPORTED,
                EvidenceRelationshipStatus.PARTIALLY_SUPPORTED,
            }:
                raise ValueError("verified evidence link must support the claim")
        return self


class HistoricalSourcePacket(HistoricalSourceModel):
    schema_version: int = Field(default=2, ge=2, le=2)
    sources: tuple[HistoricalSource, ...] = ()
    claims: tuple[HistoricalCandidateClaim, ...] = ()
    citation_scopes: tuple[HistoricalCitationScope, ...] = ()
    evidence_links: tuple[HistoricalEvidenceLink, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def schema_v2_is_required(cls, value: Any) -> Any:
        if isinstance(value, dict) and value.get("schema_version", 2) != 2:
            raise ValueError("historical source packet schema changed; regenerate schema version 2")
        return value

    @model_validator(mode="after")
    def references_are_complete(self) -> Self:
        source_ids = [item.source_id for item in self.sources]
        claim_ids = [item.claim_id for item in self.claims]
        scope_ids = [item.scope_id for item in self.citation_scopes]
        link_ids = [item.link_id for item in self.evidence_links]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("source IDs must be unique")
        if len(claim_ids) != len(set(claim_ids)):
            raise ValueError("claim IDs must be unique")
        if len(scope_ids) != len(set(scope_ids)):
            raise ValueError("citation scope IDs must be unique")
        if len(link_ids) != len(set(link_ids)):
            raise ValueError("link IDs must be unique")
        known_sources = set(source_ids)
        known_claims = set(claim_ids)
        for scope in self.citation_scopes:
            unknown_claims = sorted(set(scope.claim_ids) - known_claims)
            if unknown_claims:
                raise ValueError(
                    "citation scope references unknown claim IDs: "
                    + ", ".join(unknown_claims)
                )
            unknown_sources = sorted(set(scope.source_ids) - known_sources)
            if unknown_sources:
                raise ValueError(
                    "citation scope references unknown source IDs: "
                    + ", ".join(unknown_sources)
                )
        allowed_pairs = {
            (claim_id, source_id)
            for scope in self.citation_scopes
            for claim_id in scope.claim_ids
            for source_id in scope.source_ids
        }
        for link in self.evidence_links:
            if link.claim_id not in known_claims:
                raise ValueError(f"evidence link references unknown claim: {link.claim_id}")
            if link.source_id not in known_sources:
                raise ValueError(f"evidence link references unknown source: {link.source_id}")
            if (link.claim_id, link.source_id) not in allowed_pairs:
                raise ValueError("evidence link falls outside the claim's citation scope")
        return self


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"source packet JSON cannot be read: {path.name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"source packet JSON root must be an object: {path.name}")  # noqa: TRY004 - malformed packet
    return value


def _snapshot_file(evidence: Path, relative: str) -> Path:
    target = (evidence / relative).resolve()
    root = evidence.resolve()
    if not target.is_relative_to(root):
        raise ValueError("snapshot_path must be a safe relative path")
    return target


def source_snapshot_text(source: HistoricalSource, content: bytes) -> str | None:
    media_type = (source.media_type or "").split(";", 1)[0].lower()
    if media_type and not (media_type.startswith("text/") or media_type == "application/json"):
        return None
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return None if "\0" in text else text


def load_source_packet(folder: Path) -> HistoricalSourcePacket | None:
    evidence = folder / "evidence"
    manifest_path = evidence / "source-manifest.json"
    index_path = evidence / "source-evidence-index.json"
    if not manifest_path.exists() and not index_path.exists():
        return None
    if not manifest_path.is_file():
        raise ValueError("source-manifest.json is required when a source evidence index exists")
    manifest = _read_object(manifest_path)
    index = (
        _read_object(index_path)
        if index_path.is_file()
        else {
            "schema_version": 2,
            "claims": [],
            "citation_scopes": [],
            "evidence_links": [],
        }
    )
    packet = HistoricalSourcePacket.model_validate(
        {
            "schema_version": manifest.get("schema_version", 2),
            "sources": manifest.get("sources", []),
            "claims": index.get("claims", []),
            "citation_scopes": index.get("citation_scopes", []),
            "evidence_links": index.get("evidence_links", []),
        }
    )
    snapshots: dict[str, str | None] = {}
    verified = {
        link.source_id for link in packet.evidence_links
        if link.verification_status is EvidenceVerificationStatus.VERIFIED
    }
    for source in packet.sources:
        if source.snapshot_path is None:
            continue
        path = _snapshot_file(evidence, source.snapshot_path)
        if not path.is_file():
            raise ValueError(f"source snapshot does not exist: {source.snapshot_path}")
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != source.content_hash:
            raise ValueError(f"source snapshot content hash mismatch: {source.source_id}")
        if source.source_id in verified:
            snapshots[source.source_id] = source_snapshot_text(source, content)
    for link in packet.evidence_links:
        if link.verification_status is not EvidenceVerificationStatus.VERIFIED:
            continue
        snapshot = snapshots.get(link.source_id)
        if (snapshot is None or link.character_start is None or link.character_end is None
                or snapshot[link.character_start:link.character_end] != link.supporting_quote):
            raise ValueError(f"verified quote does not match its source snapshot: {link.link_id}")
        if link.excerpt is not None and link.excerpt not in snapshot:
            raise ValueError(f"verified excerpt does not match its source snapshot: {link.link_id}")
    return packet


def source_snapshot_path(folder: Path, source: HistoricalSource) -> Path:
    if source.snapshot_path is None:
        raise ValueError(f"source has no local snapshot: {source.source_id}")
    return _snapshot_file(folder / "evidence", source.snapshot_path)


__all__ = [
    "EvidenceRelationshipStatus",
    "EvidenceVerificationStatus",
    "HistoricalCandidateClaim",
    "HistoricalCitationScope",
    "HistoricalClaimReviewStatus",
    "HistoricalEvidenceLink",
    "HistoricalSource",
    "HistoricalSourcePacket",
    "HistoricalSourceStatus",
    "SourceFidelity",
    "load_source_packet",
    "require_public_http_uri",
    "safe_snapshot_path",
    "source_snapshot_path",
]
