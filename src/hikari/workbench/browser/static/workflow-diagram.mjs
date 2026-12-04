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
  if (report.repeat) {
    const coverage = report.steps.find(({step}) => step.capability_id === "coverage_assessment");
    const discovery = report.steps.find(({step}) => step.capability_id === "information_discovery" ||
      step.step_id === "prepare-run-evidence");
    if (coverage && discovery) edges.push({from: coverage.step.step_id, to: discovery.step.step_id, repeat: true});
  }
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

const runStateLabels = {
  pending: "Pending", running: "In progress", completed: "Done", skipped: "Skipped",
  requires_human_input: "Waiting for review", blocked: "Blocked", terminal_failure: "Failed",
  retryable_failure: "Retry pending", budget_exhausted: "Budget exhausted", cancelled: "Cancelled", interrupted: "Interrupted",
};
const terminalActivity = {interrupted: "interrupted", failed: "terminal_failure", cancelled: "cancelled"};

function statusText(node) {
  const states = node.state ? [runStateLabels[node.state] || label(node.state)] : [];
  if (node.state === "completed") states[0] = "✓ Done";
  return [...states, ...node.status].join(" · ");
}

export function mermaidFlowchart({nodes, edges}, vertical = false) {
  const ids = new Map();
  const source = [`flowchart ${vertical ? "TD" : "LR"}`];
  const escape = (value) => value.replace(/[^\p{L}\p{N} ✓· -]/gu, (character) => `#${character.codePointAt(0)};`);
  nodes.forEach((node, index) => {
    const id = "n" + index;
    ids.set(node.id, id);
    const status = statusText(node);
    const title = escape(status ? `${node.title} · ${status}` : node.title);
    source.push(`${id}["${title}"]`);
  });
  edges.forEach(({from, to, repeat}, index) => {
    const arrow = repeat ? "-.->|Missing fields and budget remains|" : "-->";
    source.push(`${ids.get(from)} e${index}@${arrow} ${ids.get(to)}`);
  });
  return source.join("\n");
}

let graphSequence = 0;
let mermaidReady = false;

function activate(control, name, callback) {
  control.setAttribute("role", "button");
  control.setAttribute("tabindex", "0");
  control.setAttribute("aria-label", name);
  control.setAttribute("aria-pressed", "false");
  control.addEventListener("click", callback);
  control.addEventListener("keydown", (event) => {
    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      callback();
    }
  });
}

