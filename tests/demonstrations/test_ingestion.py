from __future__ import annotations

import json
from pathlib import Path

import pytest

from hikari.demonstrations.ingestion import (
    DemonstrationIngestionError,
    ingest_collection,
)
from hikari.demonstrations.models import DatasetPartition, IssueSeverity


def write_pair(
    root: Path,
    name: str,
    task_input: dict[str, object],
    output: str,
) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "input.json").write_text(
        json.dumps(task_input, indent=2), encoding="utf-8"
    )
    (folder / "output.csv").write_text(output, encoding="utf-8")


def test_ingests_multiple_pairs_context_evidence_and_generated_manifest(
    tmp_path: Path,
) -> None:
    source = tmp_path / "environmental_project"
    write_pair(
        source,
        "example_001",
        {"region": "north", "attribute": "temperature"},
        "station,value,unit\nA,12.0,C\n",
    )
    write_pair(
        source,
        "example_002",
        {"region": "south", "attribute": "temperature"},
        "station,value,unit\nB,19.0,C\n",
    )
    (source / "project_context.md").write_text(
        "All reported temperatures use Celsius.", encoding="utf-8"
    )
    evidence = source / "example_001" / "evidence"
    evidence.mkdir()
    (evidence / "report.txt").write_text("Station A reported 12 C.", encoding="utf-8")

    collection = ingest_collection(
        source,
        tmp_path / "internal",
        project_id="environmental-monitoring",
        partition=DatasetPartition.ADAPTATION,
    )

    assert collection.project_id == "environmental-monitoring"
    assert len(collection.demonstrations) == 2
    assert collection.supplementary_context is not None
    assert collection.supplementary_context.original_content.startswith("All reported")
    assert len(collection.demonstrations[0].evidence_artifact_ids) == 1
    assert all(
        demonstration.partition is DatasetPartition.ADAPTATION
        for demonstration in collection.demonstrations
    )
    manifest = json.loads(
        (tmp_path / "internal" / "collection-manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["collection_id"] == collection.collection_id
    assert len(manifest["demonstrations"]) == 2


def test_demonstration_identifiers_are_stable_across_ingestions(tmp_path: Path) -> None:
    source = tmp_path / "project"
    write_pair(source, "example_001", {"target": "alpha"}, "id,value\n1,10\n")

    first = ingest_collection(source, tmp_path / "first", project_id="project")
    second = ingest_collection(source, tmp_path / "second", project_id="project")

    assert first.collection_id == second.collection_id
    assert first.demonstrations[0].demonstration_id == second.demonstrations[0].demonstration_id
    assert first.demonstrations[0].task_input.content_hash == second.demonstrations[0].task_input.content_hash
    assert first.demonstrations[0].task_output.content_hash == second.demonstrations[0].task_output.content_hash


def test_duplicate_pairs_are_reported_without_inflating_demonstration_count(
    tmp_path: Path,
) -> None:
    source = tmp_path / "project"
    task = {"target": "alpha"}
    output = "id,value\n1,10\n"
    write_pair(source, "example_001", task, output)
    write_pair(source, "example_002", task, output)

    collection = ingest_collection(source, tmp_path / "internal", project_id="project")

    assert len(collection.demonstrations) == 1
    assert len(collection.issues) == 1
    assert collection.issues[0].severity is IssueSeverity.WARNING
    assert collection.issues[0].code == "duplicate_demonstration"


@pytest.mark.parametrize(
    ("missing_name", "present_name"),
    [("input.json", "output.csv"), ("output.csv", "input.json")],
)
def test_malformed_pair_aborts_collection_without_partial_manifest(
    tmp_path: Path,
    missing_name: str,
    present_name: str,
) -> None:
    source = tmp_path / "project"
    write_pair(source, "valid", {"target": "alpha"}, "id,value\n1,10\n")
    malformed = source / "malformed"
    malformed.mkdir()
    content = "{}" if present_name.endswith(".json") else "id,value\n1,10\n"
    (malformed / present_name).write_text(content, encoding="utf-8")
    internal = tmp_path / "internal"

    with pytest.raises(DemonstrationIngestionError) as caught:
        ingest_collection(source, internal, project_id="project")

    assert missing_name in str(caught.value)
    assert not (internal / "collection-manifest.json").exists()


def test_invalid_json_and_invalid_csv_are_rejected(tmp_path: Path) -> None:
    source = tmp_path / "project"
    pair = source / "example"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text("{not json", encoding="utf-8")
    (pair / "output.csv").write_text("", encoding="utf-8")

    with pytest.raises(DemonstrationIngestionError) as caught:
        ingest_collection(source, tmp_path / "internal", project_id="project")

    assert {issue.code for issue in caught.value.issues} == {
        "invalid_json_input",
        "empty_csv_output",
    }


def test_duplicate_csv_headers_are_rejected_before_profiling(tmp_path: Path) -> None:
    source = tmp_path / "project"
    write_pair(source, "example", {"target": "alpha"}, "value,value\n1,2\n")

    with pytest.raises(DemonstrationIngestionError) as caught:
        ingest_collection(source, tmp_path / "internal", project_id="project")

    assert {issue.code for issue in caught.value.issues} == {"duplicate_csv_header"}


@pytest.mark.parametrize("extra_name", ["alternate.json", "alternate.csv"])
def test_multiple_root_input_or_output_candidates_are_rejected(
    tmp_path: Path, extra_name: str
) -> None:
    source = tmp_path / "project"
    write_pair(source, "example", {"target": "alpha"}, "value\n1\n")
    (source / "example" / extra_name).write_text(
        "{}" if extra_name.endswith(".json") else "value\n2\n",
        encoding="utf-8",
    )

    with pytest.raises(DemonstrationIngestionError) as caught:
        ingest_collection(source, tmp_path / "internal", project_id="project")

    assert {issue.code for issue in caught.value.issues} == {
        "multiple_pair_candidates"
    }
