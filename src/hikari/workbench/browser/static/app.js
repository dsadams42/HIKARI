import {workflowDiagram} from "./workflow-diagram.mjs";
import {droppedFiles, selectedFiles} from "./upload-files.mjs";

const byId = (id) => document.getElementById(id);
const element = (tag, text = "", attributes = {}) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  Object.assign(node, attributes);
  return node;
};
const notice = (message = "") => {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
};
const panels = ["start", "about", "project"];
const activeStates = new Set(["queued", "running"]);
const labelize = (key) => key.replace(/[_-]/g, " ");
const route = () => location.hash.slice(1).split("/")[0] || "start";
const workflowRoute = () => location.hash.slice(1).split("/")[1] || "";
const projectUrl = (id) => "/api/projects/" + encodeURIComponent(id);
const runUrl = (id, run) => projectUrl(id) + "/runs/" + encodeURIComponent(run);
const scopeUrl = (url, workflow = workflowRoute()) =>
  workflow && url.startsWith("/api/projects/") ? url + "?workflow=" + encodeURIComponent(workflow) : url;
const files = [];
let projects = [];
let project = null;
let watchedJob = null;
let pollTimer = null;
let pollInFlight = false;
let initialRequest = crypto.randomUUID();

async function api(url, data) {
  const options = {};
  if (data !== undefined) {
    options.method = "POST";
    options.headers = {"X-Hikari-Request": "1"};
    if (data instanceof FormData) options.body = data;
    else {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(data);
    }
  }
  const response = await fetch(scopeUrl(url), options);
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(problem.error || problem.detail || "Workstation request failed (" + response.status + ").");
  }
  return response.json();
}

function multipart(metadata, uploads) {
  const data = new FormData();
  data.append("metadata", JSON.stringify(metadata));
  for (const file of uploads) data.append("files", file, file.name);
  return data;
}

function field(caption, options = {}) {
  const {tag = "input", help, ...attributes} = options;
  const wrapper = element("label", caption);
  const input = element(tag, "", attributes);
  wrapper.append(input);
  if (help) wrapper.append(element("small", help));
  return {wrapper, input};
}

function check(caption) {
  const wrapper = element("label", "", {className: "check"});
  const input = element("input", "", {type: "checkbox", required: true});
  wrapper.append(input, document.createTextNode(caption));
  return {wrapper, input};
}

function select(caption, options) {
  const result = field(caption, {tag: "select"});
  for (const [value, name] of options) result.input.append(element("option", name, {value}));
  return result;
}

function disclosure(title, ...children) {
  const node = element("details");
  node.append(element("summary", title), ...children);
  return node;
}

function code(value) {
  return element("pre", JSON.stringify(value, null, 2));
}

function list(items) {
  const node = element("ul");
  for (const value of items) node.append(element("li", value));
  return node;
}

function panel(title, ...children) {
  const node = element("section", "", {className: "panel"});
  node.append(element("h2", title), ...children);
  return node;
}

function submit(form, action) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.submitter;
    if (button?.disabled) return;
    if (button) button.disabled = true;
    notice();
    try { await action(); }
    catch (error) { notice(error.message); }
    finally { if (button) button.disabled = false; }
  });
}

function renderTabs() {
  const tabs = byId("tabs");
  tabs.replaceChildren();
  for (const {id, name} of [{id: "start", name: "Get started"}, {id: "about", name: "About HIKARI"}, ...projects]) {
    const link = element("a", name, {href: "#" + id, title: name});
    if (id === route()) link.setAttribute("aria-current", "page");
    tabs.append(link);
  }
}

const MAX_INTAKE_FILES = 120;
const ISOLATED_ROLES = ["holdout_reference", "development_reference", "operational_config"];
const ROLE_OPTIONS = [
  ["", "Let HIKARI assess"], ["input", "Historical task instructions"],
  ["output", "Historical results"], ["downstream", "Downstream requirements"],
  ["context", "Supporting context"],
  ["data_dictionary", "Data dictionary"], ["output_template", "Output template"],
  ["baseline", "Baseline dataset or release"], ["inventory", "Inventory to check"],
  ["coverage_summary", "Coverage summary"], ["holdings", "Existing holdings"],
  ["execution_evidence", "Execution evidence"], ["geographic_reference", "Geographic reference"],
  ["scientific_policy", "Scientific policy"], ["reviewed_example", "Reviewed example"],
  ["rejected_example", "Rejected example"], ["correction", "Correction"],
  ["exploratory_evidence", "Exploratory evidence"],
  ["development_reference", "Development reference (isolated)"],
  ["holdout_reference", "Withheld reference (isolated)"],
  ["operational_config", "Operational configuration (isolated)"],
];
const intakeRole = (role) => ({input: "historical_input", output: "historical_output",
  downstream: "output_template"}[role] || role);
