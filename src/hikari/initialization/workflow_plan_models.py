"""The reasoning proposal and the independently verified pre-build report."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer

from hikari.core.contracts import IDENTIFIER_PATTERN


Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=100)]
FindingKind = Literal[
    "missing_capability", "compiler_gap", "missing_input", "authorization",
    "scientific_decision", "dependency", "deliverable",
]
EvidenceRoute = Literal["local", "replay", "live"]
StepExecution = Literal["application", "compiled", "operator", "review", "unavailable"]


class PlanModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True, hide_input_in_errors=True)


class ProposedStep(PlanModel):
    step_id: Identifier
    capability_id: Identifier
    purpose: str = Field(min_length=1, max_length=500)
    depends_on: tuple[Identifier, ...] = Field(default=(), max_length=12)


class UnavailableRequirement(PlanModel):
    capability_id: Identifier
    requirement: str = Field(min_length=1, max_length=500)


class ProposedWorkflow(PlanModel):
    summary: str = Field(min_length=1, max_length=1200)
    evidence_mode: EvidenceRoute
    steps: tuple[ProposedStep, ...] = Field(min_length=1, max_length=16)
    unavailable_requirements: tuple[UnavailableRequirement, ...] = Field(default=(), max_length=16)

    @model_serializer(mode="wrap")
    def _serialize(self, handler: SerializerFunctionWrapHandler):
        payload = handler(self)
        if not self.unavailable_requirements:
            # Preserve the digest and shape of previously verified plans.
            payload.pop("unavailable_requirements", None)
        return payload


class VerifiedStep(PlanModel):
    step: ProposedStep
    execution: StepExecution
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    operator_command: str | None = None


class FeasibilityFinding(PlanModel):
    kind: FindingKind
    message: str
    blocking: bool
    step_id: Identifier | None = None


class WorkflowFeasibilityReport(PlanModel):
    basis_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    verdict: Literal["pilot_ready", "operator_assisted", "blocked"]
    proposal: ProposedWorkflow
    steps: tuple[VerifiedStep, ...]
    findings: tuple[FeasibilityFinding, ...]
    backend_name: str
    backend_version: str | None = None
