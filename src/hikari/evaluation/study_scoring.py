"""Score immutable study captures in an evaluator-owned process."""

from __future__ import annotations

import argparse
import hashlib
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated, Any, Literal, TypedDict

from pydantic import (
    Field,
    JsonValue,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from hikari.evaluation.corpus_search import CorpusSearcher, SearchReceipt
from hikari.evaluation.matching import (
    MatchingConfig,
    MatchingResult,
    compare_record_fields,
    match_records,
)
from hikari.evaluation.metrics import (
    EvaluationMetrics,
    calculate_metrics,
    citation_fragment_ids,
)
from hikari.evaluation.references import NumericInterval, ReferenceAuthority
from hikari.evaluation.study import (
    Identifier,
    StudyCapture,
    StudyModel,
    StudyPreparation,
    StudyRecords,
    StudyReviewCapture,
    StudyRunIdentity,
    StudyRunSpec,
    canonical_digest,
    write_study_artifact,
)
from hikari.evaluation.study_pairing import (
    PairedStudyComparison,
    PairedStudyScore,
    StudyPartition,
    score_paired_comparison,
)

ReferenceKey = tuple[str | int | float | bool | None, ...]


class SetValuedRecord(StudyModel):
    kind: Literal["set_valued"]
    key: ReferenceKey
    alternatives: tuple[Annotated[dict[str, JsonValue], Field(min_length=1)], ...] = Field(min_length=1)


class ConstrainedRecord(StudyModel):
    kind: Literal["constraint_based"]
    key: ReferenceKey
    intervals: dict[str, NumericInterval] = Field(min_length=1)


RecordCriterion = Annotated[SetValuedRecord | ConstrainedRecord, Field(discriminator="kind")]


class ReferenceTask(StudyModel):
    task_id: Identifier
    cluster_id: Identifier | None = None
    matching: MatchingConfig
    records: tuple[dict[str, Any], ...]
    expected_abstentions: tuple[tuple[str | int | float | bool, ...], ...] | None = None
    reference_semantics: Literal["exact", "partial"] = "exact"
    record_criteria: tuple[RecordCriterion, ...] = ()
    reference_authority: ReferenceAuthority | None = None

    @model_validator(mode="after")
    def validate_criteria(self) -> ReferenceTask:
        if not self.record_criteria:
            return self
        if self.reference_authority is None:
            raise ValueError("Set-valued and constraint-based criteria require a reference authority.")
        key_fields = self.matching.key_fields
        eligible_fields = set(self.matching.evaluated_fields).difference(
            key_fields, self.matching.ignored_fields, {"evidence_fragment_ids", "supported"},
        )
        try:
            keys = {tuple(record[field] for field in key_fields) for record in self.records}
        except (KeyError, TypeError) as exc:
            raise ValueError("Reference records need complete scalar matching keys to define criteria.") from exc
        seen: set[ReferenceKey] = set()
        for criterion in self.record_criteria:
            if criterion.key not in keys:
                raise ValueError("A criterion key must identify an existing reference record.")
            if criterion.key in seen:
                raise ValueError("A reference record can declare only one criterion.")
            seen.add(criterion.key)
            criterion_fields = (
                {field for alternative in criterion.alternatives for field in alternative}
                if isinstance(criterion, SetValuedRecord) else set(criterion.intervals)
            )
            if not criterion_fields <= eligible_fields:
                raise ValueError("Criteria can only change evaluated scientific fields outside the matching key.")
        return self


class StudyReferences(StudyModel):
    experiment_id: Identifier
    tasks: tuple[ReferenceTask, ...] = Field(min_length=1)
    paired_comparisons: tuple[PairedStudyComparison, ...] = ()

    @model_validator(mode="after")
    def check_tasks(self) -> StudyReferences:
        tasks = {item.task_id: item for item in self.tasks}
        if len(tasks) != len(self.tasks):
            raise ValueError("Duplicate evaluator reference task ID")
        if len({item.comparison_id for item in self.paired_comparisons}) != len(self.paired_comparisons):
            raise ValueError("Duplicate evaluator paired comparison ID")
        for comparison in self.paired_comparisons:
            if not set(comparison.task_ids) <= tasks.keys():
                raise ValueError("A paired comparison may only name declared evaluator reference tasks.")
            if comparison.attainment is not None and any(
                not comparison.attainment.applies_to(tasks[task_id]) for task_id in comparison.task_ids
            ):
                raise ValueError("Every paired task needs a reference applicable to an attainment threshold.")
        return self


class _RecordCounts(TypedDict):
    record_count: int
    schema_valid_count: int | None
    unprojected_observation_count: int


class AbstentionCounts(StudyModel):
    appropriate: int = Field(ge=0)
    incorrect: int = Field(ge=0)
    missed: int = Field(ge=0)


class ScoredStudyRecords(StudyModel):
    record_count: int
    schema_valid_count: int | None
    unprojected_observation_count: int = Field(default=0, ge=0)
    unexpected_record_count: int | None = Field(default=None, ge=0)
    unassessed_record_count: int | None = Field(default=None, ge=0)
    assessed_record_correctness: float | None = Field(default=None, ge=0, le=1)
    reference_records_with_unretrieved_evidence: int | None = Field(default=None, ge=0)
    abstention: AbstentionCounts | None = None
    metrics: EvaluationMetrics | None = None
    error: str | None = None


class StudyScore(StudyModel):
    identity: StudyRunIdentity
    capture_state: str
    reference_semantics: Literal["exact", "partial"] = "exact"
    reference_authority: ReferenceAuthority | None = None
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
    paired_comparisons: tuple[PairedStudyScore, ...] = ()

    @model_serializer(mode="wrap")
    def omit_undeclared_comparisons(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        payload = handler(self)
        if not self.paired_comparisons:
            payload.pop("paired_comparisons", None)
        return payload


def _match_reference_records(records: StudyRecords, reference: ReferenceTask) -> MatchingResult:
    matching = reference.matching
    result = match_records(records.records, reference.records, matching)
    if not reference.record_criteria:
        return result
    criteria = {criterion.key: criterion for criterion in reference.record_criteria}
    matches = []
    for match in result.matches:
        criterion = criteria.get(match.key)
        if isinstance(criterion, SetValuedRecord):
            candidate = records.records[match.prediction_index]
            baseline = reference.records[match.reference_index]
            fields = max(
                (compare_record_fields(candidate, baseline | alternative, matching)
                 for alternative in criterion.alternatives),
                key=lambda option: sum(field.correct for field in option),
            )
        elif isinstance(criterion, ConstrainedRecord):
            fields = tuple(
                field.model_copy(update={
                    "reference_value": interval.model_dump(exclude_none=True),
                    "correct": interval.contains(field.predicted_value),
                    "absolute_error": None,
                }) if (interval := criterion.intervals.get(field.field)) is not None else field
                for field in match.fields
            )
        else:
            matches.append(match)
            continue
        matches.append(match.model_copy(update={"fields": fields, "record_correct": all(field.correct for field in fields)}))
    return result.model_copy(update={"matches": tuple(matches)})


def _score(
    records: StudyRecords, reference: ReferenceTask, capture: StudyCapture, corpus_evidence: frozenset[str],
) -> ScoredStudyRecords:
    base: _RecordCounts = {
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
            if not ids or not ids <= corpus_evidence:
                raise ValueError("Evaluator annotations must use study corpus fragment IDs")
            annotated[index] = ids
    expected_abstentions = set(reference.expected_abstentions) if reference.expected_abstentions is not None else None
    actual_abstentions = set(records.abstention_keys)
    try:
        matched = _match_reference_records(records, reference)
        metrics = calculate_metrics(
            matched, predictions=records.records, reference_count=len(reference.records),
            exposed_fragment_ids=evidence, reference_evidence=annotated,
            expected_abstention_keys=expected_abstentions, actual_abstention_keys=actual_abstentions,
            reasoning_calls=capture.reasoning_calls or 0, tool_calls=capture.tool_calls or 0,
            runtime_seconds=capture.runtime_seconds or 0.0,
        )
    except (TypeError, ValueError) as exc:
        return ScoredStudyRecords(**base, error=str(exc))
    unlisted = len(matched.unmatched_prediction_indices)
    unexpected = unlisted if reference.reference_semantics == "exact" else 0
    assessed = metrics.matched_records + unexpected
    correct = sum(match.record_correct for match in matched.matches)
    return ScoredStudyRecords(
        **base, metrics=metrics,
        unexpected_record_count=unexpected,
        unassessed_record_count=unlisted - unexpected,
        assessed_record_correctness=correct / assessed if assessed else None,
        reference_records_with_unretrieved_evidence=sum(not ids <= evidence for ids in annotated.values()),
        abstention=AbstentionCounts(
            appropriate=len(actual_abstentions & expected_abstentions),
            incorrect=len(actual_abstentions - expected_abstentions), missed=len(expected_abstentions - actual_abstentions),
        ) if expected_abstentions is not None else None,
    )


def _validate_exposure(spec: StudyRunSpec, capture: StudyCapture, directory: Path) -> frozenset[str]:
    fragments = spec.corpus.fragments()
    corpus_ids = tuple(item["fragment_id"] for item in fragments)
    if spec.route == "search_corpus":
        receipts = sorted(directory.glob("corpus-search-*.json"))
        if len(receipts) != capture.tool_calls or len(receipts) > spec.budget.max_tool_calls:
            raise ValueError("The corpus search receipts do not match the captured budget and call count.")
        searcher = CorpusSearcher(fragments)
        retrieved: dict[str, None] = {}
        for number, path in enumerate(receipts, 1):
            if path.name != f"corpus-search-{number:02}.json":
                raise ValueError("Corpus search receipt sequence is incomplete.")
            receipt = SearchReceipt.model_validate_json(path.read_bytes())
            expected = tuple(fragment["fragment_id"] for fragment in searcher.search(receipt.query))
            if receipt.fragment_ids != expected:
                raise ValueError("Corpus search receipt does not match the frozen evidence.")
            retrieved.update(dict.fromkeys(expected))
        exposed = tuple(retrieved)
    else:
        exposed = corpus_ids
    if capture.evidence_fragments != exposed:
        raise ValueError("Capture fragment IDs do not match its declared evidence exposure")
    return frozenset(corpus_ids)


def score_study_runs(
    paths: Sequence[Path],
    references: StudyReferences,
    destination: Path,
    *,
    evaluator_canary: Path | None = None,
    limitations: tuple[str, ...] = (),
) -> StudyScoreReport:
    """Keep task, arm and replicate identity for every capture."""
    if not paths and not references.paired_comparisons:
        raise ValueError("Supply a study capture or an evaluator-declared comparison schedule.")
    by_task = {item.task_id: item for item in references.tasks}
    matched_inputs = {}
    replicate_settings = {}
    seen = set()
    result = []
    by_partition: dict[StudyPartition, list[StudyScore]] = defaultdict(list)
    for path in paths:
        capture = StudyCapture.model_validate_json(path.read_bytes())
        spec = StudyRunSpec.model_validate_json((path.parent / "request.json").read_bytes())
        identity = capture.identity
        if spec.identity != identity or spec.partition != capture.partition:
            raise ValueError("Capture metadata does not match its execution specification")
        if identity.experiment_id != references.experiment_id or identity.task_id not in by_task:
            raise ValueError("Capture does not match this evaluator's experiment and task")
        cell = (identity.comparison, identity.arm_key, identity.task_id, identity.replicate)
        if cell in seen:
            raise ValueError("Several captures claim the same comparison, arm, task, and replicate")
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
        arm = (identity.comparison, capture.partition, identity.task_id, identity.arm_key)
        settings = (
            identity.framework_digest, identity.package_digest, identity.model_configuration,
            spec.budget, spec.demonstrations,
            spec.external_capture.implementation_version if spec.external_capture else None,
        )
        if replicate_settings.setdefault(arm, settings) != settings:
            raise ValueError("Replicates of one arm must keep the same framework, model, and context")
        corpus_evidence = _validate_exposure(spec, capture, path.parent)
        reference = by_task[identity.task_id]
        reviewed_path = path.parent / "reviewed.json"
        reviewed = None
        if reviewed_path.exists():
            reviewed = StudyReviewCapture.model_validate_json(reviewed_path.read_bytes())
            if reviewed.identity != identity:
                raise ValueError("Reviewed artifacts must match the original capture identity")
        scored = StudyScore(
            identity=identity, capture_state=capture.state, draft=_score(capture.draft, reference, capture, corpus_evidence),
            reference_semantics=reference.reference_semantics,
            reference_authority=reference.reference_authority,
            reviewed=_score(reviewed.reviewed, reference, capture, corpus_evidence) if reviewed else None,
            review_seconds=reviewed.review_seconds if reviewed else None, preparations=spec.preparations,
            review_workflow_state=reviewed.workflow_state if reviewed else None,
            remaining_review_observation_count=(
                len(reviewed.remaining_review_observation_ids) if reviewed and reviewed.workflow_state else None
            ),
            reasoning_calls=capture.reasoning_calls, tool_calls=capture.tool_calls,
            runtime_seconds=capture.runtime_seconds, failures=capture.failures,
        )
        result.append(scored)
        by_partition[capture.partition].append(scored)
    paired_comparisons = tuple(
        score_paired_comparison(comparison, by_task, by_partition[comparison.partition])
        for comparison in references.paired_comparisons
    )
    paired_limitations = (
        "Paired results are descriptive estimates for the declared, scoreable task episodes.",
        "Each cluster contributes equally after averaging paired replicates within tasks and scored tasks within clusters.",
        "Missing and unscoreable pairs are reported separately from the conditional quality estimate.",
    ) if paired_comparisons else ()
    if any(comparison.attainment is not None for comparison in paired_comparisons):
        paired_limitations += (
            "Declared attainment means confirmed task success across all scheduled cells, including missing captures.",
            "Attainment outcome counts retain distinct scientific, integrity, technical, and unscoreable outcomes.",
        )
    report = StudyScoreReport(
        experiment_id=references.experiment_id,
        runs=tuple(result),
        paired_comparisons=paired_comparisons,
        limitations=(
            "Technical schema validity, record accuracy and provenance coverage measure different properties.",
            "Citation annotations are evaluator judgments and may omit valid alternative evidence.",
            "Unlisted records have separately reported scientific assessment status. Provenance checks use all predictions.",
            *paired_limitations,
            *limitations,
        ),
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    write_study_artifact(destination, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--capture", action="append", type=Path, default=[])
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
    if not options.capture and not references.paired_comparisons:
        parser.error("Supply --capture or an evaluator reference file with paired comparisons")
    score_study_runs(options.capture, references, options.output, evaluator_canary=options.evaluator_canary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
