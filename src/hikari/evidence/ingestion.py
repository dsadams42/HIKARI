"""One controlled interface for preserving and parsing local evidence."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.parsing import ParseResult, parse_evidence
from hikari.evidence.store import ArtifactStore


class IngestedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: SourceArtifact
    parse_result: ParseResult


class DocumentIngestor:
    def __init__(self, store: ArtifactStore) -> None:
        self.store = store

    def ingest_bytes(
        self,
        content: bytes,
        *,
        source_uri: str,
        artifact_type: ArtifactType,
        media_type: str | None = None,
        publisher: str | None = None,
        language: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> IngestedDocument:
        artifact = self.store.put_bytes(
            content,
            source_uri=source_uri,
            artifact_type=artifact_type,
            media_type=media_type,
            publisher=publisher,
            language=language,
            metadata=metadata,
        )
        return IngestedDocument(
            artifact=artifact,
            parse_result=parse_evidence(artifact, content),
        )


__all__ = ["DocumentIngestor", "IngestedDocument"]
