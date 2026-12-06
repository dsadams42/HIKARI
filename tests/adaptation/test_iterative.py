from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from hikari.adaptation.diagnosis import (
    FailureCategory,
    FailureEvidence,
    diagnose_failures,
)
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
from hikari.core.contracts import ReasoningRequest, ReasoningResult, ReasoningStatus, ValidationReport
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


def _scientific_contract():
    from hikari.adaptation.iterative import ScientificRefinementContract

    return ScientificRefinementContract(
        evaluator_digest="a" * 64,
        authority_digest="b" * 64,
        development_digest="c" * 64,
        task_ids=("development-task-001",),
    )


def _scientific_evaluation(package, *, attained, feedback=(), unsupported=0, model_calls=2):
    from hikari.adaptation.iterative import (
        ScientificDevelopmentReceipt,
        ScientificOutcomeVector,
    )
    from hikari.projects.loader import package_digest

    return DevelopmentEvaluation(
        evaluation_id=f"scientific-{package.package_version}",
        partition=DatasetPartition.DEVELOPMENT,
        task_ids=("development-task-001",),
        metrics=_metrics(correctness=1, coverage=1),
        failures=(
            FailureEvidence(
                failure_id="raw-engineering-message",
                category=FailureCategory.OPERATIONAL_FAILURE,
                task_ids=("development-task-001",),
                summary="Nonscientific implementation note excluded from the learner",
            ),
        ),
        scientific=ScientificDevelopmentReceipt(
            evaluator_digest="a" * 64,
            authority_digest="b" * 64,
            development_digest="c" * 64,
            package_digest=package_digest(package),
            judgment_digests={"development-task-001": "d" * 64},
            outcomes=ScientificOutcomeVector(
                scheduled_tasks=1,
                target_slots=1,
                evaluated_tasks=1,
                scientifically_attained_tasks=attained,
                accepted_unique_observations=attained,
                correct_assertions=attained,
                unsupported_assertions=unsupported,
                consequential_errors=0,
                appropriate_abstentions=0,
                unnecessary_abstentions=1 - attained,
                technical_failures=0,
                model_calls=model_calls,
            ),
            feedback=feedback,
        ),
    )


def _scientific_feedback(cause, *, task_id="development-task-001", confidence="established"):
    from hikari.adaptation.iterative import ScientificFeedback

    return ScientificFeedback(
        feedback_id=f"feedback-{cause}",
        task_id=task_id,
        requirement_id="eligible-measurement",
        judgment_digest="d" * 64,
        observed_failure=f"Observed {cause}",
        cause_class=cause,
        cause_confidence=confidence,
        trace_refs=("trace-1",),
        suggested_improvement="Resolve the applicable measurement qualifier.",
        constraints_to_preserve=("original-source attribution",),
    )


def _repair_for_scientific():
    return ObjectiveRepairRequirements(
        authoritative_objective=_package().objective,
        scientific_requirements=("Preserve original-source attribution.",),
        required_capabilities=("evidence_extraction",),
    )


def test_typed_scientific_mutation_repairs_invalid_target_and_preserves_incumbent_authority(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    original = registry.load(initial)
    repairs = []
    evaluated = []

    class MutationBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            assert "proposed_package_json" not in request.output_schema.get("properties", {})
            repair = request.context.get("technical_repair")
            repairs.append(repair)
            return ReasoningResult(
                status=ReasoningStatus.SUCCEEDED, backend_name="mutation-fixture",
                validation=ValidationReport(valid=True),
                structured_output={
                    "scientific_hypothesis": "Evidence instructions can preserve the observed qualifier.",
                    "operation": {
                        "kind": "add_extraction_guidance",
                        "agent_id": original.agents[0].agent_id if repair else "absent-agent",
                        "guidance": "Preserve the stated qualifier when it is explicitly supported.",
                    },
                    "expected_scientific_behavior": "Preserve source qualifier.",
                    "constraints_to_preserve": ["Source attribution"],
                    "limitations": [],
                },
            )

    def evaluate(package):
        evaluated.append(package)
        return _scientific_evaluation(package, attained=int(package != original))

    result = IterativePackageAdapter(MutationBackend(), registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"}, criteria=SelectionCriteria(),
        limits=IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=2, max_runtime_seconds=10,
        ),
        repair_requirements=_repair_for_scientific(), scientific_contract=_scientific_contract(),
        revision_strategy="resampling",
    )
    assert len(repairs) == 2 and repairs[0] is None and repairs[1]
    assert len(evaluated) == 2
    assert evaluated[1].objective == original.objective
    assert evaluated[1].extensions == original.extensions
    assert result.reasoning_calls_used == 2
    assert result.iterations[0].decision is CandidateDecision.ACCEPTED
    assert [step.status for step in result.iterations[0].mutation_attempts] == ["invalid", "compiled"]


