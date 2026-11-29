"""Origin-aware, versioned scientific project knowledge ledger."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.projects.models import KnowledgeStatus


class LedgerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class KnowledgeOrigin(str, Enum):
    EXPLICIT_SCIENTIFIC_OBJECTIVE = "explicit_scientific_objective"
    EXPLICIT_USER_REQUIREMENT = "explicit_user_requirement"
    SUPPLIED_SCIENTIFIC_DOCUMENTATION = "supplied_scientific_documentation"
    EXPLICIT_TASK_INSTRUCTION = "explicit_task_instruction"
    EXPLICIT_SUPPLEMENTARY_CONTEXT = "explicit_supplementary_context"
    HISTORICAL_DEMONSTRATION = "historical_demonstration"
    DETERMINISTIC_DATA_PROFILING = "deterministic_data_profiling"
    CROSS_DEMONSTRATION_ABSTRACTION = "cross_demonstration_abstraction"
    EVIDENCE_OUTPUT_INDUCTION = "evidence_output_induction"
    MODEL_GENERATED_HYPOTHESIS = "model_generated_hypothesis"
    MODEL_PRIOR_HYPOTHESIS = "model_prior_hypothesis"
    EXPLORATORY_EVIDENCE_INFORMED_PROPOSAL = "exploratory_evidence_informed_proposal"
    UNREVIEWED_PILOT_OBSERVATION = "unreviewed_pilot_observation"
    HUMAN_REVIEWED_PILOT_DEMONSTRATION = "human_reviewed_pilot_demonstration"
    HUMAN_CORRECTION = "human_correction"
    EXPERIMENTAL_REFINEMENT = "experimental_refinement"
    DEVELOPMENT_SET_EXPERIMENTAL_SUPPORT = "development_set_experimental_support"
    INDEPENDENT_SCIENTIFIC_EVALUATION = "independent_scientific_evaluation"
    CLARIFICATION_RESPONSE = "clarification_response"
    RESOURCE_INTERPRETATION = "resource_interpretation"
    PROVISIONAL_PILOT_ASSUMPTION = "provisional_pilot_assumption"


class KnowledgeRevision(LedgerModel):
    revision: int = Field(gt=0)
    description: str = Field(min_length=1)
    status: KnowledgeStatus
    project_package_version: str | None = None


class KnowledgeAssertion(LedgerModel):
    assertion_id: str = Field(pattern=IDENTIFIER_PATTERN)
    description: str = Field(min_length=1)
    category: str = Field(pattern=IDENTIFIER_PATTERN)
    scope: dict[str, object] = Field(default_factory=dict)
    supporting_demonstration_ids: tuple[str, ...] = ()
    supporting_input_paths: tuple[str, ...] = ()
    supporting_output_references: tuple[str, ...] = ()
    supporting_context_artifact_ids: tuple[str, ...] = ()
    contradictory_demonstration_ids: tuple[str, ...] = ()
    alternative_interpretations: tuple[str, ...] = ()
    origin: KnowledgeOrigin
    status: KnowledgeStatus
    confirmation_required: bool = True
    authoritative: bool = False
    revision_history: tuple[KnowledgeRevision, ...] = ()
    project_package_versions: tuple[str, ...] = ()
    task_brief_refs: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_epistemic_boundary(self) -> KnowledgeAssertion:
        statuses_requiring_support = {
            KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
            KnowledgeStatus.CONFLICTING_EVIDENCE,
            KnowledgeStatus.CONTRADICTED,
        }
        if self.status in statuses_requiring_support and not (
            self.supporting_demonstration_ids
            or self.contradictory_demonstration_ids
        ):
            raise ValueError(f"{self.status.value} requires demonstration support")
        if self.authoritative and self.status is KnowledgeStatus.TENTATIVELY_INFERRED:
            raise ValueError("tentative knowledge cannot be authoritative")
        provisional_origins = {
            KnowledgeOrigin.MODEL_GENERATED_HYPOTHESIS,
            KnowledgeOrigin.MODEL_PRIOR_HYPOTHESIS,
            KnowledgeOrigin.EXPLORATORY_EVIDENCE_INFORMED_PROPOSAL,
            KnowledgeOrigin.UNREVIEWED_PILOT_OBSERVATION,
            KnowledgeOrigin.RESOURCE_INTERPRETATION,
            KnowledgeOrigin.PROVISIONAL_PILOT_ASSUMPTION,
        }
        if (
            self.authoritative
            and self.origin in provisional_origins
            and self.status is not KnowledgeStatus.HUMAN_CONFIRMED
        ):
            raise ValueError(
                "model or pilot-origin knowledge requires human confirmation before authority"
            )
        return self


class KnowledgeLedger(LedgerModel):
    ledger_version: str = "0.1.0"
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    assertions: tuple[KnowledgeAssertion, ...]

    @model_validator(mode="after")
    def identifiers_are_unique(self) -> KnowledgeLedger:
        identifiers = [assertion.assertion_id for assertion in self.assertions]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("knowledge assertion identifiers must be unique")
        return self

