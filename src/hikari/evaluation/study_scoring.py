"""Score immutable study captures in an evaluator-owned process."""

from __future__ import annotations

import argparse
import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from pydantic import Field, model_validator

from hikari.evaluation.matching import MatchingConfig, match_records
from hikari.evaluation.metrics import EvaluationMetrics, calculate_metrics, citation_fragment_ids
from hikari.evaluation.study import (
    Identifier,
    StudyCapture,
    StudyModel,
    StudyRecords,
    StudyReviewCapture,
    StudyRunIdentity,
    StudyRunSpec,
    StudyPreparation,
    canonical_digest,
    write_study_artifact,
)


class ReferenceTask(StudyModel):
    task_id: Identifier
    matching: MatchingConfig
    records: tuple[dict[str, Any], ...]
    expected_abstentions: tuple[tuple[str | int | float | bool, ...], ...] | None = None


class StudyReferences(StudyModel):
    experiment_id: Identifier
    tasks: tuple[ReferenceTask, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check_tasks(self) -> StudyReferences:
        if len({item.task_id for item in self.tasks}) != len(self.tasks):
            raise ValueError("Duplicate evaluator reference task ID")
        return self


class ScoredStudyRecords(StudyModel):
    record_count: int
    schema_valid_count: int | None
    unprojected_observation_count: int = Field(default=0, ge=0)
    metrics: EvaluationMetrics | None = None
    error: str | None = None


class StudyScore(StudyModel):
    identity: StudyRunIdentity
    capture_state: str
    draft: ScoredStudyRecords
    reviewed: ScoredStudyRecords | None
    review_seconds: float | None = None
    review_workflow_state: str | None = None
    remaining_review_observation_count: int | None = Field(default=None, ge=0)
    preparations: StudyPreparation
    reasoning_calls: int | None = None
    tool_calls: int | None = None
    runtime_seconds: float | None = None
    failures: tuple[str, ...] = ()


class StudyScoreReport(StudyModel):
    experiment_id: str
    runs: tuple[StudyScore, ...]
    limitations: tuple[str, ...]


def _score(
    records: StudyRecords, reference: ReferenceTask, capture: StudyCapture,
) -> ScoredStudyRecords:
    base = {
        "record_count": len(records.records),
        "schema_valid_count": records.schema_valid,
        "unprojected_observation_count": records.unprojected_observation_count,
    }
    matching = reference.matching
    reserved = set(matching.key_fields) | (set(matching.evaluated_fields) - set(matching.ignored_fields))
    if reserved & {"evidence_fragment_ids", "supported"}:
        raise ValueError("Scientific matching cannot use provenance metadata")
    if records.unprojected_observation_count:
        return ScoredStudyRecords(
            **base, error="Record projection is incomplete. Examine the preserved observations.",
        )
    evidence = frozenset(capture.evidence_fragments)
    annotated = {}
    for index, record in enumerate(reference.records):
        if "evidence_fragment_ids" in record:
            ids = citation_fragment_ids(record["evidence_fragment_ids"])
            if not ids or not ids <= evidence:
                raise ValueError("Evaluator annotations must use exposed study fragment IDs")
            annotated[index] = ids
    try:
        matched = match_records(records.records, reference.records, matching)
        metrics = calculate_metrics(
            matched, predictions=records.records, reference_count=len(reference.records),
            exposed_fragment_ids=evidence, reference_evidence=annotated,
            expected_abstention_keys=(
                set(reference.expected_abstentions) if reference.expected_abstentions is not None else None
            ),
            actual_abstention_keys=set(records.abstention_keys),
            reasoning_calls=capture.reasoning_calls or 0, tool_calls=capture.tool_calls or 0,
            runtime_seconds=capture.runtime_seconds or 0.0,
        )
    except (TypeError, ValueError) as exc:
        return ScoredStudyRecords(**base, error=str(exc))
    return ScoredStudyRecords(**base, metrics=metrics)


def score_study_runs(
    paths: Sequence[Path],
    references: StudyReferences,
    destination: Path,
    *,
    evaluator_canary: Path | None = None,
    limitations: tuple[str, ...] = (),
) -> StudyScoreReport:
    """Keep task, arm and replicate identity for every capture."""
    if not paths:
        raise ValueError("Supply at least one study capture")
    by_task = {item.task_id: item for item in references.tasks}
    matched_inputs = {}
    replicate_settings = {}
    seen = set()
    result = []
    for path in paths:
        capture = StudyCapture.model_validate_json(path.read_bytes())
        spec = StudyRunSpec.model_validate_json((path.parent / "request.json").read_bytes())
        identity = capture.identity
        if spec.identity != identity or spec.partition != capture.partition:
            raise ValueError("Capture metadata does not match its execution specification")
        if identity.experiment_id != references.experiment_id or identity.task_id not in by_task:
            raise ValueError("Capture does not match this evaluator's experiment and task")
        cell = (identity.comparison, identity.treatment, identity.route, identity.task_id, identity.replicate)
        if cell in seen:
            raise ValueError("Several captures claim the same comparison, treatment, route, task, and replicate")
        seen.add(cell)
        if capture.partition == "holdout":
            if evaluator_canary is None or not evaluator_canary.is_absolute():
                raise ValueError("Holdout scoring requires the evaluator-owned isolation canary")
            if (
                hashlib.sha256(evaluator_canary.read_bytes()).hexdigest() != spec.evaluator_canary_digest
                or canonical_digest(str(evaluator_canary)) != capture.isolation.canary_path_digest
                or capture.isolation.probe == "unverified"
            ):
                raise ValueError("Holdout isolation probe did not match an evaluator-owned canary")
        matched_key = (identity.comparison, capture.partition, identity.task_id)
        common = (
            spec.task.model_dump(mode="json"), spec.corpus.digest, spec.output_schema,
            spec.abstention_key_fields,
        )
        if identity.comparison == "mechanistic":
            common += (
                spec.route, spec.framework_digest, spec.model_configuration, spec.budget,
            )
        if matched_inputs.setdefault(matched_key, common) != common:
            raise ValueError("Arms do not share the declared task, evidence, output, and comparison settings")
        arm = (identity.comparison, capture.partition, identity.task_id, identity.treatment, identity.route)
        settings = (
            identity.framework_digest, identity.package_digest, identity.model_configuration,
            spec.budget, spec.demonstrations,
            spec.external_capture.implementation_version if spec.external_capture else None,
        )
        if replicate_settings.setdefault(arm, settings) != settings:
            raise ValueError("Replicates of one treatment must keep the same framework, model, and context")
        expected = tuple(item["fragment_id"] for item in spec.corpus.fragments())
        if capture.evidence_fragments != expected:
            raise ValueError("Capture fragment IDs do not match its declared evidence corpus")
        reference = by_task[identity.task_id]
        reviewed_path = path.parent / "reviewed.json"
        reviewed = None
        if reviewed_path.exists():
            reviewed = StudyReviewCapture.model_validate_json(reviewed_path.read_bytes())
            if reviewed.identity != identity:
                raise ValueError("Reviewed artifacts must match the original capture identity")
        result.append(StudyScore(
            identity=identity, capture_state=capture.state, draft=_score(capture.draft, reference, capture),
            reviewed=_score(reviewed.reviewed, reference, capture) if reviewed else None,
            review_seconds=reviewed.review_seconds if reviewed else None, preparations=spec.preparations,
            review_workflow_state=reviewed.workflow_state if reviewed else None,
            remaining_review_observation_count=(
                len(reviewed.remaining_review_observation_ids) if reviewed and reviewed.workflow_state else None
            ),
            reasoning_calls=capture.reasoning_calls, tool_calls=capture.tool_calls,
            runtime_seconds=capture.runtime_seconds, failures=capture.failures,
        ))
    report = StudyScoreReport(
        experiment_id=references.experiment_id,
        runs=tuple(result),
        limitations=(
            "Technical schema validity, record accuracy and provenance coverage measure different properties.",
            "Citation annotations are evaluator judgments and may omit valid alternative evidence.",
            *limitations,
        ),
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_study_artifact(destination, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--capture", required=True, action="append", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--evaluator-canary", type=Path)
    options = parser.parse_args()
    runtime_roots = {path.resolve().parent.parent for path in options.capture}
    if any(
        item.resolve().is_relative_to(root)
        for root in runtime_roots
        for item in (options.references, options.output, options.evaluator_canary)
        if item is not None
    ):
        parser.error("Keep evaluator references, canary, and score report outside the runtime archive")
    references = StudyReferences.model_validate_json(options.references.read_bytes())
    score_study_runs(options.capture, references, options.output, evaluator_canary=options.evaluator_canary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
