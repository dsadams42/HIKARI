from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from hikari.demonstrations.ingestion import (
    DemonstrationIngestionError,
    ingest_collection,
)
from hikari.demonstrations.sources import (
    EvidenceRelationshipStatus,
    EvidenceVerificationStatus,
    HistoricalCandidateClaim,
    HistoricalSourcePacket,
)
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
    verified_link: bool = True,
) -> None:
    evidence = folder / "evidence"
    snapshot = evidence / snapshot_path
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(content)
    manifest = {
        "schema_version": 2,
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
        "schema_version": 2,
        "claims": [
            {
                "claim_id": "claim-1",
                "observation_id": "facility-1",
                "row_index": 0,
                "field_name": "employee_count",
                "reported_value": "42",
                "unit": "employees",
            }
        ],
        "citation_scopes": [
            {
                "scope_id": "scope-1",
                "observation_id": "facility-1",
                "claim_ids": ["claim-1"],
                "source_ids": ["source-1"],
            }
        ],
        "evidence_links": [
            {
                "link_id": "link-1",
                "claim_id": "claim-1",
                "source_id": "source-1",
                "segment_id": "segment-1",
                "supporting_quote": "employs 42 people",
                "excerpt": "Example Plant employs 42 people at this site.",
                "relationship_status": "supported",
                "verification_status": "verified",
                "character_start": 14,
                "character_end": 31,
                "value_match": True,
                "unit_match": True,
            }
        ],
    }
    if not verified_link:
        index["evidence_links"] = []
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
    assert packet.evidence_links[0].source_id == packet.sources[0].source_id
    assert packet.sources[0].artifact_id is not None
    assert ArtifactStore(tmp_path / "internal" / "artifacts").read_bytes(
        packet.sources[0].artifact_id
    ) == content


def test_ingestion_carries_operational_evidence_readiness_into_metadata(
    tmp_path: Path,
) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    _write_packet(folder, b"Example Plant employs 42 people at this site.")
    readiness = {
        "demonstration_id": "example",
        "status": "ready",
        "candidate_claim_count": 1,
        "selected_claim_count": 1,
        "verified_selected_claim_count": 1,
        "verified_observation_count": 1,
        "required_verified_claim_count": 1,
        "required_verified_observation_count": 1,
        "batch_count": 1,
        "completed_batch_count": 1,
    }
    (folder / "evidence" / "source-linking.json").write_text(
        json.dumps({"schema_version": 1, "readiness": readiness}),
        encoding="utf-8",
    )

    collection = ingest_collection(
        source, tmp_path / "internal", project_id="project"
    )

    assert collection.demonstrations[0].metadata[
        "historical_evidence_readiness"
    ] == readiness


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
        "schema_version": 2,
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
        '{"schema_version": 2, "claims": [], "citation_scopes": [], "evidence_links": []}',
        encoding="utf-8",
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
    _write_packet(folder, content, snapshot_path="source_artifacts/source-1/original.pdf",
                  media_type="application/pdf", verified_link=False)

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

    claim = HistoricalCandidateClaim(
        claim_id="claim-long-unit",
        observation_id="hospital-one",
        row_index=0,
        field_name="Nurse",
        reported_value=334.14,
        unit=unit,
    )

    assert claim.unit == unit


