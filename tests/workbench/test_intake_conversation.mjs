import assert from "node:assert/strict";
import test from "node:test";
import {intakeConversation, webRunApproval} from "../../src/hikari/workbench/browser/static/intake-conversation.mjs";

const issue = (issue_id, impact, {severity = "blocking", stage = "before_candidate"} = {}) =>
  ({issue_id, impact, severity, stage, question: issue_id});
const response = (issue_id, disposition, resource_id = null) => ({issue_id, disposition, resource_id});

test("suggests complete examples and context for a first assessment without including other uploads", async () => {
  const {initialAssessmentSelection, assessmentFileIds} =
    await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const file = (resource_id, source_path, roles = [], transfer_allowed = false) => ({
    resource_id, byte_count: 12, resource: {source_path, name: source_path.split("/").at(-1),
      roles, pair: "", transfer_allowed},
  });
  const resources = [
    file("north-input", "north/input.json"), file("north-output", "north/output.csv"),
    file("south-input", "south/input.json"), file("south-output", "south/output.csv"),
    file("context", "project-context.md"), file("notes", "observations.txt"),
    file("withheld", "holdout/context.md"), file("isolated", "research-context.txt", ["holdout_reference"]),
    file("orphan", "east/input.json"),
  ];
  const state = {resources, assessment: null, pending_call: null};
  const {examples, contexts} = initialAssessmentSelection(state);
  assert.deepEqual(assessmentFileIds(examples, contexts),
    ["north-input", "north-output", "south-input", "south-output", "context"]);
  assert.deepEqual(assessmentFileIds(examples.slice(1), []), ["south-input", "south-output"]);
  assert.deepEqual(assessmentFileIds([], contexts), ["context"]);
  assert.equal(initialAssessmentSelection({...state, assessment: {}}), null);
  assert.equal(initialAssessmentSelection({...state, pending_call: {}}), null);
  assert.equal(initialAssessmentSelection({...state, resources: [...resources, file("existing", "notes.txt", [], true)]}), null);
});

test("offers only newly added local assessment files and keeps a historical pair together", async () => {
  const {newFileAssessmentChoices, requestsFileReassessment} =
    await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const file = (resource_id, name, roles = [], pair = "", transfer_allowed = false) => ({
    resource_id, byte_count: 10, resource: {name, source_path: name, roles, pair, transfer_allowed},
  });
  const resources = [
    file("old", "older-local.txt"), file("rule", "rules.md"),
    file("input", "new-input.json", ["historical_input"], "new"),
    file("output", "new-output.csv", ["historical_output"], "new"),
    file("orphan", "another-input.json", ["historical_input"], "orphan"),
    file("restricted", "development.txt", ["development_reference"]),
    file("withheld", "holdout-notes.md"), file("already-eligible", "selected.md", [], "", true),
  ];
  assert.deepEqual(newFileAssessmentChoices({
    resources, newly_attached_resource_ids: resources.slice(1).map(({resource_id}) => resource_id),
  }).map((group) => group.map(({resource_id}) => resource_id)), [["rule"], ["input", "output"]]);
  assert.equal(requestsFileReassessment("I added three files. Please re-review."), true);
  assert.equal(requestsFileReassessment("Could you take another look at the files I uploaded?"), true);
  assert.equal(requestsFileReassessment("Can you review them again?"), true);
  assert.equal(requestsFileReassessment("What rules determine whether a row is complete?"), false);
});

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

test("asks for provisional decisions when planning a live pilot", () => {
  const state = {unresolved: [
    issue("counting", 90, {severity: "pilot_compatible", stage: "before_pilot"}),
    issue("validation", 80, {stage: "before_recurring"}),
  ], resources: [], responses: []};
  assert.equal(intakeConversation({...state, planned_evidence_route: "local"}).next, null);
  const live = {...state, planned_evidence_route: "live"};
  assert.equal(intakeConversation(live).next.issue_id, "counting");
  assert.equal(intakeConversation(live).questionCount, 2);
  assert.equal(intakeConversation({...live, responses: [response("counting", "confirm")]}).next.issue_id, "validation");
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
  assert.deepEqual(intakeConversation(state).requiredResources.map(item => item.request_id), ["source", "unlinked"]);
});

