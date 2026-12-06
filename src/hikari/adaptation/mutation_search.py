"""Empirical search over typed edits to immutable scientific configurations."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, get_args

from pydantic import ValidationError

from hikari.adaptation.iterative import (
    AdaptationIteration,
    CandidateDecision,
    CandidatePreflight,
    DevelopmentEvaluator,
    IterativeAdaptationLimits,
    IterativeAdaptationResult,
    IterativePackageAdapter,
    MutationAttempt,
    MutationHypotheses,
    ObjectiveRepairRequirements,
)
from hikari.adaptation.scientific_mutation import (
    MutationOperation,
    ScientificMutationDraft,
    ScientificMutationProposal,
    apply_scientific_mutation_with_receipt,
    mutation_context,
    scientific_configuration_digest,
)
from hikari.adaptation.scientific_refinement import (
    RevisionStrategy,
    ScientificRefinementContract,
    preserve_scientific_safeguards,
)
from hikari.core.contracts import ExecutionBudget, ReasoningRequest, ReasoningStatus
from hikari.projects.lifecycle import PackageState
from hikari.projects.loader import compare_packages, package_digest


def _operation_scope(proposal: ScientificMutationProposal | ScientificMutationDraft) -> tuple[str, str | None]:
    scope = _raw_operation_scope(proposal.model_dump())
    assert scope is not None
    return scope


def _raw_operation_scope(raw: dict[str, Any] | None) -> tuple[str, str | None] | None:
    operation = raw.get("operation") if raw else None
    if not isinstance(operation, dict) or not isinstance(operation.get("kind"), str):
        return None
    target = next((operation[key] for key in ("agent_id", "rule_id", "formula_rule_id", "attribute_id")
                   if isinstance(operation.get(key), str)), None)
    return operation["kind"], target


_OPERATION_SCHEMA_NAMES = {
    get_args(operation.model_fields["kind"].annotation)[0]: operation.__name__
    for operation in get_args(MutationOperation)
}


def _mutation_repair_context(
    raw: dict[str, Any] | None, failure: str, validation: ValidationError | None = None,
) -> dict[str, Any]:
    diagnostics = [{"configuration_field": None, "message": failure}]
    if validation is not None:
        diagnostics = []
        scope = _raw_operation_scope(raw)
        operation_schema = _OPERATION_SCHEMA_NAMES.get(scope[0]) if scope else None
        for issue in validation.errors(include_url=False):
            path = issue["loc"]
            if operation_schema is not None and len(path) > 1 and path[0] == "operation":
                if path[1] != operation_schema:
                    continue
                path = (path[0], *path[2:])
            diagnostics.append({
                "configuration_field": ".".join(map(str, path)) or None,
                "message": issue["msg"],
            })
    return {
        "validation_failure": failure,
        "initial_proposal": raw,
        "diagnostics": diagnostics,
        "correction_boundary": (
            "Correct the same typed operation and grounded target in feedback-driven repair. Preserve scientific "
            "authority and acceptance criteria. The runtime binds parent identity and unique authorized feedback."
        ),
    }


def _grounded_matches(
    proposal: ScientificMutationProposal | ScientificMutationDraft, eligible: dict[str, Any],
) -> set[str]:
    kind, target = _operation_scope(proposal)
    return {feedback_id for feedback_id, item in eligible.items()
            if target in item["operations"].get(kind, ())}


def _bind_mutation(
    draft: ScientificMutationDraft, parent_digest: str, eligible: dict[str, Any], strategy: RevisionStrategy,
) -> ScientificMutationProposal:
    feedback_id = draft.feedback_choice
    if strategy == "resampling":
        if feedback_id is not None:
            raise ValueError("sampling control cannot cite development feedback")
    else:
        matches = _grounded_matches(draft, eligible)
        if not matches:
            raise ValueError("mutation operation or target is outside the grounded hypotheses")
        if feedback_id is None:
            if len(matches) != 1:
                raise ValueError("several grounded hypotheses permit this mutation; select feedback_choice")
            feedback_id, = matches
        elif feedback_id not in matches:
            raise ValueError("the selected hypothesis does not authorize this mutation operation and target")
    return ScientificMutationProposal.model_validate({
        **draft.model_dump(exclude={"feedback_choice"}),
        "parent_digest": parent_digest,
        "addressed_feedback_ids": (feedback_id,) if feedback_id is not None else (),
    })


def _check_targets(proposal: ScientificMutationProposal, eligible: dict[str, Any], strategy: RevisionStrategy) -> None:
    ids = proposal.addressed_feedback_ids
    if strategy == "resampling":
        if ids:
            raise ValueError("sampling control cannot cite development feedback")
        return
    if not ids or not set(ids) <= eligible.keys():
        raise ValueError("proposal must cite authorized development hypothesis identifiers")
    if not set(ids) <= _grounded_matches(proposal, eligible):
        raise ValueError("mutation operation or target is outside the cited hypothesis")


def check_technical_repair(
    initial: ScientificMutationProposal, repair: ScientificMutationProposal, eligible: dict[str, Any],
    strategy: RevisionStrategy,
) -> None:
    """Keep the grounded scope stable while permitting correction of a malformed reference."""
    _check_targets(repair, eligible, strategy)
    if repair.parent_digest != initial.parent_digest:
        raise ValueError("technical repair cannot change the proposal parent")
    if strategy == "resampling":
        return
    original_ids = frozenset(initial.addressed_feedback_ids)
    repaired_ids = frozenset(repair.addressed_feedback_ids)
    if original_ids and original_ids <= eligible.keys():
        if repaired_ids != original_ids:
            raise ValueError("technical repair cannot substitute a different grounded hypothesis")
        return
    kind, target = _operation_scope(initial)
    candidates = _grounded_matches(initial, eligible)
    if len(candidates) != 1 or repaired_ids != candidates or _operation_scope(repair) != (kind, target):
        raise ValueError("technical repair must restore the unique reference for its original typed intervention")


def refine_with_mutations(
    adapter: IterativePackageAdapter,
    *,
    initial_digest: str,
    evaluate: DevelopmentEvaluator,
    capabilities: set[str],
    limits: IterativeAdaptationLimits,
    requirements: ObjectiveRepairRequirements,
    contract: ScientificRefinementContract,
    strategy: RevisionStrategy,
    hypotheses: MutationHypotheses | None,
    preflight: CandidatePreflight | None,
    checkpoint: Callable[[AdaptationIteration], None] | None,
) -> IterativeAdaptationResult:
    if strategy not in ("feedback", "resampling"):
        raise ValueError("unknown revision strategy")
    if strategy == "feedback" and hypotheses is None:
        raise ValueError("typed scientific search requires independently verified development hypotheses")
    started = time.monotonic()
    initial = adapter.lifecycle.load(initial_digest)
    if initial.objective != requirements.authoritative_objective:
        raise ValueError("repair objective does not match the original candidate")
    package = initial
    initial_fields = initial.model_dump(mode="json")
    evaluation = evaluate(package)
    incumbent = adapter._checked_development(contract, evaluation, initial_digest)
    seen = {scientific_configuration_digest(package)}
    history: list[AdaptationIteration] = []
    alternatives: list[str] = []
    reasoning_calls = evaluated = candidate_slots = 0

    for index in range(1, limits.max_iterations + 1):
        if (reasoning_calls >= limits.max_reasoning_calls or candidate_slots >= limits.max_candidates
                or time.monotonic() - started >= limits.max_runtime_seconds):
            break
        parent = initial if strategy == "resampling" else package
        parent_fingerprint = package_digest(parent)
        eligible = hypotheses(parent, incumbent) if hypotheses is not None and strategy == "feedback" else {}
        if strategy == "feedback":
            if not eligible:
                break
            if not set(eligible) <= {item.feedback_id for item in incumbent.feedback}:
                raise ValueError("hypotheses do not belong to the incumbent sealed development evaluation")
        editable = dict(mutation_context(parent, available_capabilities=capabilities))
        editable.pop("parent_digest", None)
        context: dict[str, Any] = {
            "strategy": strategy, "editable_configuration": editable,
            "scientific_requirements": requirements.scientific_requirements,
            "retain_rejected_proposal": True,
        }
        if strategy == "feedback":
            context["hypotheses"] = eligible
            context["prior_trials"] = [{
                "hypothesis": row.proposal_rationale,
                "decision": row.decision.value,
                "candidate_outcomes": row.candidate_evaluation.scientific.outcomes.model_dump(mode="json")
                if row.candidate_evaluation and row.candidate_evaluation.scientific else None,
            } for row in history]
        attempts: list[MutationAttempt] = []
        candidate = proposal = None
        initial_scope = None
        initial_proposal = None
        backend_name = type(adapter.backend).__name__
        backend_version = None
        for attempt in (1, 2):
            if (reasoning_calls >= limits.max_reasoning_calls
                    or time.monotonic() - started >= limits.max_runtime_seconds):
                break
            request = ReasoningRequest(
                request_id=f"scientific-mutation-{index}-a{attempt}",
                task_instructions=(
                    "Propose one bounded typed scientific configuration mutation. Use only an operation and target "
                    "authorized by the supplied context. Add guidance that preserves scientific authority and applies "
                    "to future observations of the same type. Keep expected values, case names, and task-specific "
                    "answers out of configuration edits. A technical repair corrects the same grounded intervention. "
                    + ("If several hypotheses authorize an operation and target, name one in feedback_choice; "
                       "otherwise leave feedback_choice null and the runtime will bind the unique hypothesis."
                       if strategy == "feedback" else "Leave feedback_choice null.")
                ),
                context=context,
                output_schema=ScientificMutationDraft.model_json_schema(),
                budget=ExecutionBudget(max_reasoning_calls=1, max_tool_calls=0, timeout_seconds=150),
            )
            reasoning_calls += 1
            raw = None
            try:
                result = adapter.backend.reason(request)
                backend_name, backend_version = result.backend_name, result.backend_version
                raw = result.structured_output
            except Exception as exc:  # noqa: BLE001 - preserve provider failures in the experimental trajectory.
                attempts.append(MutationAttempt(request_id=request.request_id, repair=attempt == 2,
                                                status="unavailable", diagnostic=str(exc)[:600]))
                break
            problem = "; ".join(result.errors or result.validation.errors) or result.status.value
            if result.usage is not None and result.usage.reasoning_calls > 1:
                attempts.append(MutationAttempt(request_id=request.request_id, repair=attempt == 2,
                                                status="unavailable", diagnostic="Provider exceeded the call budget."))
                break
            if result.status is not ReasoningStatus.SUCCEEDED:
                if raw is not None or result.usage is not None or problem.startswith((
                    "Codex returned invalid JSON", "Codex output must be a JSON object",
                )):
                    validation = None
                    if raw is not None:
                        try:
                            ScientificMutationDraft.model_validate(raw)
                        except ValidationError as exc:
                            validation = exc
                        scope = _raw_operation_scope(raw)
                        if initial_scope is None and scope is not None and scope[1] is not None:
                            initial_scope = scope
                    attempts.append(MutationAttempt(
                        request_id=request.request_id, repair=attempt == 2,
                        status="invalid", proposal=raw, diagnostic=problem,
                    ))
                    context = {**context, "technical_repair": _mutation_repair_context(raw, problem, validation)}
                    continue
                attempts.append(MutationAttempt(request_id=request.request_id, repair=attempt == 2,
                                                status="unavailable", diagnostic=problem))
                break
            candidate = None
            proposal = None
            applied = None
            try:
                draft = ScientificMutationDraft.model_validate(raw)
                scope = _operation_scope(draft)
                if strategy == "feedback" and initial_scope is not None and initial_scope != scope:
                    raise ValueError("technical repair cannot substitute a different grounded operation or target")
                if initial_scope is None:
                    initial_scope = scope
                proposal = _bind_mutation(draft, parent_fingerprint, eligible, strategy)
                if initial_proposal is not None:
                    check_technical_repair(initial_proposal, proposal, eligible, strategy)
                else:
                    initial_proposal = proposal
                applied = apply_scientific_mutation_with_receipt(parent, proposal, available_capabilities=capabilities)
                proposed = applied.package
                fingerprint = scientific_configuration_digest(proposed)
                if fingerprint in seen:
                    raise ValueError("scientific behavior already evaluated")
                adapter._validate_revision(parent, proposed)
                adapter._validate_objective_repair(proposed, requirements, initial_fields, parent)
                preserve_scientific_safeguards(initial, proposed)
                if preflight is not None:
                    preflight(proposed, index, attempt)
                candidate = proposed
            except (OSError, TypeError, ValueError) as exc:
                receipt = applied.receipt.model_dump(mode="json") if applied is not None else None
                attempts.append(MutationAttempt(
                    request_id=request.request_id, repair=attempt == 2,
                    status="compile_failed" if receipt is not None else "invalid",
                    proposal=raw, resolved_proposal=proposal.model_dump(mode="json") if proposal else None,
                    diagnostic=str(exc), receipt=receipt,
                ))
                context = {**context, "technical_repair": _mutation_repair_context(
                    raw, str(exc), exc if isinstance(exc, ValidationError) else None,
                )}
                if "already evaluated" in str(exc):
                    break
                continue
            attempts.append(MutationAttempt(
                request_id=request.request_id, repair=attempt == 2, status="compiled", proposal=raw,
                resolved_proposal=proposal.model_dump(mode="json"),
                candidate_digest=package_digest(candidate), receipt=applied.receipt.model_dump(mode="json"),
            ))
            seen.add(fingerprint)
            break

        candidate_evaluation = None
        decision = CandidateDecision.FAILED
        rationale = attempts[-1].diagnostic if attempts else "Mutation budget expired."
        if candidate is not None:
            candidate_slots += 1
            try:
                descriptor = adapter.lifecycle.register(candidate, parent_digest=parent_fingerprint)
                if descriptor.parent_digest != parent_fingerprint:
                    raise ValueError("candidate lifecycle parent does not match the proposal")
                candidate_digest = descriptor.package_digest
                if descriptor.state is PackageState.CANDIDATE:
                    adapter.lifecycle.validate(candidate_digest, actor="scientific-mutation",
                                               rationale="Typed mutation and scientific authority verified.")
                if descriptor.state in (PackageState.CANDIDATE, PackageState.VALIDATED):
                    adapter.lifecycle.mark_executable(candidate_digest, available_capabilities=capabilities,
                                                      actor="scientific-mutation", rationale="Candidate preflight completed.")
                candidate_evaluation = evaluate(candidate)
                evaluated += 1
                resolution = adapter._checked_development(contract, candidate_evaluation, candidate_digest)
                status, rationale = contract.assess(incumbent.outcomes, resolution.outcomes)
                decision = CandidateDecision(status)
                if decision is CandidateDecision.ALTERNATIVE:
                    alternatives.append(candidate_digest)
                elif decision is CandidateDecision.REJECTED and descriptor.state is not PackageState.REJECTED:
                    adapter.lifecycle.reject(candidate_digest, actor="scientific-mutation", rationale=rationale)
            except (OSError, ValueError, RuntimeError) as exc:
                rationale = f"Candidate evaluation unavailable: {exc}"
        record = AdaptationIteration(
            iteration=index, parent_digest=package_digest(package),
            proposer_parent_digest=parent_fingerprint,
            candidate_digest=package_digest(candidate) if candidate is not None else None,
            proposal_rationale=proposal.scientific_hypothesis if proposal else None,
            addressed_failure_ids=proposal.addressed_feedback_ids if proposal else (),
            changed_components=compare_packages(parent, candidate).changed_sections if candidate else (),
            parent_evaluation=evaluation, candidate_evaluation=candidate_evaluation,
            decision=decision, decision_rationale=rationale or "Mutation failed.",
            backend_name=backend_name, backend_version=backend_version,
            proposed_package=candidate, mutation_attempts=tuple(attempts),
        )
        history.append(record)
        if checkpoint is not None:
            checkpoint(record)
        if decision is CandidateDecision.ACCEPTED and candidate is not None and candidate_evaluation is not None:
            package, evaluation, incumbent = candidate, candidate_evaluation, resolution

    return IterativeAdaptationResult(
        initial_digest=initial_digest, selected_digest=package_digest(package), selected_evaluation=evaluation,
        iterations=tuple(history), reasoning_calls_used=reasoning_calls, candidates_evaluated=evaluated,
        elapsed_seconds=time.monotonic() - started, scientific_contract=contract, revision_strategy=strategy,
        alternative_digests=tuple(item for item in alternatives if item != package_digest(package)),
    )
