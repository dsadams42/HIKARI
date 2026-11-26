from __future__ import annotations

import json
from pathlib import Path

from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.profiling import (
    compare_json_profiles,
    profile_csv,
    profile_json,
)


def test_json_profile_flattens_arbitrary_nested_structures() -> None:
    profile = profile_json(
        {
            "objective": "collect temperature",
            "location": {"country": "AA", "regions": ["north", "south"]},
            "constraints": [{"name": "minimum", "value": 5}],
        }
    )

    by_path = {field.path: field for field in profile.fields}
    assert by_path["objective"].values == ("collect temperature",)
    assert by_path["location.country"].values == ("AA",)
    assert by_path["location.regions[]"].values == ("north", "south")
    assert by_path["constraints[].name"].values == ("minimum",)
    assert by_path["constraints[].value"].inferred_types == ("integer",)


def test_json_comparison_separates_stable_and_variable_task_values() -> None:
    comparison = compare_json_profiles(
        [
            profile_json({"objective": "temperature", "region": "north", "limit": 5}),
            profile_json({"objective": "temperature", "region": "south", "limit": 10}),
        ]
    )

    assert comparison.stable_values == {"objective": "temperature"}
    assert comparison.variable_values == {
        "limit": (5, 10),
        "region": ("north", "south"),
    }


def test_identical_multi_value_arrays_are_stable_configuration() -> None:
    required = ["publisher", "coverage", "resolution", "license"]

    comparison = compare_json_profiles(
        [
            profile_json({"required_fields": required, "theme": "elevation"}),
            profile_json({"required_fields": required, "theme": "land_cover"}),
        ]
    )

    assert comparison.stable_values["required_fields[]"] == required
    assert "required_fields[]" not in comparison.variable_values


def test_csv_profile_reports_types_missingness_ranges_and_candidate_roles() -> None:
    table = profile_csv(
        "id,category,value,source_url,observation_date,region\n"
        "1,common,10,https://example.test/a,2026-01-01,north\n"
        "2,common,,https://example.test/b,2026-01-02,north\n"
        "3,rare,100,https://example.test/c,2026-01-03,south\n"
        "4,common,20,https://example.test/d,2026-01-04,south\n"
    )

    columns = {column.name: column for column in table.columns}
    assert table.record_count == 4
    assert columns["id"].inferred_type == "integer"
    assert columns["id"].unique_count == 4
    assert "identifier" in columns["id"].candidate_roles
    assert columns["value"].missing_count == 1
    assert columns["value"].missing_rate == 0.25
    assert columns["value"].numeric_min == 10
    assert columns["value"].numeric_max == 100
    assert "source_url" in columns["source_url"].candidate_roles
    assert "temporal" in columns["observation_date"].candidate_roles
    assert "geographic" in columns["region"].candidate_roles


def test_representative_sampling_preserves_missing_rare_and_boundaries() -> None:
    csv_text = (
        "id,category,value\n"
        "1,common,10\n"
        "2,common,\n"
        "3,rare,100\n"
        "4,common,20\n"
        "5,common,30\n"
    )

    first = profile_csv(csv_text, max_representative_records=4)
    second = profile_csv(csv_text, max_representative_records=4)

    assert first.representative_records == second.representative_records
    records = {record.row_number: record for record in first.representative_records}
    assert 2 in records and "missing:value" in records[2].selection_reasons
    assert 3 in records and "rare:category=rare" in records[3].selection_reasons
    assert any("minimum:value" in record.selection_reasons for record in records.values())
    assert any("maximum:value" in record.selection_reasons for record in records.values())
    assert len(records) <= 4


def test_many_missing_rows_do_not_displace_numeric_boundaries() -> None:
    rows = ["id,value,category"]
    rows.extend(f"{index},,common" for index in range(1, 13))
    rows.extend(("13,1,common", "14,999,rare"))

    profile = profile_csv("\n".join(rows) + "\n", max_representative_records=12)
    reasons = {
        reason
        for record in profile.representative_records
        for reason in record.selection_reasons
    }

    assert "missing:value" in reasons
    assert "minimum:value" in reasons
    assert "maximum:value" in reasons
    assert "rare:category=rare" in reasons


def test_ingestion_attaches_profiles_without_changing_original_artifacts(
    tmp_path: Path,
) -> None:
    source = tmp_path / "project"
    pair = source / "example_001"
    pair.mkdir(parents=True)
    input_content = json.dumps({"region": "north", "objective": "temperature"})
    output_content = "station,value\nA,12\nB,\n"
    (pair / "input.json").write_text(input_content, encoding="utf-8")
    (pair / "output.csv").write_text(output_content, encoding="utf-8")

    collection = ingest_collection(source, tmp_path / "internal", project_id="project")
    demonstration = collection.demonstrations[0]

    assert demonstration.task_input.profile is not None
    assert demonstration.task_output.profile is not None
    assert demonstration.task_output.profile["record_count"] == 2
    assert demonstration.task_input.original_content == input_content