const uploadRole = (role) => ({historical_input: "input", historical_output: "output"}[role]) || role || "";
const isHistorical = (role) => role === "input" || role === "output";
const attachmentKey = (name, path, pair, roles) => path || JSON.stringify([name, pair, roles]);
function fileStem(name) {
  return name.toLowerCase().replace(/\.(json|csv)$/, "")
    .replace(/[-_. ]+(input|task|config|prompt|output|results|result)$/, "");
}
function suggestPairs() {
  const groups = new Map();
  for (const item of files) {
    const {name} = item.file;
    const folderPair = item.path && /^(input\.json|output\.csv)$/i.test(name);
    if (item.path && !folderPair) continue;
    if (!/\.(json|csv)$/i.test(name)) continue;
    const directory = item.path.slice(0, item.path.lastIndexOf("/"));
    const pair = folderPair ? (directory.split("/").slice(1).join("/") || directory) : fileStem(name);
    if (!pair || pair.length > 80) continue;
    const key = folderPair ? directory : pair;
    if (!groups.has(key)) groups.set(key, {pair, inputs: [], outputs: []});
    groups.get(key)[/\.json$/i.test(name) ? "inputs" : "outputs"].push(item);
  }
  for (const {pair, inputs, outputs} of groups.values()) {
    if (inputs.length !== 1 || outputs.length !== 1 || inputs[0].role || outputs[0].role) continue;
    if (files.some((item) => isHistorical(item.role) && item.pair === pair)) continue;
    Object.assign(inputs[0], {role: "input", pair});
    Object.assign(outputs[0], {role: "output", pair});
  }
}
function renderUploads() {
  byId("uploads").replaceChildren();
  if (files.length) byId("uploads").append(element("h2", `Check your files (${files.length})`));
  files.forEach((item, index) => {
    const row = element("div", "", {className: "upload-row"});
    const role = select("Use as", ROLE_OPTIONS);
    role.input.value = item.role;
    const pair = field("Pair name", {value: item.pair, maxLength: 80});
    const syncPair = () => {
      const paired = isHistorical(item.role);
      pair.wrapper.hidden = !paired;
      pair.input.required = paired;
    };
    role.input.onchange = () => {
      item.role = role.input.value;
      if (!item.pair) pair.input.value = item.pair = fileStem(item.file.name);
      syncPair();
    };
    pair.input.oninput = () => { item.pair = pair.input.value; };
    syncPair();
    const remove = element("button", "Remove", {type: "button", className: "secondary"});
    remove.setAttribute("aria-label", "Remove " + (item.path || item.file.name));
    remove.onclick = () => { files.splice(index, 1); renderUploads(); };
    row.append(element("strong", item.path || item.file.name), role.wrapper, pair.wrapper, remove);
    byId("uploads").append(row);
  });
}
function addUploads(incoming) {
  notice();
  const skipped = [];
  for (const {file, path} of incoming) {
    if ((path || file.name).split("/").some((part) => part.startsWith("."))) continue;
    if (files.some((item) => path ? item.path === path : !item.path && item.file.name === file.name &&
                            item.file.size === file.size && item.file.lastModified === file.lastModified)) continue;
    if (files.length >= MAX_INTAKE_FILES || file.size > 8 * 1024 * 1024 || file.size < 1) {
      skipped.push(path || file.name);
      continue;
    }
    files.push({file, path, role: "", pair: ""});
  }
  if (skipped.length) notice(`Skipped ${skipped.length} file(s). Use up to ${MAX_INTAKE_FILES} non-empty files, each at most 8 MiB.`);
  suggestPairs();
  renderUploads();
}
for (const id of ["files", "folder"]) {
  byId(id).onchange = (event) => {
    addUploads(selectedFiles(event.target.files));
    event.target.value = "";
  };
}
const drop = byId("drop");
let pendingDrops = 0;
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", async (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  pendingDrops += 1;
  drop.setAttribute("aria-busy", "true");
  try {
    addUploads(await droppedFiles(event.dataTransfer));
  } catch {
    notice("HIKARI could not read the dropped items. Try Browse folder or Browse files.");
  } finally {
    pendingDrops -= 1;
    if (!pendingDrops) drop.removeAttribute("aria-busy");
  }
});
submit(byId("onboard"), async () => {
  if (pendingDrops) throw new Error("Wait for HIKARI to finish reading the dropped files.");
  const form = byId("onboard");
  const data = new FormData(form);
  const objective = data.get("objective").trim();
  const hasPairs = files.some(({role}) => isHistorical(role));
  const hasScientificFiles = files.some(({role}) => !ISOLATED_ROLES.includes(role));
  const intent = {
    project_id: "pending", workflow_id: "workflow-1", objective: data.get("objective"),
    downstream_use: data.get("downstream"), context: data.get("context"),
    starting_points: data.get("starting") ? [data.get("starting")] : [],
    mode: objective ? (hasPairs ? "hybrid" : "objective_driven") :
      hasScientificFiles ? "demonstration_driven" : "objective_driven",
  };
  const response = await api("/api/intake-projects", {name: data.get("name"), request_id: initialRequest, intent});
  const item = {id: response.intent.project_id, name: data.get("name")};
  if (!projects.some(({id}) => id === item.id)) projects.push(item);
  const endpoint = projectUrl(item.id) + "/intakes/" + response.session_id;
  const existing = new Map(response.resources.map((entry) => [entry.resource_id, entry.resource]));
  const choices = new Map();
  const pending = [];
  for (const upload of files) {
    const {file, path, role, pair} = upload;
    const roles = role ? [intakeRole(role)] : [];
    const key = attachmentKey(file.name, path, pair, roles);
    const id = existing.has(upload.resourceId) ? upload.resourceId :
      [...existing].find(([resourceId, resource]) => !choices.has(resourceId) &&
        key === attachmentKey(resource.name, resource.source_path, resource.pair, resource.roles))?.[0];
    const metadata = {name: file.name, source_path: path, roles, pair, transfer_allowed: data.has("authorized")};
    if (id) {
      upload.resourceId = id;
      choices.set(id, metadata);
    } else pending.push({upload, metadata});
  }
  let partitionChanged = false;
  for (const [id, resource] of existing) {
    const oldIsolated = resource.roles.some((role) => ISOLATED_ROLES.includes(role));
    const chosen = choices.get(id);
    const roleChanged = JSON.stringify(resource.roles) !== JSON.stringify(chosen?.roles);
    const changingPartition = chosen && roleChanged &&
      (oldIsolated || chosen.roles.some((role) => ISOLATED_ROLES.includes(role)));
    if (changingPartition) partitionChanged = true;
    if (oldIsolated) continue;
    const desired = chosen && !changingPartition ? chosen : {...resource, transfer_allowed: false};
    if (resource.transfer_allowed !== desired.transfer_allowed || resource.pair !== desired.pair ||
        JSON.stringify(resource.roles) !== JSON.stringify(desired.roles)) {
      await api(endpoint + "/classify", {resource_id: id, metadata: desired});
    }
  }
  if (partitionChanged) {
    throw new Error("Reload to start a new intake when changing the access partition of an already uploaded file.");
  }
  for (const {upload, metadata} of pending) {
    const updated = await api(endpoint + "/attach", multipart(metadata, [upload.file]));
    upload.resourceId = updated.resources.at(-1).resource_id;
  }
  initialRequest = crypto.randomUUID();
  form.reset();
  files.length = 0;
  renderUploads();
  location.hash = item.id + "/" + intent.workflow_id;
});

function showJob(job) {
  const target = byId("job-status");
  target.hidden = !job;
  target.replaceChildren();
  if (!job) return;
  if (activeStates.has(job.state)) {
    target.append(element("img", "", {src: "/assets/emblem.svg", className: "spinner", alt: ""}));
  }
  target.append(element("strong", job.stage));
  if (job.error) target.append(element("span", job.error));
}

function schedulePoll() {
  clearTimeout(pollTimer);
  if (watchedJob && !pollInFlight) pollTimer = setTimeout(pollJob, 1500);
}
async function pollJob() {
  if (pollInFlight || !watchedJob) return;
  pollInFlight = true;
  const watched = watchedJob;
  try {
    const job = await api(projectUrl(watched.projectId) + "/jobs/" + watched.id);
    if (watchedJob === watched && route() === watched.projectId) {
      showJob(job);
      if (!activeStates.has(job.state)) await openProject(watched.projectId);
    }
  } catch {
    if (watchedJob === watched) showJob({stage: "Connection interrupted. Retrying status…"});
  } finally {
    pollInFlight = false;
    schedulePoll();
  }
}

function watch(projectId, job) {
  watchedJob = job && activeStates.has(job.state) ? {projectId, id: job.id} : null;
  schedulePoll();
}

function approval(current) {
  const form = element("form", "", {className: "form"});
  const actor = field("Reviewer name or identifier", {required: true, maxLength: 100});
  const rationale = field("Approval rationale", {tag: "textarea", rows: 2, required: true});
  const isGuided = !!current.intake;
  const provisional = current.candidate.package.extensions?.scientific_intent?.pilot_only === true
    || Boolean(current.candidate.package.induced_scientific_rules?.some((item) => !item.confirmed_by));
  const pilotApproved = current.active?.state === "approved_for_bounded_pilot";
  const options = [];
  if ((isGuided || provisional) && !pilotApproved) options.push(["pilot", "Approve a bounded supervised pilot"]);
  if (!provisional) options.push(["recurring", "Approve supervised recurring runs"]);
  const scope = select("Approval scope", options);
  form.append(actor.wrapper, rationale.wrapper, scope.wrapper, element("button", "Record approval", {type: "submit"}));
  submit(form, async () => {
    await api(projectUrl(current.id) + "/approve", {
      digest: current.candidate_digest, actor: actor.input.value, rationale: rationale.input.value,
      pilot: scope.input.value === "pilot",
    });
    await openProject(current.id);
  });
  return form;
}

function revision(current) {
  const form = element("form", "", {className: "form"});
  const feedback = field("What should the workflow do differently?", {tag: "textarea", rows: 3, maxLength: 4000});
  const authorized = check("I authorize sending approved summaries and feedback to Codex.");
  form.append(feedback.wrapper, authorized.wrapper, element("button", current.candidate ? "Build revised draft" : "Retry build"));
  submit(form, async () => {
    await api(projectUrl(current.id) + "/revision", {authorized: authorized.input.checked, feedback: feedback.input.value});
    await openProject(current.id);
  });
  return disclosure(current.candidate ? "Refine the workflow" : "Retry the workflow build", form);
}

function clarify(current, question) {
  const form = element("form", "", {className: "form"});
  const response = field("Scientific decision", {tag: "textarea", rows: 2, required: true});
  const actor = field("Your identifier", {required: true, placeholder: "researcher-1"});
  form.append(element("p", question.why_it_matters));
  form.append(list(question.candidate_interpretations.map(
    (value, index) => value + " — " + question.downstream_consequences[index]
  )));
  form.append(actor.wrapper, response.wrapper, element("button", "Save clarification", {className: "secondary"}));
  submit(form, async () => {
    await api(projectUrl(current.id) + "/clarify", {
      digest: current.candidate_digest, question_id: question.question_id,
      actor: actor.input.value, response: response.input.value,
    });
    await openProject(current.id);
  });
  return disclosure(question.question, form);
}