def test_typed_mutation_resolves_the_unique_grounded_feedback_and_parent_without_repair(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    original = registry.load(initial)
    target = original.agents[0].agent_id
    feedback = _scientific_feedback("learned_configuration")
    responses = []

    class MutationBackend(ReasoningBackend):
        def reason(self, request: ReasoningRequest) -> ReasoningResult:
            assert "parent_digest" not in request.output_schema.get("properties", {})
            assert "addressed_feedback_ids" not in request.output_schema.get("properties", {})
            responses.append(request)
            return ReasoningResult(
                status=ReasoningStatus.SUCCEEDED, backend_name="mutation-fixture",
                validation=ValidationReport(valid=True),
                structured_output={
                    "scientific_hypothesis": "Preserve effective observation date.",
                    "operation": {"kind": "add_extraction_guidance", "agent_id": target,
                                  "guidance": "Preserve an effective date that the source explicitly links to the count."},
                    "expected_scientific_behavior": "Preserve source effective time.",
                    "constraints_to_preserve": ["Source attribution"], "limitations": [],
                },
            )

    result = IterativePackageAdapter(MutationBackend(), registry).refine(
        initial_digest=initial,
        evaluate_development=lambda p: _scientific_evaluation(p, attained=int(p != original), feedback=(feedback,)),
        available_capabilities={"evidence_extraction"}, criteria=SelectionCriteria(),
        limits=IterativeAdaptationLimits(max_iterations=1, max_candidates=1, max_reasoning_calls=2, max_runtime_seconds=10),
        repair_requirements=_repair_for_scientific(), scientific_contract=_scientific_contract(),
        mutation_hypotheses=lambda _package, _receipt: {
            feedback.feedback_id: {"operations": {"add_extraction_guidance": [target]}}
        },
    )
    assert len(responses) == 1
    step = result.iterations[0]
    assert step.decision is CandidateDecision.ACCEPTED
    raw_attempt, = step.mutation_attempts
    assert "parent_digest" not in raw_attempt.proposal
    assert raw_attempt.resolved_proposal["parent_digest"] == initial
    assert raw_attempt.resolved_proposal["addressed_feedback_ids"] == [feedback.feedback_id]
    assert "sampling control" not in responses[0].task_instructions


def test_scientific_refinement_uses_verified_feedback_and_retains_improved_draft(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    package = _package()
    agent = package.agents[0].model_copy(update={"instructions": "Preserve the source qualifier."})
    candidate = package.model_copy(update={"package_version": "0.1.1", "agents": (agent,)})
    backend = CapturingBackend({
        "rationale": "Resolve the applicable qualifier.",
        "addressed_failure_ids": ["feedback-learned_configuration"],
        "proposed_package_json": candidate.model_dump_json(),
    })
    feedback = (
        _scientific_feedback("learned_configuration"),
        _scientific_feedback("software_defect"),
        _scientific_feedback("incorrect_task_binding", confidence="suspected"),
    )

    def evaluate(package):
        return _scientific_evaluation(
            package, attained=int(package.package_version == "0.1.1"),
            feedback=feedback if package.package_version == "0.1.0" else (),
        )

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=2, max_candidates=2, max_reasoning_calls=2, max_runtime_seconds=2,
        ),
        criteria=SelectionCriteria(), repair_requirements=_repair_for_scientific(),
        scientific_contract=_scientific_contract(), historical_full_package=True,
    )
    assert result.selected_digest != initial
    assert registry.describe(result.selected_digest).state is PackageState.EXECUTABLE
    assert result.iterations[0].decision is CandidateDecision.ACCEPTED
    assert len(backend.requests) == 1
    request = backend.requests[0]
    assert not request.available_tools
    assert "feedback-learned_configuration" in request.model_dump_json()
    assert "feedback-software_defect" not in request.model_dump_json()
    assert "feedback-incorrect_task_binding" not in request.model_dump_json()
    assert "raw-engineering-message" not in request.model_dump_json()
    assert not request.prior_reasoning_state


