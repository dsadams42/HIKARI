"""Converge demonstration, objective, and hybrid onboarding on one package model."""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import BaseModel, ConfigDict

from hikari.adaptation.induced_rules import InductionSources, UNRESOLVED_METHOD_ALTERNATIVE
from hikari.adaptation.ledger import (
    KnowledgeAssertion,
    KnowledgeLedger,
    KnowledgeOrigin,
    KnowledgeRevision,
)
from hikari.adaptation.research_policies import ResearchPolicyProposal
from hikari.adaptation.single_pass import (
    AdaptationReport,
    SinglePassAdapter,
)
from hikari.coverage.models import CoverageObjective
from hikari.demonstrations.coverage import SCOPE_KEY
from hikari.demonstrations.models import DemonstrationCollection
from hikari.initialization.formulation import (
    FormulationReport,
    ProjectFormulationService,
)
from hikari.initialization.brief import link_task_brief, task_brief_context, validate_task_brief
from hikari.initialization.elicitation_models import ScientificTaskBrief
from hikari.initialization.models import (
    ClarificationResponse,
    OnboardingMode,
    ProjectInitializationRequest,
)
from hikari.projects.loader import package_digest
from hikari.projects.models import (
    CapabilityGap,
    KnowledgeRule,
    KnowledgeStatus,
    ProjectPackage,
    UnresolvedKnowledge,
)
from hikari.validation.models import ConstraintStatus


class InitializationOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    mode: OnboardingMode
    package: ProjectPackage
    ledger: KnowledgeLedger
    formulation_report: FormulationReport | None = None
    adaptation_report: AdaptationReport | None = None
    parent_package_digest: str | None = None