function scientificRuleDetails(current, pkg, ledger, busy) {
  const node = element("div");
  const bindings = new Map((pkg.induced_scientific_rules || []).map((item) => [item.assertion_id, item]));
  const calculations = new Map((pkg.declarative_rules || []).map((item) => [item.rule_id, item]));
  const constraints = new Map((pkg.validation_policy?.constraints || []).map((item) => [item.constraint_id, item]));
  for (const assertion of ledger.assertions) {
    const binding = bindings.get(assertion.assertion_id);
    const consumer = binding?.consumer === "declarative_rule" ? calculations.get(binding.rule_id)
      : constraints.get(binding?.rule_id);
    const details = element("div");
    details.append(list([
      "Scientific status · " + labelize(assertion.status),
      "Origin · " + labelize(assertion.origin),
      binding ? "Runtime consumer · " + labelize(binding.consumer) + " · " + binding.rule_id
        : assertion.scope?.binding_error ? "Unresolved · " + assertion.scope.binding_error
          : "Descriptive knowledge or policy rationale",
      binding?.confirmed_by ? "Confirmed by " + binding.confirmed_by
        : assertion.confirmation_required ? "Scientific confirmation required" : "No confirmation pending",
      ...(assertion.supporting_demonstration_ids || []).map((id) => "Demonstration · " + id),
      ...(assertion.supporting_context_artifact_ids || []).map((id) => "Resource · " + id),
      ...(assertion.alternative_interpretations || []).map((item) => "Alternative · " + item),
    ]));
    if (consumer) {
      details.append(disclosure("Executable configuration", code(consumer)));
      details.append(element("p", "Run details show which calculations produced observations and which constraints were checked."));
    }
    if (binding && !busy) {
      const form = element("form", "", {className: "form"});
      const actor = field("Scientist identifier", {required: true});
      const rationale = field("Scientific rationale", {tag: "textarea", required: true});
      const choices = binding.confirmed_by ? [] : [["confirm", "Confirm this rule"]];
      choices.push(["withhold", "Mark this rule unresolved"]);
      const decision = select("Scientific decision", choices);
      form.append(actor.wrapper, decision.wrapper, rationale.wrapper, element("button", "Save decision in a new version", {type: "submit"}));
      submit(form, async () => {
        await api(projectUrl(current.id) + "/confirm-rule", {
          digest: current.candidate_digest, rule_id: binding.rule_id,
          actor: actor.input.value, rationale: rationale.input.value,
          confirm: decision.input.value === "confirm",
        });
        await openProject(current.id);
      });
      details.append(form);
    }
    node.append(disclosure(assertion.description, details));
  }
  return node;
}

function packageRevision(current, pkg) {
  const previous = current.previous_package;
  if (!previous) return null;
  const sections = current.changed_package_sections || [];
  const node = element("div");
  node.append(element("p", "Version " + previous.package_version + " → " + pkg.package_version));
  for (const section of sections.filter((name) => name !== "package_version")) {
    const changes = element("div");
    changes.append(element("h4", "Before"), code(previous[section]), element("h4", "After"), code(pkg[section]));
    node.append(disclosure(labelize(section), changes));
  }
  return disclosure("What changed in this version", node);
}

function workflowPanel(current, busy) {
  if (!current.candidate) {
    const work = panel("Workflow draft", element("p", busy
      ? "Your draft will appear here once the build finishes."
      : "There is no saved draft yet."));
    if (!busy && !current.intake) work.append(revision(current));
    return work;
  }
  const {package: pkg, ledger, formulation_report: report, adaptation_report: adaptation} = current.candidate;
  const approved = current.active?.package_digest === current.candidate_digest;
  const pilotApproved = approved && current.active?.state === "approved_for_bounded_pilot";
  const provisional = pkg.extensions?.scientific_intent?.pilot_only
    || pkg.induced_scientific_rules?.some((item) => !item.confirmed_by);
  const work = panel(approved ? "Approved workflow" : "Here’s the workflow I propose.",
    element("span", (pilotApproved ? "Approved for bounded pilot" : approved ? "Approved for supervised runs" : "Draft for review")
      + " · v" + pkg.package_version, {className: "tag"}),
    element("p", adaptation?.project_summary || report?.project_summary || pkg.objective));
  const fieldNames = Object.keys(pkg.output_schema.properties || {});
  if (fieldNames.length) work.append(element("h3", "Expected output"), list(fieldNames.map(labelize)));
  if (pkg.task_variables.length) work.append(disclosure("Inputs for a new task",
    list(pkg.task_variables.map((item) => labelize(item.input_path) + " · " + item.description))));
  if (pkg.workflow.steps?.length) work.append(disclosure("Workflow steps", list(pkg.workflow.steps.map(labelize))));
  if (pkg.unresolved.length) work.append(element("h3", "Open scientific questions"));
  const questions = new Map((report?.clarification_questions || []).map((item) => [item.question_id, item]));
  for (const item of pkg.unresolved) {
    const question = questions.get(item.issue_id);
    work.append(question && !busy && !current.intake ? clarify(current, question) : element("p", item.question));
  }
  if (pkg.capability_gaps.length) work.append(disclosure("Capability requirements",
    list(pkg.capability_gaps.map((item) => labelize(item.capability_id) + " — " + item.reason))));
  const handoffs = pkg.extensions?.scientific_intent?.operator_handoffs || [];
  if (handoffs.length) work.append(disclosure("Available operator tools",
    list(handoffs.map((item) => item.purpose + " · hikari " + item.command))));
  work.append(disclosure("Rules, sources and package details",
    scientificRuleDetails(current, pkg, ledger, busy),
    disclosure("Full knowledge ledger", code(ledger)),
    disclosure("Project package", code(pkg))));
  const comparison = packageRevision(current, pkg);
  if (comparison) work.append(comparison);
  if (!busy) {
    if (!current.intake) work.append(revision(current));
    if ((!approved || (pilotApproved && !provisional)) &&
        !pkg.extensions?.scientific_intent?.intake_capability_gaps?.length &&
        !pkg.capability_gaps.some((gap) => !pkg.required_capabilities.includes(gap.capability_id))) {
      work.append(disclosure("Approve this workflow", approval(current)));
    }
  }
  return work;
}

const intakeUrl = (current, action) =>
  projectUrl(current.id) + "/intakes/" + encodeURIComponent(current.intake.session_id) + "/" + action;

function workflowPicker(current) {
  const links = element("div", "", {className: "toolbar"});
  for (const item of current.intakes || []) {
    const link = element("a", labelize(item.workflow_id), {
      href: "#" + current.id + "/" + item.workflow_id, className: "button secondary",
      title: item.objective,
    });
    if (item.workflow_id === workflowRoute()) link.setAttribute("aria-current", "page");
    links.append(link);
  }
  const form = element("form", "", {className: "form"});
  const name = field("Workflow name", {required: true, maxLength: 75});
  const objective = field("What are you trying to produce or decide?", {tag: "textarea", rows: 2, required: true});
  const downstream = field("How will you use the result?", {maxLength: 2500});
  form.append(name.wrapper, objective.wrapper, downstream.wrapper, element("button", "Start intake"));
  submit(form, async () => {
    const workflow = name.input.value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
    const data = await api(projectUrl(current.id) + "/intakes", {
      workflow_id: /^[a-z][a-z0-9-]+$/.test(workflow) ? workflow : "workflow-" + workflow,
      objective: objective.input.value, downstream_use: downstream.input.value,
    });
    location.hash = current.id + "/" + data.intent.workflow_id;
  });
  const rules = current.project_conventions;
  const shared = element("form", "", {className: "form"});
  const statements = field("One shared rule per line", {tag: "textarea", rows: 3,
    value: rules.rules.map((item) => item.statement).join("\n")});
  const actor = field("Your identifier", {required: true, maxLength: 100});
  const reason = field("Why should these rules apply across workflows?", {required: true, maxLength: 2500});
  shared.append(element("p", "New workflows inherit this version. Existing workflows can explicitly adopt it."),
    statements.wrapper, actor.wrapper, reason.wrapper, element("button", "Confirm shared rules"));
  submit(shared, async () => {
    await api(projectUrl(current.id) + "/conventions", {
      version: rules.version, confirmed_by: actor.input.value, rationale: reason.input.value,
      rules: statements.input.value.split("\n").map((line) => line.trim()).filter(Boolean)
        .map((statement, index) => ({convention_id: "rule-" + (index + 1), statement})),
    });
    await openProject(current.id);
  });
  return panel("Workflows", links, disclosure("Describe another workflow", form),
    disclosure("Shared project rules · v" + rules.version, shared));
}