def test_scientific_control_samples_with_no_evaluation_feedback(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    package = _package()
    agent = package.agents[0].model_copy(update={"instructions": "Preserve the source qualifier."})
    candidate = package.model_copy(update={"package_version": "0.1.1", "agents": (agent,)})
    backend = CapturingBackend({
        "rationale": "Alternative candidate.",
        "addressed_failure_ids": [],
        "proposed_package_json": candidate.model_dump_json(),
    })

    def evaluate(package):
        return _scientific_evaluation(
            package, attained=int(package.package_version == "0.1.1"),
            feedback=(_scientific_feedback("learned_configuration"),),
        )

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=1, max_runtime_seconds=2,
        ),
        criteria=SelectionCriteria(), repair_requirements=_repair_for_scientific(),
        scientific_contract=_scientific_contract(), historical_full_package=True, revision_strategy="resampling",
    )
    assert result.selected_digest != initial
    assert "development_evaluation" not in backend.requests[0].context
    assert "prior_revision_diagnostics" not in backend.requests[0].context
    assert "development-task-001" not in backend.requests[0].model_dump_json()
    assert "Resolve the applicable" not in backend.requests[0].model_dump_json()


def test_scientific_guard_preserves_evidence_and_excludes_mixed_partitions(tmp_path: Path):
    from hikari.validation.models import ScientificValidationPolicy

    registry, initial = _registry_with_initial(tmp_path)
    relaxed = ScientificValidationPolicy(
        policy_id="weaken-safeguards", version="1.0.0", require_evidence=False,
        minimum_evidence_fragments=0, semantic_validation_required=False,
    )
    candidate = _package().model_copy(update={"package_version": "0.1.1", "validation_policy": relaxed})
    backend = CapturingBackend({
        "rationale": "Improves apparent yield by relaxing the evidence policy.",
        "addressed_failure_ids": ["feedback-learned_configuration"],
        "proposed_package_json": candidate.model_dump_json(),
    })

    def evaluate(package):
        assert package.package_version == "0.1.0"
        return _scientific_evaluation(
            package, attained=0, feedback=(_scientific_feedback("learned_configuration"),),
        )

    adapter = IterativePackageAdapter(backend, registry)
    options = {
        "initial_digest": initial, "available_capabilities": {"evidence_extraction"},
        "limits": IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=1, max_runtime_seconds=2,
        ),
        "criteria": SelectionCriteria(), "repair_requirements": _repair_for_scientific(),
        "scientific_contract": _scientific_contract(),
        "historical_full_package": True,
    }
    result = adapter.refine(evaluate_development=evaluate, **options)
    assert result.selected_digest == initial
    assert "validation" in result.iterations[0].decision_rationale
    untouched_count = len(backend.requests)

    def mixed_feedback(package):
        return _scientific_evaluation(
            package, attained=0,
            feedback=(_scientific_feedback("learned_configuration", task_id="held-out-task"),),
        )

    with pytest.raises(ValueError, match="frozen development"):
        adapter.refine(evaluate_development=mixed_feedback, **options)
    assert len(backend.requests) == untouched_count


def test_scientific_tradeoff_is_archived_without_replacing_incumbent(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    package = _package()
    agent = package.agents[0].model_copy(update={"instructions": "Recover the precisely qualified measurement."})
    candidate = package.model_copy(update={"package_version": "0.1.1", "agents": (agent,)})
    backend = CapturingBackend({
        "rationale": "More specific on measurement alignment.",
        "addressed_failure_ids": ["feedback-learned_configuration"],
        "proposed_package_json": candidate.model_dump_json(),
    })

    def evaluate(package):
        changed = package.package_version != "0.1.0"
        result = _scientific_evaluation(
            package, attained=int(changed), feedback=(_scientific_feedback("learned_configuration"),),
        )
        assert result.scientific is not None
        outcomes = result.scientific.outcomes.model_copy(update={"appropriate_abstentions": int(not changed)})
        return result.model_copy(update={"scientific": result.scientific.model_copy(update={"outcomes": outcomes})})

    result = IterativePackageAdapter(backend, registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=1, max_runtime_seconds=2,
        ),
        criteria=SelectionCriteria(), repair_requirements=_repair_for_scientific(),
        scientific_contract=_scientific_contract(), historical_full_package=True,
    )
    iteration, = result.iterations
    assert iteration.decision is CandidateDecision.ALTERNATIVE
    assert result.selected_digest == initial
    assert result.alternative_digests == (iteration.candidate_digest,)
    assert registry.load(result.alternative_digests[0]) == candidate


