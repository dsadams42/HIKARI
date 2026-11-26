from __future__ import annotations

from pathlib import Path

import pytest

from hikari.collection.models import (
    CollectionBudget,
    CollectionRun,
    CollectionRunState,
)
from hikari.collection.store import CollectionStore
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective
from hikari.persistence.database import Database


def _run() -> CollectionRun:
    return CollectionRun(
        collection_id="collection-persisted",
        project_id="synthetic-monitoring",
        package_digest="a" * 64,
        package_content={"project_id": "synthetic-monitoring"},
        task=ScientificTask(
            task_id="new-monitoring-task",
            objective="Collect two supported measurements.",
            parameters={},
        ),
        discovery_objective=DiscoveryObjective(
            scientific_need="Collect monitoring measurements.",
            terminology=("nitrogen",),
        ),
        approval=ExecutionApproval.EXPERIMENTAL,
        budget=CollectionBudget(
            max_rounds=2,
            max_follow_up_objectives=2,
            max_reasoning_calls=4,
            max_tool_calls=0,
        ),
    )


def test_collection_store_persists_state_and_rejects_conflicting_create(
    tmp_path: Path,
) -> None:
    store = CollectionStore(Database(tmp_path / "collection.sqlite3"))
    run = _run()
    store.create(run)

    reopened = CollectionStore(Database(tmp_path / "collection.sqlite3"))
    assert reopened.get(run.collection_id) == run

    with pytest.raises(ValueError, match="already exists"):
        reopened.create(run.model_copy(update={"state": CollectionRunState.RUNNING}))

