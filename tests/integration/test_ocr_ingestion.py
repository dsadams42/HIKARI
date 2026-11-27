from __future__ import annotations

import base64
import io
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from hikari.evidence.ingestion import DocumentIngestor
from hikari.evidence.models import ArtifactType
from hikari.evidence.store import ArtifactStore
from hikari.ocr.models import OcrAvailability, OcrPolicy, OcrRequest, OcrResult


def _image_only_pdf() -> bytes:
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    output = io.BytesIO()
    document = canvas.Canvas(output, pagesize=letter)
    document.drawImage(ImageReader(io.BytesIO(png)), 72, 700, width=20, height=20)
    document.showPage()
    document.save()
    return output.getvalue()


def _text_pdf() -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output, pagesize=letter)
    document.drawString(72, 700, "OCR recovered station S-1 value 12 mg/L.")
    document.showPage()
    document.save()
    return output.getvalue()


class _OcrProvider:
    provider_id = "fixture-ocr"

    def __init__(self) -> None:
        self.calls = 0

    def availability(self) -> OcrAvailability:
        return OcrAvailability(available=True, provider_id=self.provider_id)

    def process(self, request: OcrRequest, policy: OcrPolicy) -> OcrResult:
        self.calls += 1
        return OcrResult(
            source_artifact_id=request.source_artifact_id,
            content=_text_pdf(),
            provider_id=self.provider_id,
            provider_version="1",
            languages=request.languages,
            warnings=("Synthetic OCR output.",),
        )


def test_image_only_pdf_creates_separate_ocr_derived_artifact_and_lineage(
    tmp_path: Path,
) -> None:
    store = ArtifactStore(tmp_path / "store")
    provider = _OcrProvider()
    ingested = DocumentIngestor(store, ocr_provider=provider).ingest_bytes(
        _image_only_pdf(),
        source_uri="synthetic://scan.pdf",
        artifact_type=ArtifactType.DOCUMENT,
        media_type="application/pdf",
        ocr_policy=OcrPolicy(languages=("eng",)),
    )

    assert provider.calls == 1
    assert ingested.original_artifact.artifact_id != ingested.artifact.artifact_id
    assert ingested.artifact.metadata["derived_from_artifact_id"] == ingested.original_artifact.artifact_id
    assert ingested.parse_result.fragments[0].content.startswith("OCR recovered")
    assert ingested.processing_record is not None
    restored = store.get_document_processing(ingested.processing_record.processing_id)
    assert restored.original_artifact_id == ingested.original_artifact.artifact_id
    assert restored.derived_artifact_id == ingested.artifact.artifact_id