def test_scientific_resampling_uses_initial_package_across_accepted_proposals(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)
    package = _package()
    approval = _repair_for_scientific()
    requests = []

    def respond(request):
        requests.append(request)
        choice = len(requests)
        agent = package.agents[0].model_copy(update={"instructions": f"Explore source interpretation {choice}."})
        candidate = package.model_copy(update={"package_version": f"0.1.{choice}", "agents": (agent,)})
        return {
            "rationale": "Alternate source interpretation.",
            "addressed_failure_ids": [],
            "proposed_package_json": candidate.model_dump_json(),
        }

    def evaluate(candidate):
        return _scientific_evaluation(candidate, attained=int(candidate.package_version != "0.1.0"))

    result = IterativePackageAdapter(MockReasoningBackend(respond), registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=2, max_candidates=2, max_reasoning_calls=2, max_runtime_seconds=2,
        ),
        criteria=SelectionCriteria(), repair_requirements=approval,
        scientific_contract=_scientific_contract(), historical_full_package=True, revision_strategy="resampling",
    )
    first, second = result.iterations
    assert first.decision is CandidateDecision.ACCEPTED
    assert second.parent_digest == first.candidate_digest
    assert second.proposer_parent_digest == initial
    assert requests[1].context["starting_package"] == requests[0].context["starting_package"]
    assert "development_evaluation" not in requests[1].context


def test_scientific_feedback_requires_matching_reviewer_seals():
    from hikari.adaptation.scientific_refinement import development_feedback_from_review
    from hikari.evaluation.scientific_review import (
        RequirementJudgment,
        SealedDiagnosis,
        SealedJudgment,
    )
    from hikari.evaluation.scientific_review import (
        ScientificFeedback as ReviewerFeedback,
    )
    from hikari.evaluation.study import canonical_digest

    def seal(cls, **data):
        document = cls.model_construct(digest="0" * 64, **data).model_dump(mode="json", exclude={"digest"})
        return cls.model_validate({**document, "digest": canonical_digest(document)})

    judgment = seal(
        SealedJudgment,
        context_digest="a" * 64, case_digest="b" * 64, submission_digest="c" * 64,
        evaluation_id="development-judgment", task_id="development-task-001", reconstruction_digest="d" * 64,
        requirements=(RequirementJudgment(
            requirement_id="population", complete_observations=0, required_observations=1, state="unattained",
        ),),
    )
    diagnosis_data = {
        "context_digest": judgment.context_digest,
        "case_digest": judgment.case_digest,
        "submission_digest": judgment.submission_digest,
        "judgment_digest": judgment.digest,
    }
    diagnosis = seal(
        SealedDiagnosis, **diagnosis_data,
        feedback=(ReviewerFeedback(
            feedback_id="proposal-one", requirement_id="population", observed_failure="Population qualifier was omitted.",
            cause_class="learned_configuration", cause_confidence="established",
            trace_refs=("instruction-trace",), suggested_improvement="Keep qualified measurements.",
        ),),
    )
    feedback, = development_feedback_from_review(judgment, diagnosis)
    assert feedback.task_id == judgment.task_id
    assert feedback.judgment_digest == judgment.digest
    assert feedback.eligible_for_revision

    mismatched = seal(
        SealedDiagnosis, **(diagnosis_data | {"judgment_digest": "e" * 64}),
    )
    with pytest.raises(ValueError, match="does not match the sealed judgment"):
        development_feedback_from_review(judgment, mismatched)


def test_scientific_refinement_stops_when_findings_cannot_guide_configuration(tmp_path: Path):
    registry, initial = _registry_with_initial(tmp_path)

    def no_reasoning(_request):
        pytest.fail("The model received a technical defect rather than configuration feedback")

    def evaluate(package):
        return _scientific_evaluation(
            package, attained=0,
            feedback=(_scientific_feedback("evaluation_projection_error"),
                      _scientific_feedback("incorrect_scientific_rule", confidence="suspected")),
        )

    result = IterativePackageAdapter(MockReasoningBackend(no_reasoning), registry).refine(
        initial_digest=initial, evaluate_development=evaluate,
        available_capabilities={"evidence_extraction"},
        limits=IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=1, max_runtime_seconds=2,
        ),
        criteria=SelectionCriteria(), repair_requirements=_repair_for_scientific(),
        scientific_contract=_scientific_contract(), historical_full_package=True,
    )
    assert result.selected_digest == initial
    assert result.reasoning_calls_used == 0
    assert not result.iterations


