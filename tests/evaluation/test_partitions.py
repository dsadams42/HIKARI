from __future__ import annotations

import pytest
from pydantic import ValidationError

from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.partitions import ExperimentalItem, ExperimentalManifest


def test_grouped_partitions_reject_source_family_leakage() -> None:
    with pytest.raises(ValidationError, match="group leakage"):
        ExperimentalManifest(
            experiment_id="exp-001",
            items=(
                ExperimentalItem(item_id="adapt-a", partition=DatasetPartition.ADAPTATION, group_ids=("publisher-a",)),
                ExperimentalItem(item_id="holdout-a", partition=DatasetPartition.HOLDOUT, group_ids=("publisher-a",)),
            ),
        )


def test_runtime_view_exposes_only_requested_partition_and_no_reference_paths() -> None:
    manifest = ExperimentalManifest(
        experiment_id="exp-002",
        items=(
            ExperimentalItem(item_id="adapt-a", partition=DatasetPartition.ADAPTATION, group_ids=("source-a",), input_reference="inputs/a"),
            ExperimentalItem(item_id="holdout-b", partition=DatasetPartition.HOLDOUT, group_ids=("source-b",), input_reference="inputs/b", reference_output="references/b.csv"),
        ),
    )

    view = manifest.runtime_view(DatasetPartition.ADAPTATION)

    assert [item["item_id"] for item in view["items"]] == ["adapt-a"]
    assert "reference_output" not in view["items"][0]
    assert "references/b.csv" not in str(view)
