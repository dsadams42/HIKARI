from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from hikari.demonstrations.ingestion import (
    DemonstrationIngestionError,
    ingest_collection,
)
from hikari.demonstrations.sources import HistoricalClaimLink
from hikari.evidence.store import ArtifactStore


def _write_pair(root: Path, name: str = "example") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (folder / "output.csv").write_text(
        "item_id,facility_name,employee_count,source_url\n"
        "facility-1,Example Plant,42,https://example.org/facility\n",
        encoding="utf-8",
    )
    return folder


def _write_packet(
    folder: Path,
    content: bytes,
    *,
    uri: str = "https://example.org/facility",
    snapshot_path: str = "source_artifacts/source-1/snapshot.md",
    content_hash: str | None = None,
    media_type: str = "text/markdown",
) -> None:
    evidence = folder / "evidence"
    snapshot = evidence / snapshot_path
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(content)
    manifest = {
        "schema_version": 1,
        "sources": [
            {
                "source_id": "source-1",
                "cited_uri": uri,
                "snapshot_path": snapshot_path,
                "content_hash": content_hash or hashlib.sha256(content).hexdigest(),
                "media_type": media_type,
                "provider": "historical-corpus",
                "fidelity": "original_bytes",
                "status": "archived",
            }
        ],
    }
    index = {
        "schema_version": 1,
        "claims": [
            {
                "claim_id": "claim-1",
                "observation_id": "facility-1",
                "field_name": "employee_count",
                "reported_value": "42",
                "unit": "employees",
                "supporting_quote": "employs 42 people",
                "excerpt": "Example Plant employs 42 people at this site.",
                "source_id": "source-1",
                "quote_located": True,
                "review_status": "verified_in_snapshot",
            }
        ],
    }
    (evidence / "source-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (evidence / "source-evidence-index.json").write_text(json.dumps(index), encoding="utf-8")


def test_ingests_claim_linked_source_packet_and_preserves_snapshot(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    content = b"Example Plant employs 42 people at this site."
    _write_packet(folder, content)

    collection = ingest_collection(source, tmp_path / "internal", project_id="project")

    packet = collection.demonstrations[0].source_packet
    assert packet is not None
    assert packet.claims[0].field_name == "employee_count"
    assert packet.claims[0].source_id == packet.sources[0].source_id
    assert packet.sources[0].artifact_id is not None
    assert ArtifactStore(tmp_path / "internal" / "artifacts").read_bytes(
        packet.sources[0].artifact_id
    ) == content


def test_legacy_pair_without_source_packet_remains_loadable(tmp_path: Path) -> None:
    source = tmp_path / "project"
    _write_pair(source)

    collection = ingest_collection(source, tmp_path / "internal", project_id="project")

    assert collection.demonstrations[0].source_packet is None


def test_rejects_non_object_source_manifest_as_ingestion_error(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    evidence = folder / "evidence"
    evidence.mkdir()
    (evidence / "source-manifest.json").write_text("[]", encoding="utf-8")

    with pytest.raises(DemonstrationIngestionError, match="root must be an object"):
        ingest_collection(source, tmp_path / "internal", project_id="project")


def test_rejects_source_snapshot_path_traversal_before_reading(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    evidence = folder / "evidence"
    evidence.mkdir()
    outside = folder / "outside.md"
    outside.write_text("must not be read", encoding="utf-8")
    manifest = {
        "schema_version": 1,
        "sources": [
            {
                "source_id": "source-1",
                "cited_uri": "https://example.org/facility",
                "snapshot_path": "../outside.md",
                "content_hash": hashlib.sha256(outside.read_bytes()).hexdigest(),
                "media_type": "text/markdown",
                "provider": "historical-corpus",
                "fidelity": "original_bytes",
                "status": "archived",
            }
        ],
    }
    (evidence / "source-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (evidence / "source-evidence-index.json").write_text(
        '{"schema_version": 1, "claims": []}', encoding="utf-8"
    )

    with pytest.raises(DemonstrationIngestionError, match="safe relative path"):
        ingest_collection(source, tmp_path / "internal", project_id="project")


def test_rejects_source_snapshot_hash_mismatch(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    _write_packet(folder, b"current content", content_hash="0" * 64)

    with pytest.raises(DemonstrationIngestionError, match="content hash mismatch"):
        ingest_collection(source, tmp_path / "internal", project_id="project")


@pytest.mark.parametrize(
    "uri",
    ["file:///private/report.md", "http://127.0.0.1/report", "ftp://example.org/report"],
)
def test_rejects_nonpublic_source_uri(tmp_path: Path, uri: str) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    _write_packet(folder, b"content", uri=uri)

    with pytest.raises(DemonstrationIngestionError, match="public HTTP"):
        ingest_collection(source, tmp_path / "internal", project_id="project")


def test_preserves_binary_source_bytes_without_decoding(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    content = b"%PDF-1.7\n\xff\x00\xfe historical source"
    _write_packet(folder, content, snapshot_path="source_artifacts/source-1/original.pdf", media_type="application/pdf")

    collection = ingest_collection(source, tmp_path / "internal", project_id="project")

    packet = collection.demonstrations[0].source_packet
    assert packet is not None and packet.sources[0].artifact_id is not None
    assert ArtifactStore(tmp_path / "internal" / "artifacts").read_bytes(
        packet.sources[0].artifact_id
    ) == content


def test_historical_claim_preserves_descriptive_scientific_unit() -> None:
    unit = (
        "annual-average full-time equivalents of Gesundheits- und Krankenpflegerinnen "
        "und Gesundheits- und Krankenpfleger"
    )

    claim = HistoricalClaimLink(
        claim_id="claim-long-unit",
        observation_id="hospital-one",
        field_name="Nurse",
        reported_value=334.14,
        unit=unit,
        source_id="source-hospital",
    )

    assert claim.unit == unit
