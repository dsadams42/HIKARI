"""Internal, reproducible representation of paired project demonstrations."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.demonstrations.sources import HistoricalSourcePacket
from hikari.demonstrations.supervision import SupervisionAuthority, SupervisionExcerpt


class DemonstrationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetPartition(str, Enum):
    ADAPTATION = "adaptation"
    DEVELOPMENT = "development"
    HOLDOUT = "holdout"


class IngestionStatus(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class IssueSeverity(str, Enum):
    WARNING = "warning"
    ERROR = "error"


class IngestionIssue(DemonstrationModel):
    code: str = Field(pattern=IDENTIFIER_PATTERN)
    severity: IssueSeverity
    path: str
    message: str = Field(min_length=1)


class TaskInputArtifact(DemonstrationModel):
    artifact_id: str
    original_name: str
    file_format: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_content: str
    parsed: dict[str, Any]
    profile: dict[str, Any] | None = None


class TaskOutputArtifact(DemonstrationModel):
    artifact_id: str
    original_name: str
    file_format: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    profile: dict[str, Any] | None = None


class SupplementaryProjectContext(DemonstrationModel):
    artifact_id: str
    original_name: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_content: str
    scope: str = "project"
    author: str | None = None
    revision: int = Field(default=1, gt=0)


class ProjectDemonstration(DemonstrationModel):
    demonstration_id: str = Field(pattern=IDENTIFIER_PATTERN)
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    task_input: TaskInputArtifact
    task_output: TaskOutputArtifact
    evidence_artifact_ids: tuple[str, ...] = ()
    trace_artifact_ids: tuple[str, ...] = ()
    review_artifact_ids: tuple[str, ...] = ()
    source_packet: HistoricalSourcePacket | None = None
    training_supervision: tuple[SupervisionExcerpt, ...] = ()
    training_product_authority: SupervisionAuthority | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    partition: DatasetPartition = DatasetPartition.ADAPTATION
    ingestion_status: IngestionStatus = IngestionStatus.ACCEPTED


class DemonstrationCollection(DemonstrationModel):
    collection_id: str = Field(pattern=IDENTIFIER_PATTERN)
    collection_version: str = "0.1.0"
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    partition: DatasetPartition
    demonstrations: tuple[ProjectDemonstration, ...] = Field(min_length=1)
    supplementary_context: SupplementaryProjectContext | None = None
    issues: tuple[IngestionIssue, ...] = ()
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def demonstrations_match_collection_partition(self) -> DemonstrationCollection:
        mismatched = [
            item.demonstration_id
            for item in self.demonstrations
            if item.partition is not self.partition
        ]
        if mismatched:
            raise ValueError(
                "demonstration partitions must match the collection partition: "
                + ", ".join(mismatched)
            )
        return self
