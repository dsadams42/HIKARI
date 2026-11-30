import assert from "node:assert/strict";
import test from "node:test";
import {diagramModel} from "../../src/hikari/workbench/browser/static/workflow-diagram.mjs";

function verified(step_id, capability_id, depends_on = [], execution = "compiled") {
  return {step: {step_id, capability_id, depends_on, purpose: "Proposed work"}, execution};
}

test("preserves forks and joins without inventing connections", () => {
  const model = diagramModel({proposal: {evidence_mode: "local"}, findings: [], steps: [
    verified("parse", "document_parsing"),
    verified("extract", "evidence_extraction", ["parse"]),
    verified("translate", "evidence_translation", ["parse"]),
    verified("validate", "scientific_validation", ["extract", "translate"]),
    verified("approve", "human_review", ["validate"], "review"),
  ]});
  assert.deepEqual(model.nodes.map((node) => node.kind), ["tool", "reasoning", "mixed", "validation", "human"]);
  assert.deepEqual(model.edges.map(({from, to}) => [from, to]), [
    ["parse", "extract"], ["parse", "translate"], ["extract", "validate"],
    ["translate", "validate"], ["validate", "approve"],
  ]);
});

test("keeps operator handoffs and blocked steps visible and flags unresolved dependencies", () => {
  const model = diagramModel({proposal: {evidence_mode: "replay"}, findings: [
    {step_id: "brief", blocking: true}, {step_id: "plan", blocking: false},
  ], steps: [
    verified("plan", "inventory_coverage_planning", [], "operator"),
    verified("brief", "inventory_acquisition_brief", ["plan", "missing", "later"], "operator"),
    verified("later", "unknown_science", [], "unavailable"),
  ]});
  assert.deepEqual(model.nodes.map(({status}) => status), [
    ["Operator handoff"], ["Operator handoff", "Blocked"], ["Unavailable"],
  ]);
  assert.deepEqual(model.nodes[1].unresolved, ["missing", "later"]);
  assert.equal(model.edges.length, 1);
});

test("distinguishes live provider activity from deterministic replay", () => {
  const steps = [verified("discover", "information_discovery", [], "application")];
  assert.equal(diagramModel({proposal: {evidence_mode: "live"}, findings: [], steps}).nodes[0].kind, "provider");
  assert.equal(diagramModel({proposal: {evidence_mode: "replay"}, findings: [], steps}).nodes[0].kind, "tool");
});
