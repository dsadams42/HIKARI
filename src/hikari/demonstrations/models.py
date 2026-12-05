"""Internal, reproducible representation of paired project demonstrations."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.demonstrations.products import HistoricalProduct, ProductRelationship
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
    task_output: TaskOutputArtifact | None = None
    products: tuple[HistoricalProduct, ...] = Field(default=(), max_length=8)
    relationships: tuple[ProductRelationship, ...] = Field(default=(), max_length=24)
    evidence_artifact_ids: tuple[str, ...] = ()
    trace_artifact_ids: tuple[str, ...] = ()
    review_artifact_ids: tuple[str, ...] = ()
    source_packet: HistoricalSourcePacket | None = None
    training_supervision: tuple[SupervisionExcerpt, ...] = ()
    training_product_authority: SupervisionAuthority | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    partition: DatasetPartition = DatasetPartition.ADAPTATION
    ingestion_status: IngestionStatus = IngestionStatus.ACCEPTED

    @model_validator(mode="after")
    def distinct_product_contracts(self) -> ProjectDemonstration:
        if bool(self.task_output) == bool(self.products):
            raise ValueError("Supply a legacy paired output or named products.")
        if not self.products and self.relationships:
            raise ValueError("Product relationships require named products.")
        if len({product.name for product in self.products}) != len(self.products):
            raise ValueError("Historical product names must be distinct.")
        names = {product.name for product in self.products}
        if any(link.source not in names or link.target not in names for link in self.relationships):
            raise ValueError("Relationships must name declared products.")
        return self

    @model_serializer(mode="wrap")
    def serialize_products(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = handler(self)
        if not self.products:
            data.pop("products", None)
            data.pop("relationships", None)
        if self.task_output is None:
            data.pop("task_output", None)
        return data

    @property
    def product_fingerprint(self) -> str:
        if self.task_output is not None:
            return self.task_output.content_hash
        return self.metadata["product_bundle_sha256"]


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
