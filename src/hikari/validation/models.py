"""Scientific validation policy, reports, and explicit abstention outcomes."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN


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


class ScientificValidationPolicy(ScientificValidationModel):
    policy_id: str = Field(pattern=IDENTIFIER_PATTERN)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
    require_evidence: bool = True
    minimum_evidence_fragments: int = Field(default=1, ge=0)
    semantic_validation_required: bool = True
    constraints: tuple[ValueConstraint, ...] = ()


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
    "ObservationValidationResult",
    "ScientificValidationPolicy",
    "ScientificValidationReport",
    "TechnicalValidationReport",
    "ValidationDisposition",
    "ValueConstraint",
]
