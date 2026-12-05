"""Exercise the offline source-to-related-product experiment through its public runner."""

import hashlib
import json
import shutil
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pyarrow as pa
import pytest
from pyarrow import parquet

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/run_phase_v_source_benchmark.py"
FIXTURES = ROOT / "benchmarks/synthetic/source_to_related_products"


def call(*arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, arguments)], capture_output=True, text=True, check=False,
    )


@pytest.fixture(scope="module")
def experiment(tmp_path_factory):
    destination = tmp_path_factory.mktemp("phase-v-source") / "first"
    result = call("run", FIXTURES / "tasks.json", destination)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((destination / "result.json").read_text())
    return destination, report


def test_sealed_source_to_two_products_and_general_workflow_examples(experiment):
    destination, report = experiment
    assert report["task_manifest_sha256"] == hashlib.sha256((FIXTURES / "tasks.json").read_bytes()).hexdigest()
    assert report["configuration_origin"] == "manually_constructed"
    assert report["live_model_calls"] == 0
    cases = {entry["case_id"]: entry for entry in report["cases"]}
    assert {case["workflow"] for case in cases.values()} == {
        "related_products", "observation_collection", "fixed_input_analysis",
    }
    assert all(case["compilation"]["executable"] for case in cases.values())
    assert all(case["state"] == "requires_human_input" and case["release_gate"] == "held" for case in cases.values())
    assert {case["package_digest"] for case in cases.values() if case["workflow"] == "related_products"} == {
        cases["case-001"]["package_digest"],
    }
    assert cases["case-002"]["acquisition"]["retrievals"] == 2
    assert cases["case-008"]["reasoning_calls"] == 1
    assert cases["case-009"]["reasoning_calls"] == cases["case-009"]["acquisition"]["retrievals"] == 0
    for case_id in (f"case-{index:03d}" for index in range(1, 8)):
        case = cases[case_id]
        assert case["reasoning_calls"] == 1
        assert set(case["deliverables"]) == {"geometry", "population", "readback", "relationship_lineage"}
        assert case["deliverables"]["geometry"]["artifact_type"] == "geoparquet_dataset"
        assert case["deliverables"]["population"]["artifact_type"] == "parquet_table"
        assert {item["capability_id"] for item in case["operations"]} >= {
            "evidence_extraction", "scientific_validation", "geographic_dataset_construction",
            "parquet_export", "geoparquet_export", "artifact_readback",
        }
    scored = call("score", FIXTURES / "evaluator/references.json", destination / "result.json")
    assert scored.returncode == 0, scored.stdout + scored.stderr
    summary = json.loads(scored.stdout)
    assert summary["passed"] == summary["total"] == 9
    result = {item["case_id"]: item for item in summary["cases"]}
    assert result["case-003"]["checks"]["aggregate_scope"]
    assert result["case-005"]["checks"]["relationship_correctness"]
    assert result["case-006"]["checks"]["product_completeness"]
    assert result["case-007"]["checks"]["product_completeness"]


def test_frozen_runs_repeat_scientific_outcomes_and_scoring_rejects_broken_seal(experiment, tmp_path):
    destination, first = experiment
    second_destination = tmp_path / "second"
    result = call("run", FIXTURES / "tasks.json", second_destination)
    assert result.returncode == 0, result.stdout + result.stderr
    second = json.loads((second_destination / "result.json").read_text())
    for previous, repeated in zip(first["cases"], second["cases"], strict=True):
        assert previous["package_digest"] == repeated["package_digest"]
        assert previous.get("corpus_digest") == repeated.get("corpus_digest")
        assert previous["acquisition"]["sources"] == repeated["acquisition"]["sources"]
    original = call("score", FIXTURES / "evaluator/references.json", destination / "result.json")
    repeated = call("score", FIXTURES / "evaluator/references.json", second_destination / "result.json")
    assert original.returncode == repeated.returncode == 0
    assert original.stdout == repeated.stdout
    second["task_manifest_sha256"] = "0" * 64
    result_path = second_destination / "result.json"
    result_path.write_text(json.dumps(second))
    scored = call("score", FIXTURES / "evaluator/references.json", result_path)
    assert scored.returncode != 0
    assert "sealed task manifest digest" in scored.stderr


def test_evaluator_checks_published_product_fingerprints(experiment, tmp_path):
    destination, report = experiment

    altered = tmp_path / "altered"
    shutil.copytree(destination / "drafts", altered / "drafts")
    (altered / "result.json").write_text(json.dumps(report))
    (altered / "drafts/case-001/population.parquet").write_bytes(b"different bytes")
    scored = call("score", FIXTURES / "evaluator/references.json", altered / "result.json")
    assert scored.returncode != 0, scored.stdout
    case = json.loads(scored.stdout)["cases"][0]
    assert case["case_id"] == "case-001"
    assert case["checks"]["product_integrity"] is False


def test_evaluator_can_reject_wrong_science_with_structurally_valid_products(experiment, tmp_path):
    destination, report = experiment
    report = deepcopy(report)
    altered = tmp_path / "structurally-valid"
    shutil.copytree(destination / "drafts", altered / "drafts")
    population = altered / "drafts/case-003/population.parquet"
    original = parquet.read_table(population)
    changed = original.set_column(original.schema.get_field_index("value"), "value", pa.array([92]))
    parquet.write_table(changed, population)
    case = next(item for item in report["cases"] if item["case_id"] == "case-003")
    case["deliverables"]["population"]["content_hash"] = hashlib.sha256(population.read_bytes()).hexdigest()
    (altered / "result.json").write_text(json.dumps(report))
    scored = call("score", FIXTURES / "evaluator/references.json", altered / "result.json")
    assert scored.returncode != 0, scored.stdout
    result = next(item for item in json.loads(scored.stdout)["cases"] if item["case_id"] == "case-003")
    assert result["checks"]["product_integrity"] is True
    assert result["checks"]["structural_validity"] is True
    assert result["checks"]["scientific_correctness"] is False


def test_three_workflow_shapes_share_the_injected_formulation_interface(tmp_path):
    destination = tmp_path / "injected"
    result = call("run", FIXTURES / "tasks.json", destination, "--inject-formulation")
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((destination / "result.json").read_text())
    assert report["configuration_origin"] == "injected_formulation"
    assert report["demonstration_driven_induction"] is False
    assert report["live_model_calls"] == 0
    assert {key: item["formulation_route"] for key, item in report["formulation"].items()} == {
        "related_products": "composed_observations", "observation_collection": "composed_observations",
        "fixed_input_analysis": "standalone_artifacts",
    }
    assert all(item["backend_name"] == "mock" and item["usage"]["reasoning_calls"] == 1
               and not item["source_documents_exposed"] for item in report["formulation"].values())
    score = call("score", FIXTURES / "evaluator/references.json", destination / "result.json")
    assert score.returncode == 0, score.stdout + score.stderr
    assert json.loads(score.stdout)["passed"] == 9
