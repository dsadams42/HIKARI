from __future__ import annotations

import json
from pathlib import Path

from hikari.phase_ii import main


def test_phase_ii_ingest_command_generates_internal_manifest(
    tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    root = tmp_path / "examples"
    pair = root / "example_001"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"region":"north"}', encoding="utf-8")
    (pair / "output.csv").write_text("value\n12\n", encoding="utf-8")
    workspace = tmp_path / "workspace"

    exit_code = main([
        "ingest",
        str(root),
        "--workspace",
        str(workspace),
        "--project-id",
        "cli-project",
    ])

    result = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert result["demonstration_count"] == 1
    assert result["partition"] == "adaptation"
    assert (workspace / "ingestion" / "collection-manifest.json").is_file()


def test_phase_ii_adapt_requires_explicit_external_transfer_authorization(
    tmp_path: Path,
) -> None:
    root = tmp_path / "examples"
    pair = root / "example_001"
    pair.mkdir(parents=True)
    (pair / "input.json").write_text('{"region":"north"}', encoding="utf-8")
    (pair / "output.csv").write_text("value\n12\n", encoding="utf-8")

    exit_code = main([
        "adapt",
        str(root),
        "--workspace",
        str(tmp_path / "workspace"),
        "--project-name",
        "CLI Project",
    ])

    assert exit_code == 2
