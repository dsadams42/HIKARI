from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from hikari.evidence.models import ArtifactType, ReviewState
from hikari.evidence.ingestion import DocumentIngestor
from hikari.evidence.parsing import (
    DocumentClassification,
    EvidenceParseError,
    parse_evidence,
)
from hikari.evidence.store import ArtifactStore


def _artifact(tmp_path: Path, content: bytes, media_type: str):
    return ArtifactStore(tmp_path / "store").put_bytes(
        content,
        source_uri="synthetic://controlled-evidence",
        artifact_type=ArtifactType.DOCUMENT,
        media_type=media_type,
    )


@pytest.mark.parametrize(
    ("media_type", "content", "expected", "location_field"),
    [
        ("text/plain", b"Heading\nTemperature is 12 C.\n", "Temperature is 12 C.", "character_start"),
        ("text/html", b"<h1>Report</h1><p>Temperature is 12 C.</p>", "Temperature is 12 C.", "section"),
        ("text/csv", b"station,temp\nalpha,12\n", "12", "column"),
        ("application/json", b'{"station":"alpha","temp":12}', "12", "section"),
    ],
)
def test_controlled_evidence_parsers_preserve_meaningful_locations(
    tmp_path: Path,
    media_type: str,
    content: bytes,
    expected: str,
    location_field: str,
) -> None:
    artifact = _artifact(tmp_path, content, media_type)

    result = parse_evidence(artifact, content)

    matching = [fragment for fragment in result.fragments if expected in fragment.content]
    assert matching
    assert getattr(matching[0].location, location_field) is not None
    assert result.complete is True
    assert result.warnings == ()


def _pdf_bytes(*pages: str | None, image_only: bool = False) -> bytes:
    output = io.BytesIO()
    document = canvas.Canvas(output)
    for content in pages or (None,):
        if image_only:
            image = Image.new("RGB", (20, 20), "white")
            document.drawImage(ImageReader(image), 72, 700, width=20, height=20)
        elif content is not None:
            document.drawString(72, 700, content)
        document.showPage()
    document.save()
    return output.getvalue()


def test_text_pdf_preserves_pages_metadata_and_explicit_layout_warning(
    tmp_path: Path,
) -> None:
    content = _pdf_bytes("Station alpha reports 12 C.", "Station beta reports 14 C.")
    artifact = _artifact(tmp_path, content, "application/pdf")

    result = parse_evidence(artifact, content)

    assert result.complete is True
    assert result.classification is DocumentClassification.TEXT_BASED
    assert result.document_metadata["page_count"] == 2
    assert [fragment.location.page for fragment in result.fragments] == [1, 2]
    assert "Station beta reports 14 C." in result.fragments[1].content
    assert result.page_reports[0].extracted_characters > 0
    assert any("reading order" in warning.lower() for warning in result.warnings)


@pytest.mark.parametrize(
    ("content", "classification"),
    [
        (_pdf_bytes(None), DocumentClassification.EMPTY_OR_UNEXTRACTABLE),
        (_pdf_bytes(None, image_only=True), DocumentClassification.IMAGE_ONLY),
        (
            _pdf_bytes("Extractable first page", None),
            DocumentClassification.MIXED_CONTENT,
        ),
    ],
)
def test_pdf_without_extractable_text_is_incomplete_and_requests_ocr(
    tmp_path: Path,
    content: bytes,
    classification: DocumentClassification,
) -> None:
    artifact = _artifact(tmp_path, content, "application/pdf")

    result = parse_evidence(artifact, content)

    assert result.complete is False
    assert result.classification is classification
    assert any("OCR" in warning for warning in result.warnings)
    assert any(not page.complete for page in result.page_reports)


def test_malformed_pdf_fails_without_claiming_that_evidence_was_inspected(
    tmp_path: Path,
) -> None:
    content = b"%PDF-1.7 malformed synthetic"
    artifact = _artifact(tmp_path, content, "application/pdf")

    with pytest.raises(EvidenceParseError, match="PDF evidence cannot be parsed"):
        parse_evidence(artifact, content)


@pytest.mark.parametrize(
    ("media_type", "content"),
    [
        ("text/plain", b"Synthetic text evidence."),
        ("text/html", b"<p>Synthetic HTML evidence.</p>"),
        ("text/csv", b"name,value\nalpha,1\n"),
        ("application/json", b'{"name":"alpha","value":1}'),
        ("application/pdf", _pdf_bytes("Synthetic PDF evidence.")),
    ],
)
def test_document_ingestor_uses_one_artifact_and_fragment_interface(
    tmp_path: Path, media_type: str, content: bytes
) -> None:
    ingestor = DocumentIngestor(ArtifactStore(tmp_path / "unified-store"))

    ingested = ingestor.ingest_bytes(
        content,
        source_uri=f"synthetic://{media_type}",
        artifact_type=ArtifactType.DOCUMENT,
        media_type=media_type,
    )

    assert ingested.artifact.content_hash
    assert ingested.parse_result.artifact_id == ingested.artifact.artifact_id
    assert ingested.parse_result.fragments
    assert all(
        fragment.artifact_id == ingested.artifact.artifact_id
        for fragment in ingested.parse_result.fragments
    )
    assert ingestor.store.read_bytes(ingested.artifact.artifact_id) == content


def test_review_states_include_draft_and_corrected() -> None:
    assert ReviewState.DRAFT.value == "draft"
    assert ReviewState.CORRECTED.value == "corrected"