function intakeQuestion(current, question, disabled = false) {
  const form = element("form", "", {className: "form"});
  const disposition = select("How would you like to respond?", [
    ["confirm", "Confirm a scientific decision"], ["answer", "Provide information for interpretation"],
    ["correct", "Correct the interpretation"], ["resource", "Point to a supplied resource"],
    ["defer", "Defer"], ["unknown", "I do not know yet"], ["out_of_scope", "This is outside the task"],
  ]);
  const text = field("Scientific response", {tag: "textarea", rows: 2, maxLength: 4000});
  const available = current.intake.resources.filter((item) => item.resource.roles.length &&
    !item.resource.roles.some((role) => ["holdout_reference", "development_reference", "operational_config"].includes(role)));
  const resource = select("Supplied resource", [["", "Select a resource"], ...available.map((item) =>
    [item.resource_id, item.resource.name])]);
  disposition.input.onchange = () => { resource.wrapper.hidden = disposition.input.value !== "resource"; };
  disposition.input.onchange();
  form.append(element("p", question.why), list(question.alternatives.map(
    (item) => item.interpretation + " — " + item.consequence
  )));
  if (question.provisional_assumption) form.append(element("p", "Pilot assumption: " + question.provisional_assumption));
  for (const proposal of current.intake.assessment?.proposed_resolutions || []) {
    if (proposal.issue_id !== question.issue_id) continue;
    form.append(element("p", "A supplied resource suggests: " + proposal.proposed_answer),
      element("blockquote", proposal.supporting_excerpt));
  }
  if (!disabled) {
    form.append(disposition.wrapper, text.wrapper, resource.wrapper, element("button", "Save response"));
    submit(form, async () => {
      await api(intakeUrl(current, "respond"), {
        issue_id: question.issue_id, disposition: disposition.input.value, text: text.input.value,
        resource_id: disposition.input.value === "resource" ? resource.input.value || null : null,
      });
      await openProject(current.id);
    });
  }
  return disclosure(question.question + (question.severity === "blocking" ? " · required" : ""), form);
}

function intakeUpload(current, requested = null) {
  const form = element("form", "", {className: "form"});
  const file = field("File", {type: "file", required: true});
  const roles = requested ? requested.roles.map((role) => [role, labelize(role)]) : ROLE_OPTIONS;
  const roleChoice = select("Scientific role", roles.filter(([role]) => role !== "input" && role !== "output").concat(
    !requested ? [["historical_input", "Historical task instructions"], ["historical_output", "Historical results"]] : []
  ));
  const pair = field("Historical pair name", {maxLength: 80});
  const authorized = check("Allow a bounded excerpt from this resource when I authorize Codex.");
  authorized.input.required = false;
  const togglePair = () => { pair.wrapper.hidden = !roleChoice.input.value.startsWith("historical_"); };
  roleChoice.input.onchange = togglePair;
  togglePair();
  form.append(file.wrapper, roleChoice.wrapper, pair.wrapper, authorized.wrapper, element("button", "Attach resource"));
  submit(form, async () => {
    const item = file.input.files[0];
    await api(intakeUrl(current, "attach"), multipart({
      name: item.name, roles: roleChoice.input.value ? [intakeRole(roleChoice.input.value)] : [],
      pair: pair.input.value, request_id: requested?.request_id ?? null, transfer_allowed: authorized.input.checked,
    }, [item]));
    await openProject(current.id);
  });
  return form;
}

function explorationForm(current) {
  const form = element("form", "", {className: "form"});
  const query = field("Search query you have reviewed", {maxLength: 500, required: true});
  const modes = [["replay", "Use a replay corpus"]];
  if (current.intake.intent.allow_live_evidence) modes.push(["codex-web", "Use Codex web search"]);
  const mode = select("Evidence source", modes);
  const fixture = field("Replay corpus", {type: "file", required: true, accept: ".json"});
  const domains = field("Approved public domains", {placeholder: "example.org"});
  const authorization = check("I authorize sending this public search query to Codex.");
  const synchronize = () => {
    const live = mode.input.value === "codex-web";
    fixture.wrapper.hidden = live;
    fixture.input.required = !live;
    domains.wrapper.hidden = authorization.wrapper.hidden = !live;
    domains.input.required = authorization.input.required = live;
  };
  mode.input.onchange = synchronize;
  synchronize();
  form.append(mode.wrapper, query.wrapper, fixture.wrapper, domains.wrapper,
    authorization.wrapper, element("button", "Explore evidence"));
  submit(form, async () => {
    const live = mode.input.value === "codex-web";
    await api(intakeUrl(current, "explore"), multipart({
      revision: current.intake.revision, query: query.input.value, mode: mode.input.value,
      authorized: authorization.input.checked,
      allowed_domains: live ? domains.input.value.split(",").map((item) => item.trim()).filter(Boolean) : [],
    }, live ? [] : fixture.input.files));
    await openProject(current.id);
  });
  return form;
}

function feasibilityPanel(report) {
  const verdict = {
    pilot_ready: report.proposal.evidence_mode === "live"
      ? "Feasible for an approved supervised run"
      : "Ready for a supervised pilot once prerequisites are met",
    operator_assisted: "Feasible with an operator step",
    blocked: "Blocked",
  }[report.verdict];
  const section = panel("Workflow feasibility", element("p", verdict, {className: "tag"}),
    element("p", report.proposal.summary),
    element("p", "Evidence route: " + labelize(report.proposal.evidence_mode)));
  const diagram = workflowDiagram(report);
  if (diagram) section.append(diagram);
  const steps = element("ol");
  for (const {step, execution, inputs, outputs, operator_command: command} of report.steps) {
    const item = element("li");
    item.append(element("strong", labelize(step.capability_id) + " · " + labelize(execution)),
      element("p", step.purpose));
    if (inputs.length) item.append(element("p", "Inputs: " + inputs.map(labelize).join(", ")));
    if (outputs.length) item.append(element("p", "Outputs: " + outputs.map(labelize).join(", ")));
    if (step.depends_on.length) item.append(element("p", "Follows: " + step.depends_on.map(labelize).join(", ")));
    if (command) item.append(element("code", command));
    steps.append(item);
  }
  section.append(element("h3", "Step details"), steps);
  if (report.findings.length) section.append(element("h3", "What to resolve or supply"),
    list(report.findings.map((item) => labelize(item.kind) + " · " + item.message)));
  section.append(element("p", "This check plans the work and verifies available tools. The pilot still needs separate approval."));
  return section;
}