def test_scientific_refinement_requires_provisional_provenance_for_new_execution_rules():
    from hikari.adaptation.scientific_refinement import preserve_scientific_safeguards
    from hikari.transformations.models import DeclarativeRule

    package = _package()
    candidate = package.model_copy(update={
        "package_version": "0.1.1",
        "required_capabilities": (*package.required_capabilities, "deterministic_transformation"),
        "declarative_rules": (DeclarativeRule(
            rule_id="new-sum", version="1.0.0", operator="add",
            input_attribute_ids=("component-a", "component-b"), output_attribute_id="value",
        ),),
    })
    with pytest.raises(ValueError, match="provisional ledger provenance"):
        preserve_scientific_safeguards(package, candidate)


@pytest.mark.parametrize("selection", [None, "feedback-incorrect_task_binding", "unrelated-feedback"])
def test_mutation_feedback_choice_is_required_only_for_a_grounded_ambiguity(selection):
    from hikari.adaptation.mutation_search import _bind_mutation
    from hikari.adaptation.scientific_mutation import ScientificMutationDraft

    draft = ScientificMutationDraft.model_validate({
        "scientific_hypothesis": "Preserve source-reported precision.",
        "operation": {"kind": "add_extraction_guidance", "agent_id": "extractor",
                      "guidance": "Record the stated uncertainty with the source-backed number."},
        "expected_scientific_behavior": "Preserve source precision.", "constraints_to_preserve": [], "limitations": [],
        "feedback_choice": selection,
    })
    eligible = {name: {"operations": {"add_extraction_guidance": ["extractor"]}}
                for name in ("feedback-incorrect_task_binding", "feedback-learned_configuration")}
    if selection not in eligible:
        with pytest.raises(ValueError, match="grounded hypotheses|does not authorize"):
            _bind_mutation(draft, "a" * 64, eligible, "feedback")
        return
    assert _bind_mutation(draft, "a" * 64, eligible, "feedback").addressed_feedback_ids == (selection,)


def test_typed_mutation_repair_retains_rejected_proposal_and_exact_field(tmp_path: Path):
    from hikari.backends.mock import MockReasoningBackend

    registry, initial = _registry_with_initial(tmp_path)
    original = registry.load(initial)
    valid = {
        "scientific_hypothesis": "Preserve the source measurement qualifier.",
        "operation": {
            "kind": "add_extraction_guidance",
            "agent_id": original.agents[0].agent_id,
            "guidance": "Preserve any qualifier explicitly linked to the value by its source.",
        },
        "expected_scientific_behavior": "Record the qualifier with the measurement.",
        "constraints_to_preserve": ["Original attribution"],
        "limitations": [],
    }
    rejected = {**valid, "operation": {**valid["operation"], "guidance": 42}}

    def reason(request):
        repair = request.context.get("technical_repair")
        if repair is None:
            return rejected
        assert repair["initial_proposal"] == rejected
        assert any(
            issue["configuration_field"] == "operation.guidance"
            and "string" in issue["message"]
            for issue in repair["diagnostics"]
        )
        assert "same" in repair["correction_boundary"]
        return valid

    result = IterativePackageAdapter(MockReasoningBackend(reason), registry).refine(
        initial_digest=initial,
        evaluate_development=lambda p: _scientific_evaluation(p, attained=int(p != original)),
        available_capabilities={"evidence_extraction"}, criteria=SelectionCriteria(),
        limits=IterativeAdaptationLimits(
            max_iterations=1, max_candidates=1, max_reasoning_calls=2, max_runtime_seconds=10,
        ),
        repair_requirements=_repair_for_scientific(), scientific_contract=_scientific_contract(),
        revision_strategy="resampling",
    )
    attempts = result.iterations[0].mutation_attempts
    assert [step.status for step in attempts] == ["invalid", "compiled"]
    assert attempts[0].proposal == rejected
    assert attempts[1].resolved_proposal["parent_digest"] == initial
