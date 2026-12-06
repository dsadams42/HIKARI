"""Frozen empirical scoring and feedback eligibility for iterative development."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.initialization.candidate_evaluation import pareto_dominates
from hikari.projects.loader import compare_packages
from hikari.projects.models import KnowledgeStatus, ProjectPackage
from hikari.validation.models import ConstraintStatus, ScientificValidationPolicy

if TYPE_CHECKING:
    from hikari.evaluation.scientific_review import SealedDiagnosis, SealedJudgment

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Count = Annotated[int, Field(ge=0, strict=True)]
Cause = Literal[
    "learned_configuration", "missing_scientific_knowledge", "incorrect_scientific_rule",
    "incorrect_task_binding", "software_defect", "evaluation_projection_error",
    "conflicting_scientific_requirements", "unavailable_evidence",
    "missing_scientific_authority", "resource_exhaustion", "unresolved",
]
RevisionStrategy = Literal["feedback", "resampling"]
EmpiricalDecision = Literal["accepted", "rejected", "alternative"]
AssessmentState = Literal["assessed", "evaluator_failed", "operational_failed", "deferred"]

_CONFIGURATION_CAUSES = frozenset({
    "learned_configuration", "missing_scientific_knowledge",
    "incorrect_scientific_rule", "incorrect_task_binding",
})
_PROTECTED_KNOWLEDGE = frozenset({
    KnowledgeStatus.EXPLICITLY_PROVIDED,
    KnowledgeStatus.HUMAN_CONFIRMED,
    KnowledgeStatus.EXPERIMENTALLY_SUPPORTED,
})


class _ScientificModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class ScientificAssessmentCoverage(_ScientificModel):
    task_states: dict[str, AssessmentState]
    assessed_requirements: dict[str, tuple[str, ...]]

    @model_validator(mode="after")
    def requirement_scope(self) -> ScientificAssessmentCoverage:
        if self.assessed_requirements.keys() != self.assessed_tasks:
            raise ValueError("assessed requirement lists must match the tasks with completed scientific review")
        if any(not task.strip() for task in self.task_states) or any(
            not requirements or any(not item.strip() for item in requirements) or len(requirements) != len(set(requirements))
            for requirements in self.assessed_requirements.values()
        ):
            raise ValueError("scientific assessment coverage needs distinct, nonempty task and requirement identifiers")
        return self

    @property
    def assessed_tasks(self) -> set[str]:
        return {task for task, status in self.task_states.items() if status == "assessed"}

    @property
    def is_complete(self) -> bool:
        return bool(self.task_states) and self.assessed_tasks == self.task_states.keys()


class ScientificOutcomeVector(_ScientificModel):
    """Counts and denominators from matched independent development judgments."""

    scheduled_tasks: int = Field(gt=0, strict=True)
    target_slots: Count
    evaluated_tasks: Count
    scientifically_attained_tasks: Count
    accepted_unique_observations: Count
    correct_assertions: Count
    unsupported_assertions: Count
    consequential_errors: Count
    appropriate_abstentions: Count
    unnecessary_abstentions: Count
    technical_failures: Count
    model_calls: Count
    unassessed_assertions: Count = 0
    scientifically_complete_records: Count | None = None
    verified_derivations: Count | None = None
    useful_partial_observations: Count | None = None
    assessment_coverage: ScientificAssessmentCoverage | None = Field(default=None, exclude_if=lambda value: value is None)
    release_blocked_tasks: Count | None = Field(default=None, exclude_if=lambda value: value is None)
    provider_requests: Count | None = None
    total_reported_tokens: Count | None = None
    wall_seconds: float | None = Field(default=None, ge=0)
    human_minutes: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def valid_denominators(self) -> ScientificOutcomeVector:
        if not self.scientifically_attained_tasks <= self.evaluated_tasks <= self.scheduled_tasks:
            raise ValueError("scientifically attained tasks must be included in evaluated scheduled tasks")
        if self.accepted_unique_observations > self.target_slots:
            raise ValueError("accepted unique target observations cannot exceed scheduled target slots")
        if self.technical_failures > self.scheduled_tasks:
            raise ValueError("technical failures cannot exceed scheduled tasks")
        if self.release_blocked_tasks is not None and self.release_blocked_tasks > self.scheduled_tasks:
            raise ValueError("release-blocked tasks cannot exceed scheduled tasks")
        if self.assessment_coverage is not None:
            if (
                len(self.assessment_coverage.task_states) != self.scheduled_tasks
                or len(self.assessment_coverage.assessed_tasks) != self.evaluated_tasks
            ):
                raise ValueError("task assessment coverage does not match scheduled and evaluated denominators")
            if self.useful_partial_observations is None or (
                self.accepted_unique_observations + self.useful_partial_observations > self.target_slots
            ):
                raise ValueError("complete and useful partial observations require disjoint credit within frozen target slots")
        return self

    def scientific_cost(self, *, include_partial: bool = False) -> tuple[int | None, ...]:
        """Use lower-is-better coordinates without summing unlike units."""
        baseline = (
            -self.scientifically_attained_tasks, -self.accepted_unique_observations,
            -self.correct_assertions, -self.appropriate_abstentions,
            self.unnecessary_abstentions, self.technical_failures,
            -self.scientifically_complete_records if self.scientifically_complete_records is not None else None,
            -self.verified_derivations if self.verified_derivations is not None else None,
        )
        if include_partial:
            # Completing an existing partial leaves total progress unchanged and increases
            # the separate accepted-observation coordinate.
            partial = self.useful_partial_observations
            return (*baseline, -(self.accepted_unique_observations + partial) if partial is not None else None)
        return baseline

    def operational_cost(self) -> tuple[float | int | None, ...]:
        return (self.model_calls, self.provider_requests, self.total_reported_tokens, self.wall_seconds,
                self.human_minutes)


class ScientificFeedback(_ScientificModel):
    """A development diagnosis joined to its sealed scientific judgment."""

    feedback_id: str = Field(min_length=1, max_length=160)
    task_id: str = Field(min_length=1, max_length=160)
    requirement_id: str = Field(min_length=1, max_length=160)
    judgment_digest: Digest
    observed_failure: str = Field(min_length=1, max_length=2000)
    cause_class: Cause
    cause_confidence: Literal["established", "suspected", "unknown"]
    trace_refs: tuple[str, ...] = Field(default=(), max_length=20)
    evidence_refs: tuple[str, ...] = Field(default=(), max_length=40)
    suspected_cause: str | None = Field(default=None, max_length=2000)
    suggested_improvement: str | None = Field(default=None, max_length=2000)
    constraints_to_preserve: tuple[str, ...] = Field(default=(), max_length=20)
    adjudication_required: bool = False

    @property
    def eligible_for_revision(self) -> bool:
        return (
            self.cause_class in _CONFIGURATION_CAUSES
            and self.cause_confidence == "established"
            and bool(self.trace_refs)
            and all(item.strip() for item in self.trace_refs)
            and not self.adjudication_required
        )


def development_feedback_from_review(
    judgment: SealedJudgment, diagnosis: SealedDiagnosis,
) -> tuple[ScientificFeedback, ...]:
    """Bind post-judgment diagnosis to the corresponding sealed development case."""
    from hikari.evaluation.scientific_review import SealedDiagnosis, SealedJudgment
    from hikari.evaluation.study import canonical_digest

    judgment = SealedJudgment.model_validate_json(judgment.model_dump_json())
    diagnosis = SealedDiagnosis.model_validate_json(diagnosis.model_dump_json())
    if (
        diagnosis.judgment_digest != judgment.digest
        or diagnosis.context_digest != judgment.context_digest
        or diagnosis.case_digest != judgment.case_digest
        or diagnosis.submission_digest != judgment.submission_digest
    ):
        raise ValueError("scientific diagnosis does not match the sealed judgment")
    if judgment.state != "completed" or diagnosis.state != "completed":
        return ()
    requirements = {item.requirement_id for item in judgment.requirements}
    if any(item.requirement_id not in requirements for item in diagnosis.feedback):
        raise ValueError("scientific diagnosis refers to requirements outside the sealed judgment")
    return tuple(
        ScientificFeedback(
            feedback_id="feedback-" + canonical_digest((judgment.task_id, item.feedback_id))[:24],
            task_id=judgment.task_id,
            judgment_digest=judgment.digest,
            **item.model_dump(exclude={"feedback_id"}),
        )
        for item in diagnosis.feedback
    )


class ScientificDevelopmentReceipt(_ScientificModel):
    evaluator_digest: Digest
    authority_digest: Digest
    development_digest: Digest
    package_digest: Digest
    judgment_digests: dict[str, Digest]
    outcomes: ScientificOutcomeVector
    feedback: tuple[ScientificFeedback, ...] = Field(default=(), max_length=100)


class ScientificRefinementContract(_ScientificModel):
    evaluator_digest: Digest
    authority_digest: Digest
    development_digest: Digest
    task_ids: tuple[str, ...] = Field(min_length=1)
    target_slots: Count | None = None
    maximum_unsupported_assertions: Count = 0
    maximum_consequential_errors: Count = 0
    maximum_unassessed_assertions: Count = 0
    comparison_policy: Literal["legacy", "coverage_matched"] = Field(
        default="legacy", exclude_if=lambda value: value == "legacy",
    )
    assessment_roster: dict[str, tuple[str, ...]] | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def unique_case_ids(self) -> ScientificRefinementContract:
        if any(not item.strip() for item in self.task_ids) or len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("frozen development task IDs must be distinct and nonempty")
        if self.assessment_roster is not None and (
            self.assessment_roster.keys() != set(self.task_ids) or any(
                not items or len(items) != len(set(items)) or any(not item.strip() for item in items)
                for items in self.assessment_roster.values()
            )
        ):
            raise ValueError("frozen assessment roster needs distinct and nonempty requirements for each task")
        return self

    def validate_receipt(
        self,
        receipt: ScientificDevelopmentReceipt | None,
        *,
        package_digest: str,
        task_ids: tuple[str, ...],
    ) -> ScientificDevelopmentReceipt:
        if receipt is None:
            raise ValueError("scientific refinement requires a development judgment receipt")
        if (receipt.evaluator_digest, receipt.authority_digest, receipt.development_digest) != (
            self.evaluator_digest, self.authority_digest, self.development_digest,
        ):
            raise ValueError("scientific judgment does not match the frozen evaluator, authority, and development inputs")
        allowed = set(self.task_ids)
        if (len(task_ids) != len(allowed) or set(task_ids) != allowed or receipt.package_digest != package_digest
                or receipt.outcomes.scheduled_tasks != len(allowed)
                or (self.target_slots is not None and self.target_slots != receipt.outcomes.target_slots)):
            raise ValueError("scientific judgment does not match the frozen development roster and candidate")
        if (not receipt.judgment_digests.keys() <= allowed
                or len(receipt.judgment_digests) != receipt.outcomes.evaluated_tasks):
            raise ValueError("sealed judgments do not account for the evaluated frozen development tasks")
        if self.comparison_policy == "coverage_matched":
            coverage = receipt.outcomes.assessment_coverage
            if (coverage is None or coverage.task_states.keys() != allowed
                    or coverage.assessed_tasks != receipt.judgment_digests.keys()):
                raise ValueError("coverage-matched refinement requires explicit coverage bound to the sealed development tasks")
            if self.assessment_roster is not None and any(
                not set(requirements) <= set(self.assessment_roster[task])
                for task, requirements in coverage.assessed_requirements.items()
            ):
                raise ValueError("scientific review coverage includes requirements outside the frozen assessment roster")
        feedback_ids = {item.feedback_id for item in receipt.feedback}
        if len(feedback_ids) != len(receipt.feedback) or any(
            receipt.judgment_digests.get(item.task_id) != item.judgment_digest for item in receipt.feedback
        ):
            raise ValueError("feedback must cite a sealed judgment in the frozen development partition")
        return receipt

    def assess(
        self, incumbent: ScientificOutcomeVector, proposal: ScientificOutcomeVector,
    ) -> tuple[EmpiricalDecision, str]:
        if (incumbent.target_slots, incumbent.scheduled_tasks) != (proposal.target_slots, proposal.scheduled_tasks):
            return "rejected", "The candidate changed the frozen target-slot denominator."
        coverage_matched = self.comparison_policy == "coverage_matched"
        if not coverage_matched and proposal.evaluated_tasks + proposal.technical_failures < proposal.scheduled_tasks:
            return "rejected", "Some scheduled development tasks have neither a judgment nor a technical failure."
        if not self.admissible(proposal):
            return "rejected", "The candidate exceeded a frozen scientific integrity limit."
        if (
            proposal.unsupported_assertions > incumbent.unsupported_assertions
            or proposal.consequential_errors > incumbent.consequential_errors
            or (not coverage_matched and proposal.unassessed_assertions > incumbent.unassessed_assertions)
        ):
            return "rejected", "The candidate increased unsupported, consequentially incorrect, or unassessed output."
        if coverage_matched and not self._comparable(incumbent, proposal):
            return "alternative", "Independent assessment coverage is incomplete or incomparable; empirical superiority is unresolved."
        if not self.admissible(incumbent):
            return "accepted", "The candidate restored scientific admissibility within the frozen limits."

        prior = incumbent.scientific_cost(include_partial=coverage_matched)
        revised = proposal.scientific_cost(include_partial=coverage_matched)
        if pareto_dominates(revised, prior):
            return "accepted", "The candidate improved at least one scientific endpoint without degrading the others."
        if pareto_dominates(prior, revised):
            return "rejected", "The incumbent dominated the candidate on the scientific endpoints."
        if prior != revised:
            return "alternative", "The candidate presented an unresolved scientific tradeoff."

        prior_cost, revised_cost = incumbent.operational_cost(), proposal.operational_cost()
        if pareto_dominates(revised_cost, prior_cost):
            return "accepted", "Scientific endpoints were equal and the candidate reduced observed resource use."
        if pareto_dominates(prior_cost, revised_cost):
            return "rejected", "Scientific endpoints were equal and the incumbent used fewer observed resources."
        return "alternative", "The candidates were indistinguishable or traded off observed resource metrics."

    def admissible(self, outcomes: ScientificOutcomeVector) -> bool:
        """Check scientific integrity limits for the selected experimental comparison policy."""
        return (
            outcomes.unsupported_assertions <= self.maximum_unsupported_assertions
            and outcomes.consequential_errors <= self.maximum_consequential_errors
            and (self.comparison_policy == "coverage_matched" or outcomes.unassessed_assertions <= self.maximum_unassessed_assertions)
        )

    def release_eligible(self, outcomes: ScientificOutcomeVector) -> bool:
        """Check review prerequisites for release, independently of experimental admissibility."""
        coverage = outcomes.assessment_coverage
        return (
            coverage is not None and self._full_coverage(coverage)
            and outcomes.scientifically_attained_tasks == outcomes.scheduled_tasks
            and outcomes.release_blocked_tasks == 0 and outcomes.technical_failures == 0
            and outcomes.unassessed_assertions == outcomes.unsupported_assertions == outcomes.consequential_errors == 0
        )

    def _full_coverage(self, coverage: ScientificAssessmentCoverage) -> bool:
        return (
            coverage.is_complete and coverage.task_states.keys() == set(self.task_ids)
            and (self.assessment_roster is None or all(
                set(requirements) == set(self.assessment_roster[task])
                for task, requirements in coverage.assessed_requirements.items()
            ))
        )

    def _comparable(self, incumbent: ScientificOutcomeVector, proposal: ScientificOutcomeVector) -> bool:
        before, after = incumbent.assessment_coverage, proposal.assessment_coverage
        return (
            before is not None and after is not None and self._full_coverage(before) and self._full_coverage(after)
            and incumbent.unassessed_assertions == proposal.unassessed_assertions == 0
            and all(set(requirements) == set(after.assessed_requirements[task])
                    for task, requirements in before.assessed_requirements.items())
        )


def preserve_scientific_safeguards(parent: ProjectPackage, candidate: ProjectPackage) -> None:
    """Permit configuration search within the investigator's existing authority."""
    changes = set(compare_packages(parent, candidate).changed_sections)
    if not changes - {"package_version", "name"}:
        raise ValueError("no persistent scientific configuration component changed")
    immutable = {
        "scientific_formulas", "output_schema", "project_invariants",
        "extensions", "coverage_objective",
    }
    if protected := changes & immutable:
        raise ValueError(f"scientific refinement cannot rewrite frozen package authority: {sorted(protected)}")
    if "scientific_validation" in parent.required_capabilities and "scientific_validation" not in candidate.required_capabilities:
        raise ValueError("scientific refinement cannot remove scientific validation")
    if set(parent.demonstration_ids) != set(candidate.demonstration_ids):
        raise ValueError("scientific refinement cannot change historical demonstration exposure")
    original_knowledge = {item.rule_id: item for item in parent.knowledge_rules
                          if item.status in _PROTECTED_KNOWLEDGE}
    proposed_knowledge = {item.rule_id: item for item in candidate.knowledge_rules
                          if item.status in _PROTECTED_KNOWLEDGE}
    if original_knowledge != proposed_knowledge:
        raise ValueError("scientific refinement cannot create, remove, or change authoritative knowledge")

    current_requirements = {item.requirement_id: item for item in parent.conditional_requirements
                            if item.status in _PROTECTED_KNOWLEDGE}
    candidate_requirements = {item.requirement_id: item for item in candidate.conditional_requirements
                              if item.status in _PROTECTED_KNOWLEDGE}
    if current_requirements != candidate_requirements:
        raise ValueError("scientific refinement cannot rewrite authoritative conditional requirements")
    if any(
        item.confirmed_by is not None and item not in candidate.induced_scientific_rules
        for item in parent.induced_scientific_rules
    ):
        raise ValueError("scientific refinement cannot discard a confirmed method")
    confirmed = {item.rule_id for item in parent.induced_scientific_rules if item.confirmed_by is not None}
    if any(binding.rule_id in confirmed and binding not in candidate.formula_bindings for binding in parent.formula_bindings):
        raise ValueError("scientific refinement cannot revise a confirmed formula binding")
    if not {item.rule_id for item in parent.formula_bindings} <= {item.rule_id for item in candidate.formula_bindings}:
        raise ValueError("scientific refinement cannot discard an existing formula pathway")
    _preserve_declarative_authority(parent, candidate)
    if (parent.collection_policy and parent.collection_policy.completion_rules
            and (candidate.collection_policy is None
                 or parent.collection_policy.completion_rules != candidate.collection_policy.completion_rules)):
        raise ValueError("scientific refinement cannot rewrite frozen row-completion requirements")

    original_tools = {tool for agent in parent.agents for tool in agent.allowed_tools}
    if {tool for agent in candidate.agents for tool in agent.allowed_tools} - original_tools or (
        any(agent.delegation_allowed for agent in candidate.agents)
        and not any(agent.delegation_allowed for agent in parent.agents)
    ):
        raise ValueError("scientific refinement cannot expand external permissions")
    _preserve_validation(parent.validation_policy, candidate.validation_policy)


