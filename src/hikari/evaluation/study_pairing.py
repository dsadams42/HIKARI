"""Evaluator-owned descriptive comparisons across paired tasks and episodes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from statistics import mean
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field, model_validator

from hikari.evaluation.study import (
    ComparisonKind,
    Identifier,
    NamedStudyArmModel,
    StudyModel,
    StudyRoute,
    StudyTreatment,
)

if TYPE_CHECKING:
    from hikari.evaluation.study_scoring import ReferenceTask, StudyScore


StudyPartition = Literal["development", "holdout"]
ScientificMetric = Literal[
    "correct_coverage", "reference_coverage", "assessed_record_correctness", "provenance_completeness",
    "unsupported_observation_rate", "appropriate_abstention",
]
ScoreStatus = Literal["scored", "missing_capture", "failed_capture", "missing_review", "undefined_metric"]
Replicate = Annotated[int, Field(ge=1, strict=True)]


class StudyArm(NamedStudyArmModel):
    treatment: StudyTreatment
    route: StudyRoute

    @property
    def arm_key(self) -> tuple[StudyTreatment, StudyRoute, str | None]:
        return self.treatment, self.route, self.arm_id


class PairedStudyComparison(StudyModel):
    comparison_id: Identifier
    comparison: ComparisonKind
    partition: StudyPartition = "development"
    left: StudyArm
    right: StudyArm
    task_ids: tuple[Identifier, ...] = Field(min_length=1)
    replicates: tuple[Replicate, ...] = Field(min_length=1)
    metric: ScientificMetric = "correct_coverage"
    stage: Literal["draft", "reviewed"] = "draft"

    @model_validator(mode="after")
    def distinct_arm_and_cell_ids(self) -> PairedStudyComparison:
        if self.left == self.right:
            raise ValueError("A paired comparison requires distinct arms.")
        if self.comparison == "mechanistic" and self.left.route != self.right.route:
            raise ValueError("Mechanistic paired comparisons require the same route in both arms.")
        if len(set(self.task_ids)) != len(self.task_ids) or len(set(self.replicates)) != len(self.replicates):
            raise ValueError("Pairing task IDs and replicates must each be unique.")
        return self


class PairedReplicateScore(StudyModel):
    replicate: Replicate
    left_run_id: str | None = None
    right_run_id: str | None = None
    left_status: ScoreStatus
    right_status: ScoreStatus
    left_value: float | None = None
    right_value: float | None = None
    difference: float | None = None


class PairedTaskScore(StudyModel):
    task_id: Identifier
    replicates: tuple[PairedReplicateScore, ...]
    mean_difference: float | None = None


class PairedClusterScore(StudyModel):
    cluster_id: Identifier | None = None
    tasks: tuple[PairedTaskScore, ...]
    mean_difference: float | None = None


class PairedStudyScore(StudyModel):
    specification: PairedStudyComparison
    clusters: tuple[PairedClusterScore, ...]
    paired_replicate_count: int
    paired_task_count: int
    paired_cluster_count: int
    missing_pair_count: int
    unscoreable_pair_count: int
    mean_difference: float | None = None


_FAILED_STATES = {
    "failed", "pending", "running", "retryable_failure", "terminal_failure",
    "blocked", "budget_exhausted", "cancelled", "skipped",
}


def _score_value(run: StudyScore | None, comparison: PairedStudyComparison) -> tuple[ScoreStatus, float | None]:
    if run is None:
        return "missing_capture", None
    if run.capture_state in _FAILED_STATES:
        return "failed_capture", None
    records = run.draft if comparison.stage == "draft" else run.reviewed
    if records is None:
        return "missing_review", None
    metrics = records.metrics
    value = None
    if metrics is not None:
        match comparison.metric:
            case "assessed_record_correctness":
                value = records.assessed_record_correctness
            case "correct_coverage" | "reference_coverage":
                if metrics.reference_records:
                    value = getattr(metrics, comparison.metric)
            case "provenance_completeness" | "unsupported_observation_rate":
                if metrics.predicted_records:
                    value = getattr(metrics, comparison.metric)
            case "appropriate_abstention":
                value = metrics.appropriate_abstention
    return ("scored", value) if value is not None else ("undefined_metric", None)


def _optional_mean(values: Sequence[float | None]) -> float | None:
    observed = [value for value in values if value is not None]
    return mean(observed) if observed else None


def score_paired_comparison(
    comparison: PairedStudyComparison,
    references: Mapping[str, ReferenceTask],
    runs: Sequence[StudyScore],
) -> PairedStudyScore:
    """Average right-minus-left, weighting each scored episode equally."""
    lookup = {
        (run.identity.arm_key, run.identity.task_id, run.identity.replicate): run
        for run in runs if run.identity.comparison == comparison.comparison
    }
    groups: dict[tuple[str | None, str | None], list[PairedTaskScore]] = {}
    pairs = []
    for task_id in comparison.task_ids:
        replicates = []
        for replicate in comparison.replicates:
            left = lookup.get((comparison.left.arm_key, task_id, replicate))
            right = lookup.get((comparison.right.arm_key, task_id, replicate))
            left_status, left_value = _score_value(left, comparison)
            right_status, right_value = _score_value(right, comparison)
            replicates.append(PairedReplicateScore(
                replicate=replicate, left_run_id=left.identity.run_id if left else None,
                right_run_id=right.identity.run_id if right else None,
                left_status=left_status, right_status=right_status, left_value=left_value, right_value=right_value,
                difference=right_value - left_value if left_value is not None and right_value is not None else None,
            ))
        pairs.extend(replicates)
        cluster = references[task_id].cluster_id
        groups.setdefault((cluster, None if cluster else task_id), []).append(PairedTaskScore(
            task_id=task_id, replicates=tuple(replicates),
            mean_difference=_optional_mean([pair.difference for pair in replicates]),
        ))
    clusters = tuple(PairedClusterScore(
        cluster_id=cluster, tasks=tuple(tasks), mean_difference=_optional_mean([task.mean_difference for task in tasks]),
    ) for (cluster, _), tasks in groups.items())
    paired = sum(pair.difference is not None for pair in pairs)
    missing = sum("missing_capture" in (pair.left_status, pair.right_status) for pair in pairs)
    return PairedStudyScore(
        specification=comparison, clusters=clusters, paired_replicate_count=paired,
        paired_task_count=sum(task.mean_difference is not None for tasks in groups.values() for task in tasks),
        paired_cluster_count=sum(cluster.mean_difference is not None for cluster in clusters),
        missing_pair_count=missing, unscoreable_pair_count=len(pairs) - paired - missing,
        mean_difference=_optional_mean([cluster.mean_difference for cluster in clusters]),
    )
