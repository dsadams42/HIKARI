from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.models import (
    AcquisitionBudget,
    AcquisitionMode,
    RetrievalRequest,
    RetrievedArtifact,
    SearchRequest,
    SearchResponse,
)
from hikari.demonstrations.source_preparation import (
    prepare_source_packets,
    review_prepared_sources,
)
from hikari.demonstrations.sources import load_source_packet


class _ReviewProvider(AcquisitionProvider):
    def __init__(self, root: Path) -> None:
        super().__init__(
            cache_root=root / "provider-cache",
            budget=AcquisitionBudget(max_requests=10, max_results=10, max_bytes=100_000),
        )

    def retrieve(self, request: RetrievalRequest) -> RetrievedArtifact:
        content = b"The historical observation reports 10 people."
        return RetrievedArtifact(
            request_id=request.request_id,
            uri=request.uri,
            mode=AcquisitionMode.LIVE,
            provider="codex-web",
            media_type="text/markdown",
            content=content,
            content_hash=hashlib.sha256(content).hexdigest(),
        )

    def search(self, request: SearchRequest) -> SearchResponse:
        return SearchResponse(
            request_id=request.request_id,
            query=request.query,
            mode=AcquisitionMode.LIVE,
            provider="codex-web",
            candidates=(),
        )


def _pair(root: Path, rows: list[dict[str, str]]) -> Path:
    folder = root / "demo-one"
    folder.mkdir(parents=True)
    (folder / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    with (folder / "output.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return folder


def test_prepares_generic_source_columns_and_deduplicates_urls(tmp_path: Path) -> None:
    folder = _pair(
        tmp_path / "project",
        [
            {
                "item_id": "row-one",
                "facility_name": "First Facility",
                "value": "10",
                "source_url": "https://example.org/report",
                "source_urls": "https://example.org/report; https://example.org/other",
            },
            {
                "item_id": "row-two",
                "facility_name": "Second Facility",
                "value": "20",
                "source_url": "https://example.org/report",
                "source_urls": "",
            },
        ],
    )

    report = prepare_source_packets(tmp_path / "project", format_hint="generic")

    packet = load_source_packet(folder)
    assert packet is not None
    assert len(packet.sources) == 2
    assert {source.cited_uri for source in packet.sources} == {
        "https://example.org/report",
        "https://example.org/other",
    }
    assert {claim.observation_id for claim in packet.claims} == {"row-one", "row-two"}
    assert report.output_rows_with_sources == 2
    assert report.indexed_output_rows == 2
    assert report.unique_source_count == 2


def test_preparation_reports_unique_sources_across_demonstrations(tmp_path: Path) -> None:
    project = tmp_path / "project"
    _pair(
        project,
        [
            {
                "item_id": "row-one",
                "facility_name": "First Facility",
                "source_url": "https://example.org/report",
            }
        ],
    )
    second = project / "demo-two"
    second.mkdir()
    (second / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    (second / "output.csv").write_text(
        "item_id,facility_name,source_url\n"
        "row-two,Second Facility,https://example.org/report\n",
        encoding="utf-8",
    )

    report = prepare_source_packets(project)

    assert report.demonstration_count == 2
    assert report.unique_source_count == 1


def test_oasis_preparation_maps_direct_count_quote_value_and_group(tmp_path: Path) -> None:
    folder = _pair(
        tmp_path / "project",
        [
            {
                "item_id": "restaurant-one",
                "facility_name": "Example Restaurant",
                "evidence_role": "direct_occupancy",
                "lead_index": "0",
                "qaqc_status": "verified",
                "source_url": "https://example.org/incident",
                "source_urls": "https://example.org/incident",
            }
        ],
    )
    evidence = folder / "evidence"
    evidence.mkdir()
    (evidence / "raw-harvest-evidence.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "occupancy_leads": [
                    {
                        "source_url": "https://example.org/incident",
                        "evidence_quote": "The 25 guests were evacuated.",
                        "location": {"facility_name": "Example Restaurant"},
                        "occupancy_data": [{"count": 25, "group_type": "guests"}],
                    }
                ],
                "component_leads": [],
                "component_bundles": [],
                "allocated_component_leads": [],
            }
        ),
        encoding="utf-8",
    )

    report = prepare_source_packets(tmp_path / "project", format_hint="structured")

    packet = load_source_packet(folder)
    assert packet is not None
    assert report.format_counts == {"structured": 1}
    assert len(packet.claims) == 1
    claim = packet.claims[0]
    assert claim.observation_id == "restaurant-one"
    assert claim.field_name == "count_guests"
    assert claim.reported_value == 25
    assert claim.unit == "people"
    assert claim.supporting_quote == "The 25 guests were evacuated."
    assert claim.metadata["qaqc_status"] == "verified"