function intakePanel(current, busy) {
  const state = current.intake;
  const section = panel("Guided intake", element("p", state.assessment?.understanding || state.intent.objective ||
    "When you are ready, interpret your historical examples."),
    element("span", (state.readiness === "ready_for_candidate" ? "Intent assessed" : labelize(state.readiness))
      + " · Revision " + state.revision, {className: "tag"}));
  if (state.last_error) section.append(element("p", "Previous call: " + labelize(state.last_error)));
  if (state.last_warnings?.length) section.append(list(state.last_warnings));
  if (state.assessment) {
    section.append(list(state.assessment.deliverables.map(labelize)));
    if (state.assessment.requirements.length) section.append(disclosure("Scientific requirements",
      list(state.assessment.requirements.map((item) => labelize(item.origin) + " · " + item.statement))));
    if (state.assessment.exploratory_objective) section.append(disclosure("Suggested exploratory search",
      element("p", state.assessment.exploratory_objective)));
    section.append(disclosure("Preflight",
      list(state.assessment.acceptance_checks),
      list(state.assessment.completion_criteria || []),
      list(state.assessment.variable_parameters || []),
      list(state.capability_gaps.map((item) => "Capability gap: " + labelize(item))),
      element("p", "A scientist reviews pilot results. Live provider access requires separate authorization.")));
  }
  if (state.feasibility) section.append(feasibilityPanel(state.feasibility));
  else if (state.feasibility_stale) section.append(element("p",
    "The intake or available tools changed. Check workflow feasibility again before building."));
  for (const question of state.questions) section.append(intakeQuestion(current, question, busy));
  const shown = new Set(state.questions.map((question) => question.issue_id));
  if (state.unresolved.some((item) => !shown.has(item.issue_id))) section.append(disclosure("Other unresolved decisions",
    ...state.unresolved.filter((item) => !shown.has(item.issue_id)).map((item) => intakeQuestion(current, item, busy))));
  for (const request of state.next_resource_requests) section.append(disclosure(request.description,
    element("p", request.reason), element("p", "Minimum scope: " + request.minimum_scope),
    list([...request.formats, ...request.alternatives, ...(request.access_constraints ? [request.access_constraints] : [])]),
    ...(busy ? [] : [intakeUpload(current, request)])));

  const reviews = new Map((state.assessment?.resource_reviews || []).map((item) => [item.resource_id, item]));
  const usefulness = {primary: "Primary material", supporting: "Useful context", skip: "Low relevance", uncertain: "Uncertain"};
  const materials = [];
  for (const item of state.resources) {
    const {name, roles, transfer_allowed: allowed} = item.resource;
    const isolated = roles.some((role) => ISOLATED_ROLES.includes(role));
    const review = allowed && !isolated ? reviews.get(item.resource_id) : null;
    const title = (item.resource.source_path || name) + (review ? " · " + usefulness[review.usefulness] : "");
    const entry = disclosure(title, element("p", isolated ? "Isolated from reasoning" :
      (roles.map(labelize).join(", ") || (allowed ? "Automatic review" : "No role assigned")) +
      (allowed ? " · eligible for transfer" : " · local only")));
    if (review) {
      const role = ROLE_OPTIONS.find(([value]) => value === uploadRole(review.suggested_role))?.[1];
      entry.append(element("p", [role, review.reason].filter(Boolean).join(" · ")));
    } else if (allowed && !isolated) {
      entry.append(element("p", state.assessment && !state.input_changed ?
        "No file recommendation was returned." : "Awaiting a file assessment."));
    }
    if (!busy && !isolated) {
      const form = element("form", "", {className: "form"});
      const choice = select("Confirm scientific role", ROLE_OPTIONS.filter(([role]) =>
        !ISOLATED_ROLES.includes(role)));
      choice.input.value = uploadRole(roles[0]);
      const pair = field("Historical pair name", {maxLength: 80, value: item.resource.pair});
      const syncPair = () => {
        pair.wrapper.hidden = !isHistorical(choice.input.value);
        pair.input.required = isHistorical(choice.input.value);
      };
      choice.input.onchange = syncPair;
      syncPair();
      const auth = check("Allow excerpts from this resource when I authorize Codex.");
      auth.input.required = false;
      auth.input.checked = allowed;
      form.append(choice.wrapper, pair.wrapper, auth.wrapper, element("button", "Save resource role"));
      submit(form, async () => {
        await api(intakeUrl(current, "classify"), {resource_id: item.resource_id,
          metadata: {name, roles: choice.input.value ? [intakeRole(choice.input.value)] : [],
            pair: isHistorical(choice.input.value) ? pair.input.value : "",
            transfer_allowed: auth.input.checked}});
        await openProject(current.id);
      });
      entry.append(form);
    }
    materials.push(entry);
  }
  if (materials.length) {
    const group = disclosure(`Uploaded material (${materials.length})`, ...materials);
    group.classList.add("intake-resources");
    section.append(group);
  }
  if (!busy) {
    if (current.project_conventions.version !== state.project_conventions.version) {
      const adopt = element("button", "Adopt updated shared project rules", {type: "button"});
      adopt.onclick = async () => {
        try { await api(intakeUrl(current, "adopt-conventions"), {}); await openProject(current.id); }
        catch (error) { notice(error.message); }
      };
      section.append(adopt);
    }
    section.append(disclosure("Attach another resource", intakeUpload(current)));
    section.append(disclosure("Explore evidence availability", explorationForm(current)));
    const edit = element("form", "", {className: "form"});
    const objective = field("What are you trying to produce or decide?", {tag: "textarea", rows: 3, value: state.intent.objective});
    const downstream = field("Downstream use", {value: state.intent.downstream_use});
    const context = field("Anything else HIKARI should know?", {tag: "textarea", rows: 3, value: state.intent.context});
    const fileLimit = field("Attachment limit", {type: "number", required: true,
      min: Math.max(1, state.resources.length), max: MAX_INTAKE_FILES, value: state.intent.limits.max_resources});
    const liveEvidence = check("Allow live evidence as an option for this workflow. Each run still requires separate authorization.");
    liveEvidence.input.checked = state.intent.allow_live_evidence;
    const outputs = element("fieldset");
    outputs.append(element("legend", "Choose the intended deliverables (optional)"));
    const types = ["observations", "scientific_audit", "acquisition_brief", "harmonization_package",
      "feasibility_assessment", "evidence_bundle", "other"].map((id) => {
      const option = check(labelize(id));
      option.input.checked = state.intent.desired_deliverables.includes(id);
      outputs.append(option.wrapper);
      return {id, selected: option.input};
    });
    edit.append(objective.wrapper, downstream.wrapper, context.wrapper, fileLimit.wrapper, outputs, liveEvidence.wrapper,
      element("button", "Save corrected intent"));
    submit(edit, async () => {
      await api(intakeUrl(current, "revise"), {
        objective: objective.input.value, downstream_use: downstream.input.value, context: context.input.value,
        max_resources: fileLimit.input.valueAsNumber,
        allow_live_evidence: liveEvidence.input.checked,
        desired_deliverables: types.filter((item) => item.selected.checked).map((item) => item.id),
      });
      await openProject(current.id);
    });
    section.append(disclosure("Correct the intent or add context", edit));
    const canCheck = state.assessment && !state.input_changed &&
      state.feasibility_calls < state.intent.limits.max_feasibility_calls;
    const canBuild = state.feasibility?.verdict === "pilot_ready" && state.readiness === "ready_for_candidate";
    const action = state.pending_call ? "recover" : canBuild ? "build" :
      canCheck ? "feasibility" : state.input_changed && state.readiness !== "budget_exhausted" ? "advance" : "";
    if (!action && state.assessment && !state.input_changed && !canBuild &&
        state.feasibility_calls >= state.intent.limits.max_feasibility_calls) {
      section.append(element("p", "The workflow feasibility reasoning budget is exhausted."));
    }
    if (action) {
      const form = element("form", "", {className: "form"});
      const auth = check(action === "build" ?
        "I authorize sending this intake, authorized historical task inputs, and selected output and supporting excerpts to Codex." :
        "I authorize sending this objective, responses, and selected resource excerpts to Codex.");
      auth.input.required = action !== "recover";
      const assume = check("I acknowledge the documented provisional assumptions for a supervised pilot.");
      const hasAssumptions = state.unresolved.some((item) => item.severity === "pilot_compatible");
      if (action !== "recover") form.append(auth.wrapper);
      if (action === "build" && hasAssumptions) { assume.input.required = true; form.append(assume.wrapper); }
      form.append(element("button", {recover: "Recover interrupted intake", advance: "Assess scientific intent",
        feasibility: state.feasibility ? "Recheck workflow feasibility" : "Check workflow feasibility",
        build: "Build my workflow"}[action]));
      submit(form, async () => {
        await api(intakeUrl(current, action), action === "recover" ? {} : {
          authorized: auth.input.checked, revision: state.revision, acknowledge_pilot_assumptions: assume.input.checked,
        });
        await openProject(current.id);
      });
      section.append(form);
    }
  }
  if (state.responses.length) section.append(disclosure("Scientific responses",
    list(state.responses.map((item) => labelize(item.disposition) + " · " + (item.text || labelize(item.issue_id))))));
  section.append(disclosure("Intake history", list(state.history.map((item) =>
    item.revision + " · " + labelize(item.event)))));
  return section;
}

