"""Form a candidate package from the latest scientist-reviewed intake revision."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from hikari.adaptation.single_pass import SinglePassAdapter
from hikari.backends.base import ReasoningBackend
from hikari.core.capability_registry import default_capability_registry
from hikari.core.capabilities import IMPLEMENTED_CAPABILITIES
from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DemonstrationCollection
from hikari.initialization.brief import validate_task_brief
from hikari.initialization.elicitation import Elicitation
from hikari.initialization.elicitation_models import (
    Dimension, Interpretation, ResourceRecord, ScientificIssue, ScientificTaskBrief,
)
from hikari.initialization.formulation import ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import InitializationOutcome, ProjectInitializationService
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import package_digest
from hikari.projects.models import ProjectPackage

if TYPE_CHECKING:
    from hikari.initialization.elicitation_models import IntakeSession


def _demonstrations(engine: Elicitation, session: IntakeSession, root: Path) -> DemonstrationCollection | None:
    pairs: dict[str, dict[str, ResourceRecord]] = {}
    for record in session.resources:
        roles = set(record.resource.roles) & {"historical_input", "historical_output"}
        if not roles or not record.resource.transfer_allowed:
            continue
        if not record.resource.pair or len(roles) != 1:
            raise ValueError("Each historical file needs one role and a pair name.")
        role = next(iter(roles))
        pair = pairs.setdefault(record.resource.pair.casefold(), {})
        if role in pair:
            raise ValueError("A historical pair contains two files with the same role.")
        pair[role] = record
    if not pairs:
        return None
    if any(len(pair) != 2 for pair in pairs.values()):
        raise ValueError("Provide both historical files for each pair or reclassify the incomplete pair as context.")
    source = root / "demonstrations"
    for number, pair in enumerate(pairs.values(), 1):
        target = source / f"example-{number:03d}"
        target.mkdir(parents=True, exist_ok=False)
        for role, filename in (("historical_input", "input.json"), ("historical_output", "output.csv")):
            (target / filename).write_bytes(engine.approved_content(pair[role]))
    return ingest_collection(source, root / "ingestion", project_id=session.intent.project_id)


def build_guided_workflow(
    engine: Elicitation,
    session_id: str,
    *,
    project_name: str,
    authorized: bool,
    acknowledge_pilot_assumptions: bool,
    output: Path,
    backend: ReasoningBackend,
) -> tuple[InitializationOutcome, ScientificTaskBrief]:
    if not authorized:
        raise ValueError("Explicitly authorize transferring the selected intake material before building a workflow.")
    brief = engine.brief(session_id, acknowledge_pilot_assumptions=acknowledge_pilot_assumptions)
    validate_task_brief(brief, brief.intent.project_id)
    session = engine.load(session_id, brief.revision)
    if session.project_conventions != engine.conventions(session.intent.project_id):
        raise ValueError("Adopt the latest shared project conventions and reassess before building.")
    output.mkdir(parents=True, exist_ok=False)
    # Record the exact reviewed brief even if preparation or reasoning subsequently fails.
    (output / "scientific-task-brief.json").write_text(brief.model_dump_json(), encoding="utf-8")
    collection = _demonstrations(engine, session, output)
    supporting = engine.supporting_materials(session, include_historical=False)
    if collection is not None:
        mode = OnboardingMode.HYBRID if session.intent.objective else OnboardingMode.DEMONSTRATION_DRIVEN
    elif session.intent.mode is OnboardingMode.DEMONSTRATION_DRIVEN:
        if not session.intent.objective:
            raise ValueError("Confirm at least one authorized historical pair or add a scientific objective.")
        mode = OnboardingMode.OBJECTIVE_DRIVEN
    else:
        mode = session.intent.mode
    request = ProjectInitializationRequest(
        project_id=session.intent.project_id, project_name=project_name, mode=mode,
        objective=session.intent.objective or None, intended_downstream_use=session.intent.downstream_use or None,
        supplementary_context=session.intent.context or None,
        supporting_artifact_ids=tuple(item["artifact_id"] for item in supporting),
        demonstration_collection_id=collection.collection_id if collection else None,
    )
    capabilities = default_capability_registry()
    outcome = ProjectInitializationService(
        formulation_service=ProjectFormulationService(backend, capabilities),
        demonstration_adapter=SinglePassAdapter(backend, capabilities),
    ).initialize(request, collection=collection, supporting_materials=supporting, scientific_task_brief=brief)
    if outcome.formulation_report:
        blockers = set(outcome.package.extensions.get("blocking_unresolved_issue_ids", ()))
        issues = tuple(
            ScientificIssue(
                issue_id=f"candidate-{hashlib.sha256(question.question_id.encode()).hexdigest()[:16]}",
                dimension=Dimension.METHOD, knowledge_type="methodological",
                requirement=question.unresolved_requirement, question=question.question, why=question.why_it_matters,
                severity="blocking", impact=question.priority,
                alternatives=tuple(Interpretation(interpretation=option, consequence=consequence)
                    for option, consequence in zip(
                        question.candidate_interpretations, question.downstream_consequences, strict=True,
                    )),
                resolution_mechanisms=("ask", "scientist_review"),
            )
            for question in outcome.formulation_report.clarification_questions
            if question.question_id in blockers
        )
        if issues:
            engine.add_candidate_issues(session_id, issues)
    # Workflow version identifiers keep siblings from competing for one project version.
    lineage = hashlib.sha256(brief.intent.workflow_id.encode()).hexdigest()[:12]
    version = f"0.1.{brief.revision}-workflow-{lineage}"
    outcome = outcome.model_copy(update={
        "package": outcome.package.model_copy(update={"package_version": version}),
        "ledger": outcome.ledger.model_copy(update={
            "assertions": tuple(item.model_copy(update={"project_package_versions": (version,)})
                                for item in outcome.ledger.assertions),
        }),
    })
    (output / "project-package.json").write_text(outcome.package.model_dump_json(indent=2), encoding="utf-8")
    (output / "knowledge-ledger.json").write_text(outcome.ledger.model_dump_json(indent=2), encoding="utf-8")
    return outcome, brief


def approve_workflow_candidate(
    registry: PackageLifecycleRegistry, package: ProjectPackage, *, actor: str, rationale: str, pilot: bool = False,
) -> str:
    if not actor.strip() or not rationale.strip():
        raise ValueError("Approval requires your reviewer name and rationale.")
    intent = package.extensions.get("scientific_intent", {})
    if intent.get("intake_capability_gaps"):
        raise ValueError("Resolve the workflow capability gaps before approving execution.")
    if intent.get("blocking_before_pilot") or package.extensions.get("blocking_unresolved_issue_ids"):
        raise ValueError("Resolve the scientific questions marked as blocking before execution.")
    if intent.get("pilot_only") and not pilot:
        raise ValueError("This provisional methodology requires explicit supervised pilot approval.")
    digest = package_digest(package)
    try:
        state = registry.describe(digest)
    except KeyError:
        state = registry.register(package)
    if state.state is PackageState.CANDIDATE:
        state = registry.validate(digest, actor=actor, rationale=rationale)
    if state.state is PackageState.VALIDATED:
        available = set(IMPLEMENTED_CAPABILITIES)
        if package.location_resolution_policy is not None:
            available.add("geocoding")
        state = registry.mark_executable(digest, available_capabilities=available, actor=actor, rationale=rationale)
    if pilot:
        if state.state is PackageState.EXECUTABLE:
            registry.approve_pilot(digest, actor=actor, rationale=rationale)
        elif state.state is not PackageState.APPROVED_PILOT:
            raise ValueError("This version already has a different approval state. Review or revise it before choosing a pilot.")
    elif state.state in {PackageState.EXECUTABLE, PackageState.APPROVED_PILOT}:
        registry.approve(digest, actor=actor, rationale=rationale)
    registry.select_for_execution(digest, actor=actor, rationale=rationale)
    return digest
