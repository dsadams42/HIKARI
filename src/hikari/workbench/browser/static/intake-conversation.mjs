import {contextFilesForAssessment, historicalExamplesForAssessment, ISOLATED_ROLES, recommendedForAssessment} from "./upload-files.mjs";

const decisions = new Set(["confirm", "correct", "out_of_scope"]);

export function initialAssessmentSelection(state) {
  if (state.assessment || state.pending_call || state.resources.some(({resource}) => resource.transfer_allowed)) return null;
  const examples = historicalExamplesForAssessment(state.resources);
  const contexts = contextFilesForAssessment(state.resources);
  return examples.length || contexts.length ? {examples, contexts} : null;
}

export function assessmentFileIds(examples, contexts) {
  return [...new Set([...examples.flatMap(({inputId, outputId}) => [inputId, outputId]),
    ...contexts.map(({resource_id}) => resource_id)])];
}

export function newFileAssessmentChoices(state) {
  const fresh = new Set(state.newly_attached_resource_ids || []);
  if (!fresh.size) return [];
  const records = new Map(state.resources.map((item) => [item.resource_id, item]));
  const choices = new Map();
  for (const {inputId, outputId, needsPair} of historicalExamplesForAssessment(state.resources)) {
    if (needsPair) continue;
    const local = [records.get(inputId), records.get(outputId)].filter(({resource}) => !resource.transfer_allowed);
    if (local.length && local.every(({resource_id}) => fresh.has(resource_id))) {
      choices.set(local[0].resource_id, local);
    }
  }
  const result = [];
  for (const record of state.resources) {
    const {resource_id, resource} = record;
    if (!fresh.has(resource_id) || resource.transfer_allowed || !recommendedForAssessment(resource) ||
        resource.roles.some((role) => ISOLATED_ROLES.includes(role))) continue;
    if (choices.has(resource_id)) result.push(choices.get(resource_id));
    else if (!resource.roles.some((role) => ["historical_input", "historical_output"].includes(role))) result.push([record]);
  }
  return result;
}

export function requestsFileReassessment(text) {
  const message = text.toLowerCase().replace(/[‐‑‒–—]/g, "-");
  if (/\b(?:don't|don’t|do not|no need to)\s+(?:re[- ]?)?(?:review|assess|read|check)\b/.test(message)) return false;
  return /\b(?:re[- ]?(?:review|assess|read|check)|(?:review|assess|read|check)\s+(?:them\s+)?again|take another look|look again)\b/.test(message) ||
    /\b(?:review|assess|read|check|look at|take another look at)\b[^.?!]*\b(?:new|additional|added|uploaded|those|these)\b[^.?!]*\b(?:files?|materials?|uploads?|attachments?)\b/.test(message) ||
    /\b(?:review|assess|read|check|look at)\b[^.?!]*\b(?:files?|materials?|uploads?|attachments?)\b[^.?!]*\b(?:added|uploaded)\b/.test(message);
}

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
  const live = (state.planned_evidence_route || state.feasibility?.proposal.evidence_mode) === "live";
  const required = state.unresolved.filter(({severity, stage}) => {
    const blocking = ["blocking", "external_dependency"].includes(severity);
    return blocking && ["before_candidate", "before_pilot"].includes(stage) ||
      live && (severity === "pilot_compatible" || blocking && stage === "before_recurring");
  })
    .sort((first, second) => second.impact - first.impact || first.issue_id.localeCompare(second.issue_id));
  const unanswered = required.filter(({issue_id}) => !decisions.has(latest.get(issue_id)?.disposition));
  const fresh = unanswered.filter(({issue_id}) => !latest.has(issue_id));
  const remaining = [...fresh, ...unanswered.filter(({issue_id}) => latest.has(issue_id))];
  const requiredIds = new Set(required.map(({issue_id}) => issue_id));
  const optional = state.unresolved.filter(({issue_id}) => !requiredIds.has(issue_id));
  const optionalIds = new Set(optional.map(({issue_id}) => issue_id));
  const excluded = new Set(state.output_design_draft?.out_of_scope_issue_ids || []);
  const openQuestions = remaining.filter(({issue_id}) => !excluded.has(issue_id));
  const outstandingIds = new Set(openQuestions.map(({issue_id}) => issue_id));
  const requests = state.next_resource_requests || [];
  const requiredResources = requests.filter(({related_issue_ids: related}) =>
    related.length ? related.some((id) => outstandingIds.has(id)) : !hasExamples);
  const requiredSet = new Set(requiredResources);
  const extensionResources = requests.filter((request) => !requiredSet.has(request) &&
    (!request.related_issue_ids.length || request.related_issue_ids.some((id) => optionalIds.has(id) && !excluded.has(id))));
  const assessmentRevision = state.history?.find(({event, revision}) =>
    event === "assessment_recorded" && revision > (state.transfer_scope_revision || 0))?.revision;
  const hasReadbackReply = state.feedback_turns?.some(({review_revision}) => review_revision > assessmentRevision);
  const filesPending = Boolean(state.pending_resource_ids?.length);
  const awaitingReadback = !filesPending && Boolean(state.assessment?.material_readback && assessmentRevision &&
    !hasReadbackReply && !state.responses.length && !state.feasibility);
  const questionsVisible = !awaitingReadback && !filesPending;
  const next = questionsVisible ? openQuestions[0] || null : null;
  return {latest, required, remaining, fresh, optional, requiredResources, extensionResources,
    awaitingReadback, next, questionCount: questionsVisible ? openQuestions.length : 0,
    questionResources: next ? requiredResources.filter(({related_issue_ids}) =>
      related_issue_ids.includes(next.issue_id)) : [],
    standaloneRequest: questionsVisible && !next ? requiredResources.find(({related_issue_ids}) =>
      !related_issue_ids.length) : null};
}

export function historicalSourceTurn(current, {
  awaitingReadback = false, busy = false, currentDraft = false, skippedScope = null,
} = {}) {
  const {intake, learning_materials: materials} = current;
  const status = materials?.source_review;
  if (!status?.cited_source_count || !intake?.assessment || intake.input_changed ||
      intake.pending_call || intake.pending_resource_ids?.length || awaitingReadback || busy || currentDraft) return null;

  const pairs = materials.example_coverage.examples
    .map(({input_resource_id, output_resource_id}) => [input_resource_id, output_resource_id]).sort();
  const scope = JSON.stringify([intake.transfer_scope_revision, pairs]);
  const lastJob = current.jobs?.[0];
  const linkingStopped = lastJob?.kind === "historical-source-linking" &&
    ["failed", "interrupted"].includes(lastJob.state);
  const action = status.semantic_linking_enabled && !linkingStopped ? "complete" :
    skippedScope === scope ? "skipped" : status.reviewed_source_count ? "link" : "review";
  return {action, scope, status};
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
    !state.input_changed && !current.candidate_historical_evidence_changed);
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
