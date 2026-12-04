import assert from "node:assert/strict";
import test from "node:test";
import * as diagram from "../../src/hikari/workbench/browser/static/workflow-diagram.mjs";
const {diagramModel, mermaidFlowchart, runDiagramReport} = diagram;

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

test("uses real run states, preserves dependency branches, and stops showing work after interruption", () => {
  const operations = [
    {operation_id: "read", capability_id: "document_parsing", depends_on: [], state: "completed"},
    {operation_id: "extract", capability_id: "evidence_extraction", depends_on: ["read"], state: "running"},
    {operation_id: "review", capability_id: "human_review", kind: "human_gate", depends_on: ["read", "extract"], state: "pending"},
  ];
  const data = {mode: "replay", jobState: "running", operations, persisted: true};
  const active = diagramModel(runDiagramReport(data));
  assert.deepEqual(active.nodes.map(({state}) => state), ["completed", "completed", "running", "pending"]);
  assert.deepEqual(active.nodes.at(-1).dependencies, ["read", "extract"]);
  const stopped = diagramModel(runDiagramReport({...data, jobState: "interrupted"}));
  assert.equal(stopped.nodes.find(({id}) => id === "extract").state, "interrupted");
});

test("shows acquisition activity while the scientific run is still being prepared", () => {
  const report = runDiagramReport({mode: "codex-web", jobState: "running", preparing: true, operations: []});
  const [phase] = diagramModel(report).nodes;
  assert.equal(phase.title, "Search and retrieve evidence");
  assert.equal(phase.state, "running");
});

test("emits Mermaid dependencies and bounded repeat separately from DAG edges", () => {
  const report = runDiagramReport({mode: "replay", jobState: "running", repeat: true, persisted: true, operations: [
    {operation_id: "read", capability_id: "evidence_extraction", depends_on: [], state: "running"},
    {operation_id: "cover", capability_id: "coverage_assessment", depends_on: ["read"], state: "pending"},
  ]});
  const graph = mermaidFlowchart(diagramModel(report));
  assert.match(graph, /n1 e1@--> n2/);
  assert.match(graph, /n2 e2@-\.->\|Missing fields and budget remains\| n0/);
});

test("compiled collection review shows the real return to application discovery", () => {
  const review = {evidence_mode: "replay", collection_policy: {max_rounds: 2, max_requests: 6},
    application_steps: [{capability_id: "information_discovery"}, {capability_id: "information_acquisition"}],
    operations: [
      {operation_id: "read", capability_id: "evidence_extraction", depends_on: []},
      {operation_id: "cover", capability_id: "coverage_assessment", depends_on: ["read"]},
    ]};
  const model = diagramModel(diagram.compiledDiagramReport(review));
  assert.deepEqual(model.edges, [
    {from: "prepare-run-evidence", to: "read"},
    {from: "read", to: "cover"},
    {from: "cover", to: "prepare-run-evidence", repeat: true},
  ]);
  assert.equal(model.nodes[0].title, "Search and retrieve evidence");
  assert.ok(model.nodes.every(({state}) => state === undefined));
});
