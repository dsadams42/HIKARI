"""Deterministic document routing and sparse spreadsheet table extraction."""

from __future__ import annotations

import io
import json
import math
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

from pydantic import Field, model_validator
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from hikari.acquisition.base import AcquisitionProvider
from hikari.evidence.models import ArtifactType, EvidenceFragment, SourceArtifact
from hikari.evidence.parsing import DelimitedTextPolicy, DocumentClassification, parse_evidence
from hikari.evidence.pdf_layout import PdfLayoutPolicy, extract_pdf_layout
from hikari.evidence.spreadsheets import SpreadsheetPolicy, parse_workbook
from hikari.inventory.tables import parse_json, read_document
from hikari.inventory.workflow_adapters import OperatorConfig, OperatorDefinition


DOCUMENT_MEDIA_SUFFIX = {
    "text/plain": ".txt", "text/markdown": ".md", "text/html": ".html", "application/pdf": ".pdf",
    "application/vnd.ms-excel": ".xls", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "text/csv": ".csv", "text/tab-separated-values": ".tsv", "application/json": ".json",
    "image/png": ".png", "image/jpeg": ".jpg",
}
_MEDIA_TYPES = {suffix: media_type for media_type, suffix in DOCUMENT_MEDIA_SUFFIX.items()}
_MEDIA_TYPES.update({".htm": "text/html", ".jpeg": "image/jpeg"})
_WORKBOOK_SUFFIX = {".xlsx", ".xls"}
_WORKBOOK_POLICY = SpreadsheetPolicy(
    max_bytes=8 * 1024 * 1024, max_sheets=10, max_rows_per_sheet=10_000,
    max_columns_per_sheet=256, max_cells=20_000, max_cell_characters=1024,
)
_MAX_TEXT_BYTES = 512 * 1024


class DocumentStructureConfig(OperatorConfig):
    max_fragments: int = Field(default=80, ge=1, le=150, strict=True)
    max_pages: int = Field(default=100, ge=1, le=150, strict=True)
    inspect_pdf_tables: bool = True


class StructuredTableConfig(OperatorConfig):
    sheet_name: str | None = Field(default=None, min_length=1, max_length=128)
    row_start: int = Field(default=1, ge=1, le=10_000, strict=True)
    row_end: int | None = Field(default=None, ge=1, le=10_000, strict=True)
    max_cells: int = Field(default=2000, ge=1, le=4000, strict=True)
    max_pdf_pages: int = Field(default=25, ge=1, le=100, strict=True)

    @model_validator(mode="after")
    def ordered_rows(self) -> StructuredTableConfig:
        if self.row_end is not None and self.row_end < self.row_start:
            raise ValueError("The last spreadsheet row must not precede the first row.")
        return self


def _serialize(payload: Any) -> bytes:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded) > 8 * 1024 * 1024:
        raise ValueError("Choose a smaller document sample or spreadsheet row range for the artifact size limit.")
    return encoded


def _source(path: Path) -> tuple[SourceArtifact, bytes]:
    media_type = _MEDIA_TYPES.get(path.suffix.lower())
    if media_type is None:
        raise ValueError("This document format has no enabled deterministic route.")
    content, digest = read_document(path)
    if not content:
        raise ValueError("The supplied document has no content.")
    return SourceArtifact(
        artifact_id=f"document-{digest}", source_uri=f"sha256:{digest}", content_hash=digest,
        artifact_type=ArtifactType.DOCUMENT, media_type=media_type, local_path="artifact-input",
    ), content


def _samples(fragments: tuple[EvidenceFragment, ...], limit: int) -> list[dict[str, Any]]:
    samples = []
    for fragment in fragments[:limit]:
        sample = fragment.model_dump(mode="json", exclude_none=True)
        if len(fragment.content) > 2000:
            sample["content"] = fragment.content[:2000]
            sample["excerpt_truncated"] = True
        samples.append(sample)
    return samples


