"""Verify a proposed pilot across real workflow and operator interfaces."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hikari.compiler.compiler import (
    PRE_WORKFLOW_CAPABILITY_ORDER, ProjectExecutionCompiler, selectable_workflow_capabilities, workflow_capability_order,
)
from hikari.compiler.conditions import evaluate_condition, matches_task_type, task_type_name
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import CapabilityDefinition, CapabilityRegistry, CapabilityStatus, default_capability_registry
from hikari.demonstrations.coverage import SCOPE_KEY, DemonstrationScope
from hikari.initialization.completion_review import review_completion_rules
from hikari.initialization.workflow_plan_models import (
    EvidenceRoute, FeasibilityFinding, FindingKind, ProposedStep, ProposedWorkflow, StepExecution,
    VerifiedStep, WorkflowFeasibilityReport,
)
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage

if TYPE_CHECKING:
    from hikari.initialization.elicitation_models import IntakeSession


_CALCULATION_STEPS = {"deterministic_transformation", "evidence_synthesis"}


@dataclass(frozen=True)
class ArtifactContract:
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    operator_inputs: tuple[str, ...] = ()


# Coarse artifact boundaries of the current runtime and existing CLI operators.
# Artifacts in operator_inputs can be furnished explicitly at pilot launch.
_CONTRACTS = {
    "task_binding": ArtifactContract(("task_parameters",), ("bound_task_parameters",)),
    "information_discovery": ArtifactContract((), ("source_candidates",)),
    "information_acquisition": ArtifactContract(("source_candidates",), ("source_documents",)),
    "document_parsing": ArtifactContract(("source_documents",), ("evidence_bundle",)),
    "task_planning": ArtifactContract((), ()),
    "language_identification": ArtifactContract(("evidence_bundle",), ("language_labels",)),
    "evidence_translation": ArtifactContract(("evidence_bundle", "language_labels"), ("evidence_bundle",)),
    "evidence_extraction": ArtifactContract(("evidence_bundle",), ("observations",)),
    "entity_resolution": ArtifactContract(("observations",), ("observations",)),
    "spatial_resolution": ArtifactContract(("observations",), ("observations",)),
    "deterministic_transformation": ArtifactContract(("observations",), ("observations",)),
    "evidence_synthesis": ArtifactContract(("observations",), ("observations",)),
    "scientific_validation": ArtifactContract(("observations",), ("observations",)),
    "geocoding": ArtifactContract(("observations",), ("observations", "location_candidates")),
    "spatial_coverage_planning": ArtifactContract(("observations",), ("coverage_assessment",)),
    "coverage_assessment": ArtifactContract(("observations",), ("coverage_assessment",)),
    "human_review": ArtifactContract(("observations",), ("reviewed_reference_run",)),
    "inventory_audit": ArtifactContract(
        ("inventory_snapshot", "audit_policy", "reviewed_reference_run"), ("scientific_audit",),
        ("inventory_snapshot", "audit_policy", "reviewed_reference_run"),
    ),
    "inventory_coverage_planning": ArtifactContract(("coverage_summary",), ("coverage_plan",), ("coverage_summary",)),
    "inventory_acquisition_brief": ArtifactContract(("coverage_plan",), ("acquisition_brief",), ("coverage_plan",)),
    "boundary_release_comparison": ArtifactContract(
        ("baseline_boundary", "candidate_boundary", "boundary_policy"), ("harmonization_package",),
        ("baseline_boundary", "candidate_boundary", "boundary_policy"),
    ),
    "evidence_feasibility_assessment": ArtifactContract(
        ("assessment_policy", "dated_evidence_bundle"), ("feasibility_assessment",),
        ("assessment_policy", "dated_evidence_bundle"),
    ),
}


def workflow_preview_parameters(package: ProjectPackage) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Use observed values or labeled placeholders solely to ask the real compiler for a graph."""
    values = {"string": "preview", "integer": 0, "number": 0.0, "boolean": False, "array": [], "object": {}}
    scope_data = package.extensions.get(SCOPE_KEY)
    scope = DemonstrationScope.model_validate(scope_data) if scope_data is not None else None
    parameters: dict[str, Any] = dict(zip(scope.fields, scope.cases[0].values, strict=True)) if scope else {}
    placeholders: list[str] = []
    for variable in sorted(package.task_variables, key=lambda item: item.input_path.count(".")):
        if variable.input_path in parameters:
            continue
        kind = task_type_name(variable.data_type)
        observed = next((item for item in variable.observed_values if matches_task_type(item, kind)), None)
        if observed is None:
            if not variable.required or kind not in values:
                continue
            observed = values[kind]
            placeholders.append(variable.input_path)
        nested = parameters
        parts = variable.input_path.split(".")
        for part in parts[:-1]:
            next_value = nested.setdefault(part, {})
            if not isinstance(next_value, dict):
                break
            nested = next_value
        else:
            nested[parts[-1]] = observed.copy() if isinstance(observed, (dict, list)) else observed
    return parameters, tuple(placeholders)


