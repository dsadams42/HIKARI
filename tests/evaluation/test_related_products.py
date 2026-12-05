import json
import subprocess
import sys

import pyarrow as pa
import pyarrow.parquet as pq


def _run(tmp_path, contract, products):
    path = tmp_path / "contract.json"
    path.write_text(json.dumps(contract))
    command = [sys.executable, "-m", "hikari.evaluation.related_products", "--contract", str(path)]
    for name, product in products.items():
        command.extend(("--product", f"{name}={product}"))
    return subprocess.run(command, check=False, text=True, capture_output=True)


def _products(tmp_path, *, scopes, geometry_ids=("a", "b"), metadata=True):
    geometry = tmp_path / "geometry.parquet"
    population = tmp_path / "population.parquet"
    point_wkb = bytes.fromhex("0101000000000000000000f03f0000000000000040")
    table = pa.table({
        "event": ["e"] * len(geometry_ids),
        "id": geometry_ids,
        "geometry": [point_wkb] * len(geometry_ids),
    })
    if metadata:
        table = table.replace_schema_metadata({b"geo": json.dumps({
            "version": "1.1.0",
            "primary_column": "geometry",
            "columns": {"geometry": {"encoding": "WKB", "geometry_types": ["Point"]}},
        }).encode()})
    pq.write_table(table, geometry)
    pq.write_table(pa.table({
        "observation_id": range(len(scopes)),
        "scope_event": pa.array([scope[0] for scope in scopes], type=pa.string()),
        "scope_id": pa.array([scope[1] for scope in scopes], type=pa.string()),
    }), population)
    return {"geometry": geometry, "population": population}


def _contract(*, nullable=True):
    return {"products": {
        "geometry": {"format": "geoparquet", "primary_key": ["event", "id"]},
        "population": {
            "format": "parquet", "primary_key": ["observation_id"],
            "relations": {"scope": {
                "fields": ["scope_event", "scope_id"], "target": "geometry", "nullable": nullable,
            }},
        },
    }}


def test_all_null_optional_scope_is_unresolved_and_valid(tmp_path):
    result = _run(tmp_path, _contract(), _products(tmp_path, scopes=[("e", "a"), (None, None)]))
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["valid"]
    assert report["products"]["geometry"]["row_count"] == 2
    assert report["products"]["geometry"]["geometry_column"] == "geometry"
    relation = report["relations"]["population"]["scope"]
    assert relation["resolved"] == 1
    assert relation["unresolved_null"] == 1
    assert relation["dangling"] == relation["partial_null"] == relation["forbidden_null"] == 0


def test_partial_and_dangling_scope_keys_are_distinct(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a"), ("wrong", "a"), (None, "b"), (None, None)])
    result = _run(tmp_path, _contract(nullable=False), files)
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert not report["valid"]
    relation = report["relations"]["population"]["scope"]
    assert relation["resolved"] == 1
    assert relation["dangling"] == relation["partial_null"] == relation["forbidden_null"] == 1


def test_invalid_target_primary_key_blocks_relation_check(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a")], geometry_ids=("a", "a", None))
    result = _run(tmp_path, _contract(), files)
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert report["products"]["geometry"]["duplicate_primary_keys"] == 1
    assert report["products"]["geometry"]["null_primary_keys"] == 1
    assert report["relations"]["population"]["scope"]["error"] == "Target primary key is invalid."


def test_geoparquet_declaration_requires_standard_metadata(tmp_path):
    result = _run(tmp_path, _contract(), _products(tmp_path, scopes=[("e", "a")], metadata=False))
    assert result.returncode == 1, result.stderr
    report = json.loads(result.stdout)
    assert "GeoParquet" in report["products"]["geometry"]["error"]


def test_inspection_refuses_oversized_artifact(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a")])
    with files["geometry"].open("ab") as stream:
        stream.truncate(8 * 1024 * 1024 + 1)
    result = _run(tmp_path, _contract(), files)
    assert result.returncode == 1, result.stderr
    assert "byte limit" in json.loads(result.stdout)["products"]["geometry"]["error"]


def test_cross_product_key_arity_is_checked_before_loading_files(tmp_path):
    contract = _contract()
    contract["products"]["population"]["relations"]["scope"]["fields"] = ["scope_id"]
    result = _run(tmp_path, contract, _products(tmp_path, scopes=[("e", "a")]))
    assert result.returncode == 2
    assert "target primary key width" in result.stderr


def test_null_typed_scope_columns_are_reported_as_unresolved(tmp_path):
    files = _products(tmp_path, scopes=[(None, None)])
    pq.write_table(pa.table({
        "observation_id": [0], "scope_event": pa.nulls(1), "scope_id": pa.nulls(1),
    }), files["population"])
    result = _run(tmp_path, _contract(), files)
    assert result.returncode == 0, result.stdout
    assert json.loads(result.stdout)["relations"]["population"]["scope"]["unresolved_null"] == 1


def test_geoparquet_crs_must_parse_if_declared_as_projjson(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a")])
    geometry = pq.read_table(files["geometry"])
    metadata = json.loads(geometry.schema.metadata[b"geo"])
    metadata["columns"]["geometry"]["crs"] = {"type": "unrecognized"}
    pq.write_table(geometry.replace_schema_metadata({b"geo": json.dumps(metadata).encode()}), files["geometry"])

    result = _run(tmp_path, _contract(), files)
    assert result.returncode == 1, result.stderr
    assert "PROJJSON" in json.loads(result.stdout)["products"]["geometry"]["error"]


def test_nanosecond_time_of_day_keeps_exact_keys(tmp_path):
    anchors = tmp_path / "anchors.parquet"
    records = tmp_path / "records.parquet"
    pq.write_table(pa.table({"time": pa.array([1, 2], type=pa.time64("ns"))}), anchors)
    pq.write_table(pa.table({"row_id": [1, 2], "time": pa.array([2, 3], type=pa.time64("ns"))}), records)
    result = _run(tmp_path, {"products": {
        "anchors": {"format": "parquet", "primary_key": ["time"]},
        "records": {"format": "parquet", "primary_key": ["row_id"], "relations": {
            "instant": {"fields": ["time"], "target": "anchors", "nullable": False},
        }},
    }}, {"anchors": anchors, "records": records})
    report = json.loads(result.stdout)
    assert report["products"]["anchors"]["duplicate_primary_keys"] == 0
    assert report["relations"]["records"]["instant"]["resolved"] == 1
    assert report["relations"]["records"]["instant"]["dangling"] == 1
