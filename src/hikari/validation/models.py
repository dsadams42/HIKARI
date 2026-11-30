"""Scientific validation policy, reports, and explicit abstention outcomes."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.evidence.applicability import ApplicabilityField


class ScientificValidationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ConstraintStatus(str, Enum):
    AUTHORITATIVE = "authoritative"
    TENTATIVE = "tentative"


class ValueConstraint(ScientificValidationModel):
    constraint_id: str = Field(pattern=IDENTIFIER_PATTERN)
    attribute_id: str = Field(min_length=1)
    expected_type: str | None = None
    required_unit: str | None = None
    target_unit: str | None = Field(default=None, min_length=1)
    minimum: float | None = None
    maximum: float | None = None
    allowed_values: tuple[str, ...] = ()
    status: ConstraintStatus

    @model_validator(mode="after")
    def ordered_range(self) -> ValueConstraint:
        if (
            self.minimum is not None
            and self.maximum is not None
            and self.maximum < self.minimum
        ):
            raise ValueError("constraint maximum must not be below minimum")
        return self


class QuoteRequirement(ScientificValidationModel):
    attribute_id: str = Field(min_length=1)
    require_literal_value: bool = False


class QuoteCheck(ScientificValidationModel):
    quote_fragment_ids: tuple[str, ...] = ()
    quoted_excerpt: str | None = None
    literal_value_found: bool | None = None

    @property
    def matched(self) -> bool:
        return bool(self.quote_fragment_ids) and self.literal_value_found is not False


class ObservationApplicability(ScientificValidationModel):
    attribute_id: str = Field(min_length=1)
    entity_task_path: str | None = Field(default=None, min_length=1)
    context_from_task: dict[ApplicabilityField, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def checks_scope(self) -> ObservationApplicability:
        if not self.entity_task_path and not self.context_from_task:
            raise ValueError("an observation applicability policy must check at least one field")
        if self.entity_task_path and "entity_id" in self.context_from_task:
            raise ValueError("use only one task path to specify the expected entity")
        if any(not path.strip() for path in self.context_from_task.values()):
            raise ValueError("applicability checks require a task parameter path")
        return self


class ScientificValidationPolicy(ScientificValidationModel):
    policy_id: str = Field(pattern=IDENTIFIER_PATTERN)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
    require_evidence: bool = True
    minimum_evidence_fragments: int = Field(default=1, ge=0)
    minimum_independent_sources: int = Field(default=0, ge=0)
    semantic_validation_required: bool = True
    constraints: tuple[ValueConstraint, ...] = ()
    quote_requirements: tuple[QuoteRequirement, ...] = ()
    applicability_requirements: tuple[ObservationApplicability, ...] = ()

    @model_validator(mode="after")
    def unique_quote_requirements(self) -> ScientificValidationPolicy:
        attributes = {item.attribute_id for item in self.quote_requirements}
        if len(attributes) != len(self.quote_requirements):
            raise ValueError("quote requirements must be unique per attribute")
        return self


class ValidationDisposition(str, Enum):
    SUPPORTED_DRAFT = "supported_draft"
    UNSUPPORTED = "unsupported"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    REQUIRES_ADDITIONAL_ACQUISITION = "requires_additional_acquisition"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    UNRESOLVED_INTERPRETATION = "unresolved_interpretation"
    REJECTED_TECHNICAL = "rejected_technical"


class TechnicalValidationReport(ScientificValidationModel):
    valid: bool
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    checked_constraint_ids: tuple[str, ...] = ()
    quote_check: QuoteCheck | None = None

    @model_validator(mode="after")
    def invalid_has_errors(self) -> TechnicalValidationReport:
        if not self.valid and not self.errors:
            raise ValueError("invalid technical report requires errors")
        return self


class ScientificValidationReport(ScientificValidationModel):
    disposition: ValidationDisposition
    supported: bool
    reasons: tuple[str, ...] = ()
    semantic_backend_used: bool = False
    semantic_backend_name: str | None = None
    misleading_evidence: bool = False


class ObservationValidationResult(ScientificValidationModel):
    observation_id: str
    policy_id: str
    technical: TechnicalValidationReport
    scientific: ScientificValidationReport
    requires_human_review: bool
    authoritative: bool = False

    @model_validator(mode="after")
    def generated_validation_is_not_authoritative(self) -> ObservationValidationResult:
        if self.authoritative:
            raise ValueError("automated validation cannot make an observation authoritative")
        return self


__all__ = [
    "ConstraintStatus",
    "ObservationApplicability",
    "ObservationValidationResult",
    "QuoteCheck",
    "QuoteRequirement",
    "ScientificValidationPolicy",
    "ScientificValidationReport",
    "TechnicalValidationReport",
    "ValidationDisposition",
    "ValueConstraint",
]
