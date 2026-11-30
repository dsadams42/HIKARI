"""Project-extensible core scientific evidence objects."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class EvidenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ArtifactType(str, Enum):
    WEBPAGE = "webpage"
    DOCUMENT = "document"
    DATASET = "dataset"
    IMAGE = "image"
    OTHER = "other"


class SourceArtifact(EvidenceModel):
    artifact_id: str = Field(min_length=1)
    source_uri: str = Field(min_length=1)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    artifact_type: ArtifactType
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    media_type: str | None = None
    local_path: str = Field(min_length=1)
    publisher: str | None = None
    language: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvidenceLocation(EvidenceModel):
    page: int | None = Field(default=None, ge=1)
    section: str | None = None
    table: str | None = None
    row: int | str | None = None
    column: int | str | None = None
    character_start: int | None = Field(default=None, ge=0)
    character_end: int | None = Field(default=None, ge=0)
    spatial_reference: str | None = None
    sheet: str | None = None
    scalar_type: str | None = None
    bounding_box: tuple[float, float, float, float] | None = None

    @model_validator(mode="after")
    def character_range_is_ordered(self) -> EvidenceLocation:
        if (
            self.character_start is not None
            and self.character_end is not None
            and self.character_end < self.character_start
        ):
            raise ValueError("character_end must not precede character_start")
        return self


class EvidenceFragment(EvidenceModel):
    fragment_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    location: EvidenceLocation = Field(default_factory=EvidenceLocation)
    extraction_method: str = Field(min_length=1)


class Entity(EvidenceModel):
    entity_id: str = Field(min_length=1)
    semantic_type: str = Field(min_length=1)
    labels: tuple[str, ...] = ()
    attributes: dict[str, Any] = Field(default_factory=dict)


class ClaimType(str, Enum):
    DIRECT = "direct"
    INTERPRETED = "interpreted"


class Claim(EvidenceModel):
    claim_id: str = Field(min_length=1)
    subject_entity_id: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    object_value: Any
    claim_type: ClaimType
    evidence_fragment_ids: tuple[str, ...] = Field(min_length=1)
    translation_record_ids: tuple[str, ...] = ()
    translation_interpretation_ids: tuple[str, ...] = ()


class Observation(EvidenceModel):
    observation_id: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    attribute_id: str = Field(min_length=1)
    value: Any
    unit: str | None = None
    temporal_context: dict[str, Any] = Field(default_factory=dict)
    geographic_context: dict[str, Any] = Field(default_factory=dict)
    scientific_context: dict[str, Any] = Field(default_factory=dict)
    evidence_fragment_ids: tuple[str, ...] = ()
    translation_record_ids: tuple[str, ...] = ()
    translation_interpretation_ids: tuple[str, ...] = ()
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    missing_reason: str | None = None
    conflict_group: str | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def missing_values_are_explicit(self) -> Observation:
        if self.value is None and not self.missing_reason:
            raise ValueError("a missing observation value requires missing_reason")
        if self.value is not None and self.missing_reason:
            raise ValueError("missing_reason is only valid for a missing value")
        return self


class Derivation(EvidenceModel):
    derivation_id: str = Field(min_length=1)
    input_observation_ids: tuple[str, ...] = Field(min_length=1)
    output_observation_id: str = Field(min_length=1)
    rule_id: str = Field(min_length=1)
    computation: str | None = None
    assumptions: tuple[str, ...] = ()
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    evidence_fragment_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def output_is_not_an_input(self) -> Derivation:
        if self.output_observation_id in self.input_observation_ids:
            raise ValueError("a derivation cannot consume its own output")
        return self


class ReviewState(str, Enum):
    DRAFT = "draft"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CORRECTED = "corrected"
    UNRESOLVED = "unresolved"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"


class ReviewDecision(EvidenceModel):
    decision_id: str = Field(min_length=1)
    target_id: str = Field(min_length=1)
    state: ReviewState
    rationale: str = Field(min_length=1)
    reviewer_type: str = Field(min_length=1)
    decided_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CollectionTaskState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    BLOCKED = "blocked"
    COMPLETED = "completed"
    FAILED = "failed"


class CollectionTask(EvidenceModel):
    task_id: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    state: CollectionTaskState = CollectionTaskState.PENDING
    artifact_ids: tuple[str, ...] = ()
    observation_ids: tuple[str, ...] = ()
    execution_history: tuple[dict[str, Any], ...] = ()