export function workflowDiagram(report, {compiled = false, onSelect = null, onEdgeSelect = null,
  runtime = false, selection = null} = {}) {
  const model = diagramModel(report);
  const {nodes, edges} = model;
  if (!nodes.length) return null;
  const figure = html("figure", "workflow-diagram");
  const caption = html("figcaption");
  caption.append(html("strong", "", runtime ? "Workflow progress" : compiled ? "Compiled operation graph" : "Proposed workflow diagram"));
  if (!runtime) caption.append(html("span", "muted", compiled
    ? (report.repeat ? "The workflow includes bounded follow-up through evidence discovery."
      : "Arrows show actual dependencies emitted by the compiler.")
    : onSelect && onEdgeSelect ? "Select a node or arrow to comment." : "Arrows show which proposed steps depend on earlier ones."));
  if (report.repeat && !edges.some((edge) => edge.repeat)) {
    caption.append(html("span", "muted", "Collection policy: repeat discovery until the complete-row target or a collection limit is reached."));
  }
  const chart = html("div", "mermaid-workflow");
  const legend = html("ul", "graph-legend");
  for (const kind of new Set(nodes.map((node) => node.kind))) {
    const item = html("li", "", operationTypes[kind]);
    item.dataset.kind = kind;
    legend.append(item);
  }
  const details = html("details", "graph-details");
  details.append(html("summary", "", "Steps and connections"));
  const list = html("ul", "graph-text-list");
  const titles = new Map(nodes.map(({id, title}) => [id, title]));
  const selectedEdge = edges.findIndex(({from, to, repeat}) => from === selection?.edge?.from_step_id &&
    to === selection?.edge?.to_step_id && Boolean(repeat) === Boolean(selection?.edge?.repeat));
  const selectedKey = selection?.step_id ? "step-" + selection.step_id : "edge-" + selectedEdge;
  const choose = (key, handler, value, control) => {
    for (const control of figure.querySelectorAll("[data-selection]")) {
      control.setAttribute("aria-pressed", String(control.dataset.selection === key));
    }
    handler(value, control);
  };
  const textControl = (key, name, handler, value) => {
    if (!handler) return html("span", "", name);
    const button = html("button", "graph-text-button secondary", name);
    button.type = "button";
    button.dataset.selection = key;
    button.setAttribute("aria-pressed", String(key === selectedKey));
    button.onclick = () => choose(key, handler, value, button);
    return button;
  };
  for (const node of nodes) {
    const item = html("li");
    item.append(textControl("step-" + node.id, node.title, onSelect, node.id));
    const annotations = [operationTypes[node.kind], statusText(node), node.purpose,
      node.unresolved.length ? `Unresolved dependency: ${node.unresolved.join(", ")}` : ""].filter(Boolean);
    item.append(html("span", "muted", " · " + annotations.join(" · ")));
    list.append(item);
  }
  const edgeName = ({from, to, repeat}) => `${titles.get(from)} → ${titles.get(to)}${repeat ? " · collection follow-up" : ""}`;
  edges.forEach((edge, index) => {
    const item = html("li");
    item.append(textControl("edge-" + index, edgeName(edge), onEdgeSelect, edge));
    list.append(item);
  });
  details.append(list);
  figure.append(caption, legend, chart, details);
  requestAnimationFrame(async () => {
    const mermaid = globalThis.mermaid;
    try {
      if (!figure.isConnected) return;
      if (!mermaid) throw new Error("The local diagram renderer is unavailable.");
      if (!mermaidReady) {
        mermaid.initialize({startOnLoad: false, securityLevel: "strict", htmlLabels: false, suppressErrorRendering: true,
          flowchart: {useMaxWidth: false, curve: "monotoneX", nodeSpacing: 26, rankSpacing: 42}});
        mermaidReady = true;
      }
      const graphId = "hikari-graph-" + (++graphSequence);
      const markup = await mermaid.render(graphId,
        mermaidFlowchart(model, runtime || matchMedia("(max-width: 700px)").matches));
      if (!figure.isConnected) return;
      const rendered = new DOMParser().parseFromString(markup.svg, "image/svg+xml").documentElement;
      if (rendered.localName !== "svg") throw new Error("Invalid workflow diagram.");
      for (const style of rendered.querySelectorAll("style")) style.remove();
      rendered.setAttribute("role", "group");
      rendered.setAttribute("aria-label", "Workflow dependency graph");
      nodes.forEach((node, index) => {
        const group = rendered.querySelector(`.node[id^="${graphId}-flowchart-n${index}-"]`);
        if (!group) return;
        group.dataset.kind = node.kind;
        group.dataset.state = node.state || "proposed";
        if (node.state === "running" || node.state === "requires_human_input") {
          group.setAttribute("aria-current", "step");
        }
        if (onSelect) {
          const key = "step-" + node.id;
          group.dataset.selection = key;
          activate(group, node.title, () => choose(key, onSelect, node.id, group));
          group.setAttribute("aria-pressed", String(key === selectedKey));
        }
      });
      chart.replaceChildren(rendered);
      edges.forEach((edge, index) => {
        if (!onEdgeSelect) return;
        const path = rendered.querySelector(`path[id="e${index}"], path[data-id="e${index}"]`);
        if (!path) return;
        const control = svg("g", {class: "graph-edge-control"});
        const key = "edge-" + index;
        control.dataset.selection = key;
        const point = path.getPointAtLength(path.getTotalLength() / 2);
        control.append(svg("path", {class: "graph-connection", d: path.getAttribute("d")}),
          svg("circle", {class: "graph-edge-target", cx: point.x, cy: point.y, r: 6}));
        path.after(control);
        activate(control, "Connection from " + edgeName(edge), () => choose(key, onEdgeSelect, edge, control));
        control.setAttribute("aria-pressed", String(key === selectedKey));
      });
    } catch {
      details.open = true;
      chart.append(html("p", "muted", "Diagram unavailable. Use the steps and connections below."));
    }
  });
  return figure;
}

export function compiledDiagramReport(review) {
  if (review.collection_policy && review.operations.length &&
      review.application_steps?.some(({capability_id}) => capability_id === "information_discovery")) {
    const report = runDiagramReport({operations: review.operations, mode: review.evidence_mode, repeat: true});
    return {...report, steps: report.steps.map(({execution, step}) => ({execution, step: {...step, state: undefined}}))};
  }
  return {
    findings: [], repeat: Boolean(review.collection_policy),
    proposal: {evidence_mode: review.evidence_mode},
    steps: review.operations.map((item) => ({
      execution: item.kind === "human_gate" ? "review" : "compiled",
      step: {step_id: item.operation_id, capability_id: item.capability_id,
        purpose: item.purpose, depends_on: item.depends_on},
    })),
  };
}

export function compiledWorkflowDiagram(review) {
  return workflowDiagram(compiledDiagramReport(review), {compiled: true});
}

export function runDiagramReport({operations = [], mode = "local", jobState, preparing = false, persisted = false, repeat = false}) {
  const prep = "prepare-run-evidence";
  const phaseState = persisted ? "completed" : preparing ? terminalActivity[jobState] ||
    (jobState === "running" ? "running" : "pending") : "pending";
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
      state: (step.state === "running" ? terminalActivity[jobState] : null) || step.state || "pending",
    }});
  }
  return {findings: [], repeat, proposal: {evidence_mode: mode === "codex-web" ? "live" : mode}, steps};
}