def _preserve_declarative_authority(parent: ProjectPackage, candidate: ProjectPackage) -> None:
    existing = {rule.rule_id: rule for rule in parent.declarative_rules}
    proposed = {rule.rule_id: rule for rule in candidate.declarative_rules}
    previous_provisional = {item.rule_id for item in parent.induced_scientific_rules
                            if item.consumer == "declarative_rule" and item.confirmed_by is None}
    if any(proposed.get(rule_id) != rule for rule_id, rule in existing.items()
           if rule_id not in previous_provisional):
        raise ValueError("scientific refinement cannot alter an existing authoritative declarative rule")

    learned_origins = {"experimental_refinement", "model_generated_hypothesis", "model_prior_hypothesis"}
    revision_provenance = {item.rule_id for item in candidate.induced_scientific_rules
                           if item.consumer == "declarative_rule" and item.confirmed_by is None
                           and item.origin in learned_origins}
    if any(existing.get(rule_id) != rule and rule_id not in revision_provenance
           for rule_id, rule in proposed.items()):
        raise ValueError("new or revised declarative rules require provisional ledger provenance")


def _preserve_validation(
    parent: ScientificValidationPolicy | None,
    candidate: ScientificValidationPolicy | None,
) -> None:
    implicit = ScientificValidationPolicy(policy_id="default-validation", version="1.0.0")
    before, after = parent or implicit, candidate or implicit
    before_constraints = {item.constraint_id: item for item in before.constraints
                          if item.status is ConstraintStatus.AUTHORITATIVE}
    after_constraints = {item.constraint_id: item for item in after.constraints
                         if item.status is ConstraintStatus.AUTHORITATIVE}
    quotes = {item.attribute_id: item for item in after.quote_requirements}
    if (
        before.require_evidence and not after.require_evidence
        or before.semantic_validation_required and not after.semantic_validation_required
        or after.minimum_evidence_fragments < before.minimum_evidence_fragments
        or after.minimum_independent_sources < before.minimum_independent_sources
        or before_constraints != after_constraints
        or any(item not in after.applicability_requirements for item in before.applicability_requirements)
        or any(item.attribute_id not in quotes or (
            item.require_literal_value and not quotes[item.attribute_id].require_literal_value
        ) for item in before.quote_requirements)
    ):
        raise ValueError("scientific refinement cannot relax validation or rewrite authoritative constraints")
