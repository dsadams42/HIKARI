"""Controlled treatment protocol that never receives evaluator-owned references."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TreatmentModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ExperimentTreatment(str, Enum):
    T1_SCHEMA_ONLY = "t1_schema_only"
    T2_RAW_DEMONSTRATIONS = "t2_raw_demonstrations"
    T3_LEARNED_PACKAGE = "t3_learned_package"
    T5_EXPLICIT_RULE_REFERENCE = "t5_explicit_rule_reference"


class InitializationTreatment(str, Enum):
    O1_OBJECTIVE_ONLY = "o1_objective_only"
    O2_OBJECTIVE_CONTEXT = "o2_objective_context"
    O3_OBJECTIVE_CONTEXT_EXPLORATION = "o3_objective_context_exploration"
    O4_OBJECTIVE_REVIEWED_PILOTS = "o4_objective_reviewed_pilots"
    D1_DEMONSTRATION_DRIVEN = "d1_demonstration_driven"
    H1_HYBRID = "h1_hybrid"


class TreatmentBudget(TreatmentModel):
    max_reasoning_calls: int = Field(ge=0)
    max_tool_calls: int = Field(ge=0)


class TreatmentSpec(TreatmentModel):
    treatment: ExperimentTreatment
    task: dict[str, Any]
    evidence: tuple[dict[str, Any], ...] = ()
    output_schema: dict[str, Any]
    budget: TreatmentBudget
    demonstrations: tuple[dict[str, Any], ...] = ()
    project_package: dict[str, Any] | None = None

    @model_validator(mode="after")
    def enforce_protocol(self) -> TreatmentSpec:
        if self.treatment is ExperimentTreatment.T1_SCHEMA_ONLY:
            if self.demonstrations or self.project_package is not None:
                raise ValueError("T1 receives schema and task only")
        elif self.treatment is ExperimentTreatment.T2_RAW_DEMONSTRATIONS:
            if not self.demonstrations or self.project_package is not None:
                raise ValueError("T2 requires raw demonstrations and no project package")
        elif self.treatment in {
            ExperimentTreatment.T3_LEARNED_PACKAGE,
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
        }:
            if self.project_package is None or self.demonstrations:
                raise ValueError("package treatments require one package and no raw demonstrations")
        return self


class TreatmentOutput(TreatmentModel):
    records: tuple[dict[str, Any], ...]
    abstention_keys: tuple[tuple[Any, ...], ...] = ()
    reasoning_calls: int = Field(ge=0)
    tool_calls: int = Field(ge=0)
    runtime_seconds: float = Field(ge=0)
    failures: tuple[str, ...] = ()


class TreatmentRun(TreatmentModel):
    run_id: str
    treatment: ExperimentTreatment
    output: TreatmentOutput
    exposed_context: tuple[str, ...]


class TreatmentRunner:
    def execute(
        self,
        spec: TreatmentSpec,
        *,
        executor: Callable[[dict[str, object]], TreatmentOutput],
    ) -> TreatmentRun:
        request: dict[str, object] = {
            "treatment": spec.treatment.value,
            "task": spec.task,
            "evidence": [deepcopy(fragment) for fragment in spec.evidence],
            "output_schema": spec.output_schema,
            "budget": spec.budget.model_dump(mode="json"),
        }
        exposed = ["task", "evidence", "output_schema", "budget"]
        if spec.demonstrations:
            request["demonstrations"] = list(spec.demonstrations)
            exposed.append("demonstrations")
        if spec.project_package is not None:
            request["project_package"] = spec.project_package
            exposed.append("project_package")
        output = executor(request)
        if output.reasoning_calls > spec.budget.max_reasoning_calls:
            raise RuntimeError("treatment exceeded reasoning-call budget")
        if output.tool_calls > spec.budget.max_tool_calls:
            raise RuntimeError("treatment exceeded tool-call budget")
        return TreatmentRun(
            run_id=f"treatment-{uuid4().hex}",
            treatment=spec.treatment,
            output=output,
            exposed_context=tuple(exposed),
        )


__all__ = [
    "ExperimentTreatment",
    "InitializationTreatment",
    "TreatmentBudget",
    "TreatmentOutput",
    "TreatmentRun",
    "TreatmentRunner",
    "TreatmentSpec",
]
