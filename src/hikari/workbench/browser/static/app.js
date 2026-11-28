"use strict";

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
const route = () => location.hash.slice(1) || "start";
const projectUrl = (id) => "/api/projects/" + encodeURIComponent(id);
const runUrl = (id, run) => projectUrl(id) + "/runs/" + encodeURIComponent(run);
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
  const response = await fetch(url, options);
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw new Error(problem.error || problem.detail || "Workstation request failed (" + response.status + ").");
  }
  return response.json();
}

function multipart(metadata, uploads) {
  const data = new FormData();
  data.append("metadata", JSON.stringify(metadata));
  for (const file of uploads) data.append("files", file);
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

const ROLE_OPTIONS = [
  ["", "Choose a role"], ["input", "Historical task instructions"],
  ["output", "Historical results"], ["downstream", "Downstream requirements"],
  ["context", "Supporting context"],
];
function fileStem(name) {
  return name.toLowerCase().replace(/\.(json|csv)$/, "")
    .replace(/[-_. ]+(input|task|config|prompt|output|results|result)$/, "");
}
function suggestPairs() {
  const unresolved = files.filter((item) => !item.role);
  for (const input of unresolved.filter((item) => /\.json$/i.test(item.file.name))) {
    const stem = fileStem(input.file.name);
    const inputs = unresolved.filter((item) => /\.json$/i.test(item.file.name) && fileStem(item.file.name) === stem);
    const outputs = unresolved.filter((item) => /\.csv$/i.test(item.file.name) && fileStem(item.file.name) === stem);
    if (inputs.length === 1 && outputs.length === 1) {
      Object.assign(input, {role: "input", pair: stem});
      Object.assign(outputs[0], {role: "output", pair: stem});
    }
  }
}
function renderUploads() {
  byId("uploads").replaceChildren();
  if (files.length) byId("uploads").append(element("h2", "Check your files"));
  files.forEach((item, index) => {
    const row = element("div", "", {className: "upload-row"});
    const role = select("Use as", ROLE_OPTIONS);
    role.input.value = item.role;
    role.input.required = true;
    const pair = field("Pair name", {value: item.pair, maxLength: 100});
    const syncPair = () => {
      const paired = ["input", "output"].includes(item.role);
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
    remove.setAttribute("aria-label", "Remove " + item.file.name);
    remove.onclick = () => { files.splice(index, 1); renderUploads(); };
    row.append(element("strong", item.file.name), role.wrapper, pair.wrapper, remove);
    byId("uploads").append(row);
  });
}
function addUploads(incoming) {
  notice();
  for (const file of incoming) {
    if (files.length >= 30 || file.size > 8 * 1024 * 1024 || file.size < 1) {
      notice("Use up to 30 non-empty files, each at most 8 MiB.");
      continue;
    }
    if (files.some((item) => item.file.name === file.name && item.file.size === file.size &&
                            item.file.lastModified === file.lastModified)) continue;
    files.push({file, role: /\.(csv|json)$/i.test(file.name) ? "" : "context", pair: ""});
  }
  suggestPairs();
  renderUploads();
}
byId("files").onchange = (event) => {
  addUploads(event.target.files);
  event.target.value = "";
};
const drop = byId("drop");
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  addUploads(event.dataTransfer.files);
});
submit(byId("onboard"), async () => {
  const form = byId("onboard");
  const data = new FormData(form);
  const payload = {
    request_id: initialRequest, name: data.get("name"), objective: data.get("objective"),
    context: data.get("context"), authorized: data.has("authorized"),
    files: files.map(({role, pair}) => ({role, pair})),
  };
  const response = await api("/api/projects", multipart(payload, files.map(({file}) => file)));
  const item = {id: response.project_id, name: payload.name};
  if (!projects.some(({id}) => id === item.id)) projects.push(item);
  initialRequest = crypto.randomUUID();
  form.reset();
  files.length = 0;
  renderUploads();
  location.hash = item.id;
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
  const button = element("button", "Approve for supervised runs", {type: "submit"});
  form.append(actor.wrapper, rationale.wrapper, button);
  submit(form, async () => {
    await api(projectUrl(current.id) + "/approve", {
      digest: current.candidate_digest, actor: actor.input.value, rationale: rationale.input.value,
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

function workflowPanel(current, busy) {
  if (!current.candidate) {
    const work = panel("Workflow draft", element("p", busy
      ? "Your draft will appear here once the build finishes."
      : "There is no saved draft yet."));
    if (!busy) work.append(revision(current));
    return work;
  }
  const {package: pkg, ledger, formulation_report: report, adaptation_report: adaptation} = current.candidate;
  const approved = current.active?.package_digest === current.candidate_digest;
  const work = panel(approved ? "Approved workflow" : "Here’s the workflow I propose.",
    element("span", (approved ? "Approved for supervised runs" : "Draft for review") + " · v" + pkg.package_version, {className: "tag"}),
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
    work.append(question && !busy ? clarify(current, question) : element("p", item.question));
  }
  if (pkg.capability_gaps.length) work.append(disclosure("Capability requirements",
    list(pkg.capability_gaps.map((item) => labelize(item.capability_id) + " — " + item.reason))));
  work.append(disclosure("Rules, sources and package details",
    list(ledger.assertions.map((item) => labelize(item.status) + " · " + item.description)),
    disclosure("Full knowledge ledger", code(ledger)),
    disclosure("Project package", code(pkg))));
  if (!busy) {
    work.append(revision(current));
    if (!approved) work.append(disclosure("Approve this workflow", approval(current)));
  }
  return work;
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
  const objective = field("Scientific task", {tag: "textarea", rows: 2, required: true, value: pkg.objective});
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
  const evidence = field("Source files", {type: "file", multiple: true, required: true,
    accept: ".txt,.md,.csv,.tsv,.json,.html,.htm,.pdf,.xls,.xlsx"});
  const terms = field("Search terms", {placeholder: "sensor, precipitation"});
  const domains = field("Allowed web domains (optional)", {placeholder: "example.org"});
  const auth = check("I authorize Codex reasoning on the approved task and evidence excerpts.");
  const web = check("I authorize sending this task’s search terms to Codex web search.");
  const geocoding = check("I authorize sending source-backed place queries to Nominatim.");
  const contact = field("Geocoding User-Agent", {placeholder: "HIKARI/0.1 contact=researcher@example.org", required: true});
  const rounds = field("Maximum collection rounds", {type: "number", min: "1", max: "4", value: "2"});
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
  form.append(element("button", "Start supervised run"));
  const split = (value) => value.split(",").map((item) => item.trim()).filter(Boolean);
  const suggested = pkg.extensions?.initialization?.search_terminology;
  if (Array.isArray(suggested)) terms.input.value = suggested.join(", ");
  let requestId = crypto.randomUUID();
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
    await api(projectUrl(current.id) + "/runs", multipart(payload, mode.input.value === "codex-web" ? [] : evidence.input.files));
    requestId = crypto.randomUUID();
    await openProject(current.id);
  });
  return form;
}

function historyPanel(current, busy) {
  const node = panel("Run history");
  const runs = current.jobs.filter((job) => ["run", "resume"].includes(job.kind));
  if (!runs.length) node.append(element("p", "Scientific runs will appear here."));
  const target = element("div");
  const links = element("div", "", {className: "button-row"});
  const selectionKey = "hikari-run:" + current.id;
  const savedRun = sessionStorage.getItem(selectionKey);
  let restore = null;
  for (const job of runs) {
    const date = new Date(job.updated_at).toLocaleString();
    const caption = labelize(job.result?.state || job.state) + " · " + date;
    const ids = job.result?.workflow_run_ids || (job.kind === "run" ? [job.id] : []);
    for (const [index, id] of ids.entries()) {
      const button = element("button", caption + (ids.length > 1 ? " · round " + (index + 1) : ""),
        {type: "button", className: "secondary"});
      const open = () => {
        sessionStorage.setItem(selectionKey, id);
        displayRun(current, id, busy, target).catch((error) => {
          target.replaceChildren(element("p", job.error || error.message));
        });
      };
      button.onclick = open;
      if (!restore && (id === savedRun || (!savedRun && job === runs[0] && job.result))) restore = open;
      links.append(button);
    }
    if (!ids.length) links.append(element("p", (job.result?.stop_reason || job.error || caption)));
  }
  node.append(links, target);
  if (restore) restore();
  return node;
}

async function displayRun(current, runId, busy, target) {
  const response = await api(runUrl(current.id, runId));
  const header = element("h3", "Scientific observations");
  target.replaceChildren(header, element("p", "Workflow status · " + labelize(response.state)));
  target.append(disclosure("Workflow activity", list(response.operations.map(
    (item) => labelize(item.name) + " · " + labelize(item.state) + (item.error ? " · " + item.error : "")
  ))));
  if (response.resumable && !busy) {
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
    target.append(disclosure("Continue this run", form));
  }
  const fields = response.field_labels || {};
  const selection = element("section");
  if (response.observations.length) {
    const tbody = element("tbody");
    for (const observation of response.observations) {
      const button = element("button", "Inspect evidence", {type: "button", className: "secondary"});
      button.setAttribute("aria-label", "Inspect " + labelize(observation.attribute_id) + " for " + observation.entity_id);
      button.onclick = () => inspectObservation(current, runId, observation.observation_id, busy, selection,
        () => displayRun(current, runId, busy, target)).catch((error) => notice(error.message));
      const row = element("tr");
      const last = element("td");
      last.append(button);
      row.append(element("td", observation.entity_id),
        element("td", fields[observation.attribute_id] || labelize(observation.attribute_id)),
        element("td", [JSON.stringify(observation.value), observation.unit].filter(Boolean).join(" ")),
        element("td", labelize(observation.review_status)), last);
      tbody.append(row);
    }
    const table = element("table");
    const thead = element("thead");
    const tr = element("tr");
    for (const name of ["Entity", "Field", "Value", "Review", "Evidence"]) tr.append(element("th", name, {scope: "col"}));
    thead.append(tr);
    table.append(thead, tbody);
    const wrap = element("div", "", {className: "table-wrap"});
    wrap.append(table);
    target.append(wrap, selection);
    if (!busy) {
      const exportButton = element("button", "Prepare export", {type: "button", className: "secondary"});
      const downloads = element("div", "", {className: "button-row"});
      exportButton.onclick = async () => {
        exportButton.disabled = true;
        notice();
        try {
          const result = await api(runUrl(current.id, runId) + "/export", {});
          downloads.replaceChildren(...Object.entries(result.downloads).map(([key, url]) =>
            element("a", labelize(key), {href: url, download: ""})));
        } catch (error) { notice(error.message); }
        finally { exportButton.disabled = false; }
      };
      target.append(exportButton, downloads);
    }
  } else target.append(element("p", "This workflow has no saved observations."));
}

async function inspectObservation(current, runId, id, busy, target, refresh) {
  const url = runUrl(current.id, runId) + "/observations/" + encodeURIComponent(id);
  const detail = await api(url);
  target.replaceChildren(element("h3", labelize(detail.observation.attribute_id) + " · " + detail.status));
  if (detail.observation.extensions?.supporting_quote) {
    target.append(element("p", "Submitted supporting quote"), element("blockquote", detail.observation.extensions.supporting_quote));
  }
  for (const item of detail.evidence) {
    const citation = element("div");
    citation.append(element("p", item.source_uri + " · " + item.fragment_id),
      element("blockquote", item.content),
      disclosure("Source location", code(item.location)),
      element("a", "Download original source", {href: url + "/sources/" + encodeURIComponent(item.artifact_id), download: ""}));
    target.append(citation);
  }
  target.append(disclosure("Validation, lineage and review history", code({
    validation: detail.validation, lineage: detail.lineage, history: detail.history,
  })));
  if (busy || !["draft", "deferred"].includes(detail.status)) return;
  const form = element("form", "", {className: "form"});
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
    await api(url, data);
    await refresh();
  });
  target.append(form);
}

async function openProject(id) {
  const data = await api(projectUrl(id));
  if (route() !== id) return;
  project = data;
  byId("project-name").textContent = data.name;
  byId("project-objective").textContent = data.objective || data.candidate?.package.objective || "";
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
  primary.append(workflowPanel(data, busy));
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
  byId("project-body").replaceChildren(columns, historyPanel(data, busy));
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