def _document_structure(
    config: DocumentStructureConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    path = inputs["document"]
    source, content = _source(path)
    media_type = source.media_type
    if media_type in {"image/png", "image/jpeg"}:
        signature = b"\x89PNG\r\n\x1a\n" if media_type == "image/png" else b"\xff\xd8\xff"
        if not content.startswith(signature):
            raise ValueError("The document bytes do not match the declared image format.")
        report = {"route": "ocr_required", "complete": False, "fragments": [], "omitted_fragments": 0,
                  "warnings": ["An OCR provider is needed to transcribe this image."]}
    elif path.suffix.lower() in _WORKBOOK_SUFFIX:
        parsed = parse_workbook(source, content, _WORKBOOK_POLICY)
        report = {
            "route": "workbook", "complete": parsed.complete and bool(parsed.fragments),
            "fragments": _samples(parsed.fragments, config.max_fragments),
            "omitted_fragments": max(0, len(parsed.fragments) - config.max_fragments),
            "sheets": [item.model_dump(mode="json") for item in parsed.sheet_reports],
            "warnings": [*parsed.warnings, "Workbook values may be cached results. Formula evaluation is out of scope."],
        }
    else:
        if media_type == "application/pdf":
            try:
                reader = PdfReader(io.BytesIO(content))
                if reader.is_encrypted or len(reader.pages) > config.max_pages:
                    raise ValueError("Supply a locally readable PDF within the configured page limit.")
            except PdfReadError as exc:
                raise ValueError("Expected a valid PDF document.") from exc
        elif len(content) > _MAX_TEXT_BYTES:
            raise ValueError("Supply a text or delimited document sample no larger than 512 KiB.")
        if media_type == "application/json":
            parse_json(content)
        delimited_policy = None
        if media_type in {"text/csv", "text/tab-separated-values"}:
            delimited_policy = DelimitedTextPolicy(
                delimiters=("," if media_type == "text/csv" else "\t",),
                max_rows=2500, max_columns=160, max_field_characters=2000,
            )
        parsed = parse_evidence(source, content, delimited_policy=delimited_policy)
        routes = {"text/html": "html", "text/csv": "delimited", "text/tab-separated-values": "delimited",
                  "application/json": "structured_json", "application/pdf": "pdf_text"}
        route = routes.get(media_type, "text")
        warnings = list(parsed.warnings)
        table_candidates = []
        if media_type == "application/pdf":
            if parsed.classification is DocumentClassification.IMAGE_ONLY:
                route = "ocr_required"
                warnings.append("An OCR provider is needed to transcribe the image-only pages.")
            elif parsed.classification is DocumentClassification.MIXED_CONTENT:
                route = "pdf_text_with_review"
                warnings.append("Review any unextractable pages for images or layout-dependent content.")
            elif parsed.classification is DocumentClassification.EMPTY_OR_UNEXTRACTABLE:
                route = "manual_review"
            if config.inspect_pdf_tables and route in {"pdf_text", "pdf_text_with_review"}:
                try:
                    layout = extract_pdf_layout(source, content, PdfLayoutPolicy(
                        max_pages=min(25, config.max_pages), max_words=20_000, max_tables=30, max_table_cells=4000,
                    ))
                    table_candidates = [{"table_id": table.table_id, "page": table.page,
                                         "bounds": table.bounding_box.as_tuple()} for table in layout.tables]
                    if table_candidates:
                        route = "pdf_layout_with_review"
                        warnings.append("Review candidate tables and their headers before scientific use.")
                except ValueError as exc:
                    warnings.append(f"PDF layout scan unavailable: {exc}")
        report = {
            "route": route, "classification": parsed.classification.value, "parser": parsed.parser,
            "complete": parsed.complete, "fragments": _samples(parsed.fragments, config.max_fragments),
            "omitted_fragments": max(0, len(parsed.fragments) - config.max_fragments),
            "page_reports": [item.model_dump(mode="json") for item in parsed.page_reports],
            "table_candidates": table_candidates,
            "locator_basis": "visible_text" if media_type == "text/html" else "parsed_document",
            "warnings": warnings,
        }
    return {"report": _serialize({"source_sha256": source.content_hash, "media_type": media_type, **report})}


def _scalar(fragment: EvidenceFragment) -> str | int | float | bool:
    scalar_type = fragment.location.scalar_type
    if scalar_type == "int":
        return int(fragment.content)
    if scalar_type == "bool":
        return fragment.content == "True"
    if scalar_type == "float":
        value = float(fragment.content)
        if math.isfinite(value):
            return value
    return fragment.content


def _structured_table(
    config: StructuredTableConfig, inputs: Mapping[str, Path], *, workspace: Path, provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    path = inputs["document"]
    if path.suffix.lower() == ".pdf":
        if config.sheet_name is not None or config.row_start != 1 or config.row_end is not None:
            raise ValueError("Sheet names and sheet row ranges apply only to spreadsheets.")
        source, content = _source(path)
        layout = extract_pdf_layout(source, content, PdfLayoutPolicy(
            max_pages=config.max_pdf_pages, max_words=20_000, max_tables=30, max_table_cells=config.max_cells,
        ))
        return {"table": _serialize({
            "source_sha256": source.content_hash, "layout_settings_digest": layout.settings_digest,
            "tables": [item.model_dump(mode="json") for item in layout.tables],
            "requires_scientific_review": True, "status": "candidate_tables" if layout.tables else "no_candidate_tables",
            "warnings": [*layout.warnings, "Check row and column header associations, units, and footnotes during review."],
        })}
    if path.suffix.lower() not in _WORKBOOK_SUFFIX:
        raise ValueError("Structured table extraction requires a text PDF, XLS, or XLSX document.")
    source, content = _source(path)
    workbook = parse_workbook(source, content, _WORKBOOK_POLICY)
    if config.sheet_name is None and len(workbook.sheet_reports) != 1:
        raise ValueError("Specify one sheet by name when a workbook has multiple sheets.")
    sheet = next((item for item in workbook.sheet_reports if config.sheet_name in {None, item.sheet_name}), None)
    if sheet is None:
        raise ValueError("The specified sheet was not found in the workbook.")
    end = config.row_end if config.row_end is not None else sheet.row_count
    selected = [fragment for fragment in workbook.fragments if fragment.location.sheet == sheet.sheet_name
                and config.row_start <= int(fragment.location.row) <= end]
    if len(selected) > config.max_cells:
        raise ValueError("Choose a smaller row range to stay within the structured table cell limit.")
    rows: dict[int, list[dict[str, Any]]] = {}
    for fragment in selected:
        rows.setdefault(int(fragment.location.row), []).append({
            "fragment_id": fragment.fragment_id, "value": _scalar(fragment),
            "location": fragment.location.model_dump(mode="json", exclude_none=True),
        })
    return {"table": _serialize({
        "source_sha256": source.content_hash, "sheet_name": sheet.sheet_name,
        "requested_rows": {"start": config.row_start, "end": config.row_end},
        "rows": [{"row": row, "cells": cells} for row, cells in rows.items()],
        "sheet_extent": {"rows": sheet.row_count, "columns": sheet.column_count},
        "requires_scientific_review": True,
        "warnings": [*sheet.warnings, "Headers and table boundaries are left for scientific review.",
                     "Blank cells remain unfilled. Formula evaluation and cache freshness are unverified."],
    })}


DOCUMENT_OPERATORS = MappingProxyType({
    "document_structure_assessment": OperatorDefinition(
        "document_structure_assessment", "1.0.0", DocumentStructureConfig,
        {"document": ("source_document",)}, {"report": "document_evidence"}, _document_structure,
    ),
    "structured_table_extraction": OperatorDefinition(
        "structured_table_extraction", "1.0.0", StructuredTableConfig,
        {"document": ("source_document",)}, {"table": "structured_scientific_table"}, _structured_table,
    ),
})
