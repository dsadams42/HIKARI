"""Provider protocol for optional OCR engines."""

from __future__ import annotations

from typing import Protocol

from hikari.ocr.models import OcrAvailability, OcrPolicy, OcrRequest, OcrResult


class OcrProvider(Protocol):
    provider_id: str

    def availability(self) -> OcrAvailability: ...

    def process(self, request: OcrRequest, policy: OcrPolicy) -> OcrResult: ...


__all__ = ["OcrProvider"]