def reconcile_unplanned_calculations(package: ProjectPackage, proposal: ProposedWorkflow) -> ProjectPackage:
    """Remove generated calculation capabilities that have neither a plan step nor a rule."""
    if package.declarative_rules:
        return package
    planned = {step.capability_id for step in proposal.steps}
    documented_gaps = {item.capability_id for item in package.capability_gaps}
    removed = (set(package.required_capabilities) & _CALCULATION_STEPS) - planned - documented_gaps
    if not removed:
        return package
    workflow = dict(package.workflow)
    if isinstance(steps := workflow.get("steps"), (list, tuple)):
        workflow["steps"] = [step for step in steps if not isinstance(step, str) or step not in removed]
    return ProjectPackage.model_validate({
        **package.model_dump(), "workflow": workflow,
        "required_capabilities": tuple(item for item in package.required_capabilities if item not in removed),
        "agents": tuple(agent.model_copy(update={
            "capabilities": tuple(item for item in agent.capabilities if item not in removed),
        }) for agent in package.agents),
    })


def review_candidate_workflow(package: ProjectPackage, *, for_induction: bool = False) -> dict[str, Any] | None:
    """Reassess the induced package using a compile-only preview, with no scientific execution."""
    intent = package.extensions.get("scientific_intent", {})
    proposal_data = intent.get("pre_induction_proposal")
    if proposal_data is None:
        return None  # Previous package versions retain their original approval contract.
    proposal = ProposedWorkflow.model_validate(proposal_data)
    registry = default_capability_registry()
    if package.location_resolution_policy is not None:
        # Preview the operation contract; provider permissions still belong to launch.
        registry = CapabilityRegistry([
            item.model_copy(update={"status": CapabilityStatus.IMPLEMENTED})
            if item.capability_id == "geocoding" else item
            for item in registry.definitions()
        ])
    external = ("information_acquisition", "document_parsing") if proposal.evidence_mode == "local" else PRE_WORKFLOW_CAPABILITY_ORDER
    parameters, placeholders = workflow_preview_parameters(package)
    compilation = ProjectExecutionCompiler(registry).compile(
        package, ScientificTask(task_id="workflow-review", objective=package.objective, parameters=parameters),
        approval=ExecutionApproval.EXPERIMENTAL, externally_satisfied_capabilities=external,
    )
    operations: list[dict[str, Any]] = []
    for operation in compilation.workflow.operations if compilation.workflow else ():
        contract = _CONTRACTS[operation.capability_id]
        operations.append({
            "operation_id": operation.operation_id, "capability_id": operation.capability_id,
            "depends_on": operation.dependencies, "kind": operation.kind.value,
            "purpose": (
                "Validate the task parameters." if operation.capability_id == "task_binding" else
                "Review the scientific observations." if operation.capability_id == "human_review" else
                registry.get(operation.capability_id).purpose
            ),
            "inputs": contract.inputs, "outputs": contract.outputs,
        })
    planned_ids = {step.step_id: step.capability_id for step in proposal.steps}
    planned_capabilities = set(planned_ids.values())
    compiled_capabilities = {item["capability_id"] for item in operations}
    control = {"task_binding", "task_planning", "human_review"}
    added = [item["capability_id"] for item in operations
             if item["capability_id"] not in planned_capabilities | control]
    missing = sorted(planned_capabilities - compiled_capabilities - set(external))
    operation_capabilities = {item["operation_id"]: item["capability_id"] for item in operations}
    actual_links = {
        (operation_capabilities[dependency], item["capability_id"])
        for item in operations for dependency in item["depends_on"]
    }
    planned_links = {
        (planned_ids[dependency], step.capability_id)
        for step in proposal.steps for dependency in step.depends_on
        if dependency in planned_ids and {planned_ids[dependency], step.capability_id} <= compiled_capabilities
    }
    removed_links = sorted(planned_links - actual_links)
    added_links = sorted({
        edge for edge in actual_links if set(edge) <= planned_capabilities
    } - planned_links)
    errors = list(compilation.report.errors)
    if intent.get("require_complete_rows") and package.collection_policy is None:
        errors.append("The scientist requires complete-row discovery. No typed collection policy compiled.")
    errors.extend(f"{gap.capability_id}: {gap.reason}" for gap in compilation.report.capability_gaps)
    errors.extend(f"{gap.requirement} {gap.reason}" for gap in package.capability_gaps)
    if (planned_capabilities | compiled_capabilities) & _CALCULATION_STEPS and not package.declarative_rules:
        errors.append("The scientific workflow calls for transformation or synthesis but contains no executable calculation.")
    if package.declarative_rules and not compilation.workflow:
        errors.append("Resolve compilation blockers before exercising the proposed calculations.")
    elif package.declarative_rules and not compiled_capabilities & _CALCULATION_STEPS:
        errors.append("The package contains calculations without a scheduled runtime consumer.")
    linked = {item.assertion_id for item in package.induced_scientific_rules}
    initialization = package.extensions.get("initialization", {})
    context_categories = ("evidence_requirements", "validation_requirements", "transformation_proposals", "derivation_proposals")
    narrative = [
        *(item.statement for item in package.knowledge_rules if item.rule_id not in linked),
        *(item.requirement for item in package.conditional_requirements if item.executable_rule_id is None),
        *(item for category in context_categories for item in initialization.get(category, ())),
        *intent.get("acceptance_checks", ()),
        *intent.get("completion_criteria", ()),
    ]
    active_rules = []
    for rule in package.declarative_rules:
        try:
            active = rule.condition is None or evaluate_condition(rule.condition, parameters)
        except ValueError:
            active = False
        active_rules.append({
            **rule.model_dump(mode="json"), "active_for_preview": active and bool(compiled_capabilities & _CALCULATION_STEPS),
        })
    validation_policy = package.validation_policy
    payload = {
        "package_digest": package_digest(package),
        "preliminary_feasibility_digest": intent["feasibility_basis_sha256"],
        "status": "blocked" if errors else "ready_for_review",
        "evidence_mode": proposal.evidence_mode,
        "required_evidence": {"local": "Bounded source files", "replay": "Bounded replay corpus",
                              "live": "Separately authorized live provider"}[proposal.evidence_mode],
        "task_inputs": [item.model_dump(mode="json", exclude={"observed_values"}) for item in package.task_variables],
        "placeholder_input_paths": placeholders,
        "output_fields": sorted(package.output_schema.get("properties", {})),
        "deliverables": tuple(intent.get("deliverables", ())),
        "operations": operations,
        "application_steps": tuple(
            {"capability_id": item, "inputs": _CONTRACTS[item].inputs, "outputs": _CONTRACTS[item].outputs}
            for item in external if item != "information_acquisition" or proposal.evidence_mode != "local"
        ),
        "rules": active_rules,
        "validation_policy": validation_policy.model_dump(mode="json") if validation_policy else None,
        "reasoning_context": list(dict.fromkeys(narrative)),
        "operator_handoffs": intent.get("operator_handoffs", ()),
        "added_capabilities": added,
        "missing_proposed_capabilities": missing,
        "changed_dependency_edges": removed_links,
        "added_dependency_edges": added_links,
        "blockers": list(dict.fromkeys(errors)),
        "warnings": compilation.report.warnings,
        "requires_acknowledgement": bool(
            added or missing or removed_links or added_links or active_rules or package.induced_scientific_rules
            or (validation_policy and (validation_policy.quote_requirements or validation_policy.applicability_requirements))
            or package.language_policy is not None
            or package.search_probe_policy is not None or package.location_resolution_policy is not None
            or package.regional_discovery_policy is not None
        ),
    }
    if package.collection_policy is not None:
        payload["collection_policy"] = package.collection_policy.model_dump(mode="json")
        payload["collection_execution"] = {
            "controller": "complete_row_collection",
            "task_controls": ["complete_row_target", "max_rounds", "max_acquisition_requests"],
            "counting": "Distinct entities with evidence for all required columns.",
            "follow_up": "Search for missing required attributes on known entities, or broaden discovery to meet the row quota.",
            "stop_conditions": ["row quota reached", "search exhausted", "budget exhausted", "unresolved entity identity"],
        }
        payload["requires_acknowledgement"] = True
        if completion_rules := review_completion_rules(package):
            payload["completion_rules"] = completion_rules
            if any(item["verification"]["status"] != "verified_controller" for item in completion_rules):
                payload["blockers"].append("A completion rule failed the partial evidence controller check.")
                payload["status"] = "blocked"
    if for_induction or "induction_design_review" in package.extensions:
        payload["execution_policies"] = {
            key: getattr(package, key).model_dump(mode="json") for key in (
                "coverage_objective", "search_probe_policy", "language_policy", "location_resolution_policy",
                "regional_discovery_policy",
            ) if getattr(package, key) is not None
        }
        payload["output_schema"] = package.output_schema
    if (design_review := package.extensions.get("induction_design_review")) is not None:
        from hikari.initialization.design_review import review_binding

        payload["requires_acknowledgement"] = True
        payload["induction_design_review"] = design_review
        if not isinstance(design_review, dict) or design_review.get("reviewed_package_digest") != review_binding(package):
            payload["blockers"].append("The induction review is stale. Review the revised package before approval.")
        elif design_review.get("status") != "ready_for_scientist":
            payload["blockers"].append("The induction review still has unresolved findings.")
            payload["blockers"].extend(design_review.get("research_blockers", ()))
        if payload["blockers"]:
            payload["status"] = "blocked"
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return {**payload, "digest": hashlib.sha256(encoded).hexdigest()}


