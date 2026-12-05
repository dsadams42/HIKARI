"""Generate advisory candidate treatments from the reviewed workflow and training view."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from hikari.compiler.compiler import (
    PRE_WORKFLOW_CAPABILITY_ORDER,
    selectable_workflow_capabilities,
)
from hikari.core.capability_registry import default_capability_registry
from hikari.demonstrations.models import DemonstrationCollection
from hikari.initialization.elicitation_models import ScientificTaskBrief
from hikari.initialization.workflow_plan_models import EvidenceRoute

HypothesisStrategy = Literal["predefined", "task_conditioned"]
Component = Literal["G", "K", "R", "P", "V"]
HYPOTHESIS_STRATEGIES: tuple[HypothesisStrategy, ...] = ("predefined", "task_conditioned")
PREDEFINED_HYPOTHESES = (
    ("direct-evidence", "Test the simplest supported workflow that satisfies every reviewed requirement."),
    ("targeted-follow-up", "Test a bounded, field-targeted evidence acquisition policy where missing evidence matters."),
    ("evidence-verification", "Test a workflow that allocates effort to evidence verification and conflict handling."),
)


class TaskCharacterization(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_route: EvidenceRoute
    reviewed_capabilities: tuple[str, ...]
    conditional_requirement_ids: tuple[str, ...]
    open_scientific_issue_ids: tuple[str, ...]
    complete_rows: bool
    example_ids: tuple[str, ...]
    output_formats: tuple[str, ...]
    supervision_modalities: tuple[str, ...]


class CandidateHypothesis(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    direction: str
    rationale: str
    components: tuple[Component, ...]
    capabilities: tuple[str, ...]
    motivators: tuple[str, ...]


def characterize_task(
    brief: ScientificTaskBrief, training_view: DemonstrationCollection | None,
) -> TaskCharacterization:
    if brief.feasibility is None:
        raise ValueError("Candidate hypotheses require a reviewed workflow plan.")
    proposal = brief.feasibility.proposal
    selectable = set(selectable_workflow_capabilities(
        default_capability_registry(), local_evidence=proposal.evidence_mode == "local",
    ))
    examples = training_view.demonstrations if training_view else ()
    formats = {product.file_format for item in examples for product in item.products}
    formats.update(item.task_output.file_format for item in examples if item.task_output is not None)
    return TaskCharacterization(
        evidence_route=proposal.evidence_mode,
        reviewed_capabilities=tuple(dict.fromkeys(
            item.step.capability_id for item in brief.feasibility.steps
            if item.execution in {"application", "compiled"} and item.step.capability_id in selectable
        )),
        conditional_requirement_ids=tuple(item.requirement_id for item in brief.assessment.requirements if item.condition),
        open_scientific_issue_ids=tuple(item.issue_id for item in brief.unresolved),
        complete_rows=brief.intent.require_complete_rows,
        example_ids=tuple(item.demonstration_id for item in examples),
        output_formats=tuple(sorted(formats)),
        supervision_modalities=tuple(sorted({sidecar.kind.value for item in examples for sidecar in item.training_supervision})),
    )


def conditioned_hypotheses(task: TaskCharacterization) -> tuple[CandidateHypothesis, ...]:
    """Propose directions. Compilation and replay determine realized diversity."""
    approved = task.reviewed_capabilities
    conditional = tuple(f"requirement:{item}" for item in task.conditional_requirement_ids)
    examples = tuple(f"episode:{item}" for item in task.example_ids)
    issues = tuple(f"issue:{item}" for item in task.open_scientific_issue_ids)
    modalities = tuple(f"supervision:{item}" for item in task.supervision_modalities)
    basis = (f"route:{task.evidence_route}", *conditional, *examples, *issues, *modalities)
    has_contrast = bool({"contrast", "correction"} & set(task.supervision_modalities))

    def prioritize(
        primary: CandidateHypothesis, follow_up: CandidateHypothesis, verification: CandidateHypothesis,
    ) -> tuple[CandidateHypothesis, ...]:
        # Keep the simple strategy in every population. Allocate the other slot
        # to verification when the selected examples expose contrast or correction.
        if has_contrast:
            return primary, verification, follow_up
        return primary, follow_up, verification

    def hypothesis(
        identifier: str, direction: str, rationale: str, components: tuple[Component, ...], *drivers: str,
    ) -> CandidateHypothesis:
        return CandidateHypothesis(
            id=identifier, direction=direction, rationale=rationale, components=components,
            capabilities=tuple(item for item in approved if item in drivers),
            motivators=(*basis, *(f"reviewed_capability:{item}" for item in drivers)),
        )

    if "deterministic_transformation" in approved:
        transform = "deterministic_transformation"
        return prioritize(
            hypothesis("explicit-derivation", "Bind the approved deterministic derivation to typed operands and units.",
                       "A reviewed derivation can be implemented as a reproducible calculation.", ("G", "R"), transform),
            hypothesis("scope-guarded-derivation", "Gate each derivation on compatible, complete lineage. Preserve unresolved operands.",
                       "Scope mismatches or missing operands can invalidate the calculation.", ("K", "R", "V"), transform),
            hypothesis("verified-derivation", "Use the same approved calculation and explicitly validate its premises and result.",
                       "The candidate can make admissibility and abstention independently inspectable.", ("R", "V"), transform),
        )
    if "evidence_synthesis" in approved:
        synthesis = "evidence_synthesis"
        return prioritize(
            hypothesis("scoped-synthesis", "Synthesize only operands that meet the approved scope and lineage rules.",
                       "The reviewed task depends on combining evidence within a common scope.", ("G", "R"), synthesis),
            hypothesis("conflict-aware-synthesis", "Preserve conflicting operands and surface unsupported synthesis as unresolved.",
                       "Reports can disagree within the same relevant scope.", ("K", "V"), synthesis),
            hypothesis("synthesis-verification", "Verify the provenance and compatibility of every synthesis premise.",
                       "Evidence can look compatible while matching different entities, periods, or measures.", ("G", "V"), synthesis),
        )
    if "information_acquisition" in approved:
        acquisition = "information_acquisition"
        extraction = tuple(item for item in approved if item == "evidence_extraction")
        return prioritize(
            hypothesis("single-pass-discovery", "Use the simplest discovery policy that satisfies every required continuation rule.",
                       "The initial evidence may provide complete support.", ("G", "P"), acquisition, *extraction),
            hypothesis("field-targeted-discovery", "Follow shortfalls with bounded queries for the missing fields.",
                       ("The reviewed task requires complete rows across its required fields." if task.complete_rows
                        else "The task may need further evidence when an initial source has incomplete coverage."),
                       ("P", "V"), acquisition, *extraction),
            hypothesis("source-verified-discovery", "Compare admissible sources and preserve unresolved conflicts within budget.",
                       "Initial discovery can retrieve weak or incompatible evidence.", ("K", "V"), acquisition, *extraction),
        )

    runtime = tuple(item for item in approved if item not in PRE_WORKFLOW_CAPABILITY_ORDER)
    return prioritize(
        hypothesis("direct-local-analysis", "Run the reviewed operations on supplied evidence and preserve its lineage.",
                   "The supplied inputs already delimit the evidence available to the task.", ("G",), *runtime),
        hypothesis("conditional-local-analysis", "Make reviewed conditional requirements, missing fields, and abstention visible.",
                   "The same supplied inputs can support different fields under different conditions.", ("G", "K", "V"), *runtime),
        hypothesis("scope-validated-analysis", "Make scope and evidence applicability explicit before retaining a result.",
                   "Available evidence can differ in entity, period, or admissibility.", ("K", "V"), *runtime),
    )