test("waits for a readback reply before showing the required question queue", () => {
  const state = {
    assessment: {material_readback: {}},
    history: [{event: "assessment_recorded", revision: 6}],
    feedback_turns: [{review_revision: 3}],
    pending_resource_ids: [],
    resources: [],
    responses: [],
    unresolved: [issue("source", 95), issue("format", 75), issue("optional", 100, {stage: "after_result"})],
    next_resource_requests: [
      {request_id: "source-file", related_issue_ids: ["source"]},
      {request_id: "format-file", related_issue_ids: ["format"]},
    ],
  };
  const opening = intakeConversation(state, true);
  assert.equal(opening.awaitingReadback, true);
  assert.equal(opening.next, null);
  assert.equal(opening.questionCount, 0);
  assert.deepEqual(opening.questionResources, []);

  state.feedback_turns.push({review_revision: 8});
  const followUp = intakeConversation(state, true);
  assert.equal(followUp.awaitingReadback, false);
  assert.equal(followUp.questionCount, 2);
  assert.equal(followUp.next.issue_id, "source");
  assert.deepEqual(followUp.questionResources.map(item => item.request_id), ["source-file"]);

  state.responses.push(response("source", "confirm"));
  const afterAnswer = intakeConversation(state, true);
  assert.equal(afterAnswer.questionCount, 1);
  assert.equal(afterAnswer.next.issue_id, "format");
  assert.deepEqual(afterAnswer.questionResources.map(item => item.request_id), ["format-file"]);
});

test("keeps the question queue after reassessment and honors saved scope decisions", () => {
  const state = {
    assessment: {material_readback: {}},
    history: [{event: "assessment_recorded", revision: 6}, {event: "assessment_recorded", revision: 11}],
    feedback_turns: [{review_revision: 8}],
    pending_resource_ids: [],
    resources: [],
    responses: [],
    unresolved: [issue("pathway", 95), issue("identity", 80)],
    next_resource_requests: [{request_id: "rule", related_issue_ids: ["pathway"]}],
    output_design_draft: {out_of_scope_issue_ids: ["pathway"]},
  };
  const chat = intakeConversation(state, true);
  assert.equal(chat.awaitingReadback, false);
  assert.equal(chat.questionCount, 1);
  assert.equal(chat.next.issue_id, "identity");
  assert.deepEqual(chat.questionResources, []);
  assert.deepEqual(chat.extensionResources, []);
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


test("returns to readiness when historical links change after drafting", async () => {
  const {workflowStages} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const state = workflowStages({
    intake: {assessment: {}, input_changed: false, pending_resource_ids: [],
      feasibility: {basis_sha256: "current", verdict: "pilot_ready"}},
    candidate: {package: {extensions: {scientific_intent: {feasibility_basis_sha256: "current"}}}},
    candidate_digest: "draft",
    candidate_historical_evidence_changed: true,
  });
  assert.equal(state.next, "readiness");
  assert.equal(state.items.find(({id}) => id === "approval").status, "Earlier draft");
});

function sourceReviewIntake(status = {}) {
  return {
    intake: {assessment: {}, pending_resource_ids: [], transfer_scope_revision: 2},
    learning_materials: {
      example_coverage: {examples: [{input_resource_id: "input-1", output_resource_id: "output-1"}]},
      source_review: {cited_source_count: 3, reviewed_source_count: 0, ...status},
    },
  };
}

test("prompts to review cited URLs after the material readback", async () => {
  const {historicalSourceTurn} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const current = sourceReviewIntake();
  assert.equal(historicalSourceTurn(current, {awaitingReadback: true}), null);
  assert.equal(historicalSourceTurn(current, {busy: true}), null);
  assert.equal(historicalSourceTurn(current, {currentDraft: true}), null);
  assert.equal(historicalSourceTurn(sourceReviewIntake({cited_source_count: 0})), null);
  assert.equal(historicalSourceTurn(current).action, "review");
  current.intake.pending_resource_ids.push("output-2");
  assert.equal(historicalSourceTurn(current), null);
});

test("asks to link retrieved evidence and acknowledges a completed attempt", async () => {
  const {historicalSourceTurn} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  assert.equal(historicalSourceTurn(sourceReviewIntake({live_review_enabled: true})).action, "review");
  const current = sourceReviewIntake({live_review_enabled: true, reviewed_source_count: 2});
  assert.equal(historicalSourceTurn(current).action, "link");
  current.learning_materials.source_review.semantic_linking_enabled = true;
  assert.equal(historicalSourceTurn(current).action, "complete");
  current.jobs = [{kind: "historical-source-linking", state: "interrupted"}];
  assert.equal(historicalSourceTurn(current).action, "link");
});

test("remembers a skip for the same historical pairs across ordinary intake revisions", async () => {
  const {historicalSourceTurn} = await import("../../src/hikari/workbench/browser/static/intake-conversation.mjs");
  const current = sourceReviewIntake();
  const skippedScope = historicalSourceTurn(current).scope;
  current.intake.revision = 9;
  assert.equal(historicalSourceTurn(current, {skippedScope}).action, "skipped");
  current.learning_materials.example_coverage.examples[0].output_resource_id = "output-2";
  assert.equal(historicalSourceTurn(current, {skippedScope}).action, "review");
  current.learning_materials.example_coverage.examples[0].output_resource_id = "output-1";
  current.intake.transfer_scope_revision += 1;
  assert.equal(historicalSourceTurn(current, {skippedScope}).action, "review");
});
