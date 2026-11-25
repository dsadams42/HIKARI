from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.backends.codex_cli import CodexCliBackend, CodexCliConfig
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.ingestion import ingest_collection


@pytest.mark.skipif(
    os.environ.get("HIKARI_RUN_LIVE_ADAPTATION") != "1",
    reason="live Codex adaptation is opt-in",
)
def test_live_codex_adapts_synthetic_environmental_project(tmp_path: Path) -> None:
    executable = shutil.which("codex")
    if executable is None:
        pytest.skip("Codex CLI is not on PATH")
    source = Path(__file__).parents[2] / "examples" / "phase_ii" / "environmental_monitoring"
    collection = ingest_collection(source, tmp_path / "ingested")
    backend = CodexCliBackend(
        CodexCliConfig(
            executable=executable,
            scratch_root=tmp_path / "codex-scratch",
            timeout_seconds=180,
            external_transfer_authorized=True,
        )
    )

    outcome = SinglePassAdapter(backend, default_capability_registry()).adapt(
        collection,
        project_name="Synthetic Environmental Monitoring",
        output_directory=tmp_path / "adaptation-run",
    )

    assert outcome.package.project_id == "environmental-monitoring"
    assert outcome.package.demonstration_ids
    assert outcome.ledger.assertions
    assert outcome.report.task_variable_paths
    assert (tmp_path / "adaptation-run" / "project-package.json").is_file()
