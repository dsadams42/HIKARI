import hashlib
import json

import pytest

from hikari.datasets.profile import DATASET_PROFILE_OPERATORS, DatasetProfileConfig, profile_dataset, read_dataset


@pytest.mark.parametrize(
    ("name", "contents", "expected"),
    [
        ("table.csv", b"\xef\xbb\xbfid,measurement\n001,3.5\n", ({"id": "001", "measurement": "3.5"},)),
        ("table.tsv", b'id\tmeasurement\n001\t"3.5"\n', ({"id": "001", "measurement": "3.5"},)),
        ("table.json", b'[{"id":"001", "measurement":3.5}]', ({"id": "001", "measurement": 3.5},)),
        ("table.jsonl", b'{"id":"001", "measurement":3.5}\n\n', ({"id": "001", "measurement": 3.5},)),
    ],
)
def test_supported_bounded_record_formats_preserve_order_types_and_source_hash(tmp_path, name, contents, expected):
    path = tmp_path / name
    path.write_bytes(contents)
    dataset = read_dataset(path)
    assert dataset.records == expected
    assert dataset.metadata.field_names == ("id", "measurement")
    assert dataset.metadata.source_sha256 == hashlib.sha256(contents).hexdigest()
    assert dataset.metadata.record_count == 1


def test_geojson_preserves_geometry_and_feature_ids_apart_from_properties(tmp_path):
    path = tmp_path / "stations.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "id": "feature-a", "properties": {"id": "station-a", "geometry": "label"},
         "geometry": {"type": "Point", "coordinates": [2, 3]}},
        {"type": "Feature", "id": "feature-b", "properties": None, "geometry": None},
    ]}), encoding="utf-8")
    dataset = read_dataset(path)
    assert dataset.records == ({"id": "station-a", "geometry": "label"}, {})
    assert dataset.feature_ids == ("feature-a", "feature-b")
    assert dataset.geometries == ({"type": "Point", "coordinates": [2, 3]}, None)
    assert dataset.metadata.crs == "OGC:CRS84"
    assert dataset.metadata.geometry_types == ("Point",)


@pytest.mark.parametrize(("name", "contents", "error"), [
    ("broken.csv", b"field,field\n1,2\n", "distinct"),
    ("bad.csv", b"x,y\n1\n", "width"),
    ("broken.json", b'[{"id":1,"id":2}]', "Duplicate JSON"),
    ("broken.jsonl", b'{"id": 1}\n[1, 2]', "record"),
    ("broken.geojson", b'{"type":"FeatureCollection","features":[{"type":"Feature","properties":{},"geometry":{"type":[]}}]}', "geometry"),
    ("holding.gpkg", b"not a layer", "GeoPackage"),
])
def test_ambiguous_invalid_or_unsupported_formats_fail_explicitly(tmp_path, name, contents, error):
    path = tmp_path / name
    path.write_bytes(contents)
    with pytest.raises(ValueError, match=error):
        read_dataset(path)


def test_metadata_sample_and_full_profiles_distinguish_scope_and_counts(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps([{"id": "001", "value": 1}, {"id": "002", "value": None},
                               {"id": "003", "value": 3}]), encoding="utf-8")
    dataset = read_dataset(path)
    metadata = profile_dataset(dataset, DatasetProfileConfig(mode="metadata"))
    assert metadata.profiled_record_count == 0
    assert metadata.columns == metadata.samples == ()
    sampled = profile_dataset(dataset, DatasetProfileConfig(mode="sample", sample_limit=2))
    assert sampled.profiled_record_count == 2
    assert [sample.row_number for sample in sampled.samples] == [1, 3]
    assert sampled.columns[1].missing_count == 0
    full = profile_dataset(dataset, DatasetProfileConfig(mode="full", sample_limit=2))
    assert full.profiled_record_count == 3
    assert full.columns[1].missing_count == 1
    assert full.columns[1].numeric_max == 3
    assert full.columns[0].inferred_type == "string"
    assert full.columns[0].candidate_roles == ("identifier",)


def test_profile_operator_serializes_the_same_result_without_source_path(tmp_path):
    path = tmp_path / "dataset.csv"
    path.write_text("title,value\nsynthetic,23\n", encoding="utf-8")
    operator = DATASET_PROFILE_OPERATORS["dataset_profiling"]
    config = operator.config_model.model_validate({"mode": "sample"})
    result = operator.execute(config, {"dataset": path}, workspace=tmp_path, provider=None)
    profile = json.loads(result["profile"])
    assert profile["metadata"]["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert profile["columns"][1]["inferred_type"] == "integer"
    assert str(path) not in result["profile"].decode()


def test_optional_parquet_preserves_native_values(tmp_path):
    arrow = pytest.importorskip("pyarrow")
    parquet = pytest.importorskip("pyarrow.parquet")
    path = tmp_path / "dataset.parquet"
    parquet.write_table(arrow.table({"id": ["001", "002"], "measurement": [1.5, None]}), path)
    result = read_dataset(path)
    assert result.metadata.format == "parquet"
    assert result.records == ({"id": "001", "measurement": 1.5}, {"id": "002", "measurement": None})


def test_full_profile_keeps_counts_when_an_oversized_preview_is_omitted(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps([{"description": "x" * (128 * 1024 + 1)}]), encoding="utf-8")
    profile = profile_dataset(read_dataset(path), DatasetProfileConfig(mode="full"))
    assert profile.profiled_record_count == 1
    assert profile.columns[0].unique_count == 1
    assert profile.samples == () and profile.omitted_sample_rows == 1
