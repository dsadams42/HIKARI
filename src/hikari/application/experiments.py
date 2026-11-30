"""Application-level comparative experiment execution and reporting."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from hikari.evaluation.matching import MatchingConfig, match_records
from hikari.evaluation.metrics import EvaluationMetrics, calculate_metrics, citation_fragment_ids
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
    treatment_runs_json: str


def _exposed_fragment_ids(spec: TreatmentSpec) -> frozenset[str]:
    counts = Counter(
        identifier for fragment in spec.evidence
        if isinstance(identifier := fragment.get("fragment_id"), str) and identifier.strip()
    )
    return frozenset(identifier for identifier, count in counts.items() if count == 1)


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
        if len({item.treatment for item in specs}) != len(specs):
            raise ValueError("Use the study runner to record distinct treatment replicates")
        matched_fields = set(matching.key_fields) | (
            set(matching.evaluated_fields) - set(matching.ignored_fields)
        )
        reserved_fields = matched_fields & {"evidence_fragment_ids", "supported"}
        if reserved_fields:
            raise ValueError(
                "Evidence metadata cannot be used for comparison record matching: "
                + ", ".join(sorted(reserved_fields))
            )
        runner = TreatmentRunner()
        evidence_by_spec = tuple(_exposed_fragment_ids(spec) for spec in specs)
        exposed_anywhere = frozenset().union(*evidence_by_spec)
        reference_evidence: dict[int, frozenset[str]] = {}
        for index, reference in enumerate(references):
            if "evidence_fragment_ids" not in reference:
                continue
            identifiers = citation_fragment_ids(reference["evidence_fragment_ids"])
            if not identifiers:
                raise ValueError(f"reference {index} requires nonempty evidence fragment IDs")
            if unknown := identifiers - exposed_anywhere:
                raise ValueError(
                    f"reference {index} cites evidence unavailable to every treatment: "
                    + ", ".join(sorted(unknown))
                )
            reference_evidence[index] = identifiers
        metrics: dict[ExperimentTreatment, EvaluationMetrics] = {}
        runs = {}
        for spec, exposed_fragment_ids in zip(specs, evidence_by_spec, strict=True):
            try:
                executor = executors[spec.treatment]
            except KeyError as exc:
                raise ValueError(
                    f"missing executor for {spec.treatment.value}"
                ) from exc
            run = runner.execute(spec, executor=executor)
            runs[spec.treatment.value] = run
            matched = match_records(run.output.records, references, matching)
            metrics[spec.treatment] = calculate_metrics(
                matched,
                predictions=run.output.records,
                reference_count=len(references),
                exposed_fragment_ids=exposed_fragment_ids,
                reference_evidence=reference_evidence,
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
        runs_path = destination / "treatment-runs.json"
        runs_path.write_text(
            json.dumps(
                {key: value.model_dump(mode="json") for key, value in runs.items()},
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return ComparativeExperimentResult(
            experiment_id=experiment_id,
            partition=partition,
            metrics={key.value: value for key, value in metrics.items()},
            report_json=str(report.json_path.resolve()),
            report_markdown=str(report.markdown_path.resolve()),
            treatment_runs_json=str(runs_path.resolve()),
        )


__all__ = ["ComparativeExperimentResult", "ComparativeExperimentService"]
