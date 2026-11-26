"""Bounded development-set refinement of immutable project packages."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.adaptation.diagnosis import FailureEvidence
from hikari.backends.base import ReasoningBackend
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningStatus
from hikari.demonstrations.models import DatasetPartition
from hikari.evaluation.metrics import EvaluationMetrics
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.models import ProjectPackage


class IterativeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DevelopmentEvaluation(IterativeModel):
    evaluation_id: str = Field(min_length=1)
    partition: DatasetPartition
    task_ids: tuple[str, ...] = Field(min_length=1)
    metrics: EvaluationMetrics
    failures: tuple[FailureEvidence, ...] = ()

    @model_validator(mode="after")
    def development_only(self) -> DevelopmentEvaluation:
        if self.partition is not DatasetPartition.DEVELOPMENT:
            raise ValueError("iterative adaptation may inspect development evaluation only")
        return self


class RevisionProposal(IterativeModel):
    rationale: str = Field(min_length=1)
    addressed_failure_ids: tuple[str, ...]
    proposed_package: ProjectPackage


class RevisionProposalWire(IterativeModel):
    """Structured-output-safe envelope parsed by trusted HIKARI code."""

    rationale: str = Field(min_length=1)
    addressed_failure_ids: tuple[str, ...]
    proposed_package_json: str = Field(min_length=2)


class IterativeAdaptationLimits(IterativeModel):
    max_iterations: int = Field(gt=0)
    max_candidates: int = Field(gt=0)
    max_reasoning_calls: int = Field(gt=0)
    max_runtime_seconds: float = Field(gt=0)


class SelectionCriteria(IterativeModel):
    minimum_correct_coverage_improvement: float = Field(default=0.01, ge=0)
    maximum_unsupported_rate_increase: float = Field(default=0.0, ge=0)
    maximum_record_correctness_decline: float = Field(default=0.0, ge=0)
    maximum_provenance_decline: float = Field(default=0.0, ge=0)


class CandidateDecision(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    FAILED = "failed"


class AdaptationIteration(IterativeModel):
    iteration: int = Field(gt=0)
    parent_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    proposal_rationale: str | None = None
    addressed_failure_ids: tuple[str, ...] = ()
    parent_evaluation: DevelopmentEvaluation
    candidate_evaluation: DevelopmentEvaluation | None = None
    decision: CandidateDecision
    decision_rationale: str
    backend_name: str
    backend_version: str | None = None


class IterativeAdaptationResult(IterativeModel):
    initial_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    selected_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    selected_evaluation: DevelopmentEvaluation
    iterations: tuple[AdaptationIteration, ...]
    reasoning_calls_used: int = Field(ge=0)
    candidates_evaluated: int = Field(ge=0)
    elapsed_seconds: float = Field(ge=0)


DevelopmentEvaluator = Callable[[ProjectPackage], DevelopmentEvaluation]


class IterativePackageAdapter:
    def __init__(
        self, backend: ReasoningBackend, lifecycle: PackageLifecycleRegistry
    ) -> None:
        self.backend = backend
        self.lifecycle = lifecycle

    def refine(
        self,
        *,
        initial_digest: str,
        evaluate_development: DevelopmentEvaluator,
        available_capabilities: set[str],
        limits: IterativeAdaptationLimits,
        criteria: SelectionCriteria,
    ) -> IterativeAdaptationResult:
        started = time.monotonic()
        current_digest = initial_digest
        current_package = self.lifecycle.load(initial_digest)
        current_evaluation = evaluate_development(current_package)
        iterations: list[AdaptationIteration] = []
        reasoning_calls = 0
        candidates = 0

        for iteration_number in range(1, limits.max_iterations + 1):
            if not current_evaluation.failures:
                break
            if candidates >= limits.max_candidates or reasoning_calls >= limits.max_reasoning_calls:
                break
            if time.monotonic() - started >= limits.max_runtime_seconds:
                break
            parent_digest = current_digest
            parent_evaluation = current_evaluation
            request = self._revision_request(
                iteration_number,
                current_package,
                current_evaluation,
                timeout_seconds=max(
                    1.0,
                    limits.max_runtime_seconds - (time.monotonic() - started),
                ),
            )
            backend_result = self.backend.reason(request)
            reasoning_calls += (
                backend_result.usage.reasoning_calls
                if backend_result.usage is not None
                else 1
            )
            if (
                backend_result.status is not ReasoningStatus.SUCCEEDED
                or backend_result.structured_output is None
            ):
                iterations.append(
                    AdaptationIteration(
                        iteration=iteration_number,
                        parent_digest=parent_digest,
                        parent_evaluation=parent_evaluation,
                        decision=CandidateDecision.FAILED,
                        decision_rationale="Revision reasoning failed: "
                        + ("; ".join(backend_result.errors) or backend_result.status.value),
                        backend_name=backend_result.backend_name,
                        backend_version=backend_result.backend_version,
                    )
                )
                break
            try:
                wire = RevisionProposalWire.model_validate(
                    backend_result.structured_output
                )
                package_payload = json.loads(wire.proposed_package_json)
                if not isinstance(package_payload, dict):
                    raise ValueError("revision package JSON must contain one object")
                proposal = RevisionProposal(
                    rationale=wire.rationale,
                    addressed_failure_ids=wire.addressed_failure_ids,
                    proposed_package=ProjectPackage.model_validate(package_payload),
                )
                known_failures = {
                    failure.failure_id for failure in parent_evaluation.failures
                }
                if not set(proposal.addressed_failure_ids).issubset(known_failures):
                    raise ValueError(
                        "revision addresses failures outside the development evaluation"
                    )
                self._validate_revision(
                    current_package, proposal.proposed_package
                )
            except (TypeError, ValueError) as exc:
                iterations.append(
                    AdaptationIteration(
                        iteration=iteration_number,
                        parent_digest=parent_digest,
                        parent_evaluation=parent_evaluation,
                        decision=CandidateDecision.FAILED,
                        decision_rationale=f"Revision candidate is invalid: {exc}",
                        backend_name=backend_result.backend_name,
                        backend_version=backend_result.backend_version,
                    )
                )
                break
            candidate_digest: str | None = None
            try:
                descriptor = self.lifecycle.register(
                    proposal.proposed_package, parent_digest=parent_digest
                )
                candidate_digest = descriptor.package_digest
                self.lifecycle.validate(
                    candidate_digest,
                    actor="iterative-adapter",
                    rationale="Candidate conforms to the project-package contract.",
                )
                self.lifecycle.mark_executable(
                    candidate_digest,
                    available_capabilities=available_capabilities,
                    actor="iterative-adapter",
                    rationale="Candidate required capabilities are available.",
                )
                candidate_evaluation = evaluate_development(
                    proposal.proposed_package
                )
            except Exception as exc:
                if candidate_digest is not None:
                    descriptor = self.lifecycle.describe(candidate_digest)
                    if descriptor.state in {
                        PackageState.CANDIDATE,
                        PackageState.VALIDATED,
                        PackageState.EXECUTABLE,
                    }:
                        self.lifecycle.reject(
                            candidate_digest,
                            actor="iterative-adapter",
                            rationale=f"Candidate execution preparation failed: {exc}",
                        )
                iterations.append(
                    AdaptationIteration(
                        iteration=iteration_number,
                        parent_digest=parent_digest,
                        candidate_digest=candidate_digest,
                        proposal_rationale=proposal.rationale,
                        addressed_failure_ids=proposal.addressed_failure_ids,
                        parent_evaluation=parent_evaluation,
                        decision=CandidateDecision.FAILED,
                        decision_rationale=f"Candidate preparation failed: {exc}",
                        backend_name=backend_result.backend_name,
                        backend_version=backend_result.backend_version,
                    )
                )
                break
            candidates += 1
            accepted, decision_rationale = _select_candidate(
                current_evaluation.metrics,
                candidate_evaluation.metrics,
                criteria,
            )
            if accepted:
                self.lifecycle.approve(
                    candidate_digest,
                    actor="iterative-adapter",
                    rationale=decision_rationale,
                )
                decision = CandidateDecision.ACCEPTED
                current_digest = candidate_digest
                current_package = proposal.proposed_package
                current_evaluation = candidate_evaluation
            else:
                self.lifecycle.reject(
                    candidate_digest,
                    actor="iterative-adapter",
                    rationale=decision_rationale,
                )
                decision = CandidateDecision.REJECTED
            iterations.append(
                AdaptationIteration(
                    iteration=iteration_number,
                    parent_digest=parent_digest,
                    candidate_digest=candidate_digest,
                    proposal_rationale=proposal.rationale,
                    addressed_failure_ids=proposal.addressed_failure_ids,
                    parent_evaluation=parent_evaluation,
                    candidate_evaluation=candidate_evaluation,
                    decision=decision,
                    decision_rationale=decision_rationale,
                    backend_name=backend_result.backend_name,
                    backend_version=backend_result.backend_version,
                )
            )

        selected = self.lifecycle.describe(current_digest)
        if selected.state is PackageState.APPROVED_SUPERVISED:
            self.lifecycle.freeze_for_evaluation(
                current_digest,
                actor="iterative-adapter",
                rationale="Selected by predefined development-set criteria and frozen before independent evaluation.",
            )
        return IterativeAdaptationResult(
            initial_digest=initial_digest,
            selected_digest=current_digest,
            selected_evaluation=current_evaluation,
            iterations=tuple(iterations),
            reasoning_calls_used=reasoning_calls,
            candidates_evaluated=candidates,
            elapsed_seconds=time.monotonic() - started,
        )

    @staticmethod
    def _revision_request(
        iteration: int,
        package: ProjectPackage,
        evaluation: DevelopmentEvaluation,
        *,
        timeout_seconds: float,
    ) -> ReasoningRequest:
        return ReasoningRequest(
            request_id=f"revise-package-{iteration}",
            task_instructions=(
                "Propose one targeted revision to the project package using only the "
                "supplied development-set failure evidence. Preserve project identity, "
                "increment package_version, retain epistemic status, and return the full "
                "candidate package serialized as one JSON string in proposed_package_json. "
                "Do not propose generalized source-code changes."
            ),
            output_schema=RevisionProposalWire.model_json_schema(),
            context={
                "partition": DatasetPartition.DEVELOPMENT.value,
                "current_package": package.model_dump(mode="json"),
                "development_evaluation": evaluation.model_dump(mode="json"),
            },
            project_knowledge={
                "allowed_change_surface": "project package only",
                "candidate_selection_is_external": True,
            },
            available_tools=(),
            constraints=(
                "Do not access or refer to holdout tasks or reference outputs.",
                "Do not modify generalized framework source code.",
                "Do not promote tentative rules to confirmed status without evidence.",
                "Do not add arbitrary executable code or tool permissions.",
            ),
            budget=ExecutionBudget(
                max_reasoning_calls=1,
                max_tool_calls=0,
                timeout_seconds=timeout_seconds,
            ),
        )

    @staticmethod
    def _validate_revision(
        parent: ProjectPackage, candidate: ProjectPackage
    ) -> None:
        if candidate.project_id != parent.project_id:
            raise ValueError("revision cannot change project identity")
        if candidate.contract_version != parent.contract_version:
            raise ValueError("revision cannot change the package contract version")
        if not set(parent.demonstration_ids).issubset(candidate.demonstration_ids):
            raise ValueError("revision cannot discard supporting demonstrations")
        parent_statuses = {rule.rule_id: rule.status for rule in parent.knowledge_rules}
        protected_statuses = {
            "human_confirmed",
            "experimentally_supported",
        }
        for rule in candidate.knowledge_rules:
            if (
                rule.status.value in protected_statuses
                and parent_statuses.get(rule.rule_id) is not rule.status
            ):
                raise ValueError(
                    "iterative reasoning cannot self-promote scientific assertions"
                )


def _select_candidate(
    parent: EvaluationMetrics,
    candidate: EvaluationMetrics,
    criteria: SelectionCriteria,
) -> tuple[bool, str]:
    unsupported_increase = (
        candidate.unsupported_observation_rate - parent.unsupported_observation_rate
    )
    if unsupported_increase > criteria.maximum_unsupported_rate_increase:
        return False, "Rejected: unsupported observation rate increased beyond the predefined limit."
    correctness_decline = parent.record_correctness - candidate.record_correctness
    if correctness_decline > criteria.maximum_record_correctness_decline:
        return False, "Rejected: record correctness declined beyond the predefined limit."
    provenance_decline = parent.provenance_completeness - candidate.provenance_completeness
    if provenance_decline > criteria.maximum_provenance_decline:
        return False, "Rejected: provenance completeness declined beyond the predefined limit."
    improvement = candidate.correct_coverage - parent.correct_coverage
    if improvement < criteria.minimum_correct_coverage_improvement:
        return False, "Rejected: correct coverage did not meet the predefined improvement threshold."
    return True, "Accepted: correct coverage improved without violating evidence or correctness safeguards."


__all__ = [
    "AdaptationIteration",
    "CandidateDecision",
    "DevelopmentEvaluation",
    "IterativeAdaptationLimits",
    "IterativeAdaptationResult",
    "IterativePackageAdapter",
    "RevisionProposal",
    "SelectionCriteria",
]
