import hashlib
import json

import pytest

from hikari.datasets.aggregation import SCIENTIFIC_AGGREGATION_OPERATORS, ScientificAggregationConfig, aggregate_dataset
from hikari.datasets.profile import read_dataset


_MEASURE = {
    "value_field": "reading", "quantity_field": "quantity", "quantity": "response-count",
    "unit_field": "unit", "unit": "count", "definition_field": "definition", "definition": "fictional eligible responses",
}
_WEIGHT = {
    "value_field": "weights", "quantity_field": "weight_kind", "quantity": "sampling-weight",
    "unit_field": "weight_unit", "unit": "1", "definition_field": "weight_definition", "definition": "approved design weight",
}
_DENOMINATOR = {
    "value_field": "eligible", "quantity_field": "eligible_kind", "quantity": "eligible-count",
    "unit_field": "eligible_unit", "unit": "count", "definition_field": "eligible_definition", "definition": "eligible response frame",
}


def _record(identifier, value, **updates):
    return {"id": identifier, "region": "north", "period": "2020", "reading": value,
            "quantity": "response-count", "unit": "count", "definition": "fictional eligible responses", **updates}


def _data(tmp_path, rows):
    path = tmp_path / "records.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return path, read_dataset(path)


def _config(operation="sum", **updates):
    return ScientificAggregationConfig.model_validate({
        "operation": operation, "measure": _MEASURE, "group_fields": ["region"], "member_key_fields": ["id"],
        "compatibility_fields": ["period"], "disjoint_members_declared": True,
        "scientific_rationale": "Fictional review authorizes this calculation over disjoint established members.",
        **updates,
    })


def test_exact_decimal_aggregation_keeps_source_and_input_record_lineage(tmp_path):
    path, dataset = _data(tmp_path, [_record("a", "0.1"), _record("b", "0.2")])
    result = aggregate_dataset(dataset, _config())
    assert result.source.source_sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    (group,) = result.groups
    assert group.value == "0.3" and group.exact_result == "3/10"
    assert group.included_record_numbers == (1, 2) and group.rounding_applied is False
    assert group.unit == "count" and group.status == "calculated"


def test_mandatory_duplicates_compatibility_and_missing_policy(tmp_path):
    _, dataset = _data(tmp_path, [
        _record("a", 5), _record("b", 3), _record("b", 3),
        _record("c", None, region="south"), _record("d", 2, region="south"),
        _record("e", 2, region="west"), _record("f", 4, region="west", period="2021"),
        _record("g", None, region="east", unit="rate"), _record("h", 1, region="east"),
    ])
    by_region = {item.group["region"]: item for item in aggregate_dataset(dataset, _config()).groups}
    assert by_region["north"].status == "abstained" and by_region["north"].duplicate_record_numbers == (2, 3)
    assert by_region["south"].status == "abstained" and by_region["south"].excluded_records[0].record_number == 4
    assert by_region["west"].status == "abstained"
    assert by_region["east"].status == "abstained"
    accepted = aggregate_dataset(dataset, _config("mean", missing_policy="omit"))
    groups = {item.group["region"]: item for item in accepted.groups}
    assert groups["south"].value == "2" and groups["south"].included_record_numbers == (5,)
    assert groups["east"].value is None and groups["west"].value is None
    assert groups["north"].value is None


def test_weighted_and_pooled_formulas_produce_exact_rational_lineage(tmp_path):
    rows = [
        _record("a", "1", weights="1", weight_unit="1", weight_kind="sampling-weight",
                weight_definition="approved design weight", eligible="4", eligible_unit="count",
                eligible_kind="eligible-count", eligible_definition="eligible response frame"),
        _record("b", "3", weights="2", weight_unit="1", weight_kind="sampling-weight",
                weight_definition="approved design weight", eligible="6", eligible_unit="count",
                eligible_kind="eligible-count", eligible_definition="eligible response frame"),
    ]
    _, dataset = _data(tmp_path, rows)
    (weighted,) = aggregate_dataset(dataset, _config("weighted_mean", weight=_WEIGHT)).groups
    assert weighted.exact_result == "7/3" and weighted.rounding_applied
    assert (weighted.numerator, weighted.denominator) == ("7", "3")
    (pooled,) = aggregate_dataset(dataset, _config("pooled_ratio", denominator=_DENOMINATOR)).groups
    assert pooled.value == "0.4" and pooled.exact_result == "2/5"
    assert (pooled.numerator, pooled.denominator) == ("4", "10")
    assert pooled.unit == "1"
    invalid = [{**rows[0], "reading": "5"}, rows[1]]
    _, bad = _data(tmp_path, invalid)
    (abstained,) = aggregate_dataset(bad, _config("pooled_ratio", denominator=_DENOMINATOR)).groups
    assert abstained.status == "abstained"


def test_operator_does_not_assert_disjointness_and_requires_reviewable_quantity_contract(tmp_path):
    path, dataset = _data(tmp_path, [_record("a", 5)])
    operator = SCIENTIFIC_AGGREGATION_OPERATORS["scientific_aggregation"]
    config = _config(disjoint_members_declared=False)
    result = operator.execute(config, {"dataset": path}, workspace=tmp_path, provider=None)
    report = json.loads(result["report"])
    assert report["groups"][0]["status"] == "abstained"
    assert report["methodology"]["disjoint_members_declared"] is False
    assert path.name not in result["report"].decode()
    count = aggregate_dataset(dataset, _config("count", disjoint_members_declared=False))
    assert count.groups[0].value == "1"
    with pytest.raises(ValueError, match="weight"):
        _config("weighted_mean")
