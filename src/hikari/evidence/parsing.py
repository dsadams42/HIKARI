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


def _fragment_id(artifact_id: str, location: str, content: str) -> str:
    material = f"{artifact_id}:{location}:{content}".encode("utf-8")
    return f"fragment-{hashlib.sha256(material).hexdigest()[:20]}"


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise EvidenceParseError(f"evidence is not valid UTF-8: {exc}") from exc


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


def _csv_fragments(artifact: SourceArtifact, text: str) -> tuple[EvidenceFragment, ...]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise EvidenceParseError("CSV evidence requires a header")
    fragments = []
    for row_number, row in enumerate(reader, start=2):
        for column in reader.fieldnames:
            value = row.get(column)
            if value is None or value == "":
                continue
            location = f"row:{row_number}:column:{column}"
            fragments.append(EvidenceFragment(
                fragment_id=_fragment_id(artifact.artifact_id, location, value),
                artifact_id=artifact.artifact_id,
                content=value,
                location=EvidenceLocation(table="csv", row=row_number, column=column),
                extraction_method="deterministic-csv-cells-v1",
            ))
    return tuple(fragments)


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


def parse_evidence(artifact: SourceArtifact, content: bytes) -> ParseResult:
    """Parse supported evidence and fail explicitly for unsupported formats."""

    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    if media_type == "application/pdf":
        return _pdf_fragments(artifact, content)
    text = _decode(content)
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
    elif media_type == "text/csv":
        fragments = _csv_fragments(artifact, text)
        parser = "csv-cells-v1"
        classification = DocumentClassification.STRUCTURED
    elif media_type in {"application/json", "text/json"}:
        fragments = _json_fragments(artifact, text)
        parser = "json-pointer-v1"
        classification = DocumentClassification.STRUCTURED
    else:
        raise EvidenceParseError(f"unsupported evidence media type: {media_type or 'unknown'}")
    if media_type not in {"text/csv", "application/json", "text/json"}:
        classification = DocumentClassification.TEXT_BASED
    return ParseResult(
        artifact_id=artifact.artifact_id,
        parser=parser,
        complete=bool(fragments),
        fragments=fragments,
        warnings=() if fragments else ("Document contains no extractable content.",),
        classification=classification,
    )


__all__ = [
    "DocumentClassification",
    "EvidenceParseError",
    "PageParseReport",
    "ParseResult",
    "parse_evidence",
]
