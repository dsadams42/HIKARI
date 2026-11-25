from __future__ import annotations

from pathlib import Path

import pytest

from hikari.evidence.models import ArtifactType, ReviewState
from hikari.evidence.parsing import EvidenceParseError, parse_evidence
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


def test_unsupported_pdf_is_reported_instead_of_silently_treated_as_complete(
    tmp_path: Path,
) -> None:
    content = b"%PDF-1.7 synthetic"
    artifact = _artifact(tmp_path, content, "application/pdf")

    with pytest.raises(EvidenceParseError, match="PDF parsing is not implemented"):
        parse_evidence(artifact, content)


def test_review_states_include_draft_and_corrected() -> None:
    assert ReviewState.DRAFT.value == "draft"
    assert ReviewState.CORRECTED.value == "corrected"
