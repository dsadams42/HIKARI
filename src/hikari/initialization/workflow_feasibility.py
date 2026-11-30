"""Verify a proposed pilot across real workflow and operator interfaces."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from hikari.compiler.compiler import PRE_WORKFLOW_CAPABILITY_ORDER, workflow_capability_order
from hikari.core.capability_registry import CapabilityStatus, default_capability_registry
from hikari.initialization.workflow_plan_models import (
    FeasibilityFinding, FindingKind, ProposedWorkflow, StepExecution, VerifiedStep, WorkflowFeasibilityReport,
)

if TYPE_CHECKING:
    from hikari.initialization.elicitation_models import IntakeSession


@dataclass(frozen=True)
class ArtifactContract:
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    operator_inputs: tuple[str, ...] = ()


# Coarse artifact boundaries of the current runtime and existing CLI operators.
# Artifacts in operator_inputs can be furnished explicitly at pilot launch.
_CONTRACTS = {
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

_INPUT_LABELS = {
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


def planning_context() -> dict[str, Any]:
    registry = default_capability_registry()
    return {
        "compiler_order": workflow_capability_order(),
        "capabilities": [item.model_dump(mode="json") for item in registry.definitions()],
        "artifact_contracts": {
            key: {"inputs": definition.inputs, "outputs": definition.outputs,
                  "operator_inputs": definition.operator_inputs}
            for key, definition in _CONTRACTS.items()
        },
    }


def feasibility_basis(session: IntakeSession) -> str:
    state = session.model_dump(mode="json", include={
        "intent", "assessment", "unresolved", "responses", "resources", "project_conventions", "input_changed",
    })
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

    if proposal.evidence_mode == "live":
        if any(issue.requires_bounded_pilot for issue in session.unresolved):
            finding(
                "scientific_decision",
                "Resolve the outstanding scientific decisions or plan the provisional pilot with local or replay evidence.",
            )
        elif session.intent.allow_live_evidence:
            finding("authorization", "Authorize a configured live provider separately for an approved supervised run.", blocking=False)
        else:
            finding("authorization", "Enable live evidence in the workflow scope or plan a local or replay pilot.")
    if proposal.evidence_mode == "replay":
        finding("missing_input", "Provide a bounded replay corpus at pilot launch.", blocking=False)
    for issue in session.unresolved:
        if issue.severity in {"blocking", "external_dependency"} and issue.stage in {"before_candidate", "before_pilot"}:
            finding("scientific_decision" if issue.severity == "blocking" else "missing_input",
                    f"Resolve before the pilot: {issue.question}")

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
        if capability == "human_review":
            execution = "review"
        elif definition is None or definition.status not in {CapabilityStatus.IMPLEMENTED, CapabilityStatus.OPERATOR_ONLY}:
            execution = "unavailable"
            if capability == "geocoding":
                finding("authorization", "Verify and authorize a compatible geocoding provider and approved location policy.",
                        step_id=step.step_id)
            else:
                finding("missing_capability", f"Provide an available implementation of {capability}.", step_id=step.step_id)
        elif definition.status is CapabilityStatus.OPERATOR_ONLY and contract:
            execution = "operator"
            command = f"hikari {definition.supported_operations[0]}"
        elif capability in order and contract:
            execution = "application" if capability in PRE_WORKFLOW_CAPABILITY_ORDER else "compiled"
        else:
            execution = "unavailable"
            finding("compiler_gap", f"Connect and validate an execution adapter for {capability}.", step_id=step.step_id)
        inputs, outputs = (contract.inputs, contract.outputs) if contract else ((), ())
        manual = set(contract.operator_inputs) if contract else set()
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
            if capability in scheduled or order[capability] < last_position:
                finding("dependency", f"Schedule {capability} once, in runtime order.", step_id=step.step_id)
            scheduled.add(capability)
            last_position = max(last_position, order[capability])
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
                    finding("missing_input", f"Supply {_INPUT_LABELS[artifact]} for the pilot.",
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
