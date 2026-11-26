"""Immutable review lifecycle contracts."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReviewModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ReviewAction(str, Enum):
    ACCEPT = "accept"
    REJECT = "reject"
    CORRECT = "correct"
    DEFER = "defer"


class ReviewStatus(str, Enum):
    DRAFT = "draft"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CORRECTED = "corrected"
    DEFERRED = "deferred"


_RESULTING_STATUS = {
    ReviewAction.ACCEPT: ReviewStatus.ACCEPTED,
    ReviewAction.REJECT: ReviewStatus.REJECTED,
    ReviewAction.CORRECT: ReviewStatus.CORRECTED,
    ReviewAction.DEFER: ReviewStatus.DEFERRED,
}


class ReviewEvent(ReviewModel):
    event_id: str = Field(min_length=1)
    observation_id: str = Field(min_length=1)
    action: ReviewAction
    previous_status: ReviewStatus
    resulting_status: ReviewStatus
    reviewer_id: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    decided_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    replacement_observation_id: str | None = None

    @model_validator(mode="after")
    def action_matches_result(self) -> ReviewEvent:
        expected = _RESULTING_STATUS[self.action]
        if self.resulting_status is not expected:
            raise ValueError(f"{self.action.value} must result in {expected.value}")
        if self.action is ReviewAction.CORRECT and not self.replacement_observation_id:
            raise ValueError("a correction requires a replacement observation")
        if self.action is not ReviewAction.CORRECT and self.replacement_observation_id:
            raise ValueError("only a correction may identify a replacement observation")
        return self


class ExportManifest(ReviewModel):
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    counts: dict[str, int]
    files: dict[str, str]
    output_schema_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class InvalidReviewTransition(RuntimeError):
    """Raised when an immutable review decision would be overwritten."""


__all__ = [
    "ExportManifest",
    "InvalidReviewTransition",
    "ReviewAction",
    "ReviewEvent",
    "ReviewStatus",
]
