"""Machine-readable and human-readable comparative evaluation reports."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from hikari.evaluation.metrics import EvaluationMetrics
from hikari.evaluation.treatments import ExperimentTreatment


@dataclass(frozen=True)
class EvaluationReportPaths:
    json_path: Path
    markdown_path: Path


_LABELS = {
    ExperimentTreatment.T1_SCHEMA_ONLY: "T1 schema only",
    ExperimentTreatment.T2_RAW_DEMONSTRATIONS: "T2 raw demonstrations",
    ExperimentTreatment.T3_LEARNED_PACKAGE: "T3 learned package",
    ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: "T5 explicit-rule reference",
}

_SCORING_VERSION = 2


def write_evaluation_report(
    destination: Path,
    *,
    experiment_id: str,
    treatment_results: dict[ExperimentTreatment, EvaluationMetrics],
    package_associations: dict[ExperimentTreatment, str],
    partition: str,
    limitations: tuple[str, ...] = (),
) -> EvaluationReportPaths:
    destination.mkdir(parents=True, exist_ok=True)
    payload = {
        "experiment_id": experiment_id,
        "scoring_version": _SCORING_VERSION,
        "partition": partition,
        "treatments": {
            treatment.value: {
                "label": _LABELS[treatment],
                "metrics": metrics.model_dump(mode="json"),
                "package_digest": package_associations.get(treatment),
            }
            for treatment, metrics in treatment_results.items()
        },
        "limitations": list(limitations),
    }
    json_path = destination / "evaluation.json"
    json_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    lines = [
        f"# Evaluation: {experiment_id}",
        "",
        f"Partition: `{partition}`",
        f"Scoring version {_SCORING_VERSION}",
        "",
        "| Treatment | Record correctness | Reference coverage | Correct coverage | Provenance | Unsupported rate | Support unassessed | Reasoning calls |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for treatment, metrics in treatment_results.items():
        support_unassessed = metrics.support_unassessed_records
        lines.append(
            f"| {_LABELS[treatment]} | {metrics.record_correctness:.3f} | "
            f"{metrics.reference_coverage:.3f} | {metrics.correct_coverage:.3f} | "
            f"{metrics.provenance_completeness:.3f} | "
            f"{metrics.unsupported_observation_rate:.3f} | "
            f"{support_unassessed if support_unassessed is not None else '—'} | "
            f"{metrics.reasoning_calls} |"
        )
    lines.extend([
        "",
        "Provenance counts records whose citations all resolve to exposed evidence. "
        "Unsupported rate counts records with invalid citations or failed evaluator checks. "
        "Support unassessed counts records with resolvable citations and no evaluator annotation.",
    ])
    if limitations:
        lines.extend(["", "## Limitations", ""])
        lines.extend(f"- {limitation}" for limitation in limitations)
    markdown_path = destination / "evaluation.md"
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return EvaluationReportPaths(json_path=json_path, markdown_path=markdown_path)


__all__ = ["EvaluationReportPaths", "write_evaluation_report"]
