from __future__ import annotations

import json
import re
from pathlib import Path

from hikari.demo import run_demo


def test_synthetic_demo_preserves_evidence_through_observation_and_run_record(
    tmp_path: Path,
) -> None:
    summary = run_demo(tmp_path, run_id="integration-demo")
    run_dir = tmp_path / "integration-demo"

    assert summary["status"] == "succeeded"
    assert (run_dir / "evidence" / "evidence.sqlite3").is_file()
    assert list((run_dir / "evidence" / "objects").rglob("*.bin"))
    fragment = json.loads((run_dir / "fragment.json").read_text(encoding="utf-8"))
    observation = json.loads(
        (run_dir / "observation.json").read_text(encoding="utf-8")
    )
    result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))

    assert observation["evidence_fragment_ids"] == [fragment["fragment_id"]]
    assert result["structured_output"]["evidence_fragment_ids"] == [
        fragment["fragment_id"]
    ]
    assert manifest["status"] == "succeeded"
    assert manifest["backend"] == "mock"


def test_generalized_source_contains_no_benchmark_project_logic() -> None:
    source_root = Path(__file__).parents[2] / "src" / "hikari"
    forbidden = re.compile(r"\b(?:PDT|OASIS|Population Digital Twin)\b", re.IGNORECASE)
    violations: list[str] = []

    for path in source_root.rglob("*.py"):
        if forbidden.search(path.read_text(encoding="utf-8")):
            violations.append(str(path.relative_to(source_root)))

    assert violations == []
