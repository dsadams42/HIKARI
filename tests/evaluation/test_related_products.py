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


def test_readback_rejects_invalid_wkb_despite_valid_metadata(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a")])
    table = pq.read_table(files["geometry"])
    table = table.set_column(table.schema.get_field_index("geometry"), "geometry", pa.array([b"bad", b"wkb"]))
    pq.write_table(table, files["geometry"])
    result = _run(tmp_path, _contract(), files)
    assert result.returncode == 1, result.stdout
    report = json.loads(result.stdout)
    assert "WKB" in report["products"]["geometry"]["error"]


def test_readback_distinguishes_default_crs84_from_unknown_crs(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a")])
    contract = _contract()
    contract["products"]["geometry"]["crs"] = "OGC:CRS84"
    result = _run(tmp_path, contract, files)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["products"]["geometry"]["crs"] == "OGC:CRS84"

    table = pq.read_table(files["geometry"])
    metadata = json.loads(table.schema.metadata[b"geo"])
    metadata["columns"]["geometry"]["crs"] = None
    pq.write_table(table.replace_schema_metadata({b"geo": json.dumps(metadata).encode()}), files["geometry"])
    result = _run(tmp_path, contract, files)
    assert result.returncode == 1, result.stdout
    assert "CRS" in json.loads(result.stdout)["products"]["geometry"]["error"]


def test_readback_checks_declared_field_integrity_and_row_values(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a"), (None, None)])
    contract = _contract()
    population = contract["products"]["population"]
    population.update({
        "expected_row_count": 2, "allow_extra_fields": False,
        "fields": {"observation_id": {"type": "int64", "nullable": False}, "scope_event": {"type": "string"},
                   "scope_id": {"type": "string"}},
        "value_checks": [{"row": 1, "values": {"observation_id": 0, "scope_id": "a"}}],
    })
    result = _run(tmp_path, contract, files)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["products"]["population"]["value_checks"] == 1

    population["value_checks"][0]["values"]["observation_id"] = False
    result = _run(tmp_path, contract, files)
    assert result.returncode == 1, result.stdout
    assert "value" in json.loads(result.stdout)["products"]["population"]["error"]

    population["value_checks"][0]["values"]["observation_id"] = 0
    population["fields"]["scope_id"]["nullable"] = False
    result = _run(tmp_path, contract, files)
    assert result.returncode == 1, result.stdout
    assert "null" in json.loads(result.stdout)["products"]["population"]["error"]


def test_readback_rejects_duplicate_matches_for_one_to_one_relationship(tmp_path):
    files = _products(tmp_path, scopes=[("e", "a"), ("e", "a"), (None, None)])
    contract = _contract()
    contract["products"]["population"]["relations"]["scope"]["cardinality"] = "one_to_one"
    result = _run(tmp_path, contract, files)
    assert result.returncode == 1, result.stdout
    relation = json.loads(result.stdout)["relations"]["population"]["scope"]
    assert relation["resolved"] == 2
    assert relation["unresolved_null"] == 1
    assert relation["cardinality_violations"] == 1


def test_readback_can_verify_pinned_product_bytes(tmp_path):
    from hashlib import sha256

    files = _products(tmp_path, scopes=[("e", "a")])
    contract = _contract()
    product = contract["products"]["population"]
    product["expected_sha256"] = sha256(files["population"].read_bytes()).hexdigest()
    result = _run(tmp_path, contract, files)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["products"]["population"]["sha256"] == product["expected_sha256"]

    product["expected_sha256"] = "0" * 64
    result = _run(tmp_path, contract, files)
    assert result.returncode == 1, result.stdout
    assert "SHA-256" in json.loads(result.stdout)["products"]["population"]["error"]
