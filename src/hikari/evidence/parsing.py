"""Deterministic parsers for controlled local and cached evidence."""

from __future__ import annotations

import csv
import hashlib
import io
import json
from html.parser import HTMLParser
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.evidence.models import EvidenceFragment, EvidenceLocation, SourceArtifact


class EvidenceParseError(ValueError):
    """The source could not be parsed without misrepresenting completeness."""


class ParseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    artifact_id: str
    parser: str
    complete: bool
    fragments: tuple[EvidenceFragment, ...]
    warnings: tuple[str, ...] = ()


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


def parse_evidence(artifact: SourceArtifact, content: bytes) -> ParseResult:
    """Parse supported evidence and fail explicitly for unsupported formats."""

    media_type = (artifact.media_type or "").split(";", 1)[0].strip().lower()
    if media_type == "application/pdf":
        raise EvidenceParseError("PDF parsing is not implemented; the artifact remains preserved but incomplete")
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
    elif media_type in {"application/json", "text/json"}:
        fragments = _json_fragments(artifact, text)
        parser = "json-pointer-v1"
    else:
        raise EvidenceParseError(f"unsupported evidence media type: {media_type or 'unknown'}")
    return ParseResult(artifact_id=artifact.artifact_id, parser=parser, complete=True, fragments=fragments)
