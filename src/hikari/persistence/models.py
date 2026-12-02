"""Persistence-specific provenance and immutable scientific history records."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PersistenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecordOrigin(str, Enum):
    SOURCE_REPORTED = "source_reported"
    EXTRACTED = "extracted"
    NORMALIZED = "normalized"
    COMPUTED = "computed"
    MODEL_INFERRED = "model_inferred"
    HUMAN_CORRECTED = "human_corrected"


class PackageRecord(PersistenceModel):
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    project_id: str = Field(min_length=1)
    package_version: str = Field(min_length=1)
    content: dict[str, Any]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ScientificTaskRecord(PersistenceModel):
    task_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    configuration: dict[str, Any]
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ScientificRecordContext(PersistenceModel):
    task_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    package_version: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    workflow_run_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    origin: RecordOrigin
    scientific_rule_id: str | None = None
    collection_id: str | None = None


class ValidationRecord(PersistenceModel):
    validation_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    technical_valid: bool
    scientific_outcome: str = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class ResolutionRecord(PersistenceModel):
    resolution_id: str = Field(min_length=1)
    resolution_type: str = Field(pattern=r"^(entity|spatial|geocoding)$")
    target_id: str = Field(min_length=1)
    decision: dict[str, Any]
    context: ScientificRecordContext
    requires_human_review: bool
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CorrectionRecord(PersistenceModel):
    correction_id: str = Field(min_length=1)
    original_observation_id: str = Field(min_length=1)
    corrected_observation_id: str = Field(min_length=1)
    review_decision_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @model_validator(mode="after")
    def observation_changes(self) -> CorrectionRecord:
        if self.original_observation_id == self.corrected_observation_id:
            raise ValueError("a correction must create a distinct observation")
        return self


class AdaptationRunRecord(PersistenceModel):
    adaptation_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload: dict[str, Any]


class EvaluationRunRecord(PersistenceModel):
    evaluation_id: str = Field(min_length=1)
    project_id: str = Field(min_length=1)
    package_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    payload: dict[str, Any]


__all__ = [
    "AdaptationRunRecord",
    "CorrectionRecord",
    "EvaluationRunRecord",
    "PackageRecord",
    "RecordOrigin",
    "ResolutionRecord",
    "ScientificRecordContext",
    "ScientificTaskRecord",
    "ValidationRecord",
]