def test_schema_v2_separates_claims_citation_scopes_and_evidence_links() -> None:
    packet = HistoricalSourcePacket.model_validate(
        {
            "schema_version": 2,
            "sources": [
                {
                    "source_id": "source-one",
                    "cited_uri": "https://example.org/one",
                    "provider": "historical-citation",
                    "fidelity": "normalized_source",
                    "status": "cited",
                },
                {
                    "source_id": "source-two",
                    "cited_uri": "https://example.org/two",
                    "provider": "historical-citation",
                    "fidelity": "normalized_source",
                    "status": "cited",
                },
            ],
            "claims": [
                {
                    "claim_id": "claim-employees",
                    "observation_id": "row-one",
                    "row_index": 0,
                    "field_name": "employee_count",
                    "reported_value": 42,
                    "unit": "employees",
                },
                {
                    "claim_id": "claim-area",
                    "observation_id": "row-one",
                    "row_index": 0,
                    "field_name": "reported_area",
                    "reported_value": 1000,
                    "unit": "m2",
                },
            ],
            "citation_scopes": [
                {
                    "scope_id": "scope-row-one",
                    "observation_id": "row-one",
                    "claim_ids": ["claim-employees", "claim-area"],
                    "source_ids": ["source-one", "source-two"],
                }
            ],
            "evidence_links": [
                {
                    "link_id": "link-employees-one",
                    "claim_id": "claim-employees",
                    "source_id": "source-one",
                    "segment_id": "segment-one",
                    "supporting_quote": "The site employs 42 people.",
                    "relationship_status": "supported",
                    "verification_status": "verified",
                    "character_start": 0,
                    "character_end": 28,
                    "value_match": True,
                    "unit_match": True,
                },
                {
                    "link_id": "link-employees-two",
                    "claim_id": "claim-employees",
                    "source_id": "source-two",
                    "segment_id": "segment-two",
                    "supporting_quote": "There are 42 employees at the site.",
                    "relationship_status": "supported",
                    "verification_status": "verified",
                    "character_start": 10,
                    "character_end": 45,
                    "value_match": True,
                    "unit_match": True,
                },
                {
                    "link_id": "link-area-one",
                    "claim_id": "claim-area",
                    "source_id": "source-one",
                    "segment_id": "segment-one",
                    "supporting_quote": "The building covers 1,000 m2.",
                    "relationship_status": "partially_supported",
                    "verification_status": "verified",
                    "character_start": 29,
                    "character_end": 59,
                    "value_match": True,
                    "unit_match": True,
                },
            ],
        }
    )

    assert not hasattr(packet.claims[0], "source_id")
    assert packet.citation_scopes[0].source_ids == ("source-one", "source-two")
    assert len([item for item in packet.evidence_links if item.claim_id == "claim-employees"]) == 2
    assert len([item for item in packet.evidence_links if item.source_id == "source-one"]) == 2
    assert packet.evidence_links[0].relationship_status is EvidenceRelationshipStatus.SUPPORTED
    assert packet.evidence_links[0].verification_status is EvidenceVerificationStatus.VERIFIED


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"claim_id": "claim-missing"}, "unknown claim"),
        ({"source_id": "source-missing"}, "unknown source"),
        ({"character_start": 20, "character_end": 10}, "character_end"),
        ({"supporting_quote": ""}, "supporting quote"),
    ],
)
def test_schema_v2_rejects_invalid_verified_links(
    update: dict[str, object], message: str
) -> None:
    link = {
        "link_id": "link-one",
        "claim_id": "claim-one",
        "source_id": "source-one",
        "segment_id": "segment-one",
        "supporting_quote": "The reported value is 12.",
        "relationship_status": "supported",
        "verification_status": "verified",
        "character_start": 0,
        "character_end": 25,
    }
    link.update(update)

    with pytest.raises(ValueError, match=message):
        HistoricalSourcePacket.model_validate(
            {
                "schema_version": 2,
                "sources": [
                    {
                        "source_id": "source-one",
                        "cited_uri": "https://example.org/source",
                        "provider": "historical-citation",
                        "fidelity": "normalized_source",
                        "status": "cited",
                    }
                ],
                "claims": [
                    {
                        "claim_id": "claim-one",
                        "observation_id": "row-one",
                        "row_index": 0,
                        "field_name": "value",
                        "reported_value": 12,
                    }
                ],
                "citation_scopes": [
                    {
                        "scope_id": "scope-one",
                        "observation_id": "row-one",
                        "claim_ids": ["claim-one"],
                        "source_ids": ["source-one"],
                    }
                ],
                "evidence_links": [link],
            }
        )


def test_schema_v2_rejects_duplicate_cross_record_ids() -> None:
    with pytest.raises(ValueError, match="link IDs must be unique"):
        HistoricalSourcePacket.model_validate(
            {
                "schema_version": 2,
                "sources": [],
                "claims": [],
                "citation_scopes": [],
                "evidence_links": [
                    {
                        "link_id": "link-one",
                        "claim_id": "claim-one",
                        "source_id": "source-one",
                        "relationship_status": "unsupported",
                        "verification_status": "unverified",
                    },
                    {
                        "link_id": "link-one",
                        "claim_id": "claim-one",
                        "source_id": "source-one",
                        "relationship_status": "unsupported",
                        "verification_status": "unverified",
                    },
                ],
            }
        )


def test_schema_v1_packet_requires_regeneration() -> None:
    with pytest.raises(ValueError, match="regenerate"):
        HistoricalSourcePacket.model_validate(
            {"schema_version": 1, "sources": [], "claims": []}
        )


def test_ingestion_rejects_verified_quote_absent_from_snapshot(tmp_path: Path) -> None:
    source = tmp_path / "project"
    folder = _write_pair(source)
    _write_packet(folder, b"Example Plant employs 30 people at this site.")

    with pytest.raises(DemonstrationIngestionError, match="quote"):
        ingest_collection(source, tmp_path / "internal", project_id="project")