function setParameter(target, dotPath, value) {
  const keys = dotPath.split(".");
  if (keys.some((key) => ["__proto__", "prototype", "constructor"].includes(key))) {
    throw new Error("The workflow contains an invalid task parameter.");
  }
  for (const key of keys.slice(0, -1)) {
    if (!Object.hasOwn(target, key)) target[key] = Object.create(null);
    if (typeof target[key] !== "object" || target[key] === null) throw new Error("Conflicting parameter paths.");
    target = target[key];
  }
  target[keys.at(-1)] = value;
}

function runForm(current) {
  const pkg = current.active_package;
  const form = element("form", "", {className: "form"});
  const guided = pkg.extensions?.scientific_intent;
  const pilot = current.active?.state === "approved_for_bounded_pilot" || guided?.pilot_only === true;
  const objective = field("Scientific task", {tag: "textarea", rows: 2, required: true, value: pkg.objective, readOnly: !!guided});
  form.append(objective.wrapper);
  const parameters = pkg.task_variables.map((variable) => {
    const numeric = ["number", "integer"].includes(variable.data_type);
    const boolean = variable.data_type === "boolean";
    const input = boolean
      ? select(labelize(variable.input_path), [["", "Select a value"], ["true", "Yes"], ["false", "No"]])
      : field(labelize(variable.input_path), {
        type: numeric ? "number" : "text",
        ...(numeric ? {step: variable.data_type === "integer" ? "1" : "any"} : {}),
        help: variable.description + (["array", "object"].includes(variable.data_type) ? " Enter JSON." : ""),
      });
    input.input.required = variable.required;
    form.append(input.wrapper);
    return {variable, input: input.input};
  });
  const mode = select("Evidence source", [["local", "Upload local evidence"], ["replay", "Replay corpus"], ["codex-web", "Codex web search"]]);
  if (pilot || (guided && !guided.evidence_modes?.includes("codex-web"))) {
    mode.input.querySelector("[value='codex-web']").remove();
  }
  const evidence = field("Source files", {type: "file", multiple: true, required: true,
    accept: ".txt,.md,.csv,.tsv,.json,.html,.htm,.pdf,.xls,.xlsx"});
  const terms = field("Search terms", {placeholder: "sensor, precipitation"});
  const domains = field("Allowed web domains (optional)", {placeholder: "example.org"});
  const auth = check("I authorize Codex reasoning on the approved task and evidence excerpts.");
  const web = check("I authorize sending this task’s search terms to Codex web search.");
  const geocoding = check("I authorize sending source-backed place queries to Nominatim.");
  const contact = field("Geocoding User-Agent", {placeholder: "HIKARI/0.1 contact=researcher@example.org", required: true});
  const rounds = field("Maximum collection rounds", {type: "number", min: "1", max: pilot ? "1" : "4", value: pilot ? "1" : "2"});
  form.append(mode.wrapper, evidence.wrapper, terms.wrapper, domains.wrapper, rounds.wrapper, auth.wrapper, web.wrapper);
  if (pkg.location_resolution_policy) form.append(geocoding.wrapper, contact.wrapper);
  const onMode = () => {
    const online = mode.input.value === "codex-web";
    const local = mode.input.value === "local";
    evidence.wrapper.hidden = online;
    evidence.input.required = !online;
    evidence.input.multiple = local;
    evidence.input.accept = local ? ".txt,.md,.csv,.tsv,.json,.html,.htm,.pdf,.xls,.xlsx" : ".json";
    terms.wrapper.hidden = local;
    domains.wrapper.hidden = !online;
    web.wrapper.hidden = !online;
    web.input.required = online;
    rounds.wrapper.hidden = local || !pkg.coverage_objective;
  };
  mode.input.onchange = onMode;
  onMode();
  form.append(element("button", pilot ? "Start supervised pilot" : "Start supervised run"));
  const split = (value) => value.split(",").map((item) => item.trim()).filter(Boolean);
  const suggested = pkg.extensions?.initialization?.search_terminology;
  if (Array.isArray(suggested)) terms.input.value = suggested.join(", ");
  let requestId = crypto.randomUUID();
  const submittedWorkflow = workflowRoute();
  submit(form, async () => {
    const task = Object.create(null);
    for (const {variable, input} of parameters) {
      if (!input.value.trim()) continue;
      const value = ["number", "integer", "boolean", "array", "object"].includes(variable.data_type)
        ? JSON.parse(input.value) : input.value;
      setParameter(task, variable.input_path, value);
    }
    const payload = {
      request_id: requestId, digest: current.active.package_digest, objective: objective.input.value,
      parameters: task, mode: mode.input.value, terminology: split(terms.input.value),
      allowed_domains: split(domains.input.value), rounds: Number(rounds.input.value) || 2,
      authorized: auth.input.checked, web_authorized: web.input.checked,
      geocoding_authorized: geocoding.input.checked, geocoding_contact: pkg.location_resolution_policy ? contact.input.value : "",
    };
    const job = await api(projectUrl(current.id) + "/runs", multipart(payload, mode.input.value === "codex-web" ? [] : evidence.input.files));
    requestId = crypto.randomUUID();
    sessionStorage.setItem(workspaceKey(current, submittedWorkflow), "runs");
    sessionStorage.setItem(runSelectionKey(current, submittedWorkflow), job.id);
    if (route() === current.id && workflowRoute() === submittedWorkflow) await openProject(current.id);
  });
  return form;
}

const workspaceKey = (current, workflow = workflowRoute()) => "hikari-workspace:" + current.id + ":" + workflow;
const runSelectionKey = (current, workflow = workflowRoute()) => "hikari-run:" + current.id + ":" + workflow;

const readableState = (state) => ({
  requires_human_input: "Needs review", partially_completed: "Partially completed",
  retryable_failure: "Can retry", terminal_failure: "Failed", budget_exhausted: "Budget exhausted",
})[state] || labelize(state || "unknown").replace(/^./, (letter) => letter.toUpperCase());

function stateLabel(state) {
  const node = element("span", readableState(state), {className: "state-label"});
  node.dataset.state = state;
  return node;
}

function historyPanel(current, busy) {
  const node = element("section", "", {className: "run-workbench"});
  const runs = current.jobs.filter((job) => ["run", "resume"].includes(job.kind));
  if (!runs.length) {
    node.append(panel("Run history", element("p", "Scientific runs will appear here.", {className: "muted"})));
    return node;
  }
  const target = element("div", "", {className: "run-detail"});
  const selectionKey = runSelectionKey(current);
  const options = new Map();
  for (const job of runs) {
    const date = new Date(job.updated_at).toLocaleString();
    const caption = readableState(job.result?.state || job.state) + " · " + date;
    const ids = job.result?.workflow_run_ids || (job.kind === "run" ? [job.id] : []);
    for (const [index, id] of ids.entries()) {
      if (!options.has(id)) options.set(id, {caption: caption + (ids.length > 1 ? " · round " + (index + 1) : ""), job});
    }
    if (!ids.length && (job.result?.stop_reason || job.error)) {
      node.append(element("p", job.result?.stop_reason || job.error, {className: "run-message"}));
    }
  }
  if (!options.size) return node;
  const picker = select("Run history", Array.from(options, ([id, entry]) => [id, entry.caption]));
  picker.wrapper.classList.add("run-picker");
  const saved = sessionStorage.getItem(selectionKey);
  picker.input.value = options.has(saved) ? saved : options.keys().next().value;
  const open = () => {
    const id = picker.input.value;
    const {job} = options.get(id);
    sessionStorage.setItem(selectionKey, id);
    target.replaceChildren(element("p", "Opening run…", {className: "run-message", role: "status"}));
    const loading = displayRun(current, id, busy, target);
    const token = runRenders.get(target);
    loading.catch((error) => {
      if (runRenders.get(target) !== token || !target.isConnected) return;
      const pending = activeStates.has(job.state);
      target.replaceChildren(panel(current.name, stateLabel(job.state),
        element("p", pending ? job.stage || "Preparing run…" : job.error || error.message)));
    });
  };
  picker.input.onchange = open;
  node.append(picker.wrapper, target);
  open();
  return node;
}

