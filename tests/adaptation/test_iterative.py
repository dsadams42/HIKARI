from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.adaptation.diagnosis import FailureCategory, FailureEvidence, diagnose_failures
from hikari.adaptation.iterative import (
    CandidateDecision,
    DevelopmentEvaluation,
    IterativeAdaptationLimits,
    IterativePackageAdapter,
    RevisionProposal,
    SelectionCriteria,
)
from hikari.backends.base import ReasoningBackend
from hikari.backends.mock import MockReasoningBackend
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.models import KnowledgeRule, KnowledgeStatus, ProjectPackage


def _package() -> ProjectPackage:
    return ProjectPackage(
        package_version="0.1.0",
        project_id="iterative-synthetic",
        name="Iterative Synthetic",
        objective="Extract synthetic measurements.",
        required_capabilities=("evidence_extraction",),
        ontology={"entity_types": ["station"], "attributes": ["value"]},
        output_schema={
            "type": "object",
            "properties": {"station": {"type": "string"}, "value": {"type": "number"}},
            "required": ["station", "value"],
        },
        knowledge_rules=(
            KnowledgeRule(
                rule_id="use-reported-value",
                category="extraction",
                statement="Use the directly reported value.",
                status=KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
                supporting_demonstration_ids=("demo-001",),
            ),
        ),
        agents=(
            {
                "agent_id": "extractor",
                "purpose": "Extract values",
                "instructions": "Use supplied evidence only.",
                "capabilities": ["evidence_extraction"],
                "completion_criteria": ["Return a draft result."],
            },
        ),
    )


def _metrics(
    *, correctness: float, coverage: float, provenance: float = 1.0, unsupported: float = 0.0
) -> EvaluationMetrics:
    return EvaluationMetrics(
        record_correctness=correctness,
        field_correctness=correctness,
        reference_coverage=coverage,
        correct_coverage=correctness * coverage,
        provenance_completeness=provenance,
        unsupported_observation_rate=unsupported,
        appropriate_abstention=1.0,
        matched_records=2,
        reference_records=4,
        predicted_records=2,
        reasoning_calls=1,
        tool_calls=0,
        runtime_seconds=0.2,
    )


def _evaluation(
    metrics: EvaluationMetrics, failures: tuple[FailureEvidence, ...] = ()
) -> DevelopmentEvaluation:
    return DevelopmentEvaluation(
        evaluation_id=f"eval-{metrics.correct_coverage}",
        partition=DatasetPartition.DEVELOPMENT,
        task_ids=("development-task-001",),
        metrics=metrics,
        failures=failures,
    )


def _registry_with_initial(tmp_path: Path) -> tuple[PackageLifecycleRegistry, str]:
    registry = PackageLifecycleRegistry(Database(tmp_path / "packages.sqlite3"))
    package = _package()
    digest = registry.register(package).package_digest
    registry.validate(digest, actor="test-suite", rationale="Valid contract.")
    registry.mark_executable(
        digest,
        available_capabilities={"evidence_extraction"},
        actor="test-suite",
        rationale="Capability available.",
    )
    registry.approve(
        digest,
        actor="scientist-01",
        rationale="Initial supervised candidate.",
    )
    return registry, digest


class CapturingBackend(ReasoningBackend):
    def __init__(self, response: dict[str, object]) -> None:
        self.requests = []
        self.delegate = MockReasoningBackend(response)

    def reason(self, request):  # type: ignore[no-untyped-def]
        self.requests.append(request)
        return self.delegate.reason(request)


def _proposal(package: ProjectPackage) -> dict[str, object]:
    revised = package.model_copy(
        update={
            "package_version": "0.2.0",
            "knowledge_rules": package.knowledge_rules
            + (
                KnowledgeRule(
                    rule_id="preserve-qualified-values",
                    category="semantics",
                    statement="Preserve qualifiers attached to a reported value.",
                    status=KnowledgeStatus.TENTATIVELY_INFERRED,
                    supporting_demonstration_ids=("demo-001",),
                ),
            ),
        }
    )
    return {
        "rationale": "Development errors indicate lost qualifiers.",
        "addressed_failure_ids": ["failure-001"],
        "proposed_package_json": revised.model_dump_json(),
    }


def test_iterative_adaptation_accepts_defensible_improvement_and_freezes_selection(
    tmp_path: Path,
) -> None:
    registry, initial_digest = _registry_with_initial(tmp_path)
    initial_package = registry.load(initial_digest)
    backend = CapturingBackend(_proposal(initial_package))

    def evaluate(package: ProjectPackage) -> DevelopmentEvaluation:
        if package.package_version == "0.1.0":
            return _evaluation(
                _metrics(correctness=0.5, coverage=1.0),
                (
                    FailureEvidence(
                        failure_id="failure-001",
                        category=FailureCategory.SCIENTIFIC_SEMANTICS,
                        summary="A reported qualifier was lost.",
                        task_ids=("development-task-001",),
                    ),
                ),
            )
        return _evaluation(_metrics(correctness=0.8, coverage=1.0))

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial_digest,
        evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1,
            max_candidates=1,
            max_reasoning_calls=1,
            max_runtime_seconds=30,
        ),
        criteria=SelectionCriteria(minimum_correct_coverage_improvement=0.05),
    )

    assert result.iterations[0].decision is CandidateDecision.ACCEPTED
    assert result.selected_digest != initial_digest
    assert registry.describe(result.selected_digest).state is PackageState.FROZEN_EVALUATION
    assert result.selected_evaluation.metrics.correct_coverage == 0.8
    request = backend.requests[0]
    assert request.available_tools == ()
    assert request.budget.max_reasoning_calls == 1
    assert request.context["partition"] == "development"
    assert "reference_outputs" not in request.context
    assert "generalized_source" not in RevisionProposal.model_json_schema()["properties"]


