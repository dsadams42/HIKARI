"""Link a reviewed intake brief to existing adaptation and package contracts."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

from hikari.adaptation.ledger import KnowledgeAssertion, KnowledgeOrigin, KnowledgeRevision
from hikari.adaptation.single_pass import _redact_text
from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, SYSTEM_WORKFLOW_STEPS, workflow_capability_order
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.coverage.models import CoverageObjective
from hikari.initialization.elicitation_models import ScientificTaskBrief
from hikari.initialization.workflow_feasibility import reconcile_unplanned_calculations
from hikari.projects.models import CapabilityGap, KnowledgeRule, KnowledgeStatus, ProjectPackage
from hikari.projects.output_design import OUTPUT_DESIGN_KEY

if TYPE_CHECKING:
    from hikari.initialization.service import InitializationOutcome


def validate_task_brief(brief: ScientificTaskBrief, project_id: str) -> None:
    if brief.intent.project_id != project_id:
        raise ValueError("The task brief belongs to a different project.")
    if brief.readiness != "ready_for_candidate" or any(
        item.stage == "before_candidate" and item.severity in {"blocking", "external_dependency"}
        for item in brief.unresolved
    ):
        raise ValueError("Resolve consequential issues and reassess the intake before building a candidate.")
    if brief.feasibility is None:
        raise ValueError("Run a current workflow feasibility check before building a candidate.")
    if brief.feasibility.verdict != "pilot_ready":
        raise ValueError("Resolve the workflow feasibility findings before building a compiled candidate.")
    if any(item.severity == "pilot_compatible" for item in brief.unresolved) and (
        not brief.pilot_assumptions_acknowledged
        or any(not item.provisional_assumption for item in brief.unresolved if item.severity == "pilot_compatible")
    ):
        raise ValueError("A scientist must acknowledge explicitly documented conservative pilot assumptions.")


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


def task_brief_context(brief: ScientificTaskBrief) -> dict[str, Any]:
    payload = brief.model_dump(mode="json")
    eligible = [resource for resource in brief.resources if resource.eligible_for_reasoning]
    payload["resources"] = [
        resource.model_dump(mode="json") for resource in eligible if resource.resource.roles
    ]
    payload["assessment"] = brief.assessment.transfer_view({resource.resource_id for resource in eligible})
    return _redact(payload)


def link_task_brief(outcome: InitializationOutcome, brief: ScientificTaskBrief) -> InitializationOutcome:
    package = outcome.package
    if brief.feasibility:
        package = reconcile_unplanned_calculations(package, brief.feasibility.proposal)
    discarded_capabilities = set(outcome.package.required_capabilities) - set(package.required_capabilities)
    design = brief.intent.output_design
    if design is not None and any(field.required is not None for field in design.fields):
        previous = package.coverage_objective or CoverageObjective()
        required = design.required_measurements(previous.required_attributes)
        optional = {field.name for field in design.fields if field.required is False}
        alternatives = tuple(
            tuple(field for field in group if field not in optional)
            for group in previous.entity_evidence_alternatives
        )
        coverage = previous.model_copy(update={
            "required_attributes": required,
            "minimum_supported_observations": min(len(required), previous.minimum_supported_observations),
            "entity_evidence_alternatives": () if () in alternatives else alternatives,
        })
        package = ProjectPackage.model_validate({
            **package.model_dump(), "coverage_objective": coverage,
            "required_capabilities": tuple(dict.fromkeys((*package.required_capabilities, "coverage_assessment"))),
        })
    digest = hashlib.sha256(brief.model_dump_json().encode()).hexdigest()
    brief_ref = f"{brief.session_id}:{brief.revision}:{digest}"
    intake_knowledge = [
        KnowledgeAssertion(
            assertion_id="convention-" + hashlib.sha256(
                f"{package.project_id}:{brief.project_conventions.version}:{item.convention_id}".encode()
            ).hexdigest()[:20],
            category="shared-scientific-convention", description=_redact_text(item.statement),
            origin=KnowledgeOrigin.EXPLICIT_USER_REQUIREMENT, status=KnowledgeStatus.HUMAN_CONFIRMED,
            scope={"convention_id": item.convention_id, "project_conventions_version": brief.project_conventions.version,
                   "actor": brief.project_conventions.confirmed_by},
            authoritative=True, confirmation_required=False, task_brief_refs=(brief_ref,),
            project_package_versions=(package.package_version,),
        ) for item in brief.project_conventions.rules
    ]
    grouped: dict[str, list] = {}
    for response in brief.responses:
        if response.disposition in {"confirm", "correct"}:
            grouped.setdefault(response.issue_id, []).append(response)
    for issue_id, history in grouped.items():
        item = history[-1]
        rule_id = "intake-" + hashlib.sha256(f"{brief.session_id}:{issue_id}".encode()).hexdigest()[:20]
        intake_knowledge.append(KnowledgeAssertion(
            assertion_id=rule_id, category="scientific-clarification",
            description=_redact_text(item.text), origin=KnowledgeOrigin.CLARIFICATION_RESPONSE,
            status=KnowledgeStatus.HUMAN_CONFIRMED, authoritative=True, confirmation_required=False,
            scope={"workflow_id": brief.intent.workflow_id, "question_id": issue_id, "actor": item.actor},
            supporting_context_artifact_ids=(item.resource_id,) if item.resource_id else (),
            revision_history=tuple(KnowledgeRevision(
                revision=index, description=_redact_text(response.text), status=KnowledgeStatus.HUMAN_CONFIRMED,
            ) for index, response in enumerate(history, 1)),
            project_package_versions=(package.package_version,), task_brief_refs=(brief_ref,),
        ))
    for item in brief.assessment.requirements:
        rule_id = "intake-" + hashlib.sha256(f"{brief.session_id}:requirement:{item.requirement_id}".encode()).hexdigest()[:20]
        intake_knowledge.append(KnowledgeAssertion(
            assertion_id=rule_id, category=item.knowledge_type, description=_redact_text(item.statement),
            origin={
                "resource_interpretation": KnowledgeOrigin.RESOURCE_INTERPRETATION,
                "demonstration_induction": KnowledgeOrigin.EVIDENCE_OUTPUT_INDUCTION,
                "objective": KnowledgeOrigin.EXPLICIT_SCIENTIFIC_OBJECTIVE,
                "model_proposal": KnowledgeOrigin.MODEL_GENERATED_HYPOTHESIS,
            }[item.origin],
            status=KnowledgeStatus.TENTATIVELY_INFERRED, scope={
                "workflow_id": brief.intent.workflow_id, "dimension": item.dimension.value,
                "scope": item.scope, "condition": _redact_text(item.condition) if item.condition else None,
            },
            supporting_context_artifact_ids=item.supporting_refs,
            project_package_versions=(package.package_version,), task_brief_refs=(brief_ref,),
        ))
    for issue in brief.unresolved:
        if issue.severity == "pilot_compatible" and issue.provisional_assumption:
            rule_id = "intake-" + hashlib.sha256(f"{brief.session_id}:pilot:{issue.issue_id}".encode()).hexdigest()[:20]
            intake_knowledge.append(KnowledgeAssertion(
                assertion_id=rule_id, category=issue.knowledge_type, description=_redact_text(issue.provisional_assumption),
                origin=KnowledgeOrigin.PROVISIONAL_PILOT_ASSUMPTION,
                status=KnowledgeStatus.TENTATIVELY_INFERRED, scope={"workflow_id": brief.intent.workflow_id},
                project_package_versions=(package.package_version,), task_brief_refs=(brief_ref,),
            ))
    assertions = (*outcome.ledger.assertions, *intake_knowledge)
    rules = (*package.knowledge_rules, *(KnowledgeRule(
        rule_id=item.assertion_id, category=item.category, statement=item.description, status=item.status,
    ) for item in intake_knowledge if item.authoritative))
    gaps = {item.capability_id: item for item in package.capability_gaps}
    requested = (
        ({item.step.capability_id for item in brief.feasibility.steps} - set(PRE_WORKFLOW_CAPABILITY_ORDER)
         if brief.feasibility else set(brief.assessment.operations)) - SYSTEM_WORKFLOW_STEPS
    )
    definitions = {item.capability_id: item for item in default_capability_registry().definitions()}
    for operation in sorted(requested - set(package.required_capabilities)):
        gaps.setdefault(operation, CapabilityGap(
            capability_id=operation,
            requirement="Operation identified in scientific intake.",
            reason="The generated package does not supply this operation as a compiled capability.",
            known_capability=operation in definitions,
        ))
    if brief.feasibility:
        for operation in sorted(set(package.required_capabilities) - set(workflow_capability_order())):
            gaps.setdefault(operation, CapabilityGap(
                capability_id=operation,
                requirement="Operation added during package generation.",
                reason="The generated package requires an operation without a supported execution path.",
                known_capability=operation in definitions,
            ))
        if brief.feasibility.proposal.evidence_mode == "local" and "information_discovery" in package.required_capabilities:
            gaps.setdefault("information_discovery", CapabilityGap(
                capability_id="information_discovery",
                requirement="Discovery added during package generation.",
                reason="The verified pilot uses supplied local evidence. Generate a package that preserves that route.",
                known_capability=True,
            ))
    operator_operations = {
        "scientific_audit": "inventory_audit", "acquisition_brief": "inventory_acquisition_brief",
        "harmonization_package": "boundary_release_comparison", "feasibility_assessment": "evidence_feasibility_assessment",
    }
    for deliverable in sorted(set(brief.assessment.deliverables) - {"observations", "evidence_bundle"}):
        capability_id = f"deliverable_{deliverable}"
        gaps.setdefault(capability_id, CapabilityGap(
            capability_id=capability_id, requirement=f"Produce the {deliverable} deliverable.",
            reason="The package executor exports observations. This deliverable needs an explicit operator tool or an execution adapter.",
            known_capability=deliverable in operator_operations,
        ))
    handoff_ids = requested | gaps.keys() | {
        operator_operations[deliverable] for deliverable in brief.assessment.deliverables
        if deliverable in operator_operations
    }
    handoffs = [
        {"capability_id": capability_id, "purpose": definitions[capability_id].purpose,
         "command": definitions[capability_id].supported_operations[0]}
        for capability_id in sorted(handoff_ids & definitions.keys())
        if (definitions[capability_id].status is CapabilityStatus.OPERATOR_ONLY
            or "operator_cli" in definitions[capability_id].execution_modes)
    ]
    extensions = {**package.extensions, "scientific_intent": {
        "session_id": brief.session_id, "revision": brief.revision, "brief_sha256": digest,
        "workflow_id": brief.intent.workflow_id, "deliverables": list(brief.assessment.deliverables),
        "project_conventions_version": brief.project_conventions.version,
        "acceptance_checks": [_redact_text(item) for item in brief.assessment.acceptance_checks],
        "completion_criteria": [_redact_text(item) for item in brief.assessment.completion_criteria],
        "evidence_modes": list(brief.evidence_access_defaults),
        **({"require_complete_rows": True} if brief.intent.require_complete_rows else {}),
        "pilot_only": any(item.requires_bounded_pilot for item in brief.unresolved),
        "blocking_before_pilot": [
            item.issue_id for item in brief.unresolved
            if item.stage == "before_pilot" and item.severity in {"blocking", "external_dependency"}
        ],
        "intake_capability_gaps": sorted(gaps),
        "operator_handoffs": handoffs,
        "feasibility_basis_sha256": brief.feasibility.basis_sha256 if brief.feasibility else None,
        "pre_induction_proposal": brief.feasibility.proposal.model_dump(mode="json") if brief.feasibility else None,
    }}
    if brief.intent.output_design:
        extensions[OUTPUT_DESIGN_KEY] = brief.intent.output_design.model_dump(mode="json")
    linked = ProjectPackage.model_validate({
        **package.model_dump(), "knowledge_rules": rules, "extensions": extensions,
        "capability_gaps": tuple(gaps.values()),
        "knowledge_ledger_refs": tuple(dict.fromkeys((*package.knowledge_ledger_refs, *(item.assertion_id for item in assertions)))),
    })
    return outcome.model_copy(update={
        "package": linked, "ledger": outcome.ledger.model_copy(update={"assertions": assertions}),
        "formulation_report": outcome.formulation_report.model_copy(update={
            "required_capabilities": tuple(
                item for item in outcome.formulation_report.required_capabilities
                if item not in discarded_capabilities
            ),
            "capability_gaps": tuple(gaps.values()),
            "executable_with_current_capabilities": not gaps,
            "safe_for_supervised_pilot": outcome.formulation_report.safe_for_supervised_pilot and not gaps
                and not extensions["scientific_intent"]["blocking_before_pilot"],
        }) if outcome.formulation_report else None,
    })