def require_candidate_workflow_review(package: ProjectPackage, reviewed_digest: str | None) -> bool:
    review = review_candidate_workflow(package)
    if review is None:
        return False
    if review["blockers"]:
        raise ValueError("Reassessed compiled workflow is blocked. " + " ".join(review["blockers"]))
    if not review["requires_acknowledgement"]:
        return False
    if reviewed_digest != review["digest"]:
        raise ValueError("Reassessed compiled workflow differs materially. Review and acknowledge the current graph.")
    return True

_INPUT_LABELS = {
    "task_parameters": "the task parameters",
    "source_documents": "bounded local source files",
    "replay_corpus": "a bounded replay corpus",
    "inventory_snapshot": "an inventory snapshot",
    "audit_policy": "an explicit field audit policy",
    "reviewed_reference_run": "a reviewed reference run with evidence lineage",
    "coverage_summary": "aggregate coverage counts",
    "coverage_plan": "a coverage plan from hikari inventory plan",
    "baseline_boundary": "the baseline WGS84 GeoJSON release",
    "candidate_boundary": "the candidate WGS84 GeoJSON release",
    "boundary_policy": "a boundary comparison policy",
    "assessment_policy": "assessment prerequisites and policy",
    "dated_evidence_bundle": "dated evidence claims and dataset metadata",
}

