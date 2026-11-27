"""Bounded PDF word-layout and heuristic candidate-table extraction."""

from __future__ import annotations

import hashlib
import io
import json

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.evidence.models import EvidenceFragment, EvidenceLocation, SourceArtifact


class LayoutModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BoundingBox(LayoutModel):
    x0: float
    top: float
    x1: float
    bottom: float

    @model_validator(mode="after")
    def ordered(self) -> BoundingBox:
        if self.x1 < self.x0 or self.bottom < self.top:
            raise ValueError("bounding box coordinates are not ordered")
        return self

    def as_tuple(self) -> tuple[float, float, float, float]:
        return (self.x0, self.top, self.x1, self.bottom)


class PdfLayoutPolicy(LayoutModel):
    max_bytes: int = Field(default=50_000_000, gt=0)
    max_pages: int = Field(default=1_000, gt=0)
    max_words: int = Field(default=1_000_000, gt=0)
    max_tables: int = Field(default=10_000, gt=0)
    max_table_cells: int = Field(default=1_000_000, gt=0)


class PdfTableCell(LayoutModel):
    row: int = Field(ge=1)
    column: int = Field(ge=1)
    content: str
    bounding_box: BoundingBox | None = None


class PdfTable(LayoutModel):
    table_id: str
    page: int = Field(ge=1)
    bounding_box: BoundingBox
    cells: tuple[PdfTableCell, ...]
    warnings: tuple[str, ...] = ()
    settings_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class PdfLayoutResult(LayoutModel):
    artifact_id: str
    complete: bool
    word_fragments: tuple[EvidenceFragment, ...]
    tables: tuple[PdfTable, ...]
    settings_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    warnings: tuple[str, ...] = ()


def _stable_id(prefix: str, *parts: str) -> str:
    value = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]
    return f"{prefix}-{value}"


def extract_pdf_layout(
    artifact: SourceArtifact,
    content: bytes,
    policy: PdfLayoutPolicy,
) -> PdfLayoutResult:
    if len(content) > policy.max_bytes:
        raise ValueError("PDF exceeds layout byte limit")
    settings = {
        "engine": "pdfplumber",
        "word_settings": {"keep_blank_chars": False, "use_text_flow": True},
        "table_settings": {
            "vertical_strategy": "lines",
            "horizontal_strategy": "lines",
        },
    }
    settings_digest = hashlib.sha256(
        json.dumps(settings, sort_keys=True).encode("utf-8")
    ).hexdigest()
    try:
        import pdfplumber

        document = pdfplumber.open(io.BytesIO(content))
    except Exception as exc:
        raise ValueError(f"PDF layout cannot be parsed: {type(exc).__name__}") from exc
    try:
        if len(document.pages) > policy.max_pages:
            raise ValueError("PDF exceeds layout page limit")
        fragments: list[EvidenceFragment] = []
        tables: list[PdfTable] = []
        word_count = 0
        cell_count = 0
        for page_number, page in enumerate(document.pages, start=1):
            words = page.extract_words(
                keep_blank_chars=False,
                use_text_flow=True,
            )
            for word in words:
                word_count += 1
                if word_count > policy.max_words:
                    raise ValueError("PDF exceeds layout word limit")
                text = str(word.get("text", "")).strip()
                if not text:
                    continue
                bbox = BoundingBox(
                    x0=float(word["x0"]),
                    top=float(word["top"]),
                    x1=float(word["x1"]),
                    bottom=float(word["bottom"]),
                )
                fragments.append(
                    EvidenceFragment(
                        fragment_id=_stable_id(
                            "fragment", artifact.artifact_id, str(page_number), str(bbox), text
                        ),
                        artifact_id=artifact.artifact_id,
                        content=text,
                        location=EvidenceLocation(
                            page=page_number,
                            bounding_box=bbox.as_tuple(),
                        ),
                        extraction_method="pdfplumber-word-layout-v1",
                    )
                )
            page_tables = page.find_tables(settings["table_settings"])
            for table_index, table in enumerate(page_tables, start=1):
                if len(tables) >= policy.max_tables:
                    raise ValueError("PDF exceeds candidate-table limit")
                extracted = table.extract()
                warnings: list[str] = [
                    "Candidate table is heuristic and requires structural review."
                ]
                if any(value in {None, ""} for row in extracted for value in row):
                    warnings.append(
                        "Blank or merged cells may indicate multi-level headers or layout ambiguity."
                    )
                cells: list[PdfTableCell] = []
                for row_number, row in enumerate(extracted, start=1):
                    for column_number, value in enumerate(row, start=1):
                        cell_count += 1
                        if cell_count > policy.max_table_cells:
                            raise ValueError("PDF exceeds candidate-table cell limit")
                        if value is None or not str(value).strip():
                            continue
                        cells.append(
                            PdfTableCell(
                                row=row_number,
                                column=column_number,
                                content=str(value).strip(),
                            )
                        )
                bbox = BoundingBox(
                    x0=float(table.bbox[0]),
                    top=float(table.bbox[1]),
                    x1=float(table.bbox[2]),
                    bottom=float(table.bbox[3]),
                )
                tables.append(
                    PdfTable(
                        table_id=_stable_id(
                            "pdf-table",
                            artifact.artifact_id,
                            str(page_number),
                            str(table_index),
                            str(bbox),
                            settings_digest,
                        ),
                        page=page_number,
                        bounding_box=bbox,
                        cells=tuple(cells),
                        warnings=tuple(warnings),
                        settings_digest=settings_digest,
                    )
                )
        result_warnings = (
            "Word order and candidate tables are layout heuristics, not confirmed document semantics.",
        )
        return PdfLayoutResult(
            artifact_id=artifact.artifact_id,
            complete=bool(document.pages),
            word_fragments=tuple(fragments),
            tables=tuple(tables),
            settings_digest=settings_digest,
            warnings=result_warnings,
        )
    finally:
        document.close()


__all__ = [
    "BoundingBox",
    "PdfLayoutPolicy",
    "PdfLayoutResult",
    "PdfTable",
    "PdfTableCell",
    "extract_pdf_layout",
]
