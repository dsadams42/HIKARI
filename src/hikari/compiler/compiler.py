"""Compile validated project knowledge into an explicit scientific workflow."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

from hikari.compiler.artifact_composition import (
    ARTIFACT_EXTENSION,
    MATERIALIZATION_CAPABILITY,
    OBSERVATION_HANDOFF,
    ArtifactWorkflow,
    ObservationHandoff,
    compile_artifact_graph,
)
from hikari.compiler.conditions import (
    ConditionEvaluationError,
    evaluate_condition,
    matches_task_type,
    task_type_name,
    validate_task_condition,
    value_at_path,
)
from hikari.compiler.models import (
    CompilationResult,
    ExecutabilityReport,
    ExecutionApproval,
    OperationKind,
    ScientificTask,
    WorkflowDefinition,
    WorkflowOperation,
)
from hikari.core.capability_registry import CapabilityGapDefinition, CapabilityRegistry, CapabilityStatus
from hikari.core.capabilities import ARTIFACT_CAPABILITIES
from hikari.core.contracts import IDENTIFIER_PATTERN, ExecutionBudget
from hikari.coverage.models import CoverageObjective, SpatialPolicyStatus
from hikari.demonstrations.coverage import scope_errors
from hikari.projects.loader import package_digest
from hikari.projects.models import KnowledgeStatus, ProjectPackage, TaskVariable
from hikari.transformations.formula_models import ArgumentSource
from hikari.transformations.models import ordered_scientific_rules


_MISSING = object()
SYSTEM_WORKFLOW_STEPS = frozenset({"bind_task_variables", "task_binding", "human_review"})
PRE_WORKFLOW_CAPABILITY_ORDER = ("information_discovery", "information_acquisition", "document_parsing")
_PRE_WORKFLOW_STEPS = set(PRE_WORKFLOW_CAPABILITY_ORDER)
_RUNTIME_CAPABILITY_ORDER = (
    "task_planning",
    "language_identification",
    "evidence_translation",
    "evidence_extraction",
    "entity_resolution",
    "spatial_resolution",
    "deterministic_transformation",
    "evidence_synthesis",
    "scientific_validation",
    "geocoding",
    "spatial_coverage_planning",
    "coverage_assessment",
)
_AUTHORITATIVE_STATUSES = {
    KnowledgeStatus.EXPLICITLY_PROVIDED,
    KnowledgeStatus.HUMAN_CONFIRMED,
    KnowledgeStatus.SUPPORTED_BY_DEMONSTRATIONS,
    KnowledgeStatus.EXPERIMENTALLY_SUPPORTED,
}


def workflow_capability_order() -> tuple[str, ...]:
    """Return the actual application, compiler and review order."""
    return (*PRE_WORKFLOW_CAPABILITY_ORDER, *_RUNTIME_CAPABILITY_ORDER, "human_review")


def selectable_workflow_capabilities(registry: CapabilityRegistry, *, local_evidence: bool = False) -> tuple[str, ...]:
    """List registered capabilities selectable as actions in a compiled workflow."""
    available = {item.capability_id for item in registry.definitions() if item.status is CapabilityStatus.IMPLEMENTED}
    available -= SYSTEM_WORKFLOW_STEPS
    if local_evidence:
        available -= {"information_discovery", "information_acquisition"}
    return tuple(item for item in workflow_capability_order() if item in available)


class ProjectExecutionCompiler:
    """Turn a package and unseen task into a bounded, inspectable workflow."""

    def __init__(self, capabilities: CapabilityRegistry) -> None:
        self.capabilities = capabilities

    def compile(
        self,
        package: ProjectPackage,
        task: ScientificTask,
        *,
        approval: ExecutionApproval = ExecutionApproval.UNAPPROVED,
        budget: ExecutionBudget | None = None,
        externally_satisfied_capabilities: tuple[str, ...] = (),
        package_digest_override: str | None = None,
        artifact_inputs: dict[str, str] | None = None,
        collection_round: bool = False,
        finalize_collection_id: str | None = None,
    ) -> CompilationResult:
        errors: list[str] = []
        if finalize_collection_id is not None and (
            collection_round or OBSERVATION_HANDOFF not in package.extensions
            or re.fullmatch(IDENTIFIER_PATTERN, finalize_collection_id) is None
        ):
            raise ValueError("Collection finalization requires a composed package and a valid collection ID.")
        try:
            ordered_scientific_rules(package.declarative_rules)
        except ValueError as exc:
            errors.append(str(exc))
        warnings: list[str] = []
        bound, missing, type_errors = _bind_variables(package.task_variables, task.parameters)
        errors.extend(type_errors)
        errors.extend(f"Missing required task variable: {path}" for path in missing)

        scope_findings = scope_errors(package.extensions, task.parameters)
        errors.extend(error for error in scope_findings if error not in errors)
        task_coverage = package.coverage_objective if scope_findings else package.coverage_for_task(task.parameters)

        allowed_paths = {variable.input_path for variable in package.task_variables}
        object_paths = {variable.input_path for variable in package.task_variables if variable.data_type == "object"}
        unknown = tuple(sorted(_leaf_paths(task.parameters, object_paths=object_paths) - allowed_paths))
        errors.extend(f"Unknown task parameter: {path}" for path in unknown)

        blocking_config = package.extensions.get("blocking_unresolved_issue_ids", [])
        if not isinstance(blocking_config, list) or not all(
            isinstance(value, str) for value in blocking_config
        ):
            errors.append("blocking_unresolved_issue_ids must be a list of issue identifiers.")
            blocking_config = []
        known_issue_ids = {issue.issue_id for issue in package.unresolved}
        unknown_blocking = sorted(set(blocking_config) - known_issue_ids)
        errors.extend(
            f"Unknown blocking unresolved issue: {issue_id}"
            for issue_id in unknown_blocking
        )
        blocking = tuple(
            issue.issue_id
            for issue in package.unresolved
            if issue.issue_id in set(blocking_config)
        )
        if blocking:
            errors.append(
                "Blocking unresolved scientific requirements prevent execution: "
                + ", ".join(blocking)
            )
        elif package.unresolved:
            warnings.append(
                "Non-blocking unresolved scientific requirements require human review."
            )
        intake = package.extensions.get("scientific_intent")
        if isinstance(intake, dict):
            pending_capabilities = intake.get("intake_capability_gaps", [])
            if not isinstance(pending_capabilities, list) or not all(isinstance(item, str) for item in pending_capabilities):
                errors.append("The scientific intent capability-gap list is invalid.")
            else:
                errors.extend(
                    f"The approved runtime cannot deliver the required intake operation: {gap}" for gap in pending_capabilities
                )
            if task.objective != package.objective:
                errors.append("Revise the guided workflow before changing its scientific objective.")
            if intake.get("blocking_before_pilot"):
                errors.append("Resolve the scientific requirements marked as blocking before pilot execution.")
            if intake.get("pilot_only") and approval is ExecutionApproval.APPROVED:
                errors.append("The scientific intent contains provisional assumptions and is restricted to experimental pilots.")

        if package.has_provisional_induced_rules and approval is ExecutionApproval.APPROVED:
            errors.append("Confirm induced scientific rules before recurring execution, or select an experimental pilot.")
        variable_types = {item.input_path: item.data_type for item in package.task_variables}
        try:
            _validate_formula_configuration(package, variable_types)
            selected_formulas = {(item.formula_id, item.formula_version) for item in package.formula_bindings}
            for formula in package.scientific_formulas:
                if (formula.formula_id, formula.version) not in selected_formulas and formula.applies(task.parameters):
                    warnings.append(f"No learned binding selects applicable scientific formula {formula.formula_id} ({formula.version}).")
        except ValueError as exc:
            errors.append(str(exc))
        rule_conditions = {rule.rule_id: rule.condition for rule in package.declarative_rules}
        provisional_rules = {record.rule_id for record in package.induced_scientific_rules if record.confirmed_by is None}
        for record in package.induced_scientific_rules:
            condition = rule_conditions.get(record.rule_id) if record.consumer == "declarative_rule" else None
            if condition is not None:
                try:
                    validate_task_condition(condition, variable_types)
                except ConditionEvaluationError as exc:
                    errors.append(f"Induced rule {record.rule_id} has an invalid condition: {exc}")
        active: list[str] = []
        enforced: list[str] = []
        tentative: list[str] = []
        condition_error = False
        for requirement in package.conditional_requirements:
            try:
                validate_task_condition(requirement.condition, variable_types)
                if requirement.executable_rule_id is not None:
                    clauses = requirement.condition.get("all")
                    condition = clauses[0] if isinstance(clauses, list) and len(clauses) == 1 else requirement.condition
                    if rule_conditions.get(requirement.executable_rule_id) != condition:
                        raise ConditionEvaluationError("The linked executable rule is absent or uses a different condition.")
                applies = evaluate_condition(requirement.condition, task.parameters)
            except ConditionEvaluationError as exc:
                message = f"Conditional requirement {requirement.requirement_id} is invalid: {exc}"
                if requirement.executable_rule_id is None:
                    warnings.append(message)
                else:
                    errors.append(message)
                    condition_error = True
                continue
            if not applies:
                continue
            active.append(requirement.requirement_id)
            if (
                requirement.status in _AUTHORITATIVE_STATUSES
                and requirement.executable_rule_id is not None
                and requirement.executable_rule_id not in provisional_rules
            ):
                enforced.append(requirement.requirement_id)
            elif requirement.status in _AUTHORITATIVE_STATUSES and requirement.executable_rule_id is None:
                warnings.append(f"Conditional requirement {requirement.requirement_id} has a descriptive consequence.")
            else:
                tentative.append(requirement.requirement_id)
                warnings.append(
                    f"Conditional requirement {requirement.requirement_id} is tentative "
                    "and was not promoted to authoritative policy."
                )

        required = package.required_capabilities if finalize_collection_id is None else tuple(
            capability for capability in package.required_capabilities if capability in ARTIFACT_CAPABILITIES
        )
        gaps = self.capabilities.gaps_for(required) + tuple(
            CapabilityGapDefinition(
                capability_id=gap.capability_id,
                known_capability=gap.known_capability,
                current_status=CapabilityStatus.UNAVAILABLE,
                reason=gap.reason,
            )
            for gap in package.capability_gaps
            if gap.capability_id not in package.required_capabilities
        )
        if (
            package.language_policy is not None
            and package.language_policy.output_language
            != package.language_policy.working_language
        ):
            warnings.append(
                "Output-language rendering differs from the working language and "
                "requires a separately reviewed export translation."
            )
        approved = approval in {ExecutionApproval.EXPERIMENTAL, ExecutionApproval.APPROVED}
        if not approved:
            errors.append("Project package is not approved for supervised execution.")
        spatial_policy = (
            package.coverage_objective.spatial_policy
            if package.coverage_objective is not None
            else None
        )
        if spatial_policy is not None and spatial_policy.knowledge_status in {
            SpatialPolicyStatus.TENTATIVELY_INFERRED,
            SpatialPolicyStatus.CONFLICTING_EVIDENCE,
            SpatialPolicyStatus.UNRESOLVED,
        }:
            if approval is ExecutionApproval.APPROVED:
                errors.append(
                    "Tentative spatial coverage policy may only execute experimentally "
                    "until it is human confirmed."
                )
            elif approval is ExecutionApproval.EXPERIMENTAL:
                warnings.append(
                    "Spatial coverage policy is tentative and is being used only as "
                    "a supervised experimental completion criterion."
                )

        requires_review = bool(
            package.extensions.get("scientific_outputs_require_human_approval", True)
            or package.unresolved
            or tentative
            or approval is ExecutionApproval.EXPERIMENTAL
        )
        artifact_operations = None
        if OBSERVATION_HANDOFF in package.extensions:
            steps, step_errors = _workflow_steps(
                package, self.capabilities, externally_satisfied_capabilities=externally_satisfied_capabilities,
                requires_review=collection_round and requires_review, artifact_capabilities=ARTIFACT_CAPABILITIES,
            )
            if not collection_round:
                steps = tuple(step for step in steps if step != "human_review")
            try:
                if not {"evidence_extraction", "scientific_validation"} <= set(steps):
                    raise ValueError("Observation handoff requires extraction and scientific validation before materialization.")
                graph = ArtifactWorkflow.model_validate(package.extensions.get(ARTIFACT_EXTENSION))
                if any(step.capability_id == "scientific_record_assembly" and step.configuration.get("accepted_only") is True
                       for step in graph.steps):
                    raise ValueError("Automatic observation materialization supplies drafts. Use accepted_only only with reviewed standalone inputs.")
                handoff = ObservationHandoff.model_validate(package.extensions[OBSERVATION_HANDOFF])
                if graph.inputs != handoff.input_types():
                    raise ValueError("Artifact inputs must match the declared observation datasets and typed reference inputs.")
                if artifact_inputs is not None and (collection_round or artifact_inputs.keys() != handoff.reference_inputs.keys()):
                    raise ValueError("Only declared reference inputs may be bound by the caller.")
                expected_attributes = set(package.output_schema.get("properties", {}))
                selected_attributes = {attribute for view in handoff.datasets.values() for attribute in view.attributes}
                if not selected_attributes <= expected_attributes:
                    raise ValueError("Observation datasets must select fields from the declared scientific output schema.")
                actual_budget = budget or _scientific_budget(package, steps)
                tail = compile_artifact_graph(
                    graph, registry=self.capabilities, project_capabilities=tuple(
                        capability for capability in package.required_capabilities if capability in ARTIFACT_CAPABILITIES
                    ), task_parameters=task.parameters, variable_types=variable_types, budget=actual_budget,
                )
                if any(step.expected_reasoning_calls or step.expected_tool_calls for step in tail):
                    raise ValueError("The composed artifact stage supports deterministic operations only.")
                observations = _build_operations(package, steps, actual_budget, task_coverage)
                if {item.operation_id for item in observations} & {item.operation_id for item in tail}:
                    raise ValueError("Artifact operation identifiers overlap scientific operation identifiers.")
                if not collection_round:
                    config = handoff.configuration()
                    if finalize_collection_id is not None or handoff.reference_inputs:
                        config = {"handoff": config}
                    if finalize_collection_id is not None:
                        config["collection_id"] = finalize_collection_id
                    if handoff.reference_inputs:
                        config["reference_artifact_ids"] = artifact_inputs or {}
                    transfer = tail[0].model_copy(update={
                        "capability_id": MATERIALIZATION_CAPABILITY,
                        "dependencies": (observations[-1].operation_id,) if finalize_collection_id is None else (),
                        "configuration": config,
                    })
                    prefix = observations if finalize_collection_id is None else ()
                    artifact_operations = (*prefix, transfer, *tail[1:])
            except ValueError as exc:
                step_errors.append(str(exc))
        elif ARTIFACT_EXTENSION in package.extensions:
            steps, step_errors = (), []
            requires_review = True
            try:
                if externally_satisfied_capabilities or package.workflow.get("steps") or (
                    package.declarative_rules or package.formula_bindings or package.validation_policy or package.language_policy
                    or package.location_resolution_policy or package.coverage_objective
                ):
                    raise ValueError("Artifact workflows require explicit capability policies in their graph.")
                graph = ArtifactWorkflow.model_validate(package.extensions[ARTIFACT_EXTENSION])
                actual_budget = budget or ExecutionBudget()
                artifact_operations = compile_artifact_graph(
                    graph, registry=self.capabilities, project_capabilities=package.required_capabilities,
                    task_parameters=task.parameters, variable_types=variable_types,
                    budget=actual_budget, bound_artifacts=artifact_inputs,
                )
            except ValueError as exc:
                step_errors.append(str(exc))
        else:
            steps, step_errors = _workflow_steps(
                package, self.capabilities, externally_satisfied_capabilities=externally_satisfied_capabilities,
                requires_review=requires_review,
            )
        if any(item.executable_rule_id is not None for item in package.conditional_requirements) and not {
            "evidence_synthesis", "deterministic_transformation"
        }.intersection(steps):
            step_errors.append("A linked conditional rule requires a scheduled declarative operation.")
        errors.extend(step_errors)
        structural_valid = not (missing or type_errors or unknown or step_errors)
        semantically_interpretable = not blocking and not condition_error and not unknown_blocking
        report = ExecutabilityReport(
            structurally_valid=structural_valid,
            semantically_interpretable=semantically_interpretable,
            capabilities_available=not gaps,
            approved_for_supervised_execution=approved,
            capability_gaps=gaps,
            missing_variable_paths=missing,
            unknown_parameter_paths=unknown,
            blocking_unresolved_issue_ids=blocking,
            errors=tuple(errors),
            warnings=tuple(warnings),
        )
        if not report.executable:
            return CompilationResult(
                report=report,
                bound_variables=bound,
                active_requirement_ids=tuple(active),
            )

        standalone_artifacts = ARTIFACT_EXTENSION in package.extensions and OBSERVATION_HANDOFF not in package.extensions
        actual_budget = budget or (ExecutionBudget() if standalone_artifacts else _scientific_budget(package, steps))
        operations = artifact_operations or _build_operations(package, steps, actual_budget, task_coverage)
        completion = tuple(
            dict.fromkeys(
                criterion
                for agent in package.agents
                for criterion in agent.completion_criteria
            )
        ) or ("Complete the compiled scientific task.",)
        digest = package_digest_override or package_digest(package)
        identity = f"{digest}:{task.task_id}:{json.dumps(bound, sort_keys=True)}"
        if finalize_collection_id is not None:
            identity += f":collection-artifacts:{finalize_collection_id}"
        workflow = WorkflowDefinition(
            workflow_id=_portable_identifier("workflow", identity),
            project_id=package.project_id,
            package_version=package.package_version,
            package_digest=digest,
            task=task,
            operations=operations,
            project_invariants=package.project_invariants,
            enforced_requirement_ids=tuple(enforced),
            tentative_requirement_ids=tuple(tentative),
            unresolved_issue_ids=tuple(issue.issue_id for issue in package.unresolved),
            requires_human_review=artifact_operations is not None or "human_review" in steps,
            completion_criteria=completion,
            budget=actual_budget,
        )
        return CompilationResult(
            report=report,
            workflow=workflow,
            bound_variables=bound,
            active_requirement_ids=tuple(active),
        )


def _scientific_budget(package: ProjectPackage, steps: tuple[str, ...]) -> ExecutionBudget:
    return ExecutionBudget(
        max_reasoning_calls=max(1, sum(_expected_reasoning_calls(package, step) for step in steps)),
        max_tool_calls=package.location_resolution_policy.max_lookups if package.location_resolution_policy else 0,
        max_retries=0,
    )



def _validate_formula_configuration(package: ProjectPackage, variable_types: Mapping[str, str]) -> None:
    from hikari.transformations.formulas import validate_formula_units

    pairs = package.ordered_formula_bindings()
    if not pairs:
        return
    if not {"evidence_synthesis", "deterministic_transformation"}.intersection(package.required_capabilities):
        raise ValueError("Formula bindings require a scheduled deterministic calculation.")
    legacy_outputs = {rule.output_attribute_id for rule in package.declarative_rules}
    formula_outputs = {formula.output.attribute_id for formula, _ in pairs}
    if legacy_outputs & formula_outputs or any(
        formula_outputs.intersection(rule.input_attribute_ids) for rule in package.declarative_rules
    ):
        raise ValueError("Formula outputs cannot duplicate a declarative output or feed an earlier declarative rule.")
    for formula, binding in pairs:
        validate_formula_units(formula)
        for path, expected in formula.task_path_types(binding).items():
            declared = task_type_name(variable_types.get(path, ""))
            if (declared != expected and (declared, expected) not in
                    {("integer", "number"), ("number", "integer")}):
                raise ValueError(f"Formula {formula.formula_id} requires declared {expected} task path {path}.")
        for choice in binding.arguments:
            if choice.source is ArgumentSource.DETERMINISTIC_DERIVATION and choice.selector not in legacy_outputs | formula_outputs:
                raise ValueError(f"Formula argument {choice.argument_id} has no scheduled derivation producer.")
            if choice.source is ArgumentSource.SOURCE_OBSERVATION and choice.selector in legacy_outputs:
                raise ValueError(f"Formula argument {choice.argument_id} selects a derived measurement as observed evidence.")


def _bind_variables(
    variables: tuple[TaskVariable, ...], parameters: Mapping[str, Any]
) -> tuple[dict[str, Any], tuple[str, ...], list[str]]:
    bound: dict[str, Any] = {}
    missing: list[str] = []
    errors: list[str] = []
    for variable in variables:
        value = value_at_path(parameters, variable.input_path)
        if value.__class__ is object:
            value = _MISSING
        if value is _MISSING or value is None:
            if variable.required:
                missing.append(variable.input_path)
            continue
        if not _matches_type(value, variable.data_type):
            errors.append(
                f"Task variable {variable.input_path} must be {variable.data_type}"
            )
            continue
        bound[variable.input_path] = value
    return bound, tuple(missing), errors


def _matches_type(value: Any, data_type: str) -> bool:
    return matches_task_type(value, data_type)


def _leaf_paths(value: Mapping[str, Any], prefix: str = "", *, object_paths: set[str]) -> set[str]:
    paths: set[str] = set()
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(item, Mapping) and item and path not in object_paths:
            paths.update(_leaf_paths(item, path, object_paths=object_paths))
        else:
            paths.add(path)
    return paths


def _workflow_steps(
    package: ProjectPackage,
    capabilities: CapabilityRegistry,
    *,
    externally_satisfied_capabilities: tuple[str, ...],
    requires_review: bool,
    artifact_capabilities: frozenset[str] = frozenset(),
) -> tuple[tuple[str, ...], list[str]]:
    configured = package.workflow.get("steps", [])
    if not isinstance(configured, list) or not all(
        isinstance(step, str) for step in configured
    ):
        return (), ["Project workflow steps must be a list of identifiers."]
    ordered: list[str] = ["task_binding"]
    errors: list[str] = []
    requested_runtime_steps: set[str] = set()
    human_review_requested = False
    for step in configured:
        normalized = "task_binding" if step == "bind_task_variables" else step
        if normalized in _PRE_WORKFLOW_STEPS:
            # These are performed by the application/provider boundary before the
            # scientific workflow begins. Do not create a false no-op operation.
            continue
        if normalized == "human_review":
            human_review_requested = True
            continue
        if normalized == "task_binding":
            continue
        if normalized not in SYSTEM_WORKFLOW_STEPS:
            try:
                capabilities.get(normalized)
            except KeyError:
                errors.append(f"Unknown workflow step: {step}")
                continue
            requested_runtime_steps.add(normalized)
    satisfied = set(externally_satisfied_capabilities)
    unsupported_satisfied = satisfied - _PRE_WORKFLOW_STEPS
    if unsupported_satisfied:
        errors.append(
            "Only discovery, acquisition, and document parsing may be externally satisfied: "
            + ", ".join(sorted(unsupported_satisfied))
        )
    missing_external = (
        set(package.required_capabilities) & _PRE_WORKFLOW_STEPS
    ) - satisfied
    if missing_external:
        errors.append(
            "Required pre-workflow capabilities were not satisfied: "
            + ", ".join(sorted(missing_external))
        )
    required_runtime_steps = set(package.required_capabilities) - _PRE_WORKFLOW_STEPS - artifact_capabilities
    selected_runtime_steps = requested_runtime_steps | required_runtime_steps
    unknown_runtime_order = selected_runtime_steps - set(_RUNTIME_CAPABILITY_ORDER)
    if unknown_runtime_order:
        errors.append(
            "Runtime capability has no safe dependency order: "
            + ", ".join(sorted(unknown_runtime_order))
        )
    for capability_id in _RUNTIME_CAPABILITY_ORDER:
        if capability_id in selected_runtime_steps:
            ordered.append(capability_id)
    if human_review_requested or requires_review:
        ordered.append("human_review")
    return tuple(ordered), errors


def _build_operations(
    package: ProjectPackage,
    steps: tuple[str, ...],
    workflow_budget: ExecutionBudget,
    task_coverage: CoverageObjective | None,
) -> tuple[WorkflowOperation, ...]:
    operations: list[WorkflowOperation] = []
    previous: str | None = None
    for step in steps:
        geocoding_policy = package.location_resolution_policy if step == "geocoding" else None
        expected_calls = _expected_reasoning_calls(package, step)
        # The same declared attribute can yield observations for several entities.
        # The runtime also caps this operation at the workflow's remaining allowance.
        operation_calls = (workflow_budget.max_reasoning_calls
                           if step == "scientific_validation" and expected_calls else max(1, expected_calls))
        operation_id = step.replace("_", "-")
        if step == "task_binding":
            kind = OperationKind.SYSTEM
            capability_id = "task_binding"
            agent_id = None
        elif step == "human_review":
            kind = OperationKind.HUMAN_GATE
            capability_id = "human_review"
            agent_id = None
        else:
            kind = OperationKind.CAPABILITY
            capability_id = step
            agent = next(
                (item for item in package.agents if step in item.capabilities), None
            )
            agent_id = agent.agent_id if agent else None
        operations.append(
            WorkflowOperation(
                operation_id=operation_id,
                capability_id=capability_id,
                kind=kind,
                dependencies=(previous,) if previous else (),
                agent_id=agent_id,
                configuration={
                    "package_workflow_step": step,
                    **(
                        {"formula_bindings": [binding.model_dump(mode="json")
                                              for _, binding in package.ordered_formula_bindings()]}
                        if step in {"evidence_synthesis", "deterministic_transformation"} and package.formula_bindings
                        else {}
                    ),
                    **(
                        {"validation_policy": package.validation_policy.model_dump(mode="json")}
                        if step == "scientific_validation"
                        and package.validation_policy is not None else {}
                    ),
                    **(
                        {"quote_requirements": [
                            item.model_dump(mode="json")
                            for item in package.validation_policy.quote_requirements
                        ]}
                        if step == "scientific_validation"
                        and package.validation_policy is not None
                        and package.validation_policy.quote_requirements else {}
                    ),
                    **(
                        {"location_resolution_policy": geocoding_policy.model_dump(mode="json")}
                        if geocoding_policy is not None else {}
                    ),
                    **(
                        {
                            "spatial_policy": (
                                package.coverage_objective.spatial_policy.model_dump(
                                    mode="json"
                                )
                            )
                        }
                        if step == "spatial_coverage_planning"
                        and package.coverage_objective is not None
                        and package.coverage_objective.spatial_policy is not None
                        else {}
                    ),
                    **(
                        {
                            "language_policy": package.language_policy.model_dump(
                                mode="json"
                            )
                        }
                        if step in {"language_identification", "evidence_translation"}
                        and package.language_policy is not None
                        else {}
                    ),
                    **(
                        {
                            "coverage_objective": task_coverage.model_dump(
                                mode="json"
                            )
                        }
                        if step == "coverage_assessment"
                        and task_coverage is not None
                        else {}
                    ),
                },
                budget=(
                    ExecutionBudget(
                        max_reasoning_calls=operation_calls,
                        max_tool_calls=(
                            min(geocoding_policy.max_lookups, workflow_budget.max_tool_calls)
                            if geocoding_policy is not None else 0
                        ),
                        max_retries=workflow_budget.max_retries,
                        timeout_seconds=workflow_budget.timeout_seconds,
                    )
                    if kind is OperationKind.CAPABILITY
                    else ExecutionBudget()
                ),
                expected_reasoning_calls=expected_calls,
                expected_tool_calls=int(geocoding_policy is not None),
                retryable=kind is OperationKind.CAPABILITY,
                requires_human_input=kind is OperationKind.HUMAN_GATE,
            )
        )
        previous = operation_id
    return tuple(operations)


def _expected_reasoning_calls(package: ProjectPackage, step: str) -> int:
    if step == "evidence_extraction":
        return 1
    if step == "evidence_translation":
        return (
            1
            if package.language_policy is not None
            and bool(package.language_policy.glossary)
            else 0
        )
    if step != "scientific_validation":
        return 0
    if (
        package.validation_policy is not None
        and not package.validation_policy.semantic_validation_required
    ):
        return 0
    properties = package.output_schema.get("properties", {})
    candidate_fields = len(properties) if isinstance(properties, dict) else 1
    return max(1, candidate_fields + len(package.declarative_rules))


def _portable_identifier(prefix: str, material: str) -> str:
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
    safe_prefix = re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-")
    return f"{safe_prefix}-{digest}"


__all__ = ["ProjectExecutionCompiler"]
