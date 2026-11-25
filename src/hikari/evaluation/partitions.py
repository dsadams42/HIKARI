"""Leakage-aware partition contracts for adaptation experiments."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.demonstrations.models import DatasetPartition


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentalItem(EvaluationModel):
    item_id: str = Field(pattern=IDENTIFIER_PATTERN)
    partition: DatasetPartition
    group_ids: tuple[str, ...] = Field(min_length=1)
    input_reference: str | None = None
    reference_output: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class ExperimentalManifest(EvaluationModel):
    experiment_id: str = Field(pattern=IDENTIFIER_PATTERN)
    version: str = "0.1.0"
    items: tuple[ExperimentalItem, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def reject_duplicate_items_and_group_leakage(self) -> ExperimentalManifest:
        item_ids = [item.item_id for item in self.items]
        if len(item_ids) != len(set(item_ids)):
            raise ValueError("experimental item identifiers must be unique")
        owners: dict[str, DatasetPartition] = {}
        for item in self.items:
            for group_id in item.group_ids:
                previous = owners.setdefault(group_id, item.partition)
                if previous is not item.partition:
                    raise ValueError(
                        f"group leakage: {group_id} appears in {previous.value} and {item.partition.value}"
                    )
        return self

    def runtime_view(self, partition: DatasetPartition) -> dict[str, object]:
        """Return only runnable inputs; reference outputs never cross this boundary."""

        return {
            "experiment_id": self.experiment_id,
            "version": self.version,
            "partition": partition.value,
            "items": [
                {
                    "item_id": item.item_id,
                    "group_ids": list(item.group_ids),
                    "input_reference": item.input_reference,
                    "metadata": item.metadata,
                }
                for item in self.items
                if item.partition is partition
            ],
        }
