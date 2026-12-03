const operationTypes = {
  tool: "Deterministic tool",
  reasoning: "AI reasoning",
  mixed: "Tool + optional AI",
  validation: "Tool checks + conditional AI review",
  human: "Scientist decision",
  provider: "Codex web acquisition",
  unknown: "Capability gap",
};

function operationKind(capability, execution, mode) {
  if (execution === "unavailable") return "unknown";
  if (execution === "review") return "human";
  if (capability === "scientific_validation") return "validation";
  if (capability === "evidence_extraction") return "reasoning";
  if (capability === "evidence_translation") return "mixed";
  if (mode === "live" && ["information_discovery", "information_acquisition", "inventory_acquisition_brief"].includes(capability)) {
    return "provider";
  }
  return "tool";
}

function label(id) {
  const text = id.replace(/[_-]/g, " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function diagramModel(report) {
  const blocked = new Set(report.findings.filter((finding) => finding.blocking).map((finding) => finding.step_id));
  const capabilities = report.steps.map(({step}) => step.capability_id);
  const earlier = new Set();
  const edges = [];
  const nodes = report.steps.map(({step, execution}) => {
    const {step_id: id, capability_id: capability, purpose} = step;
    const title = step.title || (capabilities.indexOf(capability) === capabilities.lastIndexOf(capability)
      ? label(capability) : `${label(capability)} (${id})`);
    const status = [];
    if (execution === "operator") status.push("Operator handoff");
    if (execution === "unavailable") status.push("Unavailable");
    if (blocked.has(id)) status.push("Blocked");
    const dependencies = [...new Set(step.depends_on)].filter((dependency) => earlier.has(dependency));
    const unresolved = step.depends_on.filter((dependency) => !earlier.has(dependency));
    for (const from of dependencies) edges.push({from, to: id});
    earlier.add(id);
    return {id, title, purpose, kind: operationKind(capability, execution, report.proposal.evidence_mode),
      status, dependencies, unresolved, state: step.state};
  });
  return {nodes, edges};
}

function html(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function svg(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  return node;
}

// Draw dependency arrows in a fixed gutter so labels wrap independently of the graph.
function drawEdges(gutter, cards, edges) {
  const bounds = gutter.getBoundingClientRect();
  if (!bounds.height || !bounds.width) return;
  const rows = new Map([...cards].map(([id, card], index) => [id, {index, bounds: card.getBoundingClientRect()}]));
  const segments = edges.map(({from, to}) => ({from: rows.get(from), to: rows.get(to)}))
    .sort((left, right) => left.from.index - right.from.index || left.to.index - right.to.index);
  const occupied = [];
  for (const segment of segments) {
    const free = occupied.findIndex((end) => end < segment.from.index);
    segment.lane = free < 0 ? occupied.length : free;
    occupied[segment.lane] = segment.to.index;
  }
  const endX = bounds.width - 1;
  const paths = segments.map(({from, to, lane}) => {
    const x = endX - 9 - lane * (endX - 12) / Math.max(occupied.length, 1);
    const startY = from.bounds.top - bounds.top + from.bounds.height * .33;
    const endY = to.bounds.top - bounds.top + to.bounds.height * .67;
    return svg("path", {d: `M ${endX} ${startY} H ${x} V ${endY} H ${endX} m -5 -4 l 5 4 -5 4`});
  });
  gutter.setAttribute("viewBox", `0 0 ${bounds.width} ${bounds.height}`);
  gutter.replaceChildren(...paths);
}

if (typeof customElements !== "undefined") {
  customElements.define("hikari-workflow-flow", class extends HTMLElement {
    connectedCallback() {
      this.layout = new ResizeObserver(this.draw);
      this.layout.observe(this);
      for (const card of this.querySelectorAll("li")) this.layout.observe(card);
    }

    disconnectedCallback() {
      this.layout.disconnect();
    }
  });
}

const runStateLabels = {
  pending: "Pending", running: "In progress", completed: "Done", skipped: "Skipped",
  requires_human_input: "Waiting for review", blocked: "Blocked", terminal_failure: "Failed",
  retryable_failure: "Retry pending", budget_exhausted: "Budget exhausted", cancelled: "Cancelled", interrupted: "Interrupted",
};

export function workflowDiagram(report, {compiled = false, onSelect = null, runtime = false} = {}) {
  const {nodes, edges} = diagramModel(report);
  if (!nodes.length) return null;
  const figure = html("figure", "workflow-diagram");
  const caption = html("figcaption");
  caption.append(html("strong", "", runtime ? "Workflow progress" : compiled ? "Compiled operation graph" : "Proposed workflow diagram"));
  if (!runtime) caption.append(html("span", "muted", compiled
    ? "Arrows show actual dependencies emitted by the compiler."
    : "Arrows show which proposed steps depend on earlier ones."));
  const flow = html("hikari-workflow-flow", edges.length ? "workflow-flow has-edges" : "workflow-flow");
  const gutter = svg("svg", {class: "workflow-arrows", "aria-hidden": "true"});
  const list = html("ol", "workflow-nodes");
  const cards = new Map();
  const titles = new Map(nodes.map(({id, title}) => [id, title]));
  for (const node of nodes) {
    const card = html("li", `workflow-node ${node.kind}`);
    if (node.state) card.dataset.state = node.state;
    if (node.state === "running" || node.state === "requires_human_input") card.setAttribute("aria-current", "step");
    const badges = html("div", "workflow-node-badges");
    badges.append(html("span", "workflow-kind", operationTypes[node.kind]));
    if (node.state) badges.append(html("span", "workflow-run-state", runStateLabels[node.state] || label(node.state)));
    for (const status of node.status) badges.append(html("span", "workflow-status", status));
    const title = html(onSelect ? "button" : "strong", "workflow-node-title", node.title);
    if (onSelect) {
      title.type = "button";
      title.setAttribute("aria-pressed", "false");
      title.onclick = () => {
        for (const other of cards.values()) other.querySelector("button")?.setAttribute("aria-pressed", "false");
        title.setAttribute("aria-pressed", "true");
        onSelect(node.id);
      };
    }
    card.append(title, badges);
    if (!onSelect && node.purpose) card.append(html("p", "", node.purpose));
    if (!onSelect && !runtime && node.kind === "validation") {
      card.append(html("small", "muted", "If enabled, AI review uses a fresh request with the draft, evidence, and validation policy. It may use the same model as extraction."));
    }
    if (node.dependencies.length) {
      card.append(html("small", "muted", `Depends on ${node.dependencies.map((id) => titles.get(id)).join(", ")}`));
    }
    if (node.unresolved.length) {
      card.append(html("small", "workflow-unresolved", `Unresolved dependency: ${node.unresolved.join(", ")}`));
    }
    list.append(card);
    cards.set(node.id, card);
  }
  flow.draw = () => drawEdges(gutter, cards, edges);
  if (edges.length) flow.append(gutter);
  flow.append(list);
  figure.append(caption, flow);
  return figure;
}

export function compiledWorkflowDiagram(review) {
  return workflowDiagram({
    findings: [],
    proposal: {evidence_mode: review.evidence_mode},
    steps: review.operations.map((item) => ({
      execution: item.kind === "human_gate" ? "review" : "compiled",
      step: {step_id: item.operation_id, capability_id: item.capability_id,
        purpose: item.purpose, depends_on: item.depends_on},
    })),
  }, {compiled: true});
}

export function runDiagramReport({operations = [], mode = "local", jobState, preparing = false, persisted = false}) {
  const prep = "prepare-run-evidence";
  const phaseState = persisted ? "completed" : preparing && jobState === "running" ? "running" : "pending";
  const steps = [{execution: "application", step: {
    step_id: prep,
    capability_id: mode === "local" ? "document_parsing" : "information_acquisition",
    title: mode === "local" ? "Prepare supplied evidence" : "Search and retrieve evidence",
    depends_on: [], state: phaseState,
  }}];
  for (const step of operations) {
    steps.push({execution: step.kind === "human_gate" ? "review" : "compiled", step: {
      step_id: step.operation_id, capability_id: step.capability_id,
      depends_on: step.depends_on?.length ? step.depends_on : [prep],
      state: step.state === "running" && jobState === "interrupted" ? "interrupted" : step.state || "pending",
    }});
  }
  return {findings: [], proposal: {evidence_mode: mode === "codex-web" ? "live" : mode}, steps};
}