function operationRail(operations) {
  if (!operations.length) return null;
  const current = operations.find((item) => ["running", "requires_human_input"].includes(item.state))
    || operations.find((item) => !["completed", "skipped"].includes(item.state));
  const rail = element("ol", "", {className: "run-stages", tabIndex: 0});
  rail.setAttribute("aria-label", "Workflow progress");
  for (const item of operations) {
    const step = element("li");
    step.dataset.state = item.state;
    if (item === current) step.setAttribute("aria-current", "step");
    step.append(element("strong", readableState(item.name)), element("span", readableState(item.state)));
    if (item.error) step.append(element("small", item.error, {className: "run-step-error"}));
    rail.append(step);
  }
  return rail;
}

const runRenders = new WeakMap();

async function displayRun(current, runId, busy, target) {
  const token = {};
  runRenders.set(target, token);
  const response = await api(runUrl(current.id, runId));
  if (runRenders.get(target) !== token || !target.isConnected) return;
  const heading = element("div");
  heading.append(element("h1", current.name), element("code", runId));
  const metadata = element("div", "", {className: "run-header-status"});
  metadata.append(stateLabel(response.state), element("span", "Workflow v" + response.package_version));
  const header = element("header", "", {className: "run-header"});
  header.append(heading, metadata);
  target.replaceChildren(header);
  const progress = operationRail(response.operations);
  if (progress) target.append(progress);
  if (response.executed_scientific_rules?.length) {
    const executed = disclosure("Scientific rules observed in this run", list(
      response.executed_scientific_rules.map((item) => item.description + " · " + labelize(item.evidence))
    ));
    executed.classList.add("run-rules");
    target.append(executed);
  }
  if (response.awaiting_scientific_review && !busy) {
    if (response.unreviewed_observation_count) {
      const count = response.unreviewed_observation_count;
      target.append(element("p", count + (count === 1 ? " observation needs a decision." : " observations need a decision."),
        {className: "run-message", role: "status"}));
    } else {
      const form = element("form", "", {className: "form"});
      const actor = field("Reviewer name or identifier", {required: true});
      const rationale = field("Review completion rationale", {tag: "textarea", required: true});
      form.append(actor.wrapper, rationale.wrapper, element("button", "Complete scientific review", {type: "submit"}));
      submit(form, async () => {
        await api(runUrl(current.id, runId) + "/complete-review", {
          actor: actor.input.value, rationale: rationale.input.value,
        });
        await displayRun(current, runId, busy, target);
      });
      const completion = disclosure("Complete scientific review", form);
      completion.classList.add("run-message");
      target.append(completion);
    }
  } else if (response.resumable && !busy) {
    const form = element("form", "", {className: "form"});
    const permission = check("I authorize Codex to continue the saved workflow.");
    const geocoding = check("I authorize sending source-backed place queries to Nominatim.");
    const contact = field("Geocoding User-Agent", {required: true});
    form.append(permission.wrapper);
    if (response.geocoding_required) form.append(geocoding.wrapper, contact.wrapper);
    form.append(element("button", "Resume saved workflow", {className: "secondary"}));
    submit(form, async () => {
      await api(runUrl(current.id, runId) + "/resume", {
        authorized: permission.input.checked, geocoding_authorized: geocoding.input.checked,
        geocoding_contact: contact.input.value,
      });
      await openProject(current.id);
    });
    const continuation = disclosure("Continue this run", form);
    continuation.classList.add("run-message");
    target.append(continuation);
  }
  showRunObservations(current, runId, response, busy, target);
}

function showRunObservations(current, runId, response, busy, target) {
  const observations = [...response.observations].sort((left, right) =>
    left.entity_id.localeCompare(right.entity_id, undefined, {numeric: true})
    || left.attribute_id.localeCompare(right.attribute_id));
  if (!observations.length) {
    target.append(panel("Observations", element("p", "This workflow has no saved observations.", {className: "muted"})));
    return;
  }
  const fields = response.field_labels || {};
  const selection = element("section", "", {className: "panel evidence-inspector", id: "run-inspector", tabIndex: -1});
  selection.setAttribute("aria-label", "Evidence and review");
  const selectionKey = "hikari-observation:" + current.id + ":" + workflowRoute() + ":" + runId;
  const entries = new Map();
  let selectionVersion = 0;
  const show = async (id, moveFocus = false) => {
    const version = ++selectionVersion;
    sessionStorage.setItem(selectionKey, id);
    for (const [key, {row, button}] of entries) {
      row.dataset.selected = String(key === id);
      button.setAttribute("aria-pressed", String(key === id));
    }
    selection.setAttribute("aria-busy", "true");
    selection.replaceChildren(element("h3", "Evidence and review"), element("p", "Loading evidence…", {role: "status"}));
    const isCurrent = () => selection.isConnected && version === selectionVersion;
    try {
      await inspectObservation(current, runId, id, busy, selection, isCurrent, async (replacement) => {
        if (replacement) sessionStorage.setItem(selectionKey, replacement);
        await displayRun(current, runId, busy, target);
      });
      if (isCurrent()) {
        const back = element("button", "Back to observations", {type: "button", className: "secondary inspector-back"});
        back.onclick = () => {
          const {button} = entries.get(id);
          button.focus({preventScroll: true});
          wrap.scrollIntoView({block: "start"});
        };
        selection.prepend(back);
      }
      if (isCurrent() && moveFocus && matchMedia("(max-width: 900px)").matches) {
        selection.focus({preventScroll: true});
        selection.scrollIntoView({block: "start"});
      }
    } catch (error) {
      if (isCurrent()) selection.replaceChildren(element("h3", "Evidence and review"), element("p", error.message, {role: "alert"}));
    } finally {
      if (isCurrent()) selection.removeAttribute("aria-busy");
    }
  };
  const tbody = element("tbody");
  for (const observation of observations) {
    const name = fields[observation.attribute_id] || labelize(observation.attribute_id);
    const button = element("button", "Inspect", {type: "button", className: "secondary"});
    button.setAttribute("aria-label", "Inspect " + name + " for " + observation.entity_id);
    button.setAttribute("aria-pressed", "false");
    button.setAttribute("aria-controls", selection.id);
    button.onclick = () => show(observation.observation_id, true);
    const row = element("tr");
    const review = element("td");
    review.append(stateLabel(observation.review_status));
    const action = element("td");
    action.append(button);
    const value = typeof observation.value === "string" ? observation.value : JSON.stringify(observation.value);
    row.append(element("td", observation.entity_id),
      element("td", name), element("td", [value, observation.unit].filter(Boolean).join(" ")),
      review, action);
    entries.set(observation.observation_id, {row, button});
    tbody.append(row);
  }
  const table = element("table", "", {className: "observation-table"});
  const thead = element("thead");
  const tr = element("tr");
  for (const name of ["Entity", "Field", "Value", "Review", "Evidence"]) tr.append(element("th", name, {scope: "col"}));
  thead.append(tr);
  table.append(thead, tbody);
  const wrap = element("div", "", {className: "table-wrap observation-scroll", tabIndex: 0});
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", "Scrollable observations");
  wrap.append(table);
  const records = panel("Observations", wrap);
  records.classList.add("observations-panel");
  if (!busy) records.append(exportControls(current, runId));
  const layout = element("div", "", {className: "run-review-layout"});
  layout.append(records, selection);
  target.append(layout);
  const saved = sessionStorage.getItem(selectionKey);
  show(entries.has(saved) ? saved : observations[0].observation_id);
}

