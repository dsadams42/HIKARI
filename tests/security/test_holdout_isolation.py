from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.isolation import (
    IsolationViolation,
    RestrictedRuntimeWorkspace,
)
from hikari.evaluation.partitions import ExperimentalItem, ExperimentalManifest


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def test_manifest_rejects_duplicate_artifacts_and_source_families_across_partitions() -> None:
    artifact_hash = _hash(b"same source")
    with pytest.raises(ValidationError, match="artifact leakage"):
        ExperimentalManifest(
            experiment_id="artifact-leakage",
            items=(
                ExperimentalItem(
                    item_id="adapt-a",
                    partition=DatasetPartition.ADAPTATION,
                    group_ids=("group-a",),
                    artifact_hashes=(artifact_hash,),
                ),
                ExperimentalItem(
                    item_id="holdout-a",
                    partition=DatasetPartition.HOLDOUT,
                    group_ids=("group-b",),
                    artifact_hashes=(artifact_hash,),
                ),
            ),
        )

    with pytest.raises(ValidationError, match="source-family leakage"):
        ExperimentalManifest(
            experiment_id="family-leakage",
            items=(
                ExperimentalItem(
                    item_id="adapt-a",
                    partition=DatasetPartition.ADAPTATION,
                    group_ids=("group-a",),
                    source_family_ids=("publisher-series",),
                ),
                ExperimentalItem(
                    item_id="holdout-a",
                    partition=DatasetPartition.HOLDOUT,
                    group_ids=("group-b",),
                    source_family_ids=("publisher-series",),
                ),
            ),
        )


def test_input_references_reject_absolute_and_parent_traversal_paths() -> None:
    for unsafe in ("../references/answer.csv", "/absolute/input.json", "C:/secret.txt"):
        with pytest.raises(ValidationError, match="relative path"):
            ExperimentalItem(
                item_id="unsafe-input",
                partition=DatasetPartition.HOLDOUT,
                group_ids=("safe-group",),
                input_reference=unsafe,
            )


def test_workspace_materializes_only_runtime_inputs_and_denies_escape(
    tmp_path: Path,
) -> None:
    source_root = tmp_path / "authorized-inputs"
    source_root.mkdir()
    (source_root / "task.json").write_text('{"objective":"synthetic"}', encoding="utf-8")
    references = tmp_path / "references"
    references.mkdir()
    (references / "answer.csv").write_text("holdout-secret", encoding="utf-8")
    runtime_root = tmp_path / "runtime"
    manifest = ExperimentalManifest(
        experiment_id="isolated-run",
        items=(
            ExperimentalItem(
                item_id="holdout-task",
                partition=DatasetPartition.HOLDOUT,
                group_ids=("source-holdout",),
                input_reference="task.json",
                reference_output="references/answer.csv",
            ),
        ),
    )
    workspace = RestrictedRuntimeWorkspace(source_root, runtime_root)

    materialized = workspace.materialize(
        manifest.runtime_view(DatasetPartition.HOLDOUT)
    )

    assert materialized == (runtime_root / "inputs" / "holdout-task" / "task.json",)
    assert materialized[0].read_text(encoding="utf-8") == '{"objective":"synthetic"}'
    assert "holdout-secret" not in json.dumps(manifest.runtime_view(DatasetPartition.HOLDOUT))
    assert not any("answer.csv" in str(path) for path in runtime_root.rglob("*"))
    with pytest.raises(IsolationViolation, match="outside runtime workspace"):
        workspace.resolve("../references/answer.csv")
    with pytest.raises(IsolationViolation, match="outside runtime workspace"):
        workspace.resolve(str(references / "answer.csv"))
    assert [entry.allowed for entry in workspace.access_audit] == [False, False]


def test_workspace_rejects_symlink_or_reparse_input_escape(tmp_path: Path) -> None:
    source_root = tmp_path / "authorized-inputs"
    source_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("holdout-secret", encoding="utf-8")
    link = source_root / "linked-directory"
    if os.name == "nt":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            pytest.skip(f"junction creation unavailable: {result.stderr or result.stdout}")
    else:
        link.symlink_to(outside, target_is_directory=True)
    workspace = RestrictedRuntimeWorkspace(source_root, tmp_path / "runtime")
    view = {
        "experiment_id": "escape",
        "partition": "holdout",
        "items": [
            {"item_id": "holdout-task", "input_reference": "linked-directory"}
        ],
    }

    with pytest.raises(IsolationViolation, match="link or reparse"):
        workspace.materialize(view)