_RUNTIME_PREPARATION = {
    "language_identification": "Configure a supported language policy and multilingual runtime for the pilot.",
    "evidence_translation": "Verify that the selected launch path provides the required language pair and an approved translation model.",
    "deterministic_transformation": "Confirm that the generated package contains the proposed executable rules.",
    "evidence_synthesis": "Confirm that the generated package contains the proposed synthesis rules and can bind their inputs.",
    "spatial_coverage_planning": "Confirm the study area and configure a supported spatial coverage policy.",
}


def _has_operator_contract(definition: CapabilityDefinition) -> bool:
    return definition.status is CapabilityStatus.OPERATOR_ONLY or bool(
        definition.artifact_outputs and "operator_cli" in definition.execution_modes
    )


def _artifact_workflow_outputs(definition: CapabilityDefinition | None) -> dict[str, str]:
    if (definition is None or definition.status is not CapabilityStatus.IMPLEMENTED
            or "artifact_workflow" not in definition.execution_modes or definition.capability_id in _CONTRACTS):
        return {}
    return dict(definition.artifact_outputs)


def planning_context(*, for_reasoning: bool = False, evidence_mode: EvidenceRoute | None = None) -> dict[str, Any]:
    registry = default_capability_registry()
    context = {
        "compiler_order": workflow_capability_order(),
        "capabilities": [item.model_dump(mode="json") for item in registry.definitions()],
        "artifact_contracts": {
            key: {"inputs": definition.inputs, "outputs": definition.outputs,
                  "operator_inputs": definition.operator_inputs}
            for key, definition in _CONTRACTS.items()
        },
    }
    # Keep the feasibility digest stable for previously verified drafts. The prompt lists
    # choices derived entirely from the already-digested registry and contracts.
    if for_reasoning:
        context["selectable_step_ids"] = (
            *selectable_workflow_capabilities(registry, local_evidence=evidence_mode == "local"),
            *(item.capability_id for item in registry.definitions()
              if item.capability_id in _CONTRACTS and _has_operator_contract(item)
              and item.status in {CapabilityStatus.IMPLEMENTED, CapabilityStatus.OPERATOR_ONLY}),
        )
        context["system_step_ids"] = ("task_binding", "human_review")
        context["artifact_workflow_only"] = {
            item.capability_id: outputs for item in registry.definitions()
            if (outputs := _artifact_workflow_outputs(item))
        }
    return context


