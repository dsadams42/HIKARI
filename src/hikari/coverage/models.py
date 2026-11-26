"""Coverage objectives, observations, gaps, and bounded loop results."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class CoverageModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CoverageObjective(CoverageModel):
    required_entities: tuple[str, ...] = ()
    required_attributes: tuple[str, ...] = ()
    minimum_evidence_fragments: int = Field(default=1, ge=0)
    minimum_source_families_per_attribute: int = Field(default=1, ge=0)
    required_geographic_units: tuple[str, ...] = ()
    required_temporal_periods: tuple[str, ...] = ()
    derivation_components: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    minimum_supported_observations: int = Field(default=0, ge=0)


class CoverageRecord(CoverageModel):
    observation_id: str = Field(min_length=1)
    entity_id: str = Field(min_length=1)
    attribute_id: str = Field(min_length=1)
    evidence_fragment_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    source_family_ids: tuple[str, ...] = ()
    source_content_hashes: tuple[str, ...] = ()
    geographic_unit: str | None = None
    temporal_period: str | None = None
    review_status: str = "draft"
    supported: bool = True
    conflicting: bool = False
    derivation_input_attributes: tuple[str, ...] = ()


class CoverageGapKind(str, Enum):
    MISSING_ENTITY_ATTRIBUTE = "missing_entity_attribute"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INSUFFICIENT_SOURCE_DIVERSITY = "insufficient_source_diversity"
    MISSING_GEOGRAPHY = "missing_geography"
    MISSING_TIME_PERIOD = "missing_time_period"
    MISSING_DERIVATION_COMPONENT = "missing_derivation_component"
    INSUFFICIENT_SUPPORTED_OBSERVATIONS = "insufficient_supported_observations"
    CONFLICTING_EVIDENCE = "conflicting_evidence"


class CoverageGap(CoverageModel):
    gap_id: str = Field(min_length=1)
    kind: CoverageGapKind
    priority: int = Field(ge=1, le=100)
    entity_id: str | None = None
    attribute_id: str | None = None
    target: str
    description: str
    follow_up_objective: str


class CoverageReport(CoverageModel):
    satisfied: bool
    gaps: tuple[CoverageGap, ...]
    required_entity_attribute_pairs: int = Field(ge=0)
    covered_entity_attribute_pairs: int = Field(ge=0)
    draft_supported_observations: int = Field(ge=0)
    reviewed_supported_observations: int = Field(ge=0)
    geographic_units_covered: tuple[str, ...]
    temporal_periods_covered: tuple[str, ...]
    source_families_covered: tuple[str, ...]
    redundant_source_count: int = Field(ge=0)


class CollectionLoopBudget(CoverageModel):
    max_iterations: int = Field(ge=0)
    max_follow_up_tasks: int = Field(ge=0)


class CollectionStopReason(str, Enum):
    OBJECTIVE_SATISFIED = "objective_satisfied"
    NO_NEW_INFORMATION = "no_new_information"
    BUDGET_EXHAUSTED = "budget_exhausted"
    MAX_ITERATIONS = "maximum_iterations_reached"
    HUMAN_CLARIFICATION_REQUIRED = "human_clarification_required"


class CollectionIteration(CoverageModel):
    iteration: int = Field(gt=0)
    targeted_gap_ids: tuple[str, ...]
    new_observation_ids: tuple[str, ...]
    report: CoverageReport


class GapCollectionResult(CoverageModel):
    records: tuple[CoverageRecord, ...]
    initial_report: CoverageReport
    final_report: CoverageReport
    iterations: tuple[CollectionIteration, ...]
    iterations_completed: int = Field(ge=0)
    stop_reason: CollectionStopReason


__all__ = [
    "CollectionIteration",
    "CollectionLoopBudget",
    "CollectionStopReason",
    "CoverageGap",
    "CoverageGapKind",
    "CoverageObjective",
    "CoverageRecord",
    "CoverageReport",
    "GapCollectionResult",
]