class ProjectInitializationService:
    def __init__(
        self,
        *,
        formulation_service: ProjectFormulationService | None = None,
        demonstration_adapter: SinglePassAdapter | None = None,
    ) -> None:
        self.formulation_service = formulation_service
        self.demonstration_adapter = demonstration_adapter

    def confirm_induced_rule(
        self, outcome: InitializationOutcome, rule_id: str, *, actor: str, rationale: str,
    ) -> InitializationOutcome:
        """Record a targeted scientific decision in a new immutable candidate."""
        return self.review_induced_rule(outcome, rule_id, actor=actor, rationale=rationale, confirm=True)

    def withhold_induced_rule(
        self, outcome: InitializationOutcome, rule_id: str, *, actor: str, rationale: str,
    ) -> InitializationOutcome:
        """Keep a disputed method in the ledger and remove its executable authority."""
        return self.review_induced_rule(outcome, rule_id, actor=actor, rationale=rationale, confirm=False)

    def review_induced_rule(
        self, outcome: InitializationOutcome, rule_id: str, *, actor: str, rationale: str, confirm: bool,
    ) -> InitializationOutcome:
        package = outcome.package
        record = next((item for item in package.induced_scientific_rules if item.rule_id == rule_id), None)
        if record is None or (confirm and record.confirmed_by is not None):
            raise ValueError("Select an eligible induced rule from the current candidate.")
        if not actor.strip() or not rationale.strip():
            raise ValueError("Scientific confirmation requires a reviewer and a rationale.")
        version = _next_version(package.package_version)
        parent = package_digest(package)
        confirmed = record.model_copy(update={"confirmed_by": actor.strip(), "confirmation_rationale": rationale.strip()})
        status = KnowledgeStatus.HUMAN_CONFIRMED if confirm else KnowledgeStatus.UNRESOLVED
        assertions = tuple(
            item.model_copy(update={
                "status": status, "confirmation_required": not confirm, "authoritative": confirm,
                "scope": {
                    **item.scope,
                    "scientific_review": {"actor": actor.strip(), "rationale": rationale.strip(), "confirmed": confirm},
                },
                "project_package_versions": (*item.project_package_versions, version),
                "revision_history": (*item.revision_history, KnowledgeRevision(
                    revision=len(item.revision_history) + 1, description=rationale.strip(),
                    status=status, project_package_version=version,
                )),
            }) if item.assertion_id == record.assertion_id else item
            for item in outcome.ledger.assertions
        )
        policy = package.validation_policy
        if record.consumer == "validation_constraint" and policy is not None:
            policy = policy.model_copy(update={"constraints": tuple(
                item.model_copy(update={"status": ConstraintStatus.AUTHORITATIVE})
                if item.constraint_id == rule_id else item for item in policy.constraints
                if confirm or item.constraint_id != rule_id
            )})
        declaration = {}
        if not confirm:
            declaration = {
                "unresolved": (*package.unresolved, UnresolvedKnowledge(
                    issue_id=f"withheld-{record.assertion_id}", question=record.description,
                    competing_hypotheses=record.alternative_interpretations or (UNRESOLVED_METHOD_ALTERNATIVE,),
                    requested_evidence=rationale.strip(),
                )),
                "capability_gaps": (*package.capability_gaps, CapabilityGap(
                    capability_id="unsupported-scientific-rule", requirement=record.description,
                    reason=rationale.strip(), known_capability=False,
                )),
                "formula_bindings": tuple(
                    item for item in package.formula_bindings
                    if record.consumer != "scientific_formula" or item.rule_id != rule_id
                ),
                "declarative_rules": tuple(
                    item for item in package.declarative_rules
                    if record.consumer != "declarative_rule" or item.rule_id != rule_id
                ),
            }
        revised = ProjectPackage.model_validate({
            **package.model_dump(),
            **declaration,
            "package_version": version,
            "induced_scientific_rules": tuple(
                confirmed if item == record else item for item in package.induced_scientific_rules
                if confirm or item != record
            ),
            "knowledge_rules": tuple(
                item.model_copy(update={"status": status, "notes": (*item.notes, rationale.strip())})
                if item.rule_id == record.assertion_id else item for item in package.knowledge_rules
            ),
            "conditional_requirements": tuple(
                item.model_copy(update={"status": status, "executable_rule_id": rule_id if confirm else None})
                if item.executable_rule_id == rule_id else item
                for item in package.conditional_requirements
            ),
            "validation_policy": policy,
        })
        if confirm and "induction_design_review" in package.extensions:
            from hikari.initialization.design_review import REVIEW_KEY, review_binding

            review = package.extensions[REVIEW_KEY]
            if (isinstance(review, dict) and review.get("status") == "ready_for_scientist"
                    and review.get("reviewed_package_digest") == review_binding(package)):
                authority = {"rule_id": rule_id, "actor": actor.strip(), "rationale": rationale.strip(),
                             "parent_package_digest": parent}
                revised = revised.model_copy(update={"extensions": {**revised.extensions, REVIEW_KEY: {
                    **review,
                    "model_reviewed_package_digest": review.get("model_reviewed_package_digest", review_binding(package)),
                    "reviewed_package_digest": review_binding(revised),
                    "scientist_confirmations": [*review.get("scientist_confirmations", ()), authority],
                }}})
        return outcome.model_copy(update={
            "package": revised, "parent_package_digest": parent,
            "ledger": outcome.ledger.model_copy(update={"assertions": assertions}),
        })

    def initialize(
        self,
        request: ProjectInitializationRequest,
        *,
        collection: DemonstrationCollection | None = None,
        supporting_materials: tuple[dict[str, Any], ...] = (),
        scientific_task_brief: ScientificTaskBrief | None = None,
        induction_sources: InductionSources | None = None,
    ) -> InitializationOutcome:
        if scientific_task_brief is not None:
            validate_task_brief(scientific_task_brief, request.project_id)
        context = task_brief_context(scientific_task_brief) if scientific_task_brief else None
        outcome = self._initialize(request, collection, supporting_materials, context, induction_sources)
        return link_task_brief(outcome, scientific_task_brief) if scientific_task_brief else outcome

    def _initialize(
        self, request: ProjectInitializationRequest, collection: DemonstrationCollection | None,
        supporting_materials: tuple[dict[str, Any], ...], context: dict[str, Any] | None,
        induction_sources: InductionSources | None,
    ) -> InitializationOutcome:
        if request.mode is OnboardingMode.DEMONSTRATION_DRIVEN:
            adaptation = self._adapt(request, collection, context, supporting_materials, induction_sources)
            return InitializationOutcome(
                mode=request.mode,
                package=adaptation.package,
                ledger=adaptation.ledger,
                adaptation_report=adaptation.report,
            )
        if self.formulation_service is None:
            raise ValueError("objective-driven initialization requires a formulation service")
        formulation = self.formulation_service.formulate(
            request, supporting_materials=supporting_materials, scientific_task_brief=context,
            induction_sources=induction_sources,
        )
        if request.mode is OnboardingMode.OBJECTIVE_DRIVEN or collection is None:
            return InitializationOutcome(
                mode=request.mode,
                package=formulation.package,
                ledger=formulation.ledger,
                formulation_report=formulation.report,
            )
        adaptation = self._adapt(request, collection, context, supporting_materials, induction_sources)
        package, ledger = _hybrid_package(
            formulation.package,
            formulation.ledger,
            adaptation.package,
            adaptation.ledger,
        )
        return InitializationOutcome(
            mode=request.mode,
            package=package,
            ledger=ledger,
            formulation_report=formulation.report,
            adaptation_report=adaptation.report,
        )

    def revise_with_clarifications(
        self,
        outcome: InitializationOutcome,
        responses: tuple[ClarificationResponse, ...],
    ) -> InitializationOutcome:
        if outcome.formulation_report is None:
            raise ValueError("clarification revision requires a formulation report")
        if not responses:
            raise ValueError("at least one clarification response is required")
        questions = {
            item.question_id: item
            for item in outcome.formulation_report.clarification_questions
        }
        unknown = sorted(
            {item.question_id for item in responses} - set(questions)
        )
        if unknown:
            raise ValueError("unknown clarification question: " + ", ".join(unknown))
        if len({item.question_id for item in responses}) != len(responses):
            raise ValueError("clarification question responses must be unique")
        parent_digest = package_digest(outcome.package)
        response_ids = {item.question_id for item in responses}
        assertions = list(outcome.ledger.assertions)
        rules = list(outcome.package.knowledge_rules)
        for response in responses:
            question = questions[response.question_id]
            assertion_id = _clarification_assertion_id(response.question_id)
            assertion = KnowledgeAssertion(
                assertion_id=assertion_id,
                description=response.response,
                category="scientific-clarification",
                scope={"question_id": response.question_id},
                alternative_interpretations=question.candidate_interpretations,
                origin=KnowledgeOrigin.EXPLICIT_USER_REQUIREMENT,
                status=KnowledgeStatus.HUMAN_CONFIRMED,
                confirmation_required=False,
                authoritative=True,
                project_package_versions=(_next_version(outcome.package.package_version),),
            )
            assertions.append(assertion)
            rules.append(
                KnowledgeRule(
                    rule_id=assertion_id,
                    category=assertion.category,
                    statement=assertion.description,
                    status=KnowledgeStatus.HUMAN_CONFIRMED,
                    notes=(f"Clarifies {response.question_id}.",),
                )
            )
        remaining_questions = tuple(
            item
            for item in outcome.formulation_report.clarification_questions
            if item.question_id not in response_ids
        )
        remaining_unresolved = tuple(
            item
            for item in outcome.package.unresolved
            if item.issue_id not in response_ids
        )
        extensions = dict(outcome.package.extensions)
        initialization = dict(extensions.get("initialization", {}))
        previous_responses = list(initialization.get("clarification_responses", []))
        previous_responses.extend(
            item.model_dump(mode="json") for item in responses
        )
        initialization["clarification_responses"] = previous_responses
        extensions["initialization"] = initialization
        extensions["blocking_unresolved_issue_ids"] = [
            item
            for item in extensions.get("blocking_unresolved_issue_ids", [])
            if item not in response_ids
        ]
        extensions["parent_package_digest"] = parent_digest
        revised_package = outcome.package.model_copy(
            update={
                "package_version": _next_version(outcome.package.package_version),
                "knowledge_rules": tuple(rules),
                "unresolved": remaining_unresolved,
                "project_invariants": tuple(
                    dict.fromkeys(
                        (*outcome.package.project_invariants, *(item.assertion_id for item in assertions if item.authoritative))
                    )
                ),
                "knowledge_ledger_refs": tuple(item.assertion_id for item in assertions),
                "extensions": extensions,
            }
        )
        revised_ledger = KnowledgeLedger(
            ledger_version="0.2.0",
            project_id=outcome.ledger.project_id,
            assertions=tuple(assertions),
        )
        required_questions = tuple(
            item for item in remaining_questions if item.required_before_safe_execution
        )
        revised_report = outcome.formulation_report.model_copy(
            update={
                "clarification_questions": remaining_questions,
                "unresolved_requirements": tuple(
                    item.question for item in remaining_unresolved
                ),
                "safe_for_supervised_pilot": (
                    not outcome.formulation_report.capability_gaps
                    and all(
                        item.conservative_provisional_policy
                        for item in required_questions
                    )
                ),
                "clarification_required_before_authoritative_use": bool(
                    remaining_questions
                ),
            }
        )
        return outcome.model_copy(
            update={
                "package": revised_package,
                "ledger": revised_ledger,
                "formulation_report": revised_report,
                "parent_package_digest": parent_digest,
            }
        )

    def _adapt(
        self,
        request: ProjectInitializationRequest,
        collection: DemonstrationCollection | None,
        scientific_task_brief: dict[str, Any] | None = None,
        supporting_materials: tuple[dict[str, Any], ...] = (),
        induction_sources: InductionSources | None = None,
    ):  # type: ignore[no-untyped-def]
        if self.demonstration_adapter is None:
            raise ValueError("demonstration-driven initialization requires an adapter")
        if collection is None:
            raise ValueError("demonstration-driven initialization requires a collection")
        if request.demonstration_collection_id != collection.collection_id:
            raise ValueError("initialization request does not reference the supplied collection")
        return self.demonstration_adapter.adapt(
            collection, project_name=request.project_name, scientific_task_brief=scientific_task_brief,
            supporting_materials=supporting_materials, induction_sources=induction_sources,
            confirmed_task_variables=request.confirmed_task_variables,
        )


