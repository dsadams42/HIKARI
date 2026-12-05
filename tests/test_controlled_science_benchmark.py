import hashlib
import json
import sys
from pathlib import Path
from subprocess import run

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/run_controlled_science.py"
FIXTURES = ROOT / "benchmarks/synthetic/controlled_science"


def call(*args):
    return run([sys.executable, str(SCRIPT), *map(str, args)], check=False, capture_output=True, text=True)


def test_compiled_benchmark_executes_sealed_cases_and_scores_in_a_separate_step(tmp_path):
    directory = tmp_path / "execution"
    cases = FIXTURES / "tasks.json"
    result = call("run", cases, directory)
    assert result.returncode == 0, result.stderr
    result_path = directory / "result.json"
    observed = json.loads(result_path.read_text())
    assert observed["task_manifest_sha256"] == hashlib.sha256(cases.read_bytes()).hexdigest()
    assert "expected" not in result_path.read_text()
    assert {case["partition"] for case in observed["cases"]} == {
        "induction", "development", "counterexample", "configuration_validation", "evaluation",
    }
    assert any(case["round_count"] == 2 and case["values"] and case["derivations"] == 1
               for case in observed["cases"])
    assert any(case["route"] == "local" and case["values"] and case["acquisition_requests"] == 0
               for case in observed["cases"])
    assert any(case["round_count"] == 2 and not case["values"] for case in observed["cases"])
    outcomes = {case["case_id"]: case for case in observed["cases"]}
    assert outcomes["task-007"]["reasoning_calls"] == 2
    assert outcomes["task-011"]["evidence_fragment_counts"] == [2]
    assert any("dimensional unit error" in reason for issue in outcomes["task-008"]["abstentions"]
               for reason in issue["reasons"])
    reference = FIXTURES / "evaluator/references.json"
    result = call("score", reference, result_path)
    assert result.returncode == 0, result.stdout + result.stderr
    scored = json.loads(result.stdout)
    assert scored["passed"] == scored["total"] == len(observed["cases"]) == 13
    observed["task_manifest_sha256"] = "0" * 64
    result_path.write_text(json.dumps(observed))
    result = call("score", reference, result_path)
    assert result.returncode != 0
    assert "sealed task manifest digest" in result.stderr


def test_reserved_partition_scores_without_running_other_cases(tmp_path):
    directory = tmp_path / "reserved"
    result = call("run", FIXTURES / "tasks.json", directory, "--partition", "evaluation")
    assert result.returncode == 0, result.stderr
    result = call("score", FIXTURES / "evaluator/references.json", directory / "result.json")
    assert result.returncode == 0, result.stdout + result.stderr
    scored = json.loads(result.stdout)
    assert scored["passed"] == scored["total"] == 3
    assert {case["partition"] for case in scored["cases"]} == {"evaluation"}
