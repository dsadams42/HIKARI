from __future__ import annotations

import hashlib

import pytest

from hikari.evidence.decoding import TextDecodingPolicy, decode_text
from hikari.evidence.models import ArtifactType, SourceArtifact
from hikari.evidence.parsing import DelimitedTextPolicy, EvidenceParseError, parse_evidence


def _artifact(content: bytes, media_type: str) -> SourceArtifact:
    return SourceArtifact(
        artifact_id="artifact-delimited",
        source_uri="synthetic://document/table",
        artifact_type=ArtifactType.DATASET,
        content_hash=hashlib.sha256(content).hexdigest(),
        media_type=media_type,
        local_path="objects/table",
    )


@pytest.mark.parametrize(
    ("content", "encoding", "text"),
    [
        ("café".encode("utf-8"), "utf-8", "café"),
        (b"\xef\xbb\xbfcaf\xc3\xa9", "utf-8-sig", "café"),
        (b"\xff\xfe" + "café".encode("utf-16-le"), "utf-16-le", "café"),
        (b"\xfe\xff" + "café".encode("utf-16-be"), "utf-16-be", "café"),
    ],
)
def test_decode_text_uses_bom_or_strict_utf8(
    content: bytes, encoding: str, text: str
) -> None:
    decoded = decode_text(content, TextDecodingPolicy())
    assert decoded.text == text
    assert decoded.encoding == encoding
    assert decoded.replacement_count == 0


def test_decode_text_requires_explicit_legacy_encoding_and_enforces_limit() -> None:
    content = "value €".encode("windows-1252")
    with pytest.raises(ValueError, match="not valid UTF-8"):
        decode_text(content, TextDecodingPolicy())

    decoded = decode_text(
        content,
        TextDecodingPolicy(declared_encoding="windows-1252"),
    )
    assert decoded.text == "value €"
    assert decoded.encoding == "windows-1252"

    with pytest.raises(ValueError, match="byte limit"):
        decode_text(content, TextDecodingPolicy(max_bytes=2))


@pytest.mark.parametrize(
    ("media_type", "text", "delimiter"),
    [
        ("text/csv", 'name,value\n"station\nA",12\n', ","),
        ("text/tab-separated-values", "name\tvalue\nstation A\t12\n", "\t"),
        ("text/csv", "name;value\nstation A;12\n", ";"),
    ],
)
def test_delimited_parser_detects_supported_delimiters_and_locations(
    media_type: str, text: str, delimiter: str
) -> None:
    content = text.encode("utf-8")
    result = parse_evidence(_artifact(content, media_type), content)
    assert result.encoding == "utf-8"
    assert result.delimiter == delimiter
    assert result.parse_quality["row_count"] == 1
    assert result.fragments
    assert result.fragments[0].location.row == 2


def test_delimited_parser_rejects_ambiguous_malformed_or_excessive_tables() -> None:
    ambiguous = b"name,value;unit\na,1;mg\n"
    with pytest.raises(EvidenceParseError, match="delimiter"):
        parse_evidence(_artifact(ambiguous, "text/csv"), ambiguous)

    malformed = b"name,value\na,1,extra\n"
    with pytest.raises(EvidenceParseError, match="column count"):
        parse_evidence(_artifact(malformed, "text/csv"), malformed)

    content = b"name,value\na,1\nb,2\n"
    with pytest.raises(EvidenceParseError, match="row limit"):
        parse_evidence(
            _artifact(content, "text/csv"),
            content,
            delimited_policy=DelimitedTextPolicy(max_rows=1),
        )