def test_iterative_adaptation_rejects_regression_and_preserves_prior_candidate(
    tmp_path: Path,
) -> None:
    registry, initial_digest = _registry_with_initial(tmp_path)
    backend = CapturingBackend(_proposal(registry.load(initial_digest)))

    def evaluate(package: ProjectPackage) -> DevelopmentEvaluation:
        if package.package_version == "0.1.0":
            return _evaluation(
                _metrics(correctness=0.8, coverage=0.8, unsupported=0.0),
                (
                    FailureEvidence(
                        failure_id="failure-001",
                        category=FailureCategory.VALIDATION_TOO_RESTRICTIVE,
                        summary="A supported record was not produced.",
                        task_ids=("development-task-001",),
                    ),
                ),
            )
        return _evaluation(_metrics(correctness=0.9, coverage=0.9, unsupported=0.25))

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial_digest,
        evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1,
            max_candidates=1,
            max_reasoning_calls=1,
            max_runtime_seconds=30,
        ),
        criteria=SelectionCriteria(maximum_unsupported_rate_increase=0.0),
    )

    iteration = result.iterations[0]
    assert iteration.decision is CandidateDecision.REJECTED
    assert "unsupported observation rate" in iteration.decision_rationale
    assert registry.describe(iteration.candidate_digest).state is PackageState.REJECTED
    assert result.selected_digest == initial_digest
    assert registry.describe(initial_digest).state is PackageState.FROZEN_EVALUATION


def test_iterative_contract_rejects_holdout_evaluation_and_unbounded_or_code_payloads() -> None:
    with pytest.raises(ValidationError):
        DevelopmentEvaluation(
            evaluation_id="holdout-eval",
            partition=DatasetPartition.HOLDOUT,
            task_ids=("holdout-task",),
            metrics=_metrics(correctness=1.0, coverage=1.0),
        )
    with pytest.raises(ValidationError):
        IterativeAdaptationLimits(
            max_iterations=0,
            max_candidates=1,
            max_reasoning_calls=1,
            max_runtime_seconds=30,
        )
    payload = {
        "rationale": "Unsafe request.",
        "addressed_failure_ids": ["failure-001"],
        "proposed_package": _package().model_dump(mode="json"),
        "generalized_source_changes": ["src/hikari/core.py"],
    }
    with pytest.raises(ValidationError):
        RevisionProposal.model_validate(payload)


def test_failure_diagnosis_preserves_distinct_scientific_and_architectural_causes() -> None:
    failures = diagnose_failures(
        (
            {"failure_id": "a", "code": "wrong_unit", "summary": "Unit semantics incorrect", "task_ids": ["dev-a"]},
            {"failure_id": "b", "code": "missing_capability", "summary": "OCR unavailable", "task_ids": ["dev-b"]},
            {"failure_id": "c", "code": "source_missing", "summary": "No supporting source", "task_ids": ["dev-c"]},
        )
    )

    assert [failure.category for failure in failures] == [
        FailureCategory.TRANSFORMATION,
        FailureCategory.CAPABILITY_GAP,
        FailureCategory.INSUFFICIENT_EVIDENCE,
    ]


def test_invalid_revision_is_recorded_as_failed_without_replacing_prior_package(
    tmp_path: Path,
) -> None:
    registry, initial_digest = _registry_with_initial(tmp_path)
    backend = CapturingBackend(
        {
            "rationale": "Malformed candidate.",
            "addressed_failure_ids": ["failure-001"],
            "proposed_package_json": '{"not":"a project package"}',
        }
    )

    def evaluate(package: ProjectPackage) -> DevelopmentEvaluation:
        return _evaluation(
            _metrics(correctness=0.5, coverage=1.0),
            (
                FailureEvidence(
                    failure_id="failure-001",
                    category=FailureCategory.MISSING_PROJECT_KNOWLEDGE,
                    summary="A project rule is missing.",
                    task_ids=("development-task-001",),
                ),
            ),
        )

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial_digest,
        evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1,
            max_candidates=1,
            max_reasoning_calls=1,
            max_runtime_seconds=30,
        ),
        criteria=SelectionCriteria(),
    )

    assert result.iterations[0].decision is CandidateDecision.FAILED
    assert "invalid" in result.iterations[0].decision_rationale.lower()
    assert result.selected_digest == initial_digest
    assert registry.describe(initial_digest).state is PackageState.FROZEN_EVALUATION
