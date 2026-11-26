"""Leakage-aware partition contracts for adaptation experiments."""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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
    artifact_hashes: tuple[str, ...] = ()
    source_family_ids: tuple[str, ...] = ()
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("input_reference")
    @classmethod
    def input_is_safe_relative_path(cls, value: str | None) -> str | None:
        if value is None:
            return value
        normalized = value.replace("\\", "/")
        path = PurePosixPath(normalized)
        if (
            Path(value).is_absolute()
            or path.is_absolute()
            or ".." in path.parts
            or (len(path.parts) > 0 and ":" in path.parts[0])
        ):
            raise ValueError("input_reference must be a relative path without traversal")
        return value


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
        artifact_owners: dict[str, DatasetPartition] = {}
        source_family_owners: dict[str, DatasetPartition] = {}
        for item in self.items:
            for group_id in item.group_ids:
                previous = owners.setdefault(group_id, item.partition)
                if previous is not item.partition:
                    raise ValueError(
                        f"group leakage: {group_id} appears in {previous.value} and {item.partition.value}"
                    )
            for artifact_hash in item.artifact_hashes:
                previous = artifact_owners.setdefault(artifact_hash, item.partition)
                if previous is not item.partition:
                    raise ValueError(
                        f"artifact leakage: {artifact_hash} appears in {previous.value} and {item.partition.value}"
                    )
            for source_family in item.source_family_ids:
                previous = source_family_owners.setdefault(
                    source_family, item.partition
                )
                if previous is not item.partition:
                    raise ValueError(
                        f"source-family leakage: {source_family} appears in {previous.value} and {item.partition.value}"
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