def _hybrid_package(
    formulation: ProjectPackage,
    formulation_ledger: KnowledgeLedger,
    adaptation: ProjectPackage,
    adaptation_ledger: KnowledgeLedger,
) -> tuple[ProjectPackage, KnowledgeLedger]:
    assertions = _unique_by(
        (*formulation_ledger.assertions, *adaptation_ledger.assertions),
        "assertion_id",
    )
    rules = _unique_by(
        (*formulation.knowledge_rules, *adaptation.knowledge_rules), "rule_id"
    )
    variables = _unique_by(
        (*adaptation.task_variables, *formulation.task_variables), "input_path"
    )
    conditionals = _unique_by(
        (*adaptation.conditional_requirements, *formulation.conditional_requirements),
        "requirement_id",
    )
    unresolved = _unique_by(
        (*formulation.unresolved, *adaptation.unresolved), "issue_id"
    )
    gaps = _unique_by(
        (*formulation.capability_gaps, *adaptation.capability_gaps), "capability_id"
    )
    required = tuple(
        dict.fromkeys(
            (*formulation.required_capabilities, *adaptation.required_capabilities)
        )
    )
    extensions = dict(formulation.extensions)
    if SCOPE_KEY in adaptation.extensions:
        extensions[SCOPE_KEY] = adaptation.extensions[SCOPE_KEY]
    initialization = dict(extensions.get("initialization", {}))
    initialization.update(
        {
            "mode": OnboardingMode.HYBRID.value,
            "formulation_package_digest": package_digest(formulation),
            "adaptation_package_digest": package_digest(adaptation),
        }
    )
    extensions["initialization"] = initialization
    required_fields = tuple(adaptation.output_schema.get("required", ()))
    historical_fields = set(adaptation.output_schema.get("properties", {}))
    methods = {item.rule_id: item for item in adaptation.declarative_rules}
    records = {item.rule_id: item for item in adaptation.induced_scientific_rules}
    checks = {
        item.constraint_id: item for item in adaptation.validation_policy.constraints
    } if adaptation.validation_policy else {}
    formulation_checks = {
        item.constraint_id: item for item in formulation.validation_policy.constraints
    } if formulation.validation_policy else {}
    formulation_rules = {item.rule_id: item for item in formulation.declarative_rules}
    for record in formulation.induced_scientific_rules:
        rule = formulation_rules.get(record.rule_id)
        check = formulation_checks.get(record.rule_id)
        attributes = (
            {rule.output_attribute_id, *rule.input_attribute_ids} if rule
            else {check.attribute_id} if check else set()
        )
        same = (
            rule == methods.get(record.rule_id) if rule else check == checks.get(record.rule_id)
        )
        output_conflict = rule and any(
            item.output_attribute_id == rule.output_attribute_id for item in methods.values()
        )
        if same:
            continue
        if record.rule_id in records or output_conflict or not attributes <= historical_fields:
            reason = "The proposed method conflicts with the demonstrated method or output fields."
            gaps += (CapabilityGap(
                capability_id="unsupported-scientific-rule", requirement=record.description,
                reason=reason, known_capability=False,
            ),)
            unresolved += (UnresolvedKnowledge(
                issue_id=f"unresolved-{record.assertion_id}", question=record.description,
                competing_hypotheses=record.alternative_interpretations or (UNRESOLVED_METHOD_ALTERNATIVE,),
                requested_evidence=reason,
            ),)
            continue
        records[record.rule_id] = record
        if rule:
            methods[rule.rule_id] = rule
        elif check:
            checks[check.constraint_id] = check
    validation_policy = formulation.validation_policy
    if adaptation.validation_policy and adaptation.validation_policy.quote_requirements:
        if validation_policy is not None:
            validation_policy = validation_policy.model_copy(update={
                "quote_requirements": adaptation.validation_policy.quote_requirements,
            })
        else:
            validation_policy = adaptation.validation_policy
    if validation_policy is not None and checks:
        validation_policy = validation_policy.model_copy(update={"constraints": tuple(checks.values())})
    quote_requirements = validation_policy.quote_requirements if validation_policy else ()
    alternatives = (
        (adaptation.coverage_objective and adaptation.coverage_objective.entity_evidence_alternatives)
        or (formulation.coverage_objective and formulation.coverage_objective.entity_evidence_alternatives)
        or ()
    )
    search_policy = adaptation.search_probe_policy or formulation.search_probe_policy
    location_policy = adaptation.location_resolution_policy or formulation.location_resolution_policy
    if quote_requirements or alternatives or search_policy or location_policy:
        ResearchPolicyProposal(
            rationale="Combined research policy for hybrid onboarding.",
            quote_requirements=quote_requirements,
            entity_evidence_alternatives=alternatives,
            search_probe_policy=search_policy,
            location_resolution_policy=location_policy,
        ).validate_attributes(adaptation.output_schema.get("properties", {}))
    package = ProjectPackage.model_validate(
        {
            **formulation.model_dump(),
            "package_version": "0.1.0-hybrid",
            "required_capabilities": required,
            "ontology": {
                **adaptation.ontology,
                "objective_formulation": formulation.ontology,
            },
            "output_schema": adaptation.output_schema,
            "knowledge_rules": rules,
            "unresolved": unresolved,
            "demonstration_ids": adaptation.demonstration_ids,
            "project_invariants": tuple(
                dict.fromkeys(
                    (*formulation.project_invariants, *adaptation.project_invariants)
                )
            ),
            "task_variables": variables,
            "conditional_requirements": conditionals,
            "knowledge_ledger_refs": tuple(item.assertion_id for item in assertions),
            "capability_gaps": gaps,
            "declarative_rules": tuple(methods.values()),
            "scientific_formulas": adaptation.scientific_formulas,
            "formula_bindings": adaptation.formula_bindings,
            "induced_scientific_rules": tuple(records.values()),
            "validation_policy": validation_policy,
            "search_probe_policy": search_policy,
            "location_resolution_policy": location_policy,
            "coverage_objective": CoverageObjective(
                required_attributes=required_fields if not alternatives else (),
                minimum_supported_observations=len(required_fields) if not alternatives else 0,
                entity_evidence_alternatives=alternatives,
                spatial_policy=(
                    (adaptation.coverage_objective.spatial_policy if adaptation.coverage_objective else None)
                    or (formulation.coverage_objective.spatial_policy if formulation.coverage_objective else None)
                ),
            ) if "coverage_assessment" in required else None,
            "extensions": extensions,
        }
    )
    ledger = KnowledgeLedger(
        ledger_version="0.2.0",
        project_id=package.project_id,
        assertions=assertions,
    )
    return package, ledger


def _unique_by(items: tuple[Any, ...], attribute: str) -> tuple[Any, ...]:
    unique: dict[str, Any] = {}
    for item in items:
        unique.setdefault(str(getattr(item, attribute)), item)
    return tuple(unique.values())


def _clarification_assertion_id(question_id: str) -> str:
    digest = hashlib.sha256(question_id.encode("utf-8")).hexdigest()[:10]
    return f"clarification-{question_id[:28].rstrip('-')}-{digest}"


def _next_version(version: str) -> str:
    base, separator, suffix = version.partition("-")
    major, minor, patch = (int(item) for item in base.split("."))
    return f"{major}.{minor}.{patch + 1}" + (f"-{suffix}" if separator else "")


__all__ = ["InitializationOutcome", "ProjectInitializationService"]
