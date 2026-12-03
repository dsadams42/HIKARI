import hashlib
import json

import pytest

from hikari.datasets.comparison import DATASET_COMPARISON_OPERATORS, DatasetComparisonConfig, compare_datasets
from hikari.datasets.profile import read_dataset


def _write(path, records):
    path.write_text(json.dumps(records), encoding="utf-8")
    return path


def test_compares_composite_keys_and_preserves_duplicate_and_unkeyed_evidence(tmp_path):
    baseline = _write(tmp_path / "baseline.json", [
        {"site": "north", "id": "01", "value": 4, "null_field": None},
        {"site": "south", "id": "01", "value": 5},
        {"site": "north", "id": "02", "value": 12},
        {"site": "north", "id": "02", "value": 13},
        {"site": "north", "id": None, "value": 14},
        {"site": "north", "id": "03", "value": 20},
    ])
    candidate = _write(tmp_path / "candidate.json", [
        {"site": "north", "id": "01", "value": 6},
        {"site": "south", "id": "01", "value": 5},
        {"site": "north", "id": "02", "value": 12},
        {"site": "north", "id": 3, "value": 20},
    ])
    config = DatasetComparisonConfig(key_fields=("site", "id"))
    result = compare_datasets(read_dataset(baseline), read_dataset(candidate), config)
    assert result.comparison_scope == "supplied_snapshots"
    assert result.counts == {
        "baseline_only": 1, "candidate_only": 1, "changed": 1,
        "unchanged": 1, "ambiguous_key": 1, "unkeyed": 1,
    }
    assert result.baseline.source_sha256 == hashlib.sha256(baseline.read_bytes()).hexdigest()
    assert result.removed_fields == ("null_field",)
    by_status = {finding.status: finding for finding in result.findings}
    assert by_status["ambiguous_key"].baseline_record_numbers == (3, 4)
    assert by_status["ambiguous_key"].candidate_record_numbers == (3,)
    assert by_status["unkeyed"].key is None and by_status["unkeyed"].baseline_record_numbers == (5,)
    assert by_status["candidate_only"].key == ("north", 3)
    assert by_status["baseline_only"].key == ("north", "03")
    fields = {difference.field: difference for difference in by_status["changed"].field_differences}
    assert fields["null_field"].baseline_present is True and fields["null_field"].baseline_value is None
    assert fields["null_field"].candidate_present is False
    assert fields["value"].candidate_value == 6


def test_review_excerpt_bound_does_not_change_total_counts_and_explicit_field_selection(tmp_path):
    baseline = _write(tmp_path / "baseline.json", [
        {"id": index, "value": 4, "ignored": False} for index in range(5)
    ])
    candidate = _write(tmp_path / "candidate.json", [
        {"id": index, "value": 7, "ignored": True} for index in range(5)
    ])
    operator = DATASET_COMPARISON_OPERATORS["dataset_comparison"]
    inputs = {"baseline": baseline, "candidate": candidate}
    config = operator.config_model.model_validate({"key_fields": ["id"], "compare_fields": ["value"], "max_findings": 2})
    result = operator.execute(config, inputs, workspace=tmp_path, provider=None)
    assert result == operator.execute(config, inputs, workspace=tmp_path, provider=None)
    report = json.loads(result["report"])
    assert report["counts"]["changed"] == 5
    assert report["omitted_findings"] == 3
    assert report["changed_field_counts"] == {"value": 5}
    assert len(report["findings"]) == 2
    assert str(tmp_path) not in result["report"].decode()


def test_comparison_rejects_undeclared_fields_and_targeting_key_fields(tmp_path):
    path = _write(tmp_path / "source.json", [{"id": 1, "value": 2}])
    dataset = read_dataset(path)
    with pytest.raises(ValueError, match="key field"):
        compare_datasets(dataset, dataset, DatasetComparisonConfig(key_fields=("site",)))
    with pytest.raises(ValueError, match="key field"):
        DatasetComparisonConfig(key_fields=("id",), compare_fields=("id",))
    with pytest.raises(ValueError, match="comparison fields"):
        compare_datasets(dataset, dataset, DatasetComparisonConfig(key_fields=("id",), compare_fields=("absent",)))
