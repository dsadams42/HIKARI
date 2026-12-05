"""Bounded learning excerpts from explicitly declared adaptation artifacts."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict


class SupervisionKind(StrEnum):
    PROCEDURE = "procedure"
    TRAJECTORY = "trajectory"
    CORRECTION = "correction"
    CONTRAST = "contrast"
    CONSTRAINT = "constraint"
    BEHAVIOR = "behavior"


EvidenceOrigin = Literal["observed", "expert_supplied", "synthetic", "reconstructed"]


class SupervisionExcerpt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_id: str
    sha256: str
    kind: SupervisionKind
    origin: EvidenceOrigin
    excerpt: str
    truncated: bool
