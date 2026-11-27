"""Typed resolution candidates, decisions, and controlled WGS84 geometry."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.evidence.models import Entity


class ResolutionModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Coordinate(ResolutionModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    crs: Literal["EPSG:4326"] = "EPSG:4326"
    uncertainty_radius_m: float | None = Field(
        default=None, ge=0, le=40_000_000
    )


class Polygon(ResolutionModel):
    polygon_id: str = Field(min_length=1)
    vertices: tuple[Coordinate, ...] = Field(min_length=3)
    crs: Literal["EPSG:4326"] = "EPSG:4326"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def nondegenerate(self) -> Polygon:
        positions = {(point.latitude, point.longitude) for point in self.vertices}
        if len(positions) < 3:
            raise ValueError("polygon requires at least three distinct vertices")
        return self


class EntityCandidate(ResolutionModel):
    entity: Entity
    aliases: tuple[str, ...] = ()
    identifiers: dict[str, str] = Field(default_factory=dict)
    coordinate: Coordinate | None = None
    evidence_fragment_ids: tuple[str, ...] = ()


class EntityQuery(ResolutionModel):
    label: str = Field(min_length=1)
    semantic_type: str = Field(min_length=1)
    identifiers: dict[str, str] = Field(default_factory=dict)
    coordinate: Coordinate | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class ResolutionMethod(str, Enum):
    EXACT_IDENTIFIER = "exact_identifier"
    EXACT_LABEL = "exact_label"
    NORMALIZED_LABEL = "normalized_label"
    SIMILARITY = "similarity"
    CONTEXTUAL = "contextual"
    NONE = "none"


class ResolutionStatus(str, Enum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    NO_MATCH = "no_match"
    CONFLICT = "conflict"


class CandidateScore(ResolutionModel):
    entity_id: str
    score: float = Field(ge=0, le=1)
    reasons: tuple[str, ...]


class EntityResolutionDecision(ResolutionModel):
    status: ResolutionStatus
    method: ResolutionMethod
    chosen_entity_id: str | None = None
    candidates: tuple[CandidateScore, ...] = ()
    conflicts: tuple[str, ...] = ()
    uncertainty: dict[str, Any] = Field(default_factory=dict)
    requires_human_review: bool
    supporting_evidence_fragment_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def chosen_only_for_matches(self) -> EntityResolutionDecision:
        if self.status is ResolutionStatus.MATCHED and self.chosen_entity_id is None:
            raise ValueError("matched resolution requires a chosen entity")
        if self.status is not ResolutionStatus.MATCHED and self.chosen_entity_id is not None:
            raise ValueError("non-matched resolution cannot choose an entity")
        return self


class SpatialStatus(str, Enum):
    INSIDE = "inside"
    OUTSIDE = "outside"
    BOUNDARY = "boundary"
    AMBIGUOUS = "ambiguous"


class SpatialAssociation(ResolutionModel):
    status: SpatialStatus
    region_ids: tuple[str, ...] = ()
    requires_human_review: bool
    uncertainty: dict[str, Any] = Field(default_factory=dict)


__all__ = [
    "CandidateScore",
    "Coordinate",
    "EntityCandidate",
    "EntityQuery",
    "EntityResolutionDecision",
    "Polygon",
    "ResolutionMethod",
    "ResolutionStatus",
    "SpatialAssociation",
    "SpatialStatus",
]
