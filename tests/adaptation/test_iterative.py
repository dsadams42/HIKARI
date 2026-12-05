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
    ObjectiveRepairRequirements,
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


@pytest.mark.parametrize(
    "change", ["none", "objective", "output", "capability", "binding", "regression", "authority", "remove-authority"],
)
def test_objective_repair_never_selects_a_weakened_or_unapproved_candidate(tmp_path: Path, change: str) -> None:
    registry = PackageLifecycleRegistry(Database(tmp_path / "repair.sqlite3"))
    original = _package()
    authority = original.knowledge_rules[0].model_copy(update={"status": KnowledgeStatus.HUMAN_CONFIRMED})
    original = original.model_copy(update={"knowledge_rules": (authority,)})
    initial = registry.register(original).package_digest
    changes = {"extensions": {"method_binding": {"method": "bounded-measurement"}}}
    if change == "objective":
        changes["objective"] = "Extract a single easier measurement."
    elif change == "output":
        changes["output_schema"] = {"type": "object", "properties": {}}
    elif change == "capability":
        changes["required_capabilities"] = ("scientific_validation",)
    elif change == "binding":
        changes["extensions"] = {}
    elif change == "authority":
        changes["knowledge_rules"] = (authority.model_copy(update={"statement": "Invent the measurement."}),)
    elif change == "remove-authority":
        changes["knowledge_rules"] = ()
    backend = CapturingBackend(_proposal(original.model_copy(update=changes)))
    failure = FailureEvidence(failure_id="failure-001", category=FailureCategory.CONDITIONAL_RULE,
                              summary="No compatible binding.", task_ids=("development-task-001",))

    def evaluate(package):
        if package.package_version == original.package_version:
            return _evaluation(_metrics(correctness=0.5, coverage=1.0), (failure,))
        return _evaluation(_metrics(correctness=0.8, coverage=1.0,
                                    unsupported=0.2 if change == "regression" else 0.0))

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction", "scientific_validation"},
        limits=IterativeAdaptationLimits(max_iterations=1, max_candidates=1,
                                         max_reasoning_calls=1, max_runtime_seconds=30),
        criteria=SelectionCriteria(),
        repair_requirements=ObjectiveRepairRequirements(
            authoritative_objective=original.objective,
            scientific_requirements=("Retain the original scientific output and its compatible method.",),
            protected_package_paths=("output_schema",),
            required_capabilities=("evidence_extraction",),
            required_nonempty_package_paths=("extensions.method_binding",),
        ),
    )
    assert backend.requests[0].context["objective_repair"]["authoritative_objective"] == original.objective
    assert registry.describe(initial).state is PackageState.CANDIDATE
    if change == "none":
        assert result.iterations[0].decision is CandidateDecision.ACCEPTED
        assert registry.describe(result.selected_digest).state is PackageState.EXECUTABLE
        resumed = IterativePackageAdapter(backend, registry).refine(
            initial_digest=initial, evaluate_development=evaluate,
            available_capabilities={"evidence_extraction", "scientific_validation"},
            limits=IterativeAdaptationLimits(max_iterations=1, max_candidates=1,
                                             max_reasoning_calls=1, max_runtime_seconds=30),
            criteria=SelectionCriteria(),
            repair_requirements=ObjectiveRepairRequirements(
                authoritative_objective=original.objective, scientific_requirements=("Preserve the original method.",),
            ),
        )
        assert resumed.selected_digest == result.selected_digest
        assert registry.describe(result.selected_digest).state is PackageState.EXECUTABLE
    else:
        assert result.selected_digest == initial
        assert result.iterations[0].decision is not CandidateDecision.ACCEPTED


def test_repair_charges_the_candidate_budget_when_preparation_fails(tmp_path: Path) -> None:
    registry = PackageLifecycleRegistry(Database(tmp_path / "bound.sqlite3"))
    original = _package()
    initial = registry.register(original).package_digest
    backend = CapturingBackend(_proposal(original))
    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial,
        evaluate_development=lambda _: _evaluation(_metrics(correctness=0.5, coverage=1.0), (
            FailureEvidence(failure_id="failure-001", category=FailureCategory.OPERATIONAL_FAILURE,
                            summary="Unavailable capability.", task_ids=("development-task-001",)),
        )),
        available_capabilities=set(),
        limits=IterativeAdaptationLimits(max_iterations=3, max_candidates=1, max_reasoning_calls=3,
                                         max_runtime_seconds=30),
        criteria=SelectionCriteria(),
        repair_requirements=ObjectiveRepairRequirements(
            authoritative_objective=original.objective, scientific_requirements=("Retain the original method.",),
        ),
    )
    assert result.candidates_evaluated == 0
    assert result.reasoning_calls_used == 1
    assert result.iterations[0].candidate_digest is not None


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
