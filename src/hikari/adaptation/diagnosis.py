"""Transparent failure categories for project-package refinement."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DiagnosisModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FailureCategory(str, Enum):
    SCIENTIFIC_SEMANTICS = "scientific_semantics"
    MISSING_PROJECT_KNOWLEDGE = "missing_project_knowledge"
    CONDITIONAL_RULE = "conditional_rule"
    TRANSFORMATION = "transformation"
    DERIVATION = "derivation"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    DISCOVERY_STRATEGY = "discovery_strategy"
    ENTITY_RESOLUTION = "entity_resolution"
    SPATIAL_RESOLUTION = "spatial_resolution"
    VALIDATION_TOO_RESTRICTIVE = "validation_too_restrictive"
    VALIDATION_TOO_PERMISSIVE = "validation_too_permissive"
    REASONING_LIMITATION = "reasoning_limitation"
    CAPABILITY_GAP = "capability_gap"
    OPERATIONAL_FAILURE = "operational_failure"
    BENCHMARK_AMBIGUITY = "benchmark_ambiguity"


class FailureEvidence(DiagnosisModel):
    failure_id: str = Field(min_length=1)
    category: FailureCategory
    summary: str = Field(min_length=1)
    task_ids: tuple[str, ...] = Field(min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


_CODE_CATEGORIES = {
    "wrong_semantics": FailureCategory.SCIENTIFIC_SEMANTICS,
    "missing_knowledge": FailureCategory.MISSING_PROJECT_KNOWLEDGE,
    "wrong_condition": FailureCategory.CONDITIONAL_RULE,
    "wrong_unit": FailureCategory.TRANSFORMATION,
    "wrong_transformation": FailureCategory.TRANSFORMATION,
    "wrong_derivation": FailureCategory.DERIVATION,
    "source_missing": FailureCategory.INSUFFICIENT_EVIDENCE,
    "discovery_failure": FailureCategory.DISCOVERY_STRATEGY,
    "entity_mismatch": FailureCategory.ENTITY_RESOLUTION,
    "spatial_mismatch": FailureCategory.SPATIAL_RESOLUTION,
    "false_rejection": FailureCategory.VALIDATION_TOO_RESTRICTIVE,
    "false_acceptance": FailureCategory.VALIDATION_TOO_PERMISSIVE,
    "reasoning_failure": FailureCategory.REASONING_LIMITATION,
    "missing_capability": FailureCategory.CAPABILITY_GAP,
    "operational_failure": FailureCategory.OPERATIONAL_FAILURE,
    "ambiguous_reference": FailureCategory.BENCHMARK_AMBIGUITY,
}


def diagnose_failures(
    failures: tuple[dict[str, Any], ...] | list[dict[str, Any]],
) -> tuple[FailureEvidence, ...]:
    diagnosed: list[FailureEvidence] = []
    for failure in failures:
        code = str(failure.get("code", "operational_failure"))
        diagnosed.append(
            FailureEvidence(
                failure_id=str(failure["failure_id"]),
                category=_CODE_CATEGORIES.get(code, FailureCategory.OPERATIONAL_FAILURE),
                summary=str(failure["summary"]),
                task_ids=tuple(str(item) for item in failure["task_ids"]),
                details={
                    key: value
                    for key, value in failure.items()
                    if key not in {"failure_id", "code", "summary", "task_ids"}
                },
            )
        )
    return tuple(diagnosed)


__all__ = ["FailureCategory", "FailureEvidence", "diagnose_failures"]
