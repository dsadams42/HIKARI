from __future__ import annotations

import hashlib
import io

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.pdf_layout import PdfLayoutPolicy, extract_pdf_layout


def _pdf(page_count: int = 1) -> bytes:
    output = io.BytesIO()
    page = canvas.Canvas(output, pagesize=letter)
    for _ in range(page_count):
        page.drawString(72, 740, "Station measurements")
        x_positions = (72, 200, 300)
        y_positions = (700, 675, 650)
        for x in x_positions:
            page.line(x, y_positions[-1], x, y_positions[0])
        for y in y_positions:
            page.line(x_positions[0], y, x_positions[-1], y)
        page.drawString(80, 682, "Station")
        page.drawString(210, 682, "Value")
        page.drawString(80, 657, "S-1")
        page.drawString(210, 657, "12")
        page.showPage()
    page.save()
    return output.getvalue()


def _artifact(content: bytes) -> SourceArtifact:
    return SourceArtifact(
        artifact_id="artifact-layout",
        source_uri="synthetic://layout.pdf",
        artifact_type=ArtifactType.DOCUMENT,
        content_hash=hashlib.sha256(content).hexdigest(),
        media_type="application/pdf",
        local_path="objects/layout.pdf",
    )


def test_pdf_layout_extracts_positioned_words_and_candidate_table() -> None:
    content = _pdf()
    result = extract_pdf_layout(_artifact(content), content, PdfLayoutPolicy())

    assert result.complete is True
    assert any(fragment.content == "Station" for fragment in result.word_fragments)
    word = next(fragment for fragment in result.word_fragments if fragment.content == "Station")
    assert word.location.page == 1
    assert word.location.bounding_box is not None
    assert result.tables
    assert result.tables[0].page == 1
    assert any(cell.content == "12" for cell in result.tables[0].cells)
    assert result.tables[0].settings_digest == result.settings_digest


def test_pdf_layout_enforces_page_and_byte_limits_and_rejects_malformed() -> None:
    content = _pdf()
    with pytest.raises(ValueError, match="byte limit"):
        extract_pdf_layout(_artifact(content), content, PdfLayoutPolicy(max_bytes=10))
    two_pages = _pdf(2)
    with pytest.raises(ValueError, match="page limit"):
        extract_pdf_layout(_artifact(two_pages), two_pages, PdfLayoutPolicy(max_pages=1))
    with pytest.raises(ValueError, match="cannot be parsed"):
        extract_pdf_layout(_artifact(b"bad"), b"bad", PdfLayoutPolicy())
