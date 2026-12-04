from __future__ import annotations

import csv
import json
from pathlib import Path

from hikari.demonstrations.source_preparation import prepare_source_packets
from hikari.demonstrations.sources import load_source_packet


def _pair(root: Path, rows: list[dict[str, str]], name: str = "demo-one") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "input.json").write_text('{"country": "Germany"}', encoding="utf-8")
    with (folder / "output.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return folder


def test_prepares_generic_claims_and_citations_from_arbitrary_columns(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    folder = _pair(
        project,
        [
            {
                "record_key": "alpha",
                "measurement": "42",
                "unit_label": "widgets",
                "primary_reference": "https://example.org/report",
                "other_material": (
                    '["https://example.org/report", "https://example.org/other"]'
                ),
                "context_note": "Discussed at https://example.org/context in the appendix",
                "empty_value": "",
            }
        ],
    )

    report = prepare_source_packets(project)

    packet = load_source_packet(folder)
    assert packet is not None
    assert packet.schema_version == 2
    assert {source.cited_uri for source in packet.sources} == {
        "https://example.org/report",
        "https://example.org/other",
        "https://example.org/context",
    }
    assert {claim.field_name for claim in packet.claims} == {
        "record_key",
        "measurement",
        "unit_label",
        "context_note",
    }
    assert all(not hasattr(claim, "source_id") for claim in packet.claims)
    assert len(packet.citation_scopes) == 1
    scope = packet.citation_scopes[0]
    assert set(scope.claim_ids) == {claim.claim_id for claim in packet.claims}
    assert set(scope.source_ids) == {source.source_id for source in packet.sources}
    assert packet.evidence_links == ()
    assert report.output_rows_with_sources == 1
    assert report.indexed_output_rows == 1
    assert report.unique_source_count == 3
    assert report.claim_count == 4


def test_preparation_is_stable_and_deduplicates_repeated_citations(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    folder = _pair(
        project,
        [
            {
                "name": "First",
                "value": "10",
                "citation": "https://example.org/report; https://example.org/report",
            },
            {
                "name": "Second",
                "value": "20",
                "citation": "https://example.org/report",
            },
        ],
    )

    first = prepare_source_packets(project)
    first_packet = load_source_packet(folder)
    second = prepare_source_packets(project)
    second_packet = load_source_packet(folder)

    assert first_packet == second_packet
    assert first.unique_source_count == second.unique_source_count == 1
    assert len(first_packet.sources) == 1
    assert len(first_packet.citation_scopes) == 2
    assert len({claim.claim_id for claim in first_packet.claims}) == 4


def test_preparation_ignores_project_specific_execution_trace(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    folder = _pair(
        project,
        [
            {
                "name": "Example",
                "reported_value": "7",
                "citation": "https://example.org/report",
            }
        ],
    )
    evidence = folder / "evidence"
    evidence.mkdir()
    (evidence / "raw-harvest-evidence.json").write_text(
        json.dumps(
            {
                "occupancy_leads": [
                    {
                        "source_url": "https://privileged.example/hidden",
                        "component_data": [
                            {"component_type": "secret_field", "value": 999}
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    prepare_source_packets(project)

    packet = load_source_packet(folder)
    assert packet is not None
    assert {source.cited_uri for source in packet.sources} == {
        "https://example.org/report"
    }
    assert {claim.field_name for claim in packet.claims} == {
        "name",
        "reported_value",
    }


def test_rows_without_citations_create_no_packet_claims(tmp_path: Path) -> None:
    project = tmp_path / "project"
    folder = _pair(
        project,
        [{"name": "Uncited", "measurement": "12", "notes": ""}],
    )

    report = prepare_source_packets(project)

    packet = load_source_packet(folder)
    assert packet is not None
    assert packet.sources == ()
    assert packet.claims == ()
    assert packet.citation_scopes == ()
    assert report.output_rows_with_sources == 0
    assert report.indexed_output_rows == 0


def test_preparation_reports_unique_sources_across_demonstrations(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    _pair(
        project,
        [{"name": "First", "citation": "https://example.org/report"}],
    )
    _pair(
        project,
        [{"name": "Second", "citation": "https://example.org/report"}],
        name="demo-two",
    )

    report = prepare_source_packets(project)

    assert report.demonstration_count == 2
    assert report.unique_source_count == 1


def test_preparation_regenerates_a_stale_schema_v1_packet(tmp_path: Path) -> None:
    project = tmp_path / "project"
    folder = _pair(
        project,
        [{"name": "Example", "value": "12", "citation": "https://example.org/report"}],
    )
    evidence = folder / "evidence"
    evidence.mkdir()
    (evidence / "source-manifest.json").write_text(
        json.dumps({"schema_version": 1, "sources": []}), encoding="utf-8"
    )
    (evidence / "source-evidence-index.json").write_text(
        json.dumps({"schema_version": 1, "claims": []}), encoding="utf-8"
    )

    report = prepare_source_packets(project)

    packet = load_source_packet(folder)
    assert packet is not None
    assert packet.schema_version == 2
    assert report.claim_count == 2
