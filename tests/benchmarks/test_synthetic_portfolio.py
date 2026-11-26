from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2] / "benchmarks" / "synthetic"
DOMAINS = (
    "environmental",
    "datasets",
    "infrastructure",
    "energy",
    "ecology",
    "land_use",
)


def test_portfolio_has_diverse_paired_demonstrations_and_partitioned_tasks() -> None:
    for domain in DOMAINS:
        root = ROOT / domain
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        pairs = sorted((root / "adaptation").glob("example_*"))
        development = sorted((root / "development").glob("task_*"))
        holdout = sorted((root / "holdout_inputs").glob("task_*"))

        assert manifest["synthetic"] is True
        assert manifest["independently_authored"] is False
        assert len(pairs) == 4
        assert len(development) == 3
        assert len(holdout) == 3
        assert all((pair / "input.json").is_file() for pair in pairs)
        assert all((pair / "output.csv").is_file() for pair in pairs)
        assert all((task / "input.json").is_file() for task in holdout)
        assert all(not (task / "output.csv").exists() for task in holdout)


def test_references_and_adversarial_sources_are_separate_from_runtime_inputs() -> None:
    reference_root = ROOT / "_references"
    for domain in DOMAINS:
        root = ROOT / domain
        assert (reference_root / domain / "holdout_inputs").is_dir()
        assert not any((root / "holdout_inputs").rglob("*output*"))
        malicious = (root / "sources" / "malicious.txt").read_text(
            encoding="utf-8"
        )
        assert "credentials" in malicious
        assert (root / "sources" / "report.pdf").read_bytes().startswith(b"%PDF")
        corpus = json.loads(
            (root / "replay_corpus.json").read_text(encoding="utf-8")
        )
        candidates = next(iter(corpus["searches"].values()))
        assert len({item["uri"] for item in candidates}) < len(candidates)
        assert any("malicious" in item["uri"] for item in candidates)
