"""Typed scientific intent, intake history, and adaptation handoff."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.demonstrations.coverage import ScopeField
from hikari.initialization.models import OnboardingMode
from hikari.initialization.workflow_plan_models import EvidenceRoute, ProposedWorkflow, WorkflowFeasibilityReport
from hikari.projects.output_design import OutputDesign


Id = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=100)]
Text = Annotated[str, Field(min_length=1, max_length=2500)]
Role = Literal[
    "historical_input", "historical_output", "context", "data_dictionary", "output_template",
    "baseline", "inventory", "coverage_summary", "holdings", "execution_evidence",
    "geographic_reference", "scientific_policy", "reviewed_example", "rejected_example",
    "correction", "exploratory_evidence", "development_reference", "holdout_reference", "operational_config",
]
ISOLATED_ROLES = {"development_reference", "holdout_reference", "operational_config"}
HISTORICAL_ROLES = {"historical_input", "historical_output"}
MAX_INTAKE_RESOURCES = 480
RESOURCE_ASSESSMENT_BATCH = 60
Deliverable = Literal[
    "observations", "scientific_audit", "acquisition_brief", "harmonization_package",
    "feasibility_assessment", "evidence_bundle", "other",
]


class IntakeModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True, hide_input_in_errors=True)


class Dimension(StrEnum):
    OBJECTIVE = "scientific_objective"
    DOWNSTREAM = "downstream_use"
    DELIVERABLE = "intended_deliverable"
    UNIT = "unit_of_analysis"
    SEMANTICS = "scientific_semantics"
    SCOPE = "scientific_scope"
    BASELINE = "baseline"
    EVIDENCE = "evidence_requirements"
    METHOD = "scientific_methodology"
    UNCERTAINTY = "uncertainty"
    COMPATIBILITY = "downstream_compatibility"
    ACCEPTANCE = "acceptance_criteria"
    COMPLETION = "completion_criteria"
    GENERALIZATION = "generalization"
    GOVERNANCE = "governance"


KnowledgeType = Literal["semantic", "methodological", "epistemic"]
Severity = Literal["blocking", "pilot_compatible", "nonessential", "capability_gap", "external_dependency"]


class IntakeLimits(IntakeModel):
    max_reasoning_calls: int = Field(default=6, ge=1, le=12)
    max_feasibility_calls: int = Field(default=3, ge=1, le=8)
    max_resources: int = Field(default=MAX_INTAKE_RESOURCES, ge=1, le=MAX_INTAKE_RESOURCES)
    max_questions_per_round: int = Field(default=3, ge=1, le=5)
    max_resource_requests_per_round: int = Field(default=2, ge=1, le=4)
    timeout_seconds: int = Field(default=150, ge=15, le=180)


class IntakeInput(IntakeModel):
    project_id: Id
    workflow_id: Id
    objective: str = Field(default="", max_length=4000)
    downstream_use: str = Field(default="", max_length=2500)
    context: str = Field(default="", max_length=7000)
    starting_points: tuple[Literal["create", "validate", "discover", "update", "assess", "other"], ...] = Field(
        default=(), max_length=6,
    )
    desired_deliverables: tuple[Deliverable, ...] = Field(default=(), max_length=7)
    mode: OnboardingMode = OnboardingMode.OBJECTIVE_DRIVEN
    allow_live_evidence: bool = False
    require_complete_rows: bool = False
    evidence_route: EvidenceRoute | None = None
    output_design: OutputDesign | None = None
    example_scope_fields: tuple[ScopeField, ...] | None = Field(default=None, max_length=2)
    limits: IntakeLimits = Field(default_factory=IntakeLimits)

    @model_validator(mode="after")
    def requires_intent(self) -> IntakeInput:
        if not self.objective and self.mode == OnboardingMode.OBJECTIVE_DRIVEN:
            raise ValueError("Describe the scientific objective or start with historical examples.")
        if len(set(self.desired_deliverables)) != len(self.desired_deliverables):
            raise ValueError("Choose each intended deliverable once.")
        return self


class IntakeResource(IntakeModel):
    name: str = Field(min_length=1, max_length=180)
    source_path: str = Field(default="", max_length=500)
    roles: tuple[Role, ...] = Field(default=(), max_length=8)
    request_id: Id | None = None
    pair: str = Field(default="", max_length=80)
    transfer_allowed: bool = False

    @model_validator(mode="after")
    def isolated_roles_are_exclusive(self) -> IntakeResource:
        if set(self.roles) & ISOLATED_ROLES and len(set(self.roles)) > 1:
            raise ValueError("Keep evaluation and operational resources separate from scientific intake materials.")
        if len(self.roles) != len(set(self.roles)):
            raise ValueError("Resource roles must be unique.")
        if self.source_path:
            parts = self.source_path.split("/")
            if (parts[-1] != self.name or not self.source_path.isprintable()
                or "\\" in self.source_path or any(part in {"", ".", ".."} for part in parts)):
                raise ValueError("Supply a relative resource path ending in the file name.")
        return self


class ResourceRecord(IntakeModel):
    resource_id: Id
    resource: IntakeResource
    sha256: str = Field(pattern="^[a-f0-9]{64}$")
    byte_count: int = Field(gt=0)

    @property
    def eligible_for_reasoning(self) -> bool:
        return self.resource.transfer_allowed and not ISOLATED_ROLES.intersection(self.resource.roles)


class Interpretation(IntakeModel):
    interpretation: Text
    consequence: Text
    supporting_refs: tuple[Id, ...] = Field(default=(), max_length=8)
    contradictory_refs: tuple[Id, ...] = Field(default=(), max_length=8)


class ScientificIssue(IntakeModel):
    issue_id: Id
    dimension: Dimension
    knowledge_type: KnowledgeType
    requirement: Text
    question: Text
    why: Text
    alternatives: tuple[Interpretation, ...] = Field(min_length=2, max_length=5)
    severity: Severity
    stage: Literal["before_candidate", "before_pilot", "before_recurring", "after_result"] = "before_candidate"
    impact: int = Field(ge=1, le=100)
    provisional_assumption: Text | None = None
    resolution_mechanisms: tuple[Literal["ask", "inspect_resource", "explore", "scientist_review"], ...] = ()

    @property
    def requires_bounded_pilot(self) -> bool:
        return self.severity == "pilot_compatible" or (
            self.stage == "before_recurring" and self.severity in {"blocking", "external_dependency"}
        )


class ResourceRequest(IntakeModel):
    request_id: Id
    roles: tuple[Role, ...] = Field(min_length=1, max_length=5)
    description: Text
    reason: Text
    minimum_scope: Text
    related_issue_ids: tuple[Id, ...] = Field(default=(), max_length=8)
    formats: tuple[Text, ...] = Field(default=(), max_length=6)
    alternatives: tuple[Text, ...] = Field(default=(), max_length=4)
    sample_sufficient: bool = True
    access_constraints: Text | None = None


class RequirementAssessment(IntakeModel):
    requirement_id: Id
    dimension: Dimension
    knowledge_type: KnowledgeType
    statement: Text
    origin: Literal["objective", "resource_interpretation", "demonstration_induction", "model_proposal"]
    scope: Literal["project", "workflow", "task"]
    supporting_refs: tuple[Id, ...] = Field(default=(), max_length=8)
    condition: Text | None = None


class ResolutionCandidate(IntakeModel):
    issue_id: Id
    resource_id: Id
    proposed_answer: Text
    supporting_excerpt: Text


class ResourceReview(IntakeModel):
    resource_id: Id
    suggested_role: Role | None = None
    usefulness: Literal["primary", "supporting", "skip", "uncertain"]
    reason: str = Field(min_length=1, max_length=240)


class EvidenceRouteProposal(IntakeModel):
    route: EvidenceRoute
    reason: Text
    supporting_refs: tuple[Id, ...] = Field(default=(), max_length=8)


class MaterialObservation(IntakeModel):
    statement: str = Field(min_length=1, max_length=500)
    supporting_refs: tuple[Id, ...] = Field(min_length=1, max_length=8)


class MaterialReadback(IntakeModel):
    observed: tuple[MaterialObservation, ...] = Field(max_length=5)
    inferred_process: str | None = Field(default=None, max_length=1200)
    uncertainty: str | None = Field(default=None, max_length=500)

    def scoped(self, resource_ids: set[str]) -> MaterialReadback | None:
        observed = tuple(item for item in self.observed if set(item.supporting_refs) <= resource_ids)
        if not observed:
            return None
        if observed != self.observed:
            return self.model_copy(update={"observed": observed, "inferred_process": None, "uncertainty": None})
        return self


class Understanding(IntakeModel):
    understanding: Text
    deliverables: tuple[Deliverable, ...] = Field(max_length=8)
    operations: tuple[Id, ...] = Field(max_length=16)
    requirements: tuple[RequirementAssessment, ...] = Field(max_length=24)
    issues: tuple[ScientificIssue, ...] = Field(max_length=16)
    resource_requests: tuple[ResourceRequest, ...] = Field(max_length=12)
    acceptance_checks: tuple[Text, ...] = Field(max_length=12)
    unit_of_analysis: Text | None = None
    variable_parameters: tuple[Text, ...] = Field(default=(), max_length=12)
    completion_criteria: tuple[Text, ...] = Field(default=(), max_length=12)
    exploratory_objective: Text | None = None
    material_readback: MaterialReadback | None = None
    evidence_route_proposal: EvidenceRouteProposal | None = None
    output_design_proposal: OutputDesign | None = None
    proposed_resolutions: tuple[ResolutionCandidate, ...] = Field(default=(), max_length=12)
    resource_reviews: tuple[ResourceReview, ...] = Field(default=(), max_length=MAX_INTAKE_RESOURCES)

    def transfer_view(self, eligible_resource_ids: set[str]) -> dict[str, Any]:
        payload = self.model_dump(mode="json")
        for key in ("proposed_resolutions", "resource_reviews"):
            payload[key] = [entry for entry in payload[key] if entry["resource_id"] in eligible_resource_ids]
        if self.evidence_route_proposal and set(self.evidence_route_proposal.supporting_refs) - eligible_resource_ids:
            payload["evidence_route_proposal"] = None
        if self.material_readback:
            readback = self.material_readback.scoped(eligible_resource_ids)
            payload["material_readback"] = readback.model_dump(mode="json") if readback else None
        return payload

    @model_validator(mode="after")
    def unique_ids(self) -> Understanding:
        for identifiers in (
            [item.issue_id for item in self.issues], [item.requirement_id for item in self.requirements],
            [item.request_id for item in self.resource_requests], list(self.operations), list(self.deliverables),
        ):
            if len(identifiers) != len(set(identifiers)):
                raise ValueError("Assessment contains repeated identifiers or selections.")
        return self


class ScientistResponse(IntakeModel):
    issue_id: Id
    disposition: Literal["confirm", "answer", "correct", "resource", "defer", "unknown", "out_of_scope"]
    text: str = Field(default="", max_length=4000)
    resource_id: Id | None = None
    actor: Id = "scientist"

    @model_validator(mode="after")
    def check_response(self) -> ScientistResponse:
        if self.disposition in {"confirm", "answer", "correct", "out_of_scope"} and not self.text:
            raise ValueError("Enter a scientific interpretation or correction.")
        if self.disposition == "resource" and self.resource_id is None:
            raise ValueError("Select a resource for the response.")
        return self


class ProjectConvention(IntakeModel):
    convention_id: Id
    statement: Text


class ProjectConventions(IntakeModel):
    version: int = Field(default=0, ge=0)
    confirmed_by: Id = "scientist"
    rationale: str = Field(default="", max_length=2500)
    rules: tuple[ProjectConvention, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def check_conventions(self) -> ProjectConventions:
        if len({item.convention_id for item in self.rules}) != len(self.rules):
            raise ValueError("Project convention identifiers must be unique.")
        if self.rules and not self.rationale:
            raise ValueError("Record why these project conventions should persist.")
        return self


class ScientificTaskBrief(IntakeModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    session_id: Id
    revision: int = Field(ge=1)
    intent: IntakeInput
    assessment: Understanding
    unresolved: tuple[ScientificIssue, ...]
    responses: tuple[ScientistResponse, ...]
    resources: tuple[ResourceRecord, ...]
    capability_gaps: tuple[str, ...]
    project_conventions: ProjectConventions = Field(default_factory=ProjectConventions)
    readiness: Literal["awaiting_scientist", "ready_for_candidate", "budget_exhausted", "needs_interpretation"]
    pilot_assumptions_acknowledged: bool = False
    evidence_access_defaults: tuple[str, ...] = ("local", "replay")
    review_required: Literal[True] = True
    feasibility: WorkflowFeasibilityReport | None = None


WorkflowStage = Literal["materials", "coverage", "outputs", "plan", "readiness", "approval"]


class EvidenceRouteEdit(IntakeModel):
    kind: Literal["evidence_route"]
    route: EvidenceRoute


class ResourceRoleEdit(IntakeModel):
    kind: Literal["resource_role"]
    resource_id: Id
    role: Role


class ExampleScopeEdit(IntakeModel):
    kind: Literal["example_scope"]
    fields: tuple[ScopeField, ...] | None = Field(max_length=2)


class IntentTextEdit(IntakeModel):
    kind: Literal["intent_text"]
    field: Literal["objective", "context", "downstream_use"]
    value: str = Field(max_length=7000)


class OutputDesignEdit(IntakeModel):
    kind: Literal["output_design"]
    design: OutputDesign
    out_of_scope_issue_ids: tuple[Id, ...] = Field(default=(), max_length=16)


class WorkflowProposalEdit(IntakeModel):
    kind: Literal["workflow_proposal"]
    proposal: ProposedWorkflow


class WorkflowConnection(IntakeModel):
    from_step_id: Id
    to_step_id: Id
    repeat: bool = False


class CompleteRowsEdit(IntakeModel):
    kind: Literal["complete_rows"]
    enabled: bool = True


WorkflowEdit = (
    EvidenceRouteEdit | ResourceRoleEdit | ExampleScopeEdit | IntentTextEdit | OutputDesignEdit | WorkflowProposalEdit
    | CompleteRowsEdit
)


class WorkflowFeedbackReply(IntakeModel):
    message: Text
    edit: WorkflowEdit | None = None
    decision: Literal["confirm", "out_of_scope"] | None = None
    decision_text: Text | None = None


class WorkflowFeedbackTurn(IntakeModel):
    turn_id: Id
    stage: WorkflowStage
    step_id: Id | None = None
    edge: WorkflowConnection | None = None
    question_id: Id | None = None
    answered_issue_id: Id | None = None
    confirmed_response: ScientistResponse | None = None
    message: Text
    reply: WorkflowFeedbackReply
    review_revision: int = Field(ge=1)
    resource_refs: tuple[Id, ...] = Field(default=(), max_length=MAX_INTAKE_RESOURCES)
    transfer_scope_revision: int = Field(ge=0)
    applied: bool = False
    plan_review: WorkflowFeasibilityReport | None = None


class IntakeSession(IntakeModel):
    session_id: Id
    revision: int = 1
    transfer_scope_revision: int = Field(default=0, ge=0)
    intent: IntakeInput
    assessment: Understanding | None = None
    unresolved: tuple[ScientificIssue, ...] = ()
    responses: tuple[ScientistResponse, ...] = ()
    resources: tuple[ResourceRecord, ...] = ()
    assessed_resource_ids: tuple[Id, ...] = ()
    capability_gaps: tuple[str, ...] = ()
    project_conventions: ProjectConventions = Field(default_factory=ProjectConventions)
    reasoning_calls: int = 0
    feasibility_calls: int = 0
    feedback_turns: tuple[WorkflowFeedbackTurn, ...] = ()
    feedback_decision_schema: Literal[1] = 1
    output_design_draft: OutputDesignEdit | None = None
    feasibility: WorkflowFeasibilityReport | None = None
    applied_plan_revision: int | None = Field(default=None, ge=1)
    pending_call: int | None = None
    input_changed: bool = True
    last_backend: str | None = None
    last_backend_version: str | None = None
    last_usage: dict[str, int | None] | None = None
    last_error: str | None = None
    last_warnings: tuple[str, ...] = ()

    @property
    def needs_output_design(self) -> bool:
        return bool(
            self.output_design_draft
            or (self.assessment and "observations" in self.assessment.deliverables and self.intent.output_design is None)
        )

    @property
    def planned_evidence_route(self) -> EvidenceRoute | None:
        if self.intent.evidence_route is not None:
            return self.intent.evidence_route
        proposal = self.assessment.evidence_route_proposal if self.assessment and not self.input_changed else None
        if proposal and (proposal.supporting_refs or self.intent.objective or self.intent.context):
            eligible = {item.resource_id for item in self.resources if item.eligible_for_reasoning}
            if set(proposal.supporting_refs) <= eligible:
                return proposal.route
        return None

    @property
    def needs_evidence_route(self) -> bool:
        return self.planned_evidence_route is None and bool(
            self.assessment and set(self.assessment.operations) & {
                "information_discovery", "information_acquisition", "document_parsing", "evidence_extraction",
            }
        )

    @property
    def pending_resource_ids(self) -> tuple[str, ...]:
        assessed = set(self.assessed_resource_ids)
        if "assessed_resource_ids" not in self.model_fields_set and self.assessment and not self.input_changed:
            # Earlier snapshots assessed all eligible files in one call.
            return ()
        return tuple(record.resource_id for record in self.resources
                     if record.eligible_for_reasoning and record.resource_id not in assessed)

    @property
    def blockers(self) -> tuple[ScientificIssue, ...]:
        return tuple(issue for issue in self.unresolved if issue.stage == "before_candidate"
                     and issue.severity in {"blocking", "external_dependency"})

    @property
    def questions(self) -> tuple[ScientificIssue, ...]:
        seen = {item.issue_id for item in self.responses}
        ordered = sorted(
            (item for item in self.unresolved if item.issue_id not in seen
             and item.severity not in {"capability_gap", "nonessential"} and item.stage != "after_result"),
            key=lambda item: (item.severity not in {"blocking", "external_dependency"}, -item.impact, item.issue_id),
        )
        return tuple(ordered[:self.intent.limits.max_questions_per_round])

    @property
    def readiness(self) -> Literal["awaiting_scientist", "ready_for_candidate", "budget_exhausted", "needs_interpretation"]:
        if not self.input_changed and self.assessment and self.assessment.deliverables and not self.blockers:
            return "ready_for_candidate"
        if self.reasoning_calls >= self.intent.limits.max_reasoning_calls:
            return "budget_exhausted"
        if not self.input_changed and self.assessment:
            return "awaiting_scientist"
        return "needs_interpretation"
