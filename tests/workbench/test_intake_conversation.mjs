import assert from "node:assert/strict";
import test from "node:test";
import {intakeConversation, webRunApproval} from "../../src/hikari/workbench/browser/static/intake-conversation.mjs";

const issue = (issue_id, impact, {severity = "blocking", stage = "before_candidate"} = {}) =>
  ({issue_id, impact, severity, stage, question: issue_id});
const response = (issue_id, disposition, resource_id = null) => ({issue_id, disposition, resource_id});

test("allows web runs for recurring approvals that permit web discovery", () => {
  const approved = (intent) => ({active: {state: "approved_for_supervised_experimentation", package_digest: "approved"},
    active_package: {extensions: intent ? {scientific_intent: intent} : {}}});
  assert.deepEqual(webRunApproval(approved()), {allowed: true});
  assert.deepEqual(webRunApproval(approved({evidence_modes: ["codex-web"]})), {allowed: true});
  assert.deepEqual(webRunApproval(approved({evidence_modes: ["local", "replay"]})), {allowed: false});
  assert.deepEqual(webRunApproval(approved({pilot_only: true, evidence_modes: ["codex-web"]})), {allowed: false});
});

test("requires a current reviewed live proposal for a bounded web pilot", () => {
  const review = {status: "ready_for_review", evidence_mode: "live", digest: "reviewed"};
  const current = {active: {state: "approved_for_bounded_pilot", package_digest: "approved"},
    active_package: {extensions: {scientific_intent: {evidence_modes: ["codex-web"]}}},
    candidate_digest: "approved", candidate_workflow_review: review};
  assert.deepEqual(webRunApproval(current), {allowed: true, proposal: review});
  assert.deepEqual(webRunApproval({...current, candidate_digest: "new-draft"}), {allowed: false});
  assert.deepEqual(webRunApproval({...current, candidate_workflow_review: {...review, evidence_mode: "local"}}), {allowed: false});
  assert.deepEqual(webRunApproval({...current, candidate_workflow_review: {...review, status: "blocked"}}), {allowed: false});
  assert.deepEqual(webRunApproval({...current, active_package: {...current.active_package,
    location_resolution_policy: {max_lookups: 1}}}), {allowed: false});
  assert.deepEqual(webRunApproval({...current, active_package: {extensions: {
    scientific_intent: {evidence_modes: ["codex-web"], pilot_only: true},
  }}}), {allowed: false});
});

test("counts only required intake decisions and puts unanswered questions first", () => {
  const state = {
    unresolved: [issue("first", 50), issue("second", 80), issue("needs-data", 95, {severity: "external_dependency"}),
      issue("optional", 99, {severity: "nonessential"}), issue("later", 100, {stage: "after_result"})],
    responses: [response("first", "confirm"), response("needs-data", "unknown")],
    resources: [],
  };
  const chat = intakeConversation(state);
  assert.deepEqual(chat.required.map(({issue_id}) => issue_id), ["needs-data", "second", "first"]);
  assert.deepEqual(chat.remaining.map(({issue_id}) => issue_id), ["second", "needs-data"]);
  assert.deepEqual(chat.optional.map(({issue_id}) => issue_id), ["optional", "later"]);
  assert.equal(chat.next.issue_id, "second");
});

test("reads current file permission before treating a linked decision as answered", () => {
  const state = {
    unresolved: [issue("units", 80), issue("scope", 60), issue("source", 40)],
    responses: [response("units", "confirm"), response("units", "correct", "private-file"),
      response("scope", "out_of_scope"), response("source", "resource", "allowed-file")],
    resources: [
      {resource_id: "private-file", resource: {roles: ["context"], transfer_allowed: false}},
      {resource_id: "allowed-file", resource: {roles: ["context"], transfer_allowed: true}},
    ],
  };
  const chat = intakeConversation(state);
  assert.equal(chat.latest.get("units").disposition, "confirm");
  assert.deepEqual(chat.remaining.map(({issue_id}) => issue_id), ["source"]);
  assert.equal(chat.fresh.length, 0);
});

test("keeps requests that extend example coverage out of the required turn", () => {
  const state = {
    unresolved: [issue("scope", 90), issue("new-method", 40, {severity: "nonessential", stage: "after_result"})],
    responses: [],
    resources: [],
    next_resource_requests: [
      {request_id: "source", related_issue_ids: ["scope"]},
      {request_id: "new-method-example", related_issue_ids: ["new-method"]},
      {request_id: "unlinked", related_issue_ids: []},
    ],
  };
  const chat = intakeConversation(state, true);
  assert.deepEqual(chat.requiredResources.map(item => item.request_id), ["source"]);
  assert.deepEqual(chat.extensionResources.map(item => item.request_id), ["new-method-example", "unlinked"]);
  assert.deepEqual(intakeConversation(state).requiredResources, state.next_resource_requests);
});

test("shows web search planning and readiness as distinct project stages", async () => {
  const {workflowStages} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const current = {
    intake: {assessment: {}, input_changed: false, pending_resource_ids: [], needs_evidence_route: true,
      needs_output_design: true},
    learning_materials: {counts: {attached_resources: 12, complete_pairs: 6}},
  };
  assert.deepEqual(workflowStages(current).items.map(({id}) => id),
    ["materials", "coverage", "outputs", "plan", "readiness", "approval"]);
  assert.equal(workflowStages(current).next, "outputs");
  current.intake.intent = {output_design: {entity_id_column: "station_id"}};
  current.intake.output_design_draft = {design: {entity_id_column: "site_id"}};
  assert.equal(workflowStages(current).items.find(({id}) => id === "outputs").status, "Review fields");
  current.intake.output_design_draft = null;
  assert.equal(workflowStages(current).items.find(({id}) => id === "outputs").status, "Confirmed");
  current.intake.needs_output_design = false;
  assert.equal(workflowStages(current).next, "plan");
  assert.equal(workflowStages(current).items.find(({id}) => id === "plan").status, "Plan web search");
  current.intake.needs_evidence_route = false;
  current.intake.feasibility = {basis_sha256: "scope", verdict: "blocked"};
  assert.equal(workflowStages(current).next, "readiness");
  assert.equal(workflowStages(current).items.find(({id}) => id === "readiness").status, "Needs attention");
});

test("opens a current approved legacy workflow at approval", async () => {
  const {workflowStages} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const state = workflowStages({
    intake: {assessment: {}, input_changed: false, pending_resource_ids: [], needs_evidence_route: true,
      feasibility: {basis_sha256: "current", verdict: "pilot_ready"}},
    candidate: {package: {extensions: {scientific_intent: {feasibility_basis_sha256: "current"}}}},
    candidate_digest: "draft", active: {package_digest: "draft"},
  });
  assert.equal(state.next, "approval");
  assert.equal(state.items.find(({id}) => id === "approval").status, "Approved");
});
