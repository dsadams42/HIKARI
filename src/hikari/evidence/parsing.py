"""Deterministic parsers for controlled local and cached evidence."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from html.parser import HTMLParser
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from hikari.evidence.decoding import TextDecodingPolicy, decode_text
from hikari.evidence.models import EvidenceFragment, EvidenceLocation, SourceArtifact


class EvidenceParseError(ValueError):
    """The source could not be parsed without misrepresenting completeness."""


class DocumentClassification(str, Enum):
    TEXT_BASED = "text_based"
    STRUCTURED = "structured"
    IMAGE_ONLY = "image_only"
    MIXED_CONTENT = "mixed_content"
    EMPTY_OR_UNEXTRACTABLE = "empty_or_unextractable"


class PageParseReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    page: int = Field(ge=1)
    extracted_characters: int = Field(ge=0)
    complete: bool
    contains_images: bool = False
    warnings: tuple[str, ...] = ()


class ParseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact_id: str
    parser: str
    complete: bool
    fragments: tuple[EvidenceFragment, ...]
    warnings: tuple[str, ...] = ()
    classification: DocumentClassification = DocumentClassification.TEXT_BASED
    document_metadata: dict[str, Any] = Field(default_factory=dict)
    page_reports: tuple[PageParseReport, ...] = ()
    encoding: str | None = None
    delimiter: str | None = None
    replacement_count: int = Field(default=0, ge=0)
    parse_quality: dict[str, Any] = Field(default_factory=dict)


class DelimitedTextPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    delimiters: tuple[str, ...] = (",", "\t", ";")
    max_rows: int = Field(default=100_000, gt=0)
    max_columns: int = Field(default=1_000, gt=0)
    max_field_characters: int = Field(default=1_000_000, gt=0)


def _fragment_id(artifact_id: str, location: str, content: str) -> str:
    material = f"{artifact_id}:{location}:{content}".encode("utf-8")
    return f"fragment-{hashlib.sha256(material).hexdigest()[:20]}"


def _decode(content: bytes) -> str:
    try:
        return decode_text(content, TextDecodingPolicy()).text
    except ValueError as exc:
        raise EvidenceParseError(str(exc)) from exc


class _VisibleTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._ignored = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "noscript"}:
            self._ignored += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript"} and self._ignored:
            self._ignored -= 1

    def handle_data(self, data: str) -> None:
        if not self._ignored and data.strip():
            self.parts.append(data.strip())


def _text_fragments(artifact: SourceArtifact, text: str) -> tuple[EvidenceFragment, ...]:
    fragments = []
    cursor = 0
    for line in text.splitlines(keepends=True):
        value = line.strip()
        if value:
            start = text.find(value, cursor)
            end = start + len(value)
            fragments.append(EvidenceFragment(
                fragment_id=_fragment_id(artifact.artifact_id, f"chars:{start}:{end}", value),
                artifact_id=artifact.artifact_id,
                content=value,
                location=EvidenceLocation(character_start=start, character_end=end),
                extraction_method="deterministic-text-lines-v1",
            ))
            cursor = end
    return tuple(fragments)


def _delimited_fragments(
    artifact: SourceArtifact,
    text: str,
    policy: DelimitedTextPolicy,
) -> tuple[tuple[EvidenceFragment, ...], str, int]:
    sample = text[:64_000]
    candidates = tuple(delimiter for delimiter in policy.delimiters if delimiter in sample)
    if len(candidates) != 1:
        raise EvidenceParseError("delimited evidence has an ambiguous or missing delimiter")
    delimiter = candidates[0]
    reader = csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
    try:
        header = next(reader)
    except (StopIteration, csv.Error) as exc:
        raise EvidenceParseError("delimited evidence requires a valid header") from exc
    if not header or any(not value for value in header):
        raise EvidenceParseError("delimited evidence requires non-empty headers")
    if len(header) > policy.max_columns:
        raise EvidenceParseError("delimited evidence exceeds column limit")
    fragments = []
    row_count = 0
    try:
        for row_number, row in enumerate(reader, start=2):
            row_count += 1
            if row_count > policy.max_rows:
                raise EvidenceParseError("delimited evidence exceeds row limit")
            if len(row) != len(header):
                raise EvidenceParseError(
                    f"delimited row {row_number} has an inconsistent column count"
                )
            for column, value in zip(header, row, strict=True):
                if len(value) > policy.max_field_characters:
                    raise EvidenceParseError("delimited field exceeds character limit")
                if value == "":
                    continue
                location = f"row:{row_number}:column:{column}"
                fragments.append(EvidenceFragment(
                    fragment_id=_fragment_id(artifact.artifact_id, location, value),
                    artifact_id=artifact.artifact_id,
                    content=value,
                    location=EvidenceLocation(table="delimited", row=row_number, column=column),
                    extraction_method="deterministic-delimited-cells-v2",
                ))
    except csv.Error as exc:
        raise EvidenceParseError(f"delimited evidence cannot be parsed: {exc}") from exc
    return tuple(fragments), delimiter, row_count


def _flatten_json(value: Any, pointer: str = "") -> list[tuple[str, str]]:
    if isinstance(value, dict):
        result = []
        for key in sorted(value):
            escaped = str(key).replace("~", "~0").replace("/", "~1")
            result.extend(_flatten_json(value[key], f"{pointer}/{escaped}"))
        return result
    if isinstance(value, list):
        result = []
        for index, item in enumerate(value):
            result.extend(_flatten_json(item, f"{pointer}/{index}"))
        return result
    return [(pointer or "/", json.dumps(value, ensure_ascii=False))]


def _json_fragments(artifact: SourceArtifact, text: str) -> tuple[EvidenceFragment, ...]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise EvidenceParseError(f"JSON evidence cannot be parsed: {exc.msg}") from exc
    return tuple(EvidenceFragment(
        fragment_id=_fragment_id(artifact.artifact_id, pointer, content),
        artifact_id=artifact.artifact_id,
        content=content,
        location=EvidenceLocation(section=pointer),
        extraction_method="deterministic-json-pointer-v1",
    ) for pointer, content in _flatten_json(value))


def _pdf_fragments(
    artifact: SourceArtifact, content: bytes, *, max_page_stream_bytes: int = 20_000_000
) -> ParseResult:
    try:
        reader = PdfReader(io.BytesIO(content), strict=False)
        if reader.is_encrypted and reader.decrypt("") == 0:
            raise EvidenceParseError(
                "PDF evidence is encrypted and no authorized password was supplied"
            )
    except EvidenceParseError:
        raise
    except (PdfReadError, ValueError, OSError, TypeError) as exc:
        raise EvidenceParseError(f"PDF evidence cannot be parsed: {exc}") from exc

    fragments: list[EvidenceFragment] = []
    reports: list[PageParseReport] = []
    warnings: list[str] = [
        "PDF text extraction does not guarantee visual reading order or table structure."
    ]
    for page_number, page in enumerate(reader.pages, start=1):
        page_warnings: list[str] = []
        contains_images = _page_contains_images(page)
        try:
            contents = page.get_contents()
            if contents is not None:
                stream_size = len(contents.get_data())
                if stream_size > max_page_stream_bytes:
                    page_warnings.append(
                        f"Page {page_number} content stream exceeds the safe extraction limit."
                    )
                    text = ""
                else:
                    text = page.extract_text() or ""
            else:
                text = page.extract_text() or ""
        except Exception as exc:
            page_warnings.append(
                f"Page {page_number} extraction failed: {type(exc).__name__}."
            )
            text = ""
        normalized_lines = [line.strip() for line in text.splitlines() if line.strip()]
        normalized = "\n".join(normalized_lines)
        cursor = 0
        for line in normalized_lines:
            start = normalized.find(line, cursor)
            end = start + len(line)
            location_key = f"page:{page_number}:chars:{start}:{end}"
            fragments.append(
                EvidenceFragment(
                    fragment_id=_fragment_id(
                        artifact.artifact_id, location_key, line
                    ),
                    artifact_id=artifact.artifact_id,
                    content=line,
                    location=EvidenceLocation(
                        page=page_number,
                        character_start=start,
                        character_end=end,
                    ),
                    extraction_method="pypdf-text-v1",
                )
            )
            cursor = end
        complete = bool(normalized) and not page_warnings
        if not normalized:
            page_warnings.append(
                f"Page {page_number} has no extractable text; OCR may be required."
            )
        reports.append(
            PageParseReport(
                page=page_number,
                extracted_characters=len(normalized),
                complete=complete,
                contains_images=contains_images,
                warnings=tuple(page_warnings),
            )
        )
        warnings.extend(page_warnings)

    text_pages = sum(report.extracted_characters > 0 for report in reports)
    if reports and text_pages == len(reports):
        classification = DocumentClassification.TEXT_BASED
    elif text_pages:
        classification = DocumentClassification.MIXED_CONTENT
    elif any(report.contains_images for report in reports):
        classification = DocumentClassification.IMAGE_ONLY
    else:
        classification = DocumentClassification.EMPTY_OR_UNEXTRACTABLE
    metadata = {
        "page_count": len(reader.pages),
        "encrypted": bool(reader.is_encrypted),
        "document_information": {
            str(key): str(value)
            for key, value in (reader.metadata or {}).items()
            if value is not None
        },
    }
    return ParseResult(
        artifact_id=artifact.artifact_id,
        parser="pypdf-text-v1",
        complete=bool(reports) and all(report.complete for report in reports),
        fragments=tuple(fragments),
        warnings=tuple(warnings),
        classification=classification,
        document_metadata=metadata,
        page_reports=tuple(reports),
    )


def _page_contains_images(page: Any) -> bool:
    try:
        return any(True for _ in page.images)
    except Exception:
        return False


def parse_evidence(
    artifact: SourceArtifact,
    content: bytes,
    *,
    decoding_policy: TextDecodingPolicy | None = None,
    delimited_policy: DelimitedTextPolicy | None = None,
) -> ParseResult:
    """Parse supported evidence and fail explicitly for unsupported formats."""

    raw_media_type = artifact.media_type or ""
    parts = [part.strip() for part in raw_media_type.split(";")]
    media_type = parts[0].lower()
    workbook_media_types = {
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.ms-excel.sheet.macroenabled.12",
        "application/vnd.ms-excel.sheet.binary.macroenabled.12",
        "application/vnd." + "oa" + "sis.opendocument.spreadsheet",
    }
    if media_type in workbook_media_types:
        from hikari.evidence.spreadsheets import SpreadsheetPolicy, parse_workbook

        report = parse_workbook(artifact, content, SpreadsheetPolicy())
        return ParseResult(
            artifact_id=artifact.artifact_id,
            parser="python-calamine-cell-v1",
            complete=report.complete,
            fragments=report.fragments,
            warnings=report.warnings,
            classification=DocumentClassification.STRUCTURED,
            document_metadata={
                "sheets": [item.model_dump(mode="json") for item in report.sheet_reports]
            },
            parse_quality={"sheet_count": len(report.sheet_reports)},
        )
    if media_type == "application/pdf":
        return _pdf_fragments(artifact, content)
    declared = next(
        (
            part.split("=", 1)[1].strip().strip('"')
            for part in parts[1:]
            if part.lower().startswith("charset=")
        ),
        None,
    )
    policy = decoding_policy or TextDecodingPolicy(declared_encoding=declared)
    try:
        decoded = decode_text(content, policy)
    except ValueError as exc:
        raise EvidenceParseError(str(exc)) from exc
    text = decoded.text
    delimiter = None
    quality: dict[str, Any] = {}
    if media_type in {"text/plain", "text/markdown", ""}:
        fragments = _text_fragments(artifact, text)
        parser = "text-lines-v1"
    elif media_type == "text/html":
        html = _VisibleTextParser()
        html.feed(text)
        visible = "\n".join(html.parts)
        fragments = tuple(fragment.model_copy(update={
            "location": fragment.location.model_copy(update={"section": "html-document"}),
            "extraction_method": "deterministic-html-visible-text-v1",
        }) for fragment in _text_fragments(artifact, visible))
        parser = "html-visible-text-v1"
    elif media_type in {"text/csv", "text/tab-separated-values"}:
        fragments, delimiter, row_count = _delimited_fragments(
            artifact, text, delimited_policy or DelimitedTextPolicy()
        )
        parser = "delimited-cells-v2"
        quality = {"row_count": row_count}
        classification = DocumentClassification.STRUCTURED
    elif media_type in {"application/json", "text/json"}:
        fragments = _json_fragments(artifact, text)
        parser = "json-pointer-v1"
        classification = DocumentClassification.STRUCTURED
    else:
        raise EvidenceParseError(f"unsupported evidence media type: {media_type or 'unknown'}")
    if media_type not in {"text/csv", "text/tab-separated-values", "application/json", "text/json"}:
        classification = DocumentClassification.TEXT_BASED
    return ParseResult(
        artifact_id=artifact.artifact_id,
        parser=parser,
        complete=bool(fragments),
        fragments=fragments,
        warnings=() if fragments else ("Document contains no extractable content.",),
        classification=classification,
        encoding=decoded.encoding,
        delimiter=delimiter,
        replacement_count=decoded.replacement_count,
        parse_quality=quality,
    )


__all__ = [
    "DocumentClassification",
    "DelimitedTextPolicy",
    "EvidenceParseError",
    "PageParseReport",
    "ParseResult",
    "parse_evidence",
]
