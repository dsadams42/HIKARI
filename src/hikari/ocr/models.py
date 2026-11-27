"""Contracts for optional, auditable OCR processing."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field


class OcrModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OcrPolicy(OcrModel):
    languages: tuple[str, ...] = ("eng",)
    max_input_bytes: int = Field(default=100_000_000, gt=0)
    max_output_bytes: int = Field(default=200_000_000, gt=0)
    skip_existing_text: bool = True


class OcrAvailability(OcrModel):
    available: bool
    provider_id: str
    provider_version: str | None = None
    missing_dependencies: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()


class OcrRequest(OcrModel):
    source_artifact_id: str
    content: bytes
    languages: tuple[str, ...] = ("eng",)


class OcrResult(OcrModel):
    source_artifact_id: str
    content: bytes
    provider_id: str
    provider_version: str
    languages: tuple[str, ...]
    warnings: tuple[str, ...] = ()


class DocumentProcessingRecord(OcrModel):
    processing_id: str
    original_artifact_id: str
    derived_artifact_id: str
    process_type: str = "ocr"
    provider_id: str
    provider_version: str
    languages: tuple[str, ...]
    warnings: tuple[str, ...] = ()
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


__all__ = [
    "DocumentProcessingRecord",
    "OcrAvailability",
    "OcrPolicy",
    "OcrRequest",
    "OcrResult",
]
