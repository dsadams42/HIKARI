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
from hikari.transformations.formula_models import FormulaBinding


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


class ObjectiveRepairRequirements(IterativeModel):
    """Operator-supplied invariants for draft-only development repair."""

    authoritative_objective: str = Field(min_length=1, max_length=4000)
    scientific_requirements: tuple[str, ...] = Field(min_length=1, max_length=30)
    protected_package_paths: tuple[str, ...] = Field(default=(), max_length=20)
    required_capabilities: tuple[str, ...] = Field(default=(), max_length=30)
    required_nonempty_package_paths: tuple[str, ...] = Field(default=(), max_length=20)


def _path_value(document: dict[str, Any], path: str) -> Any:
    value: Any = document
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"missing package field: {path}")
        value = value[key]
    return value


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
        repair_requirements: ObjectiveRepairRequirements | None = None,
    ) -> IterativeAdaptationResult:
        started = time.monotonic()
        current_digest = initial_digest
        current_package = self.lifecycle.load(initial_digest)
        initial_fields = current_package.model_dump(mode="json") if repair_requirements else {}
        if repair_requirements is not None:
            if current_package.objective != repair_requirements.authoritative_objective:
                raise ValueError("repair objective does not match the original candidate")
            for path in repair_requirements.protected_package_paths:
                _path_value(initial_fields, path)
        current_evaluation = evaluate_development(current_package)
        iterations: list[AdaptationIteration] = []
        reasoning_calls = 0
        candidates = 0
        attempted_candidates = 0

        for iteration_number in range(1, limits.max_iterations + 1):
            if not current_evaluation.failures:
                break
            if attempted_candidates >= limits.max_candidates or reasoning_calls >= limits.max_reasoning_calls:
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
                repair_requirements=repair_requirements,
                prior_diagnostics=tuple(item.decision_rationale for item in iterations),
                available_capabilities=available_capabilities,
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
                if repair_requirements is not None:
                    self._validate_objective_repair(
                        proposal.proposed_package, repair_requirements, initial_fields, current_package,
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
                if repair_requirements is None:
                    break
                continue
            candidate_digest: str | None = None
            reuse_executable = False
            attempted_candidates += 1
            try:
                descriptor = self.lifecycle.register(
                    proposal.proposed_package, parent_digest=parent_digest
                )
                if descriptor.parent_digest != parent_digest:
                    raise ValueError("revision was registered under a different parent")
                candidate_digest = descriptor.package_digest
                reuse_executable = repair_requirements is not None and descriptor.state is PackageState.EXECUTABLE
                if reuse_executable:
                    missing = set(proposal.proposed_package.required_capabilities) - available_capabilities
                    if missing:
                        raise ValueError(f"missing capabilities: {sorted(missing)}")
                else:
                    if descriptor.state is PackageState.CANDIDATE:
                        self.lifecycle.validate(
                            candidate_digest, actor="iterative-adapter",
                            rationale="Candidate conforms to the project-package contract.",
                        )
                    self.lifecycle.mark_executable(
                        candidate_digest, available_capabilities=available_capabilities, actor="iterative-adapter",
                        rationale="Candidate required capabilities are available.",
                    )
                candidate_evaluation = evaluate_development(
                    proposal.proposed_package
                )
            except Exception as exc:
                if candidate_digest is not None and not reuse_executable:
                    descriptor = self.lifecycle.describe(candidate_digest)
                    if descriptor.state in {PackageState.CANDIDATE, PackageState.VALIDATED} or (
                        repair_requirements is None and descriptor.state is PackageState.EXECUTABLE
                    ):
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
                if repair_requirements is None:
                    break
                continue
            candidates += 1
            accepted, decision_rationale = _select_candidate(
                current_evaluation.metrics,
                candidate_evaluation.metrics,
                criteria,
            )
            if accepted:
                if repair_requirements is None:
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
                if not reuse_executable:
                    self.lifecycle.reject(
                        candidate_digest, actor="iterative-adapter", rationale=decision_rationale,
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
        if repair_requirements is None and selected.state is PackageState.APPROVED_SUPERVISED:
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
        repair_requirements: ObjectiveRepairRequirements | None = None,
        prior_diagnostics: tuple[str, ...] = (),
        available_capabilities: set[str] | None = None,
    ) -> ReasoningRequest:
        return ReasoningRequest(
            request_id=f"revise-package-{iteration}",
            task_instructions=(
                "Propose one targeted revision to the project package using only the "
                "supplied development-set failure evidence. Preserve project identity, "
                "increment package_version, retain epistemic status, and return the full "
                "candidate package serialized as one JSON string in proposed_package_json. "
                "Do not propose generalized source-code changes."
                + (" Preserve the authoritative objective exactly, all protected package fields, "
                   "and each scientific requirement. Address diagnosed failures without changing scientific scope. "
                   "When supplied, conform formula_bindings to formula_binding_schema. "
                   "Selection is a development decision and supplies no scientific or deployment approval."
                   if repair_requirements else "")
            ),
            output_schema=RevisionProposalWire.model_json_schema(),
            context={
                "partition": DatasetPartition.DEVELOPMENT.value,
                "current_package": package.model_dump(mode="json"),
                "development_evaluation": evaluation.model_dump(mode="json"),
                **({"objective_repair": repair_requirements.model_dump(mode="json"),
                    "prior_revision_diagnostics": prior_diagnostics[-5:],
                    "available_capabilities": sorted(available_capabilities or ())}
                   if repair_requirements else {}),
                **({"formula_binding_schema": FormulaBinding.model_json_schema()}
                   if repair_requirements and package.scientific_formulas else {}),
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
        parent_rules = {rule.rule_id: rule for rule in parent.knowledge_rules}
        protected_statuses = {
            "human_confirmed",
            "experimentally_supported",
        }
        for rule in candidate.knowledge_rules:
            if (
                rule.status.value in protected_statuses
                and parent_rules.get(rule.rule_id) != rule
            ):
                raise ValueError(
                    "iterative reasoning cannot self-promote or rewrite scientific assertions"
                )
        parent_methods = {record.rule_id: record for record in parent.induced_scientific_rules}
        if any(record.confirmed_by is not None and parent_methods.get(record.rule_id) != record
               for record in candidate.induced_scientific_rules):
            raise ValueError("iterative reasoning cannot self-promote or rewrite confirmed scientific methods")

    @staticmethod
    def _validate_objective_repair(
        candidate: ProjectPackage, requirements: ObjectiveRepairRequirements,
        original: dict[str, Any], parent: ProjectPackage,
    ) -> None:
        if candidate.objective != requirements.authoritative_objective:
            raise ValueError("repair cannot change the authoritative scientific objective")
        if candidate.package_version == parent.package_version:
            raise ValueError("repair must have a distinct package version")
        candidate_rules = {rule.rule_id: rule for rule in candidate.knowledge_rules}
        for rule in parent.knowledge_rules:
            if (rule.status.value in {"human_confirmed", "experimentally_supported"}
                    and candidate_rules.get(rule.rule_id) != rule):
                raise ValueError(f"repair cannot change or remove the authoritative scientific rule: {rule.rule_id}")
        candidate_methods = {record.rule_id: record for record in candidate.induced_scientific_rules}
        for record in parent.induced_scientific_rules:
            if record.confirmed_by is not None and candidate_methods.get(record.rule_id) != record:
                raise ValueError(f"repair cannot change or remove the confirmed scientific method: {record.rule_id}")
        document = candidate.model_dump(mode="json")
        for path in requirements.protected_package_paths:
            if _path_value(document, path) != _path_value(original, path):
                raise ValueError(f"repair cannot change the protected package field: {path}")
        if missing := set(requirements.required_capabilities) - set(candidate.required_capabilities):
            raise ValueError("repair omitted required scientific capabilities: " + ", ".join(sorted(missing)))
        for path in requirements.required_nonempty_package_paths:
            if not _path_value(document, path):
                raise ValueError(f"repair omitted required scientific configuration: {path}")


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
    "ObjectiveRepairRequirements",
    "RevisionProposal",
    "SelectionCriteria",
]