def test_oasis_preparation_maps_component_arguments_and_all_sources(tmp_path: Path) -> None:
    folder = _pair(
        tmp_path / "project",
        [
            {
                "item_id": "plant-one",
                "facility_name": "Example Plant",
                "evidence_role": "component_bundle",
                "lead_index": "0",
                "qaqc_status": "verified",
                "source_url": "https://example.org/employees",
                "source_urls": "https://example.org/employees; https://example.org/area",
            }
        ],
    )
    evidence = folder / "evidence"
    evidence.mkdir()
    (evidence / "raw-harvest-evidence.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "occupancy_leads": [],
                "component_leads": [
                    {
                        "source_url": "https://example.org/employees",
                        "evidence_quote": "The plant employs 100 people.",
                        "location": {"facility_name": "Example Plant"},
                        "component_data": [
                            {"component_type": "emp", "value": 100, "unit": "employees"}
                        ],
                    }
                ],
                "component_bundles": [],
                "allocated_component_leads": [],
            }
        ),
        encoding="utf-8",
    )

    prepare_source_packets(tmp_path / "project", format_hint="auto")

    packet = load_source_packet(folder)
    assert packet is not None
    assert {source.cited_uri for source in packet.sources} == {
        "https://example.org/employees",
        "https://example.org/area",
    }
    employee = next(claim for claim in packet.claims if claim.field_name == "emp")
    assert employee.reported_value == 100
    assert employee.supporting_quote == "The plant employs 100 people."
    assert any(
        claim.source_id == next(
            source.source_id
            for source in packet.sources
            if source.cited_uri == "https://example.org/area"
        )
        for claim in packet.claims
    )


def test_preparation_writes_portable_manifest_and_index(tmp_path: Path) -> None:
    folder = _pair(
        tmp_path / "project",
        [
            {
                "item_id": "row-one",
                "facility_name": "Facility",
                "source_url": "https://example.org/report",
            }
        ],
    )

    prepare_source_packets(tmp_path / "project")

    manifest = json.loads(
        (folder / "evidence" / "source-manifest.json").read_text(encoding="utf-8")
    )
    index = json.loads(
        (folder / "evidence" / "source-evidence-index.json").read_text(encoding="utf-8")
    )
    assert manifest["schema_version"] == 1
    assert manifest["sources"][0]["source_id"].startswith("source-")
    assert index["claims"][0]["source_id"] == manifest["sources"][0]["source_id"]


def test_live_review_hydrates_portable_provisional_snapshot(tmp_path: Path) -> None:
    folder = _pair(
        tmp_path / "project",
        [
            {
                "item_id": "row-one",
                "facility_name": "Facility",
                "source_url": "https://example.org/report",
            }
        ],
    )
    prepare_source_packets(tmp_path / "project")

    report = review_prepared_sources(
        tmp_path / "project",
        tmp_path / "workspace",
        _ReviewProvider(tmp_path),
    )

    packet = load_source_packet(folder)
    assert packet is not None
    source = packet.sources[0]
    assert report.reviewed_source_count == 1
    assert source.fidelity == "model_mediated_provisional"
    assert source.status == "human_review_required"
    assert source.snapshot_path is not None
    assert (folder / "evidence" / source.snapshot_path).read_bytes().startswith(b"The historical")
    assert (folder / "evidence" / "source-review.json").is_file()
