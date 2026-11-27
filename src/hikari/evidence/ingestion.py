"""One controlled interface for preserving and parsing local evidence."""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.parsing import ParseResult, parse_evidence
from hikari.evidence.store import ArtifactStore
from hikari.ocr.base import OcrProvider
from hikari.ocr.models import DocumentProcessingRecord, OcrPolicy, OcrRequest


class IngestedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact: SourceArtifact
    parse_result: ParseResult
    original_artifact: SourceArtifact | None = None
    processing_record: DocumentProcessingRecord | None = None


class DocumentIngestor:
    def __init__(self, store: ArtifactStore, *, ocr_provider: OcrProvider | None = None) -> None:
        self.store = store
        self.ocr_provider = ocr_provider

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
        ocr_policy: OcrPolicy | None = None,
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
        parsed = parse_evidence(artifact, content)
        if (
            ocr_policy is None
            or media_type != "application/pdf"
            or parsed.classification.value not in {"image_only", "empty_or_unextractable"}
        ):
            return IngestedDocument(
                artifact=artifact,
                original_artifact=artifact,
                parse_result=parsed,
            )
        if self.ocr_provider is None:
            raise RuntimeError("OCR was requested but no OCR provider is configured")
        availability = self.ocr_provider.availability()
        if not availability.available:
            raise RuntimeError(
                "OCR provider is unavailable: " + ", ".join(availability.missing_dependencies)
            )
        result = self.ocr_provider.process(
            OcrRequest(
                source_artifact_id=artifact.artifact_id,
                content=content,
                languages=ocr_policy.languages,
            ),
            ocr_policy,
        )
        derived = self.store.put_bytes(
            result.content,
            source_uri=f"{source_uri}#ocr",
            artifact_type=artifact_type,
            media_type="application/pdf",
            publisher=publisher,
            language=language,
            metadata={
                "derived_from_artifact_id": artifact.artifact_id,
                "process": "ocr",
                "provider_id": result.provider_id,
            },
        )
        processing = DocumentProcessingRecord(
            processing_id=(
                "document-processing-"
                + hashlib.sha256(
                    f"{artifact.artifact_id}:{derived.artifact_id}".encode("utf-8")
                ).hexdigest()[:20]
            ),
            original_artifact_id=artifact.artifact_id,
            derived_artifact_id=derived.artifact_id,
            provider_id=result.provider_id,
            provider_version=result.provider_version,
            languages=result.languages,
            warnings=result.warnings,
        )
        self.store.record_document_processing(processing)
        return IngestedDocument(
            artifact=derived,
            original_artifact=artifact,
            parse_result=parse_evidence(derived, result.content),
            processing_record=processing,
        )


__all__ = ["DocumentIngestor", "IngestedDocument"]
