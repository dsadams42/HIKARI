"""Scientist-facing contracts shared by every project onboarding mode."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.projects.models import TaskVariable


class InitializationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OnboardingMode(str, Enum):
    DEMONSTRATION_DRIVEN = "demonstration_driven"
    OBJECTIVE_DRIVEN = "objective_driven"
    HYBRID = "hybrid"


class ProjectInitializationRequest(InitializationModel):
    project_id: str = Field(pattern=IDENTIFIER_PATTERN)
    project_name: str = Field(min_length=1)
    mode: OnboardingMode
    objective: str | None = None
    intended_downstream_use: str | None = None
    supplementary_context: str | None = None
    supporting_artifact_ids: tuple[str, ...] = ()
    demonstration_collection_id: str | None = None
    confirmed_task_variables: tuple[TaskVariable, ...] = Field(default=(), max_length=64)

    @model_serializer(mode="wrap")
    def serialize_confirmed_task_inputs(self, handler: SerializerFunctionWrapHandler):
        payload = handler(self)
        if not self.confirmed_task_variables:
            payload.pop("confirmed_task_variables", None)
        return payload

    @model_validator(mode="after")
    def validate_mode_inputs(self) -> ProjectInitializationRequest:
        for values in (
            {item.input_path for item in self.confirmed_task_variables},
            {item.variable_id for item in self.confirmed_task_variables},
        ):
            if len(values) != len(self.confirmed_task_variables):
                raise ValueError("confirmed task variable paths and identifiers must be unique")
        if (
            self.mode is OnboardingMode.DEMONSTRATION_DRIVEN
            and not self.demonstration_collection_id
        ):
            raise ValueError("demonstration-driven initialization requires a demonstration collection")
        if self.mode in {OnboardingMode.OBJECTIVE_DRIVEN, OnboardingMode.HYBRID}:
            if not self.objective or not self.objective.strip():
                raise ValueError("objective-driven initialization requires a scientific objective")
        if self.mode is OnboardingMode.HYBRID and not (
            self.demonstration_collection_id
            or self.supporting_artifact_ids
            or (self.supplementary_context and self.supplementary_context.strip())
        ):
            raise ValueError("hybrid initialization requires another source of project knowledge")
        return self


class ClarificationQuestion(InitializationModel):
    question_id: str = Field(pattern=IDENTIFIER_PATTERN)
    unresolved_requirement: str = Field(min_length=1)
    question: str = Field(min_length=1)
    why_it_matters: str = Field(min_length=1)
    candidate_interpretations: tuple[str, ...] = Field(min_length=2)
    downstream_consequences: tuple[str, ...] = Field(min_length=2)
    required_before_safe_execution: bool
    conservative_provisional_policy: str | None = None
    priority: int = Field(
        ge=1,
        le=100,
        description="Scientific impact priority from 1 (low) to 100 (highest).",
    )

    @model_validator(mode="after")
    def alternatives_have_consequences(self) -> ClarificationQuestion:
        if len(self.candidate_interpretations) != len(self.downstream_consequences):
            raise ValueError("candidate interpretations require corresponding consequences")
        return self


class ClarificationResponse(InitializationModel):
    question_id: str = Field(pattern=IDENTIFIER_PATTERN)
    response: str = Field(min_length=1)
    responder_id: str = Field(pattern=IDENTIFIER_PATTERN)
    responded_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


__all__ = [
    "ClarificationQuestion",
    "ClarificationResponse",
    "OnboardingMode",
    "ProjectInitializationRequest",
]
