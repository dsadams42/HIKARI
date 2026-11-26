"""Controlled evaluation protocol for Phase IV project-initialization treatments."""

from __future__ import annotations

from collections.abc import Callable
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.evaluation.treatments import InitializationTreatment


class InitializationEvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InitializationExperimentSpec(InitializationEvaluationModel):
    treatment: InitializationTreatment
    objective: str | None = None
    supplementary_context: str | None = None
    exploratory_evidence: tuple[dict[str, Any], ...] = ()
    reviewed_pilots: tuple[dict[str, Any], ...] = ()
    demonstrations: tuple[dict[str, Any], ...] = ()
    max_reasoning_calls: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_required_information(self) -> InitializationExperimentSpec:
        if self.treatment is InitializationTreatment.D1_DEMONSTRATION_DRIVEN:
            if not self.demonstrations:
                raise ValueError("D1 requires historical demonstrations")
            return self
        if not self.objective or not self.objective.strip():
            raise ValueError(f"{self.treatment.value} requires a scientific objective")
        if self.treatment in {
            InitializationTreatment.O2_OBJECTIVE_CONTEXT,
            InitializationTreatment.O3_OBJECTIVE_CONTEXT_EXPLORATION,
            InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS,
            InitializationTreatment.H1_HYBRID,
        } and not (self.supplementary_context and self.supplementary_context.strip()):
            raise ValueError(f"{self.treatment.value} requires supplementary context")
        if (
            self.treatment
            in {
                InitializationTreatment.O3_OBJECTIVE_CONTEXT_EXPLORATION,
                InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS,
            }
            and not self.exploratory_evidence
        ):
            raise ValueError(f"{self.treatment.value} requires exploratory evidence")
        if (
            self.treatment is InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS
            and not self.reviewed_pilots
        ):
            raise ValueError("O4 requires reviewed pilots")
        if self.treatment is InitializationTreatment.H1_HYBRID and not self.demonstrations:
            raise ValueError("H1 requires historical demonstrations")
        return self


class InitializationExperimentOutput(InitializationEvaluationModel):
    package_valid: bool
    executable: bool
    assertion_count: int = Field(ge=0)
    unresolved_count: int = Field(ge=0)
    high_impact_clarification_count: int = Field(ge=0)
    capability_gap_count: int = Field(ge=0)
    review_actions_required: int = Field(ge=0)
    reasoning_calls: int = Field(ge=0)
    runtime_seconds: float = Field(ge=0)
    failures: tuple[str, ...] = ()


class InitializationExperimentRun(InitializationEvaluationModel):
    run_id: str
    treatment: InitializationTreatment
    output: InitializationExperimentOutput
    exposed_context: tuple[str, ...]


class InitializationComparison(InitializationEvaluationModel):
    experiment_id: str
    runs: dict[str, InitializationExperimentRun]
    limitations: tuple[str, ...]
    report_path: str


class InitializationExperimentRunner:
    """Build a treatment-specific context without evaluator-owned references."""

    def execute(
        self,
        spec: InitializationExperimentSpec,
        *,
        executor: Callable[[dict[str, object]], InitializationExperimentOutput],
    ) -> InitializationExperimentRun:
        context: dict[str, object] = {
            "treatment": spec.treatment.value,
            "max_reasoning_calls": spec.max_reasoning_calls,
        }
        exposed: list[str] = []
        treatment = spec.treatment
        if treatment is not InitializationTreatment.D1_DEMONSTRATION_DRIVEN:
            context["objective"] = spec.objective
            exposed.append("objective")
        if treatment in {
            InitializationTreatment.O2_OBJECTIVE_CONTEXT,
            InitializationTreatment.O3_OBJECTIVE_CONTEXT_EXPLORATION,
            InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS,
            InitializationTreatment.H1_HYBRID,
        }:
            context["context"] = spec.supplementary_context
            exposed.append("context")
        if treatment in {
            InitializationTreatment.O3_OBJECTIVE_CONTEXT_EXPLORATION,
            InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS,
        }:
            context["exploration"] = list(spec.exploratory_evidence)
            exposed.append("exploration")
        if treatment is InitializationTreatment.O4_OBJECTIVE_REVIEWED_PILOTS:
            context["pilots"] = list(spec.reviewed_pilots)
            exposed.append("pilots")
        if treatment in {
            InitializationTreatment.D1_DEMONSTRATION_DRIVEN,
            InitializationTreatment.H1_HYBRID,
        }:
            context["demonstrations"] = list(spec.demonstrations)
            exposed.append("demonstrations")
        output = executor(context)
        if output.reasoning_calls > spec.max_reasoning_calls:
            raise RuntimeError("initialization treatment exceeded reasoning-call budget")
        return InitializationExperimentRun(
            run_id=f"initialization-{uuid4().hex}",
            treatment=treatment,
            output=output,
            exposed_context=tuple(exposed),
        )


def run_initialization_comparison(
    *,
    experiment_id: str,
    specs: tuple[InitializationExperimentSpec, ...],
    executors: dict[
        InitializationTreatment,
        Callable[[dict[str, object]], InitializationExperimentOutput],
    ],
    destination: Path,
    limitations: tuple[str, ...] = (),
) -> InitializationComparison:
    runner = InitializationExperimentRunner()
    runs: dict[str, InitializationExperimentRun] = {}
    for spec in specs:
        try:
            executor = executors[spec.treatment]
        except KeyError as exc:
            raise ValueError(
                f"missing executor for {spec.treatment.value}"
            ) from exc
        runs[spec.treatment.value] = runner.execute(spec, executor=executor)
    destination.mkdir(parents=True, exist_ok=True)
    report_path = destination / "initialization-evaluation.json"
    payload = {
        "experiment_id": experiment_id,
        "treatments": {
            key: value.model_dump(mode="json") for key, value in runs.items()
        },
        "limitations": list(limitations),
    }
    report_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return InitializationComparison(
        experiment_id=experiment_id,
        runs=runs,
        limitations=limitations,
        report_path=str(report_path.resolve()),
    )


__all__ = [
    "InitializationExperimentOutput",
    "InitializationComparison",
    "InitializationExperimentRun",
    "InitializationExperimentRunner",
    "InitializationExperimentSpec",
    "run_initialization_comparison",
]