def retarget_evidence_route(proposal: ProposedWorkflow, route: EvidenceRoute) -> ProposedWorkflow | None:
    """Rewire the evidence entry while preserving the existing scientific steps."""
    if proposal.evidence_mode == route:
        return proposal
    if not any(step.capability_id == "document_parsing" for step in proposal.steps):
        return None  # Operator-only plans have a different evidence contract.
    entry_capabilities = {"information_discovery", "information_acquisition"}
    removed = {step.step_id for step in proposal.steps if step.capability_id in entry_capabilities}
    retained = [step for step in proposal.steps if step.step_id not in removed]
    used = {step.step_id for step in retained}

    def entry_id(prefix: str) -> str:
        candidate = prefix
        while candidate in used:
            candidate = f"{candidate}-entry"
        return candidate

    search_id, retrieve_id = entry_id("discover-sources"), entry_id("retrieve-sources")
    steps: list[ProposedStep] = []
    if route != "local":
        if retained and retained[0].capability_id == "task_binding" and not retained[0].depends_on:
            steps.append(retained.pop(0))
        launch_dependencies = tuple(step.step_id for step in steps)
        steps.extend([
            ProposedStep(step_id=search_id, capability_id="information_discovery", depends_on=launch_dependencies,
                         purpose="Search the web for relevant sources." if route == "live" else "Select sources from the replay corpus."),
            ProposedStep(step_id=retrieve_id, capability_id="information_acquisition", depends_on=(search_id,),
                         purpose="Retrieve the selected sources and preserve their provenance."),
        ])
    for step in retained:
        dependencies = tuple(item for item in step.depends_on if item not in removed)
        if route != "local" and (step.capability_id == "document_parsing" or removed.intersection(step.depends_on)):
            dependencies = (*dependencies, retrieve_id)
        steps.append(step.model_copy(update={"depends_on": dependencies}))
    if len(steps) > 16:
        return None
    summary = {
        "live": "Find and retrieve web sources, then run the proposed scientific steps.",
        "local": "Use supplied source files to run the proposed scientific steps.",
        "replay": "Use the replay corpus as the source for the proposed scientific steps.",
    }[route]
    return ProposedWorkflow(
        summary=summary, evidence_mode=route, steps=tuple(steps),
        unavailable_requirements=proposal.unavailable_requirements,
    )


