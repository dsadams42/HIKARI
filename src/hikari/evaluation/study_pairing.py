"""Evaluator-owned descriptive comparisons across paired tasks and episodes."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from statistics import mean
from typing import TYPE_CHECKING, Annotated, Literal, get_args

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
    from hikari.evaluation.study_scoring import (
        ReferenceTask,
        ScoredStudyRecords,
        StudyScore,
    )


StudyPartition = Literal["development", "holdout"]
ScientificMetric = Literal[
    "correct_coverage", "reference_coverage", "assessed_record_correctness", "provenance_completeness",
    "unsupported_observation_rate", "appropriate_abstention",
]
ScoreStatus = Literal["scored", "missing_capture", "failed_capture", "missing_review", "undefined_metric"]
AttainmentStatus = Literal[
    "attained", "scientific_failure", "integrity_failure", "missing_capture", "failed_capture", "missing_review",
    "unscoreable",
]
Replicate = Annotated[int, Field(ge=1, strict=True)]
Rate = Annotated[float, Field(ge=0, le=1, strict=True)]


class StudyArm(NamedStudyArmModel):
    treatment: StudyTreatment
    route: StudyRoute

    @property
    def arm_key(self) -> tuple[StudyTreatment, StudyRoute, str | None]:
        return self.treatment, self.route, self.arm_id


class TaskAttainment(StudyModel):
    """Declare success thresholds before access to treatment results."""

    minimum_correct_coverage: Rate | None = None
    minimum_appropriate_abstention: Rate | None = None
    maximum_unsupported_observation_rate: Rate | None = 0.0
    require_no_unexpected_records: bool = True

    @model_validator(mode="after")
    def require_scientific_goal(self) -> TaskAttainment:
        if self.minimum_correct_coverage is None and self.minimum_appropriate_abstention is None:
            raise ValueError("Declare a coverage or abstention threshold for unconditional task attainment.")
        return self

    def applies_to(self, reference: ReferenceTask) -> bool:
        return bool(reference.records and self.minimum_correct_coverage is not None) or (
            reference.expected_abstentions is not None and self.minimum_appropriate_abstention is not None
        )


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
    attainment: TaskAttainment | None = None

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
    left_attainment: AttainmentStatus | None = None
    right_attainment: AttainmentStatus | None = None


class AttainmentRates(StudyModel):
    left_rate: Rate
    right_rate: Rate
    mean_difference: float


class PairedTaskScore(StudyModel):
    task_id: Identifier
    replicates: tuple[PairedReplicateScore, ...]
    mean_difference: float | None = None
    attainment: AttainmentRates | None = None


class PairedClusterScore(StudyModel):
    cluster_id: Identifier | None = None
    tasks: tuple[PairedTaskScore, ...]
    mean_difference: float | None = None
    attainment: AttainmentRates | None = None


class ScoreStatusCounts(StudyModel):
    scored: int = 0
    missing_capture: int = 0
    failed_capture: int = 0
    missing_review: int = 0
    undefined_metric: int = 0


class AttainmentOutcomeCounts(StudyModel):
    attained: int = 0
    scientific_failure: int = 0
    integrity_failure: int = 0
    missing_capture: int = 0
    failed_capture: int = 0
    missing_review: int = 0
    unscoreable: int = 0


class StudyAttainment(AttainmentRates):
    expected_pairs: int
    left_outcomes: AttainmentOutcomeCounts
    right_outcomes: AttainmentOutcomeCounts


class PairedStudyScore(StudyModel):
    specification: PairedStudyComparison
    clusters: tuple[PairedClusterScore, ...]
    paired_replicate_count: int
    paired_task_count: int
    paired_cluster_count: int
    missing_pair_count: int
    unscoreable_pair_count: int
    mean_difference: float | None = None
    failed_pair_count: int = 0
    left_status_counts: ScoreStatusCounts = Field(default_factory=ScoreStatusCounts)
    right_status_counts: ScoreStatusCounts = Field(default_factory=ScoreStatusCounts)
    attainment: StudyAttainment | None = None


_FAILED_STATES = {
    "failed", "pending", "running", "retryable_failure", "terminal_failure",
    "blocked", "budget_exhausted", "cancelled", "skipped",
}


def _records(
    run: StudyScore | None, comparison: PairedStudyComparison,
) -> tuple[Literal["missing_capture", "failed_capture", "missing_review"] | None, ScoredStudyRecords | None]:
    if run is None:
        return "missing_capture", None
    if run.capture_state in _FAILED_STATES:
        return "failed_capture", None
    records = run.draft if comparison.stage == "draft" else run.reviewed
    if records is None:
        return "missing_review", None
    return None, records


def _score_value(run: StudyScore | None, comparison: PairedStudyComparison) -> tuple[ScoreStatus, float | None]:
    absent, records = _records(run, comparison)
    if absent is not None:
        return absent, None
    assert records is not None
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


def _attainment_status(run: StudyScore | None, comparison: PairedStudyComparison) -> AttainmentStatus | None:
    criteria = comparison.attainment
    if criteria is None:
        return None
    absent, records = _records(run, comparison)
    if absent is not None:
        return absent
    assert records is not None
    metrics = records.metrics
    if metrics is None:
        return "unscoreable"
    if ((criteria.require_no_unexpected_records and records.unexpected_record_count)
        or (criteria.maximum_unsupported_observation_rate is not None
            and metrics.unsupported_observation_rate > criteria.maximum_unsupported_observation_rate)):
        return "integrity_failure"
    if ((criteria.minimum_correct_coverage is not None and metrics.reference_records
         and metrics.correct_coverage < criteria.minimum_correct_coverage)
        or (criteria.minimum_appropriate_abstention is not None and metrics.appropriate_abstention is not None
            and metrics.appropriate_abstention < criteria.minimum_appropriate_abstention)):
        return "scientific_failure"
    return "attained"


def _attainment_rates(left: Sequence[float | bool], right: Sequence[float | bool]) -> AttainmentRates:
    left_rate, right_rate = mean(left), mean(right)
    return AttainmentRates(left_rate=left_rate, right_rate=right_rate, mean_difference=right_rate - left_rate)


def _combine_rates(items: Sequence[AttainmentRates | None]) -> AttainmentRates | None:
    defined = [item for item in items if item is not None]
    return _attainment_rates([item.left_rate for item in defined], [item.right_rate for item in defined]) if defined else None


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
                left_attainment=_attainment_status(left, comparison), right_attainment=_attainment_status(right, comparison),
            ))
        pairs.extend(replicates)
        cluster = references[task_id].cluster_id
        groups.setdefault((cluster, None if cluster else task_id), []).append(PairedTaskScore(
            task_id=task_id, replicates=tuple(replicates),
            mean_difference=_optional_mean([pair.difference for pair in replicates]),
            attainment=_attainment_rates([pair.left_attainment == "attained" for pair in replicates],
                                          [pair.right_attainment == "attained" for pair in replicates])
            if comparison.attainment is not None else None,
        ))
    clusters = tuple(PairedClusterScore(
        cluster_id=cluster, tasks=tuple(tasks), mean_difference=_optional_mean([task.mean_difference for task in tasks]),
        attainment=_combine_rates([task.attainment for task in tasks]),
    ) for (cluster, _), tasks in groups.items())
    paired = sum(pair.difference is not None for pair in pairs)
    missing = sum("missing_capture" in (pair.left_status, pair.right_status) for pair in pairs)
    rates = _combine_rates([cluster.attainment for cluster in clusters])
    attainment = None
    if rates is not None:
        left_outcomes = Counter(pair.left_attainment for pair in pairs)
        right_outcomes = Counter(pair.right_attainment for pair in pairs)
        attainment = StudyAttainment(
            **rates.model_dump(), expected_pairs=len(pairs),
            left_outcomes=AttainmentOutcomeCounts(**{status: left_outcomes[status] for status in get_args(AttainmentStatus)}),
            right_outcomes=AttainmentOutcomeCounts(**{status: right_outcomes[status] for status in get_args(AttainmentStatus)}),
        )
    return PairedStudyScore(
        specification=comparison, clusters=clusters, paired_replicate_count=paired,
        paired_task_count=sum(task.mean_difference is not None for tasks in groups.values() for task in tasks),
        paired_cluster_count=sum(cluster.mean_difference is not None for cluster in clusters),
        missing_pair_count=missing, unscoreable_pair_count=len(pairs) - paired - missing,
        mean_difference=_optional_mean([cluster.mean_difference for cluster in clusters]),
        failed_pair_count=sum("failed_capture" in (pair.left_status, pair.right_status) for pair in pairs),
        left_status_counts=ScoreStatusCounts(**Counter(pair.left_status for pair in pairs)),
        right_status_counts=ScoreStatusCounts(**Counter(pair.right_status for pair in pairs)),
        attainment=attainment,
    )
