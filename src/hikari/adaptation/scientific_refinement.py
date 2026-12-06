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
        return self

    def scientific_cost(self) -> tuple[int | None, ...]:
        """Use lower-is-better coordinates without summing unlike units."""
        return (
            -self.scientifically_attained_tasks, -self.accepted_unique_observations,
            -self.correct_assertions, -self.appropriate_abstentions,
            self.unnecessary_abstentions, self.technical_failures,
            -self.scientifically_complete_records if self.scientifically_complete_records is not None else None,
            -self.verified_derivations if self.verified_derivations is not None else None,
        )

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

    @model_validator(mode="after")
    def unique_case_ids(self) -> ScientificRefinementContract:
        if any(not item.strip() for item in self.task_ids) or len(set(self.task_ids)) != len(self.task_ids):
            raise ValueError("frozen development task IDs must be distinct and nonempty")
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
        feedback_ids = {item.feedback_id for item in receipt.feedback}
        if len(feedback_ids) != len(receipt.feedback) or any(
            receipt.judgment_digests.get(item.task_id) != item.judgment_digest for item in receipt.feedback
        ):
            raise ValueError("feedback must cite a sealed judgment in the frozen development partition")
        return receipt

    def assess(
        self, incumbent: ScientificOutcomeVector, proposal: ScientificOutcomeVector,
    ) -> tuple[EmpiricalDecision, str]:
        if incumbent.target_slots != proposal.target_slots:
            return "rejected", "The candidate changed the frozen target-slot denominator."
        if proposal.evaluated_tasks + proposal.technical_failures < proposal.scheduled_tasks:
            return "rejected", "Some scheduled development tasks have neither a judgment nor a technical failure."
        if not self.admissible(proposal):
            return "rejected", "The candidate exceeded a frozen scientific integrity limit."
        if (
            proposal.unsupported_assertions > incumbent.unsupported_assertions
            or proposal.consequential_errors > incumbent.consequential_errors
            or proposal.unassessed_assertions > incumbent.unassessed_assertions
        ):
            return "rejected", "The candidate increased unsupported, consequentially incorrect, or unassessed output."
        if not self.admissible(incumbent):
            return "accepted", "The candidate restored scientific admissibility within the frozen limits."

        prior, revised = incumbent.scientific_cost(), proposal.scientific_cost()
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
        return (
            outcomes.unsupported_assertions <= self.maximum_unsupported_assertions
            and outcomes.consequential_errors <= self.maximum_consequential_errors
            and outcomes.unassessed_assertions <= self.maximum_unassessed_assertions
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
