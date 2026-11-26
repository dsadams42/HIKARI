"""Application-level comparative experiment execution and reporting."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from hikari.evaluation.matching import MatchingConfig, match_records
from hikari.evaluation.metrics import EvaluationMetrics, calculate_metrics
from hikari.evaluation.reports import write_evaluation_report
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentOutput,
    TreatmentRunner,
    TreatmentSpec,
)


class ComparativeExperimentResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    experiment_id: str
    partition: str
    metrics: dict[str, EvaluationMetrics]
    report_json: str
    report_markdown: str


class ComparativeExperimentService:
    def run(
        self,
        *,
        experiment_id: str,
        partition: str,
        specs: tuple[TreatmentSpec, ...],
        executors: dict[
            ExperimentTreatment, Callable[[dict[str, object]], TreatmentOutput]
        ],
        references: tuple[dict[str, object], ...],
        matching: MatchingConfig,
        destination: Path,
        package_associations: dict[ExperimentTreatment, str] | None = None,
        expected_abstention_keys: set[tuple[object, ...]] | None = None,
        limitations: tuple[str, ...] = (),
    ) -> ComparativeExperimentResult:
        if partition == "adaptation":
            raise ValueError("adaptation records are not independent evaluation tasks")
        runner = TreatmentRunner()
        metrics: dict[ExperimentTreatment, EvaluationMetrics] = {}
        for spec in specs:
            try:
                executor = executors[spec.treatment]
            except KeyError as exc:
                raise ValueError(
                    f"missing executor for {spec.treatment.value}"
                ) from exc
            run = runner.execute(spec, executor=executor)
            matched = match_records(run.output.records, references, matching)
            metrics[spec.treatment] = calculate_metrics(
                matched,
                predictions=run.output.records,
                reference_count=len(references),
                expected_abstention_keys=expected_abstention_keys,
                actual_abstention_keys=set(run.output.abstention_keys),
                reasoning_calls=run.output.reasoning_calls,
                tool_calls=run.output.tool_calls,
                runtime_seconds=run.output.runtime_seconds,
            )
        report = write_evaluation_report(
            destination,
            experiment_id=experiment_id,
            treatment_results=metrics,
            package_associations=package_associations or {},
            partition=partition,
            limitations=limitations,
        )
        return ComparativeExperimentResult(
            experiment_id=experiment_id,
            partition=partition,
            metrics={key.value: value for key, value in metrics.items()},
            report_json=str(report.json_path.resolve()),
            report_markdown=str(report.markdown_path.resolve()),
        )


__all__ = ["ComparativeExperimentResult", "ComparativeExperimentService"]