function exportControls(current, runId) {
  const controls = element("div", "", {className: "run-export"});
  const button = element("button", "Prepare export", {type: "button", className: "secondary"});
  const downloads = element("div", "", {className: "button-row", role: "status"});
  button.onclick = async () => {
    button.disabled = true;
    notice();
    try {
      const result = await api(runUrl(current.id, runId) + "/export", {});
      downloads.replaceChildren(...Object.entries(result.downloads).map(([key, url]) =>
        element("a", labelize(key), {href: scopeUrl(url), download: ""})));
    } catch (error) { notice(error.message); }
    finally { button.disabled = false; }
  };
  controls.append(button, downloads);
  return controls;
}

async function inspectObservation(current, runId, id, busy, target, isCurrent, refresh) {
  const url = runUrl(current.id, runId) + "/observations/" + encodeURIComponent(id);
  const detail = await api(url);
  if (!isCurrent()) return;
  const heading = element("div", "", {className: "inspector-heading"});
  heading.append(element("h3", "Evidence and review"), stateLabel(detail.status));
  target.replaceChildren(heading, element("p",
    detail.observation.entity_id + " · " + labelize(detail.observation.attribute_id), {className: "inspector-subject"}));
  if (detail.observation.extensions?.supporting_quote) {
    target.append(element("h4", "Supporting quote"), element("blockquote", detail.observation.extensions.supporting_quote));
  }
  if (!detail.evidence.length) target.append(element("p", "No source citations were saved.", {className: "muted"}));
  for (const item of detail.evidence) {
    const citation = element("div", "", {className: "inspector-source"});
    citation.append(element("code", item.source_uri),
      element("blockquote", item.content),
      disclosure("Citation location", element("code", item.fragment_id), code(item.location)),
      element("a", "Download original source", {href: scopeUrl(url + "/sources/" + encodeURIComponent(item.artifact_id)), download: ""}));
    target.append(citation);
  }
  if (detail.validation.length) {
    const validation = element("div", "", {className: "inspector-validation"});
    validation.append(element("h4", "Validation"));
    for (const entry of detail.validation) {
      validation.append(stateLabel(entry.scientific_outcome));
      const messages = new Set([
        ...(entry.details?.technical?.errors || []), ...(entry.details?.technical?.warnings || []),
        ...(entry.details?.scientific?.reasons || []),
      ]);
      if (messages.size) validation.append(list(messages));
    }
    target.append(validation);
  }
  target.append(disclosure("Lineage and review history", code({
    validation: detail.validation, lineage: detail.lineage, history: detail.history,
  })));
  if (busy || !["draft", "deferred"].includes(detail.status)) return;
  const form = element("form", "", {className: "form inspector-review"});
  const decision = select("Decision", [["accept", "Accept"], ["reject", "Reject"], ["defer", "Defer"], ["correct", "Correct"]]);
  const actor = field("Reviewer identifier", {required: true});
  const rationale = field("Scientific rationale", {tag: "textarea", rows: 2, required: true});
  const value = field("Corrected value (JSON)", {value: JSON.stringify(detail.observation.value), required: true});
  const unit = field("Corrected unit", {value: detail.observation.unit || ""});
  const quote = field("Corrected supporting quote", {tag: "textarea", rows: 2,
    value: detail.observation.extensions?.supporting_quote || ""});
  const onDecision = () => {
    const correcting = decision.input.value === "correct";
    value.wrapper.hidden = unit.wrapper.hidden = !correcting;
    value.input.required = correcting;
    quote.wrapper.hidden = !correcting || !detail.quote_required;
  };
  decision.input.onchange = onDecision;
  onDecision();
  form.append(decision.wrapper, actor.wrapper, rationale.wrapper, value.wrapper, unit.wrapper,
    quote.wrapper, element("button", "Record decision"));
  submit(form, async () => {
    const data = {action: decision.input.value, actor: actor.input.value, rationale: rationale.input.value};
    if (data.action === "correct") {
      data.value = JSON.parse(value.input.value);
      data.unit = unit.input.value;
      if (detail.quote_required) data.quote = quote.input.value;
    }
    const updated = await api(url, data);
    if (isCurrent()) await refresh(updated.history?.at(-1)?.replacement_observation_id);
  });
  target.append(form);
}

async function openProject(id) {
  const selectedWorkflow = workflowRoute();
  const data = await api(projectUrl(id));
  if (route() !== id || workflowRoute() !== selectedWorkflow) return;
  project = data;
  byId("project-name").textContent = data.name;
  byId("project-objective").textContent = data.intake?.intent?.objective || data.objective || data.candidate?.package.objective || "";
  const last = data.jobs[0];
  const busy = last && activeStates.has(last.state);
  showJob(busy || ["failed", "interrupted"].includes(last?.state) ? last : null);
  watch(data.id, busy ? last : null);
  const columns = element("div", "", {className: "columns"});
  const primary = element("div", "", {className: "stack"});
  const secondary = element("div", "", {className: "stack"});
  if (data.active_package && !busy) primary.append(panel("New scientific task",
    element("p", "Runs use approved workflow v" + data.active_package.package_version, {className: "muted"}),
    runForm(data)));
  if (data.intake) primary.append(intakePanel(data, busy));
  if (data.candidate || busy || (!data.intake && !data.intakes.length)) primary.append(workflowPanel(data, busy));
  secondary.append(workflowPicker(data));
  const names = data.uploads.map((item) => item.name + " · " +
    (ROLE_OPTIONS.find(([key]) => key === item.role)?.[1] || item.role) + (item.pair ? " · " + item.pair : ""));
  if (names.length) {
    const materials = panel("Project materials", list(names));
    for (const item of data.material_report || []) {
      if (!item.complete || !item.excerpt_included || item.warnings.length) {
        materials.append(disclosure(item.name + " · parsing notes",
          list([
            ...(item.complete ? [] : ["The parser reported incomplete extraction."]),
            ...(item.excerpt_included ? [] : ["No excerpt was included in this draft."]),
            ...item.warnings,
          ])));
      }
    }
    secondary.append(materials);
  }
  columns.append(primary, secondary);
  const history = historyPanel(data, busy);
  const tabs = element("nav", "", {className: "project-views"});
  tabs.setAttribute("aria-label", "Project views");
  const workflowButton = element("button", "Workflow", {type: "button", className: "secondary"});
  const runsButton = element("button", "Runs", {type: "button", className: "secondary"});
  columns.id = "workflow-view";
  history.id = "runs-view";
  workflowButton.setAttribute("aria-controls", columns.id);
  runsButton.setAttribute("aria-controls", history.id);
  const selectView = (view) => {
    sessionStorage.setItem(workspaceKey(data), view);
    const showRuns = view === "runs";
    columns.hidden = showRuns;
    history.hidden = !showRuns;
    workflowButton.setAttribute("aria-pressed", String(!showRuns));
    runsButton.setAttribute("aria-pressed", String(showRuns));
  };
  workflowButton.onclick = () => selectView("workflow");
  runsButton.onclick = () => selectView("runs");
  selectView(sessionStorage.getItem(workspaceKey(data)) === "runs" ? "runs" : "workflow");
  tabs.append(workflowButton, runsButton);
  byId("project-body").replaceChildren(tabs, columns, history);
  byId("project-body").className = "stack";
}

async function navigate() {
  notice();
  renderTabs();
  const selected = route();
  const isProject = !["start", "about"].includes(selected);
  for (const view of panels) byId(view).hidden = view !== (isProject ? "project" : selected);
  if (!isProject) { watch(null, null); return; }
  if (project?.id !== selected) {
    byId("project-name").textContent = projects.find((item) => item.id === selected)?.name || "Opening project…";
    byId("project-objective").textContent = "";
    byId("project-body").replaceChildren();
    showJob(null);
    watch(null, null);
  }
  try { await openProject(selected); }
  catch (error) { if (route() === selected) notice(error.message); }
}
window.addEventListener("hashchange", navigate);
api("/api/projects").then((items) => { projects = items; }).catch((error) => notice(error.message))
  .finally(navigate);