def feasibility_basis(session: IntakeSession) -> str:
    state = session.model_dump(mode="json", include={
        "intent", "assessment", "unresolved", "responses", "resources", "project_conventions", "input_changed",
    })
    if session.applied_plan_revision is not None:
        state["applied_plan_revision"] = session.applied_plan_revision
    for optional in ("example_scope_fields", "evidence_route", "output_design"):
        if state["intent"].get(optional) is None:
            state["intent"].pop(optional, None)
    if not state["intent"].get("require_complete_rows"):
        state["intent"].pop("require_complete_rows", None)
    if state["assessment"] is not None:
        for optional in ("evidence_route_proposal", "output_design_proposal", "material_readback"):
            if state["assessment"].get(optional) is None:
                state["assessment"].pop(optional, None)
    encoded = json.dumps([state, planning_context()], sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def verify_workflow_plan(
    session: IntakeSession, proposal: ProposedWorkflow, *, backend_name: str = "unspecified",
    backend_version: str | None = None,
) -> WorkflowFeasibilityReport:
    registry = {item.capability_id: item for item in default_capability_registry().definitions()}
    order = {capability: index for index, capability in enumerate(workflow_capability_order())}
    findings: list[FeasibilityFinding] = []
    checked: list[VerifiedStep] = []
    seen: dict[str, VerifiedStep] = {}
    produced: dict[str, tuple[str, ...]] = {}
    latest_runtime_output: dict[str, str] = {}
    last_position = -1
    scheduled: set[str] = set()

    def finding(kind: FindingKind, message: str, *, blocking: bool = True, step_id: str | None = None) -> None:
        findings.append(FeasibilityFinding(kind=kind, message=message, blocking=blocking, step_id=step_id))

    if session.intent.require_complete_rows and proposal.evidence_mode == "local":
        finding("missing_input", "Complete-row follow-up requires a discovery route. Choose replay or web search.")

    route = session.planned_evidence_route
    if route is not None and route != proposal.evidence_mode:
        finding("scientific_decision", f"The plan must use the selected {route} evidence route.")
    if proposal.evidence_mode == "live":
        if any(issue.requires_bounded_pilot for issue in session.unresolved):
            finding(
                "scientific_decision",
                "Resolve the outstanding scientific decisions or plan the provisional pilot with local or replay evidence.",
            )
        elif route == "live" or session.intent.allow_live_evidence:
            finding("authorization", "Authorize a configured live provider separately for an approved supervised run.", blocking=False)
        else:
            finding("authorization", "Enable live evidence in the workflow scope or plan a local or replay pilot.")
    if proposal.evidence_mode == "replay":
        finding("missing_input", "Provide a bounded replay corpus at pilot launch.", blocking=False)
    for issue in session.unresolved:
        if issue.severity in {"blocking", "external_dependency"} and issue.stage in {"before_candidate", "before_pilot"}:
            finding("scientific_decision" if issue.severity == "blocking" else "missing_input",
                    f"Resolve before the pilot: {issue.question}")

    def artifact_route_message(capability: str) -> str | None:
        outputs = _artifact_workflow_outputs(registry.get(capability))
        if not outputs:
            return None
        return (f"{capability} produces {', '.join(dict.fromkeys(outputs.values()))} through a typed artifact workflow. "
                "Use a separately reviewed artifact workflow with the required input artifacts.")

    for unavailable in proposal.unavailable_requirements:
        capability = unavailable.capability_id
        if message := artifact_route_message(capability):
            finding("compiler_gap", f"{message} {unavailable.requirement}")
        else:
            finding("missing_capability", f"Provide an available implementation of {capability}. {unavailable.requirement}")

    for step in proposal.steps:
        if step.step_id in seen:
            finding("dependency", f"Assign a unique step ID to {step.step_id}.", step_id=step.step_id)
            continue
        before = len(findings)
        capability = step.capability_id
        definition = registry.get(capability)
        contract = _CONTRACTS.get(capability)
        execution: StepExecution
        command = None
        if capability == "task_binding":
            execution = "compiled"
        elif capability == "human_review":
            execution = "review"
        elif definition is None or definition.status not in {CapabilityStatus.IMPLEMENTED, CapabilityStatus.OPERATOR_ONLY}:
            execution = "unavailable"
            if capability == "geocoding":
                finding("authorization", "Verify and authorize a compatible geocoding provider and approved location policy.",
                        step_id=step.step_id)
            else:
                finding("missing_capability", f"Provide an available implementation of {capability}.", step_id=step.step_id)
        elif contract and _has_operator_contract(definition):
            execution = "operator"
            command = f"hikari {definition.supported_operations[0]}"
        elif capability in order and contract:
            execution = "application" if capability in PRE_WORKFLOW_CAPABILITY_ORDER else "compiled"
        else:
            execution = "unavailable"
            finding("compiler_gap", artifact_route_message(capability) or
                    f"Connect and validate an execution adapter for {capability}.", step_id=step.step_id)
        inputs, outputs = (contract.inputs, contract.outputs) if contract else ((), ())
        manual = set(contract.operator_inputs) if contract else set()
        if capability == "task_binding":
            manual.add("task_parameters")
        if capability == "document_parsing" and proposal.evidence_mode == "local":
            manual.add("source_documents")
        if proposal.evidence_mode == "local" and capability in {"information_discovery", "information_acquisition"}:
            finding("dependency", "For local evidence, supply files directly to document parsing.", step_id=step.step_id)
        if capability == "inventory_acquisition_brief" and proposal.evidence_mode == "local":
            finding("missing_input", "Provide a replay corpus or authorize a supported discovery provider for the operator brief.",
                    blocking=False, step_id=step.step_id)
        if preparation := _RUNTIME_PREPARATION.get(capability):
            finding("missing_input", preparation, blocking=False, step_id=step.step_id)
        if execution in {"application", "compiled", "review"}:
            # The plan can show task binding as launch setup or as a compiled control step.
            position = order.get(capability, last_position)
            if capability in scheduled or position < last_position:
                finding("dependency", f"Schedule {capability} once, in runtime order.", step_id=step.step_id)
            scheduled.add(capability)
            last_position = max(last_position, position)
        for dependency in step.depends_on:
            if dependency not in seen:
                finding("dependency", f"Place dependency {dependency} before this step.", step_id=step.step_id)
            elif execution in {"application", "compiled", "review"} and seen[dependency].execution == "operator":
                finding("compiler_gap", "The runtime cannot resume from this operator tool output.", step_id=step.step_id)
        available = {artifact for dependency in step.depends_on for artifact in produced.get(dependency, ())}
        for artifact in inputs:
            latest = latest_runtime_output.get(artifact)
            if (artifact in available and execution in {"application", "compiled", "review"}
                    and latest is not None and latest not in step.depends_on):
                finding("dependency", f"Use {artifact} from {latest}, the latest version the runtime supplies.",
                        step_id=step.step_id)
            elif artifact not in available:
                if artifact in manual:
                    when = "at launch" if artifact == "task_parameters" else "for the pilot"
                    finding("missing_input", f"Supply {_INPUT_LABELS[artifact]} {when}.",
                            blocking=False, step_id=step.step_id)
                else:
                    finding("missing_input", f"Connect an earlier step that produces {artifact}.", step_id=step.step_id)
        result = VerifiedStep(step=step, execution=execution, inputs=inputs, outputs=outputs, operator_command=command)
        checked.append(result)
        seen[step.step_id] = result
        if not any(item.blocking for item in findings[before:]):
            produced[step.step_id] = outputs
            if execution in {"application", "compiled", "review"}:
                latest_runtime_output.update(dict.fromkeys(outputs, step.step_id))

    delivered = {artifact for artifacts in produced.values() for artifact in artifacts}
    deliverables = session.assessment.deliverables if session.assessment else ()
    if not deliverables:
        finding("deliverable", "Confirm at least one scientific deliverable before building.")
    for deliverable in deliverables:
        if deliverable not in delivered:
            finding("deliverable", f"No verified step produces the requested {deliverable}.")
    return WorkflowFeasibilityReport(
        basis_sha256=feasibility_basis(session),
        verdict="blocked" if any(item.blocking for item in findings) else
        "operator_assisted" if any(item.execution == "operator" for item in checked) else "pilot_ready",
        proposal=proposal, steps=tuple(checked), findings=tuple(findings),
        backend_name=backend_name, backend_version=backend_version,
    )
