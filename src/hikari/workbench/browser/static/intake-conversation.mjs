import {ISOLATED_ROLES} from "./upload-files.mjs";

const decisions = new Set(["confirm", "correct", "out_of_scope"]);

export function webRunApproval(current) {
  const intent = current.active_package.extensions?.scientific_intent;
  if (intent && !intent.evidence_modes?.includes("codex-web")) return {allowed: false};
  const isPilot = current.active.state === "approved_for_bounded_pilot";
  if (!isPilot && !intent?.pilot_only) return {allowed: true};
  const proposal = current.candidate_workflow_review;
  if (isPilot && !intent?.pilot_only && !current.active_package.location_resolution_policy &&
      current.candidate_digest === current.active.package_digest &&
      proposal?.evidence_mode === "live" && proposal.status === "ready_for_review") {
    return {allowed: true, proposal};
  }
  return {allowed: false};
}

export function intakeConversation(state, hasExamples = false) {
  const eligible = new Set(state.resources.filter(({resource}) => resource.transfer_allowed &&
    !resource.roles.some((role) => ISOLATED_ROLES.includes(role))).map(({resource_id}) => resource_id));
  const latest = new Map(state.responses.filter(({resource_id}) => !resource_id || eligible.has(resource_id))
    .map((reply) => [reply.issue_id, reply]));
  const required = state.unresolved.filter(({severity, stage}) =>
    ["blocking", "external_dependency"].includes(severity) && ["before_candidate", "before_pilot"].includes(stage))
    .sort((first, second) => second.impact - first.impact || first.issue_id.localeCompare(second.issue_id));
  const unanswered = required.filter(({issue_id}) => !decisions.has(latest.get(issue_id)?.disposition));
  const fresh = unanswered.filter(({issue_id}) => !latest.has(issue_id));
  const remaining = [...fresh, ...unanswered.filter(({issue_id}) => latest.has(issue_id))];
  const requiredIds = new Set(required.map(({issue_id}) => issue_id));
  const optional = state.unresolved.filter(({issue_id}) => !requiredIds.has(issue_id));
  const requests = state.next_resource_requests || [];
  const outstandingIds = new Set(remaining.map(({issue_id}) => issue_id));
  const requiredResources = hasExamples ? requests.filter((request) =>
    request.related_issue_ids.some((id) => outstandingIds.has(id))) : requests;
  const requiredSet = new Set(requiredResources);
  const extensionResources = requests.filter((request) => !requiredSet.has(request));
  return {latest, required, remaining, fresh, optional, requiredResources, extensionResources,
    next: fresh[0] || remaining[0]};
}

export const stageNames = {
  materials: "Materials",
  coverage: "Example coverage",
  outputs: "Output fields",
  plan: "Workflow plan",
  readiness: "Readiness",
  approval: "Approval",
};

export function workflowStages(current) {
  const state = current.intake;
  const materials = current.learning_materials;
  const counts = materials?.counts;
  const assessmentReady = Boolean(state.assessment && !state.input_changed && !state.pending_resource_ids.length);
  const report = state.feasibility;
  const currentDraft = Boolean(current.candidate_digest && report &&
    current.candidate?.package.extensions?.scientific_intent?.feasibility_basis_sha256 === report.basis_sha256 &&
    !state.input_changed);
  const approved = currentDraft && current.active?.package_digest === current.candidate_digest;

  const statuses = {
    materials: materials?.has_blockers ? "Needs attention" : assessmentReady ? "Reviewed" :
      counts?.attached_resources ? "Ready to assess" : "Add context or files",
    coverage: counts?.complete_pairs ? `${counts.complete_pairs} paired ${counts.complete_pairs === 1 ? "example" : "examples"}` :
      assessmentReady ? "Objective-led" : "Waiting for examples",
    outputs: state.intent?.output_design && !state.output_design_draft ? "Confirmed" : state.needs_output_design && !currentDraft ?
      "Review fields" : assessmentReady ? "Available" : "Waiting for assessment",
    plan: !assessmentReady ? "Waiting for assessment" : state.needs_evidence_route && !currentDraft ? "Plan web search" :
      report ? "Proposed" : "Ready to plan",
    readiness: !report ? (state.feasibility_stale ? "Recheck needed" : "Waiting for plan") :
      report.verdict === "blocked" ? "Needs attention" :
        report.verdict === "operator_assisted" ? "Operator handoff" : "Checked",
    approval: approved ? "Approved" : currentDraft ? "Draft ready" :
      current.candidate ? "Earlier draft" : "Waiting for draft",
  };
  const next = !assessmentReady ? "materials" : currentDraft ? "approval" :
    state.needs_output_design ? "outputs" : state.needs_evidence_route || !report ? "plan" : "readiness";
  return {
    items: Object.entries(stageNames).map(([id, label]) => ({id, label, status: statuses[id]})), next, currentDraft,
  };
}
