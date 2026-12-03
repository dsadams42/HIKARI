import {compiledWorkflowDiagram, runDiagramReport, workflowDiagram} from "./workflow-diagram.mjs";
import {artifactWorkbench} from "./artifact-workbench.mjs";
import {intakeConversation, stageNames, webRunApproval, workflowStages} from "./intake-conversation.mjs";
import {contextFilesForAssessment, droppedFiles, hidesIntakeUpload, historicalExamplesForAssessment, intakeFolderGroups, intakeRole, intakeUploadPath, ISOLATED_ROLES,
  MAX_INTAKE_FILES, recommendedForAssessment, selectedFiles, stageUploads, suggestedUploadSelection, suggestHistoricalPairs,
  validateIntakeUpload} from "./upload-files.mjs";

const byId = (id) => document.getElementById(id);
const element = (tag, text = "", attributes = {}) => {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  Object.assign(node, attributes);
  return node;
};

function busyEmblem() {
  const namespace = "http://www.w3.org/2000/svg";
  const emblem = document.createElementNS(namespace, "svg");
  emblem.setAttribute("viewBox", "0 0 128 128");
  emblem.setAttribute("class", "spinner");
  emblem.setAttribute("aria-hidden", "true");
  emblem.setAttribute("focusable", "false");
  for (const id of ["emblem-outer", "emblem-inner", "central-h"]) {
    const layer = document.createElementNS(namespace, "use");
    layer.setAttribute("href", `/assets/emblem.svg#${id}`);
    layer.setAttribute("class", `spinner-${id}`);
    emblem.append(layer);
  }
  return emblem;
}

const notice = (message = "") => {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
};
const panels = ["start", "load", "workflows", "about", "project"];
const activeStates = new Set(["queued", "running"]);
const labelize = (key) => key.replace(/[_-]/g, " ");
const fileCount = (count) => `${count} ${count === 1 ? "file" : "files"}`;
const route = () => location.hash.slice(1).split("/")[0] || "start";
const workflowRoute = () => location.hash.slice(1).split("/")[route() === "workflows" ? 2 : 1] || "";
const runnerHash = (projectId, workflowId = "") => "#workflows/" + [projectId, workflowId].filter(Boolean).join("/");
const projectUrl = (id) => "/api/projects/" + encodeURIComponent(id);
const runUrl = (id, run) => projectUrl(id) + "/runs/" + encodeURIComponent(run);
const scopeUrl = (url, workflow = workflowRoute()) =>
  workflow && url.startsWith("/api/projects/")
    ? url + (url.includes("?") ? "&" : "?") + "workflow=" + encodeURIComponent(workflow) : url;
const files = [];
const unsentFeedback = new Map();
let project = null;
let watchedJob = null;
let pollTimer = null;
let pollInFlight = false;
let initialRequest = crypto.randomUUID();

async function api(url, data, workflow = workflowRoute()) {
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
  const response = await fetch(scopeUrl(url, workflow), options);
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
    try { await action(event); }
    catch (error) { notice(error.message); }
    finally { if (button) button.disabled = false; }
  });
}

function updateNavigation() {
  for (const link of byId("workspace-navigation").querySelectorAll("a")) {
    if (link.hash === "#" + route()) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

async function loadProjectLibrary() {
  const library = byId("saved-projects");
  library.replaceChildren(element("p", "Loading saved projects…", {role: "status"}));
  try {
    const items = await api("/api/projects?saved=1&include_archived=1");
    if (route() !== "load") return;
    const search = field("Search saved projects", {type: "search"});
    const archived = check("Archived only");
    archived.input.required = false;
    const toolbar = element("div", "", {className: "project-library-toolbar"});
    toolbar.append(search.wrapper, archived.wrapper);
    const results = element("div", "", {className: "saved-project-list"});
    const date = new Intl.DateTimeFormat(undefined, {dateStyle: "medium", timeStyle: "short"});
    const render = () => {
      const query = search.input.value.trim().toLocaleLowerCase();
      archived.wrapper.hidden = !items.some((item) => item.archived);
      const matches = items.filter((item) => item.archived === archived.input.checked &&
        item.name.toLocaleLowerCase().includes(query));
      results.replaceChildren();
      if (!matches.length) {
        const message = query ? "No saved projects match your search." :
          archived.input.checked ? "No archived projects." :
            items.length ? "No projects in the active library." : "Projects appear here after you build a workflow.";
        results.append(element("p", message, {className: "muted", role: "status"}));
        return;
      }
      for (const item of matches) {
        const row = element("article", "", {className: "saved-project-row"});
        const info = element("div");
        const time = element("time", date.format(new Date(item.saved_at)), {dateTime: item.saved_at});
        const metadata = element("p", "", {className: "muted"});
        if (item.workflow_id && item.workflow_id !== "workflow-1") {
          metadata.append(document.createTextNode(labelize(item.workflow_id) + " · "));
        }
        metadata.append(time);
        info.append(element("h2", item.name), metadata);
        const actions = element("form", "", {className: "button-row"});
        const open = element("a", "Open", {className: "button", href: "#" + item.id +
          (item.workflow_id ? "/" + item.workflow_id : "")});
        open.setAttribute("aria-label", "Open " + item.name);
        const archive = element("button", item.archived ? "Restore" : "Archive", {className: "secondary"});
        archive.setAttribute("aria-label", (item.archived ? "Restore " : "Archive ") + item.name);
        actions.append(open, archive);
        submit(actions, async () => {
          const updated = await api(projectUrl(item.id) + "/archive", {archived: !item.archived}, "");
          Object.assign(item, updated);
          if (!items.some((entry) => entry.archived)) archived.input.checked = false;
          render();
          if (route() === "load") search.input.focus({preventScroll: true});
        });
        row.append(info, actions);
        results.append(row);
      }
    };
    search.input.oninput = archived.input.onchange = render;
    library.replaceChildren(toolbar, results);
    render();
  } catch (error) {
    if (route() !== "load") return;
    const retry = element("button", "Retry loading projects", {type: "button"});
    retry.onclick = loadProjectLibrary;
    library.replaceChildren(element("p", error.message, {role: "alert"}), retry);
  }
}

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
const uploadRole = (role) => ({historical_input: "input", historical_output: "output"}[role]) || role || "";
const isHistorical = (role) => role === "input" || role === "output";

function stageIntakeFiles(endpoint, incoming, {resources = [], onProgress, classifyMatches = false} = {}) {
  return stageUploads(incoming, {
    resources, onProgress,
    attach: (file, metadata) => api(endpoint + "/attach?compact=1", multipart(metadata, [file]), ""),
    classify: classifyMatches ? (resource_id, metadata) => api(endpoint + "/classify", {resource_id, metadata}, "") : undefined,
  });
}

function renderIntakeUploadFeedback(projectId, workflowId, result) {
  const key = `hikari-upload-feedback:${projectId}/${workflowId}`;
  if (result) sessionStorage.setItem(key, JSON.stringify(result));
  if (projectId && (route() !== projectId || (workflowRoute() && workflowRoute() !== workflowId))) return;
  const feedback = byId("intake-upload-feedback");
  feedback.replaceChildren();
  feedback.hidden = true;
  if (!projectId) return;
  const saved = result || JSON.parse(sessionStorage.getItem(key) || "null");
  if (!saved || (!saved.attached.length && !saved.reused.length && !saved.errors.length)) return;
  const messages = [];
  if (saved.attached.length) messages.push(`Saved ${fileCount(saved.attached.length)} locally.`);
  if (saved.reused.length) messages.push(`${fileCount(saved.reused.length)} already saved.`);
  if (saved.errors.length) messages.push(`${fileCount(saved.errors.length)} ${saved.errors.length === 1 ? "needs" : "need"} attention.`);
  feedback.append(element("p", messages.join(" ")));
  if (saved.errors.length) {
    const details = disclosure("Upload details", list(saved.errors.map(({path, message}) => `${path} · ${message}`)));
    details.open = saved.errors.length <= 6;
    feedback.append(details);
    feedback.append(element("p", "Open Add files or a folder in this draft to retry."));
  }
  feedback.hidden = false;
}

function renderUploads(focusItem) {
  const uploads = byId("uploads");
  uploads.replaceChildren();
  if (!files.length) return;
  const {suggested, ambiguous} = suggestHistoricalPairs(files);
  const exceptions = [];
  const pairs = new Map();
  const folders = new Map();
  let roleToFocus;
  const rowFor = (item, title = intakeUploadPath(item)) => {
    const row = element("div", "", {className: "upload-row"});
    const remove = element("button", "Remove", {type: "button", className: "secondary"});
    remove.setAttribute("aria-label", "Remove " + intakeUploadPath(item));
    remove.onclick = () => { files.splice(files.indexOf(item), 1); renderUploads(); };
    row.append(element("strong", title));
    const problem = validateIntakeUpload(item);
    if (problem) {
      row.append(element("small", problem), remove);
      return row;
    }
    const selection = suggestedUploadSelection(item, suggested);
    const role = select("Use as", ROLE_OPTIONS);
    role.input.value = selection.role || "";
    if (focusItem === item) roleToFocus = role.input;
    const pair = field("Pair name", {value: selection.pair || "", maxLength: 80,
      help: "Use the same name for the input and output."});
    pair.wrapper.hidden = !isHistorical(selection.role);
    role.input.onchange = () => {
      item.role = role.input.value;
      item.pair = pair.input.value;
      renderUploads(item);
    };
    pair.input.oninput = () => { item.role = role.input.value; item.pair = pair.input.value; };
    const roleLabel = ROLE_OPTIONS.find(([value]) => value === selection.role)?.[1];
    const settings = disclosure("File settings (optional)", role.wrapper, pair.wrapper);
    settings.classList.add("upload-file-settings");
    settings.open = focusItem === item;
    row.append(element("small", roleLabel || "HIKARI will suggest how to use this file during assessment."),
      remove, settings);
    return row;
  };
  for (const item of files) {
    const selection = suggestedUploadSelection(item, suggested);
    if (validateIntakeUpload(item) || ambiguous.has(item)) {
      exceptions.push(item);
    } else if (isHistorical(selection.role)) {
      const pair = selection.pair?.trim() || "";
      if (!pairs.has(pair)) pairs.set(pair, []);
      pairs.get(pair).push(item);
    } else {
      const path = item.path || "";
      const folder = path.slice(0, Math.max(0, path.lastIndexOf("/")));
      if (!folders.has(folder)) folders.set(folder, []);
      folders.get(folder).push(item);
    }
  }
  for (const [pair, items] of pairs) {
    if (!pair || items.length !== 2 || new Set(items.map((item) => (suggestedUploadSelection(item, suggested)).role)).size !== 2) {
      exceptions.push(...items);
      pairs.delete(pair);
    }
  }
  if (exceptions.length) {
    const review = disclosure(`Files to review (${exceptions.length})`,
      element("p", "Fix any file errors. HIKARI can assess files whose role or pairing is unclear."),
      ...exceptions.map((item) => rowFor(item)));
    review.open = exceptions.includes(focusItem) || exceptions.length <= 8;
    uploads.append(review);
  }
  if (pairs.size) {
    const examples = disclosure(`Historical example pairs (${pairs.size})`);
    examples.open = [...pairs.values()].some((items) => items.includes(focusItem));
    for (const [pair, items] of pairs) {
      const details = disclosure(pair, ...items.map((item) => rowFor(item, item.file.name)));
      details.open = items.includes(focusItem);
      examples.append(details);
    }
    uploads.append(examples);
  }
  if (folders.size) {
    const materials = disclosure(`Other files (${[...folders.values()].flat().length})`);
    materials.open = [...folders.values()].some((items) => items.includes(focusItem));
    for (const [folder, items] of folders) {
      const details = disclosure(`${folder || "Individual files"} (${items.length})`,
        ...items.map((item) => rowFor(item, item.file.name)));
      details.open = items.includes(focusItem);
      materials.append(details);
    }
    uploads.append(materials);
  }
  roleToFocus?.focus();
}
function addUploads(incoming) {
  notice();
  for (const item of incoming) if (!hidesIntakeUpload(item)) files.push(item);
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
let savingIntake = false;
drop.addEventListener("dragover", (event) => { event.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", async (event) => {
  event.preventDefault();
  drop.classList.remove("over");
  if (savingIntake) return;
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
  const {suggested} = suggestHistoricalPairs(files);
  const hasPairs = suggested.size > 0 || files.some(({role}) => isHistorical(role));
  const hasScientificFiles = files.some(({role}) => !ISOLATED_ROLES.includes(role));
  if (!objective && !hasScientificFiles) throw new Error("Describe the research objective or add past task examples.");
  const intent = {
    project_id: "pending", workflow_id: "workflow-1", objective, context: data.get("context"),
    mode: objective ? (hasPairs ? "hybrid" : "objective_driven") :
      "demonstration_driven",
  };
  const progress = byId("upload-progress");
  const controls = [...form.elements].filter((control) => !control.disabled);
  for (const control of controls) control.disabled = true;
  savingIntake = true;
  const startingHash = location.hash;
  let draftHash = "";
  let created = false;
  progress.hidden = false;
  progress.textContent = "Saving the intake draft";
  try {
    const response = await api("/api/intake-projects", {name: data.get("name"), request_id: initialRequest, intent});
    const item = {id: response.intent.project_id, name: data.get("name")};
    const workflowId = response.intent.workflow_id;
    draftHash = `#${item.id}/${workflowId}`;
    if (location.hash === startingHash) {
      // Record the draft URL before the uploads so a reload can reopen a partially saved intake.
      history.pushState(null, "", draftHash);
    }
    created = true;
    const endpoint = projectUrl(item.id) + "/intakes/" + response.session_id;
    const result = await stageIntakeFiles(endpoint, files, {
      resources: response.resources, classifyMatches: true,
      onProgress: (index, total) => {
        if (total) progress.textContent = `Saving files locally (${index} of ${total})`;
      },
    });
    renderIntakeUploadFeedback(item.id, workflowId, result);
  } finally {
    progress.hidden = true;
    savingIntake = false;
    for (const control of controls) control.disabled = false;
    if (created) {
      initialRequest = crypto.randomUUID();
      form.reset();
      files.length = 0;
      renderUploads();
      if (location.hash === draftHash) await navigate();
    }
  }
});

function showJob(job) {
  const globalStatus = byId("job-status");
  const chatStatus = byId("intake-job-status");
  const inChat = job?.kind?.startsWith("intake-") && chatStatus && !chatStatus.parentElement.closest("[hidden]");
  for (const status of [globalStatus, chatStatus].filter(Boolean)) {
    status.hidden = true;
    status.replaceChildren();
  }
  if (!job) return;
  const target = inChat ? chatStatus : globalStatus;
  target.hidden = false;
  if (activeStates.has(job.state)) {
    target.append(busyEmblem());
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
    if (watchedJob === watched) showJob({kind: watched.kind, stage: "Connection interrupted. Retrying status…"});
  } finally {
    pollInFlight = false;
    schedulePoll();
  }
}

function watch(projectId, job) {
  watchedJob = job && activeStates.has(job.state) ? {projectId, id: job.id, kind: job.kind} : null;
  schedulePoll();
}

function approval(current) {
  const form = element("form", "", {className: "form"});
  const actor = field("Reviewer name or identifier", {required: true, maxLength: 100});
  const rationale = field("Approval rationale", {tag: "textarea", rows: 2, required: true});
  form.append(actor.wrapper, rationale.wrapper,
    element("p", "Web search requires authorization at launch.", {className: "muted"}));
  const review = current.candidate_workflow_review;
  const acknowledgement = review?.requires_acknowledgement
    ? check("I reviewed the compiled graph and its differences from the preliminary plan.") : null;
  if (acknowledgement) {
    acknowledgement.input.required = true;
    form.append(acknowledgement.wrapper);
  }
  form.append(element("button", "Approve recurring runs", {type: "submit"}));
  submit(form, async () => {
    await api(projectUrl(current.id) + "/approve", {
      digest: current.candidate_digest, actor: actor.input.value, rationale: rationale.input.value,
      ...(acknowledgement?.input.checked ? {workflow_review_digest: review.digest} : {}),
    });
    await openProject(current.id);
  });
  return form;
}

function compiledReview(review, {expanded = true, showDiagram = true} = {}) {
  const section = disclosure("Compiled workflow and requirements");
  section.open = expanded;
  const diagram = showDiagram && compiledWorkflowDiagram(review);
  if (diagram) section.append(diagram);
  if (review.blockers.length) {
    section.append(element("h3", "Approval is blocked"), list(review.blockers));
  }
  section.append(element("p", "Required evidence · " + review.required_evidence));
  if (review.placeholder_input_paths.length) {
    section.append(element("p", "Preview uses placeholder values for " + review.placeholder_input_paths.map(labelize).join(", ") + "."));
  }
  if (review.application_steps.length) section.append(disclosure("Evidence preparation outside the compiled graph",
    list(review.application_steps.map((item) => labelize(item.capability_id) + " → " + item.outputs.map(labelize).join(", ")))));
  if (review.operations.length) section.append(disclosure("Operation inputs and outputs",
    list(review.operations.map((item) => labelize(item.capability_id) + " · " +
      (item.inputs.map(labelize).join(", ") || "No artifact input") + " → " +
      (item.outputs.map(labelize).join(", ") || "No artifact output")))));
  const differences = [
    ...review.added_capabilities.map((name) => "Added in compilation · " + labelize(name)),
    ...review.missing_proposed_capabilities.map((name) => "Unavailable in compilation · " + labelize(name)),
    ...review.changed_dependency_edges.map(([from, to]) => "Proposed direct dependency changed · " + labelize(from) + " → " + labelize(to)),
    ...review.added_dependency_edges.map(([from, to]) => "Compiler added a dependency · " + labelize(from) + " → " + labelize(to)),
  ];
  if (differences.length) section.append(element("h3", "Differences from the preliminary plan"), list(differences));
  if (review.rules.length) section.append(disclosure("Executable calculations",
    element("p", "Conditions shown for this preview depend on the task values supplied at launch."),
    list(review.rules.map((rule) => rule.rule_id + " · " + labelize(rule.operator) + " · " +
      [...rule.input_attribute_ids, ...rule.input_observation_ids].map(labelize).join(", ") +
      " → " + labelize(rule.output_attribute_id) + (rule.output_unit ? " (" + rule.output_unit + ")" : "") + " · " +
      (rule.active_for_preview ? "Active for preview task" : "Inactive or unavailable for preview task")))));
  if (review.validation_policy) section.append(disclosure("Executable validation policy", code(review.validation_policy)));
  if (review.reasoning_context.length) section.append(disclosure("Scientific requirements recorded as prose",
    list(review.reasoning_context)));
  if (review.warnings.length) section.append(disclosure("Compiler warnings", list(review.warnings)));
  return section;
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
  const scopeChanged = packageScopeChanged(current, pkg);
  const intent = pkg.extensions?.scientific_intent;
  const intakeChanged = Boolean(intent?.pre_induction_proposal && current.intake &&
    intent.feasibility_basis_sha256 !== current.intake.feasibility?.basis_sha256);
  const approved = current.active?.package_digest === current.candidate_digest;
  const pilotApproved = approved && current.active?.state === "approved_for_bounded_pilot";
  const provisional = pkg.extensions?.scientific_intent?.pilot_only
    || pkg.induced_scientific_rules?.some((item) => !item.confirmed_by);
  const work = panel(scopeChanged ? "Earlier workflow draft" : approved ? "Approved workflow" : "Here’s the workflow I propose.",
    element("span", (pilotApproved ? "Approved for bounded pilot" : approved ? "Approved for supervised runs" : "Draft for review")
      + " · v" + pkg.package_version, {className: "tag"}),
    element("p", adaptation?.project_summary || report?.project_summary || pkg.objective));
  if (scopeChanged) work.append(element("p", "File permissions changed. Assess the current materials and build a new draft before using this workflow."));
  if (intakeChanged && !scopeChanged) {
    work.append(element("p", "Scientific intake changed. Check feasibility and build a new draft before recording an approval."));
  }
  const design = pkg.extensions?.output_design;
  const fieldNames = design ? designedColumns(design) : Object.keys(pkg.output_schema.properties || {});
  if (design) {
    work.append(element("h3", "Expected output"));
    const required = new Set(pkg.coverage_objective?.required_attributes || []);
    const alternatives = new Set((pkg.coverage_objective?.entity_evidence_alternatives || []).flat());
    work.append(list(design.fields.map(({name}) => labelize(name) + (required.has(name) ? " · Required" :
      alternatives.has(name) ? " · Required in some cases" : " · Optional"))));
    if (design.fields.some(({include_source}) => include_source)) work.append(element("p", "Citations travel with the selected values."));
    if (design.scope_note) work.append(element("p", design.scope_note));
    work.append(disclosure("Output columns", list(fieldNames.map(labelize))));
  } else if (fieldNames.length) work.append(element("h3", "Expected output"), list(fieldNames.map((name) =>
    labelize(name) + (pkg.output_schema.required?.includes(name) ? " · Required" : ""))));
  if (pkg.task_variables.length) work.append(disclosure("Inputs for a new task",
    list(pkg.task_variables.map((item) => labelize(item.input_path) +
      (item.required ? " · Required · " : " · Optional · ") + item.description))));
  const scopePanel = savedExampleScope(pkg.extensions?.demonstration_scope);
  if (scopePanel) work.append(scopePanel);
  const review = current.candidate_workflow_review;
  const launchable = current.intake && !busy && !scopeChanged && !intakeChanged && !provisional &&
    review?.status === "ready_for_review" && review.evidence_mode === "live" && !pkg.location_resolution_policy && !approved;
  if (launchable) {
    const diagram = compiledWorkflowDiagram(review);
    if (diagram) work.append(diagram);
    work.append(runForm(current, review));
  }
  if (review) work.append(compiledReview(review, {expanded: !launchable, showDiagram: !launchable}));
  else if (pkg.workflow.steps?.length) work.append(disclosure("Package capability requests", list(pkg.workflow.steps.map(labelize))));
  const feasibility = current.intake?.feasibility;
  if (feasibility && pkg.extensions?.scientific_intent?.feasibility_basis_sha256 === feasibility.basis_sha256) {
    const diagram = workflowDiagram(feasibility);
    if (diagram) work.append(disclosure("Preliminary workflow proposal", diagram));
  }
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
    if (current.intake && review?.evidence_mode !== "live") {
      work.append(element("p", "Review a web search plan in Workflow details to launch this workflow here."));
    } else if (provisional) {
      work.append(element("p", "Resolve the provisional scientific requirements before approving web search."));
    } else if (!scopeChanged && !intakeChanged && (!approved || pilotApproved) &&
        !review?.blockers.length &&
        !pkg.extensions?.scientific_intent?.intake_capability_gaps?.length &&
        !pkg.capability_gaps.some((gap) => !pkg.required_capabilities.includes(gap.capability_id))) {
      const approvePanel = disclosure("Approve this workflow", approval(current));
      approvePanel.open = !approved && !launchable;
      if (launchable) approvePanel.querySelector("summary").textContent = "Approval settings";
      work.append(approvePanel);
    }
  }
  return work;
}

function packageScopeChanged(current, pkg) {
  const scope = pkg?.extensions?.scientific_intent;
  return Boolean(scope && current.intake?.transfer_scope_revision > scope.revision);
}

const intakeUrl = (current, action = "") =>
  projectUrl(current.id) + "/intakes/" + encodeURIComponent(current.intake.session_id) + (action ? "/" + action : "");

function workflowPicker(current) {
  const links = element("div", "", {className: "toolbar"});
  const workflows = [...(current.intakes || [])];
  if (current.root_workflow_saved && workflows.length) workflows.unshift({workflow_id: "", objective: ""});
  for (const item of workflows) {
    const link = element("a", item.workflow_id ? labelize(item.workflow_id) : "Original workflow", {
      href: "#" + current.id + (item.workflow_id ? "/" + item.workflow_id : ""), className: "button secondary",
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

function intakeMessage(sender, ...children) {
  const message = element("article", "", {className: "intake-message " + (sender === "You" ? "intake-message-user" : "")});
  message.append(element("p", sender, {className: "message-speaker"}), ...children);
  return message;
}

function showIntakeDialog(title, content) {
  const host = byId("intake-chat");
  host.querySelector("dialog[open]")?.close();
  const dialog = element("dialog", "", {className: "intake-dialog"});
  dialog.setAttribute("aria-label", title);
  const header = element("header");
  const close = element("button", "Close", {type: "button", className: "secondary"});
  close.onclick = () => dialog.close();
  header.append(element("h2", title), close);
  dialog.append(header, content);
  dialog.addEventListener("close", () => dialog.remove(), {once: true});
  host.append(dialog);
  dialog.showModal();
}

function intakeAnswer(current, questionId, disposition, text, resourceId = null) {
  return api(intakeUrl(current, "respond"), {
    issue_id: questionId, disposition, text, resource_id: resourceId,
  }).then(async () => {
    await openProject(current.id);
    focusIntakeStep(current);
  });
}

function intakeQuestion(current, question, {label, latest} = {}) {
  const questionId = question.issue_id;
  const contents = element("div", "", {className: "stack intake-question"});
  if (label) contents.append(element("p", label, {className: "message-speaker"}));
  contents.append(element("h3", question.question));
  if (question.why !== question.question) contents.append(element("p", question.why, {className: "muted"}));
  if (latest && ["unknown", "defer", "answer", "resource"].includes(latest.disposition)) {
    contents.append(element("p", "I still need a decision here. You can answer, link a file, or ask me to reassess the information already provided."));
  }
  if (question.provisional_assumption) {
    contents.append(element("p", "For a supervised pilot, I suggest " + question.provisional_assumption));
  }
  let sending = false;
  const save = async (disposition, text, resourceId = null) => {
    if (sending) return;
    sending = true;
    try {
      await intakeAnswer(current, questionId, disposition, text, resourceId);
    } finally {
      sending = false;
    }
  };
  const eligibleIds = new Set(current.intake.resources.filter(({resource}) => resource.transfer_allowed &&
    !resource.roles.some((role) => ISOLATED_ROLES.includes(role))).map(({resource_id}) => resource_id));
  const proposals = (current.intake.assessment?.proposed_resolutions || []).filter((item) =>
    item.issue_id === questionId && eligibleIds.has(item.resource_id));
  for (const proposal of proposals) {
    const suggested = element("form", "", {className: "intake-suggestion stack"});
    suggested.append(element("p", "A supplied file suggests " + proposal.proposed_answer),
      element("blockquote", proposal.supporting_excerpt), element("button", "Use suggested answer", {className: "secondary"}));
    submit(suggested, () => save("confirm", proposal.proposed_answer, proposal.resource_id));
    contents.append(suggested);
  }
  if (question.alternatives.length) {
    const choices = element("form", "", {className: "intake-answers"});
    for (const option of question.alternatives) {
      const choice = element("button", option.interpretation, {className: "secondary", value: option.interpretation});
      choice.append(element("small", option.consequence));
      choices.append(choice);
    }
    submit(choices, (event) => save("confirm", event.submitter.value));
    contents.append(choices);
  }
  const compose = element("form", "", {className: "intake-compose"});
  const answer = field("Your answer", {tag: "textarea", rows: 3, maxLength: 4000, required: true});
  compose.append(answer.wrapper, element("p", "Your answer is saved as a scientific decision. You can edit it before building.", {className: "muted"}));
  const actions = element("div", "", {className: "button-row"});
  actions.append(element("button", "Send answer"));
  if (!latest || !["unknown", "defer"].includes(latest.disposition)) {
    const unsure = element("button", "I’m not sure", {type: "button", className: "secondary"});
    unsure.onclick = async () => {
      try { await save("unknown", ""); }
      catch (error) { notice(error.message); }
    };
    actions.append(unsure);
  }
  const outside = element("button", "Outside my task", {type: "button", className: "secondary"});
  outside.onclick = () => {
    const form = element("form", "", {className: "form"});
    const reason = field("Why is this outside the task?", {tag: "textarea", rows: 2, required: true, maxLength: 4000});
    form.append(reason.wrapper, element("button", "Send response"));
    submit(form, () => save("out_of_scope", reason.input.value));
    showIntakeDialog("Scope of this question", form);
  };
  actions.append(outside);
  const available = current.intake.resources.filter(({resource_id, resource}) => eligibleIds.has(resource_id) && resource.roles.length);
  if (available.length) {
    const link = element("button", "Link a file", {type: "button", className: "secondary"});
    link.onclick = () => {
      const form = element("form", "", {className: "form"});
      const resource = select("File", [["", "Select a file"], ...available.map(({resource_id, resource}) =>
        [resource_id, resource.source_path || resource.name])]);
      resource.input.required = true;
      const note = field("What should HIKARI look for?", {tag: "textarea", rows: 2, maxLength: 4000});
      form.append(resource.wrapper, note.wrapper, element("button", "Send file reference"));
      submit(form, () => save("resource", note.input.value, resource.input.value));
      showIntakeDialog("Point HIKARI to a file", form);
    };
    actions.append(link);
  }
  compose.append(actions);
  submit(compose, () => save("confirm", answer.input.value));
  contents.append(compose);
  return contents;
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
  const domains = field("Approved public domains", {placeholder: "example.org", required: true});
  const authorization = check("I authorize sending this public search query to Codex.");
  form.append(query.wrapper, domains.wrapper, authorization.wrapper, element("button", "Search the web"));
  submit(form, async () => {
    await api(intakeUrl(current, "explore"), multipart({
      revision: current.intake.revision, query: query.input.value, mode: "codex-web",
      authorized: authorization.input.checked,
      allowed_domains: domains.input.value.split(",").map((item) => item.trim()).filter(Boolean),
    }, []));
    await openProject(current.id);
  });
  return form;
}

const evidenceRouteLabels = {
  local: "Use supplied source files",
  live: "Find sources on the web",
  replay: "Use a saved search replay",
};

function evidenceDecision(current, busy, currentDraft) {
  const state = current.intake;
  const usesSources = state.feasibility?.steps.some(({step}) => step.capability_id === "document_parsing");
  if (!state.assessment || (!state.needs_evidence_route && !state.planned_evidence_route && !usesSources)) return null;
  const selected = state.planned_evidence_route || (currentDraft ? state.feasibility?.proposal.evidence_mode : null);
  const section = element("div", "", {className: "stack source-route"});
  section.append(element("h3", "Web discovery"));
  if (selected === "live") {
    section.append(element("p", "HIKARI will search for evidence when you authorize a run."));
  } else {
    section.append(element("p", selected ? "Review a new web search plan to run this workflow in the workbench." :
      "Plan how HIKARI will find public evidence for the task."));
  }
  if (!busy && selected !== "live") {
    const controls = element("form", "", {className: "button-row"});
    controls.append(element("button", "Plan web search"));
    submit(controls, async () => {
      await api(intakeUrl(current, "plan-route"), {revision: state.revision, route: "live"});
      await openProject(current.id);
    });
    section.append(controls);
  }
  return section;
}

function inspectedStep(item, findings) {
  const {step, execution, inputs, outputs, operator_command: command} = item;
  return panel(labelize(step.capability_id), element("p", step.purpose),
    element("p", labelize(execution), {className: "tag"}),
    ...(inputs.length ? [element("p", "Inputs · " + inputs.map(labelize).join(", "))] : []),
    ...(outputs.length ? [element("p", "Outputs · " + outputs.map(labelize).join(", "))] : []),
    ...(command ? [element("code", command)] : []),
    ...(findings.length ? [list(findings.map((finding) => finding.message))] : []));
}

function plannedWorkflowPanel(current, busy, workspace) {
  const state = current.intake;
  const section = panel("Workflow plan");
  const route = evidenceDecision(current, busy, workspace.currentDraft);
  if (route) section.append(route);
  const report = state.feasibility || state.previous_feasibility;
  if (report) {
    const isCurrent = Boolean(state.feasibility);
    if (!isCurrent) section.append(element("p", "Earlier proposal · check again after the latest changes", {className: "tag"}));
    if (state.needs_evidence_route && !workspace.currentDraft) section.append(element("p",
      "Plan web search to continue with this workflow in the workbench."));
    else section.append(element("p", report.proposal.summary));
    const inspector = element("div", "", {className: "plan-step-inspector"});
    inspector.setAttribute("aria-live", "polite");
    const diagram = workflowDiagram(report, {onSelect: (stepId) => {
      const step = report.steps.find((item) => item.step.step_id === stepId);
      inspector.replaceChildren(inspectedStep(step, report.findings.filter((finding) => finding.step_id === stepId)));
      workspace.step = isCurrent ? stepId : null;
      workspace.updateChatContext?.();
    }});
    if (diagram) section.append(diagram, inspector);
  } else if (state.planned_evidence_route === "live") {
    const path = ["Search for sources", "Retrieve sources", "Parse evidence"];
    const capabilities = ["information_discovery", "information_acquisition", "document_parsing"];
    if (state.assessment.operations.includes("evidence_extraction")) {
      capabilities.push("evidence_extraction", "scientific_validation", "human_review");
      path.push("Extract observations", "Validate observations against the sources", "Send observations for analyst review");
    }
    const steps = capabilities.map((capability, index) => ({
      step: {step_id: capability, capability_id: capability, purpose: path[index],
        depends_on: index ? [capabilities[index - 1]] : []},
      execution: capability === "human_review" ? "review" : "proposed",
    }));
    section.append(workflowDiagram({steps, findings: [], proposal: {evidence_mode: "live"}}),
      element("p", "Preview based on the assessment. Check the workflow before building.", {className: "muted"}));
  } else if (!route) {
    section.append(element("p", state.assessment ? "Check the proposed scientific steps when you’re ready." :
      "Assess the materials or research objective to start a workflow plan."));
  }
  return section;
}

function workflowReadinessPanel(report) {
  if (!report) return panel("Readiness", element("p", "Check the plan to see which steps are available and what the run needs."));
  const verdict = {
    pilot_ready: report.proposal.evidence_mode === "live"
      ? "Feasible for an approved supervised run" : "Ready for a supervised pilot once prerequisites are met",
    operator_assisted: "Feasible with an operator step",
    blocked: "Needs attention",
  }[report.verdict];
  const section = panel("Readiness", element("p", verdict, {className: "tag"}));
  for (const [label, findings] of [
    ["Resolve before building", report.findings.filter((item) => item.blocking)],
    ["Supply or confirm before running", report.findings.filter((item) => !item.blocking)],
  ]) {
    if (findings.length) section.append(element("h3", label), list(findings.map((item) => item.message)));
  }
  if (report.verdict === "pilot_ready") section.append(element("p", "Build the draft to review its compiled operations and approval requirements."));
  return section;
}

function folderEligibility(current) {
  const state = current.intake;
  const records = state.resources.filter(({resource}) => !resource.roles.some((role) => ISOLATED_ROLES.includes(role)));
  if (!records.length) return null;
  const groups = intakeFolderGroups(records);
  const scope = select("Files in scope", [["", `All non-isolated files (${records.length})`],
    ...[...groups.keys()].filter(Boolean).sort().map((name) => [name, `${name} (${groups.get(name).length})`])]);
  const change = select("Permission", [["allow", "Make selected files eligible for Codex excerpts"],
    ["revoke", "Keep selected files local only"]]);
  const summary = element("p", "", {className: "muted", role: "status"});
  const exceptions = disclosure("Inspect selection or exclude files");
  const choices = element("div", "", {className: "folder-file-choices"});
  const clear = element("button", "Clear selection", {type: "button", className: "secondary"});
  exceptions.append(clear, choices);
  const button = element("button", "Save file eligibility");
  const form = element("form", "", {className: "form"});
  form.append(element("p", "Recommendations use file names, formats and assigned roles. Review the selection before granting access. Saving eligibility does not send files to Codex."),
    scope.wrapper, change.wrapper, summary, exceptions, button);
  let selection = [];
  const updateCount = () => {
    const selected = selection.filter(({input}) => input.checked).length;
    summary.textContent = `${selected} of ${selection.length} files selected. Isolated files are excluded.`;
    button.disabled = !selected;
  };
  clear.onclick = () => {
    for (const {input} of selection) input.checked = false;
    updateCount();
  };
  const showScope = () => {
    const allow = change.input.value === "allow";
    selection = groups.get(scope.input.value).map(({resource, resource_id}) => {
      const recommended = recommendedForAssessment(resource);
      const choice = check((resource.source_path || resource.name) +
        (resource.transfer_allowed ? " · eligible" : " · local only") + (!recommended && allow ? " · check scope" : ""));
      choice.input.required = false;
      choice.input.checked = allow ? recommended && !resource.transfer_allowed : resource.transfer_allowed;
      choice.input.onchange = updateCount;
      return {id: resource_id, ...choice};
    });
    choices.replaceChildren(...selection.map(({wrapper}) => wrapper));
    updateCount();
  };
  scope.input.onchange = change.input.onchange = showScope;
  showScope();
  submit(form, async () => {
    await api(intakeUrl(current, "transfer"), {revision: state.revision,
      resource_ids: selection.filter(({input}) => input.checked).map(({id}) => id),
      transfer_allowed: change.input.value === "allow"});
    await openProject(current.id);
    focusIntakeStep(current);
  });
  const section = disclosure("Set file eligibility in bulk", form);
  section.open = !records.some(({resource}) => resource.transfer_allowed);
  return section;
}

function focusIntakeStep(current) {
  if (route() !== current.id || workflowRoute() !== current.intake.intent.workflow_id) return;
  const heading = byId("intake-current-question")?.querySelector("h3") || byId("intake-next")?.querySelector("h3");
  if (!heading) return;
  heading.tabIndex = -1;
  heading.scrollIntoView({block: "center"});
  heading.focus({preventScroll: true});
}

function revealIntakeTurn() {
  const thread = byId("intake-chat")?.querySelector(".intake-thread");
  if (!thread || thread.closest("[hidden]")) return;
  const turn = byId("intake-current-question") || [...thread.children].reverse().find((item) => !item.hidden);
  if (turn) thread.scrollTop += turn.getBoundingClientRect().top - thread.getBoundingClientRect().top;
}

function assessmentContextChoices(contexts) {
  const group = element("fieldset");
  group.append(element("legend", "Project context"));
  const choices = contexts.map((record) => {
    const {resource} = record;
    const option = check(resource.source_path || resource.name);
    option.input.required = false;
    option.input.checked = true;
    group.append(option.wrapper);
    return {record, input: option.input};
  });
  return {group, selected: () => choices.filter(({input}) => input.checked).map(({record}) => record)};
}

async function selectAssessmentMaterials(current, examples, contexts, {assess = false} = {}) {
  let revision = current.intake.revision;
  try {
    for (const {inputId, outputId, needsPair} of examples) {
      if (!needsPair) continue;
      const updated = await api(intakeUrl(current, "pair"), {revision, input_id: inputId, output_id: outputId});
      revision = updated.revision;
    }
    for (const {resource_id, resource} of contexts) {
      if (resource.roles.includes("context")) continue;
      const updated = await api(intakeUrl(current, "classify"), {
        revision, resource_id, metadata: {...resource, roles: ["context"]},
      });
      revision = updated.revision;
    }
    const ids = [...examples.flatMap(({inputId, outputId}) => [inputId, outputId]),
      ...contexts.map(({resource_id}) => resource_id)];
    if (!ids.length) throw new Error("Choose at least one example or context file to assess.");
    const selected = await api(intakeUrl(current, "transfer"), {
      revision, transfer_allowed: true, resource_ids: [...new Set(ids)],
    });
    if (assess) await api(intakeUrl(current, "advance"), {revision: selected.revision, authorized: true});
  } finally {
    await openProject(current.id);
  }
  focusIntakeStep(current);
}

function exampleSelection(current, showFileChoices) {
  const resources = current.intake.resources;
  const examples = historicalExamplesForAssessment(resources);
  const contexts = contextFilesForAssessment(resources);
  const view = element("div", "", {className: "form"});
  const choose = element("button", "Choose individual files", {
    type: "button", className: examples.length || contexts.length ? "secondary" : "",
  });
  choose.onclick = showFileChoices;
  if (!examples.length && !contexts.length) {
    view.append(element("p", `${fileCount(resources.length)} saved locally. Choose the files to include in assessment.`), choose);
    return view;
  }
  const contextChoices = assessmentContextChoices(contexts);
  const names = new Map(resources.map(({resource_id, resource}) => [resource_id, resource.source_path || resource.name]));
  const count = examples.length === 1 ? "1 historical example" : `${examples.length} historical examples`;
  const form = element("form", "", {className: "form"});
  const buttons = element("div", "", {className: "button-row"});
  buttons.append(element("button", "Assess selected materials"));
  if (examples.length) {
    form.append(element("p", `I found ${count} using ${fileCount(examples.length * 2)}.`));
    const inspect = element("button", "Review paired files", {type: "button", className: "secondary"});
    inspect.onclick = () => showIntakeDialog("Files in these examples", list(examples.map(({inputId, outputId}) =>
      `${names.get(inputId)} · ${names.get(outputId)}`)));
    buttons.append(inspect);
  }
  if (contexts.length) form.append(contextChoices.group);
  buttons.append(choose);
  form.append(element("p", "Assessment sends selected file previews and task context to Codex.", {className: "muted"}), buttons);
  submit(form, () => selectAssessmentMaterials(current, examples, contextChoices.selected(), {assess: true}));
  return form;
}

function includePendingContext(current) {
  const contexts = contextFilesForAssessment(current.intake.resources).filter(({resource}) =>
    !resource.transfer_allowed || !resource.roles.includes("context"));
  if (!contexts.length) return null;
  const choices = assessmentContextChoices(contexts);
  const form = element("form", "", {className: "form"});
  form.append(choices.group, element("button", "Include context in assessment", {className: "secondary"}));
  submit(form, () => selectAssessmentMaterials(current, [], choices.selected()));
  return form;
}

function pairEditor(current) {
  const paired = new Set(current.learning_materials.pairs.filter((pair) =>
    ["complete", "duplicate"].includes(pair.status) || (pair.status === "excluded" && pair.resource_ids.length === 2))
    .flatMap((pair) => pair.resource_ids));
  const candidates = current.intake.resources.filter(({resource, resource_id}) => !paired.has(resource_id) &&
    !resource.roles.some((role) => ISOLATED_ROLES.includes(role)));
  const options = (suffix) => [["", "Select a file"], ...candidates
    .filter(({resource}) => resource.name.toLowerCase().endsWith(suffix))
    .map(({resource_id, resource}) => [resource_id, resource.source_path || resource.name])];
  const inputs = options(".json");
  const outputs = options(".csv");
  if (inputs.length === 1 || outputs.length === 1) return null;
  const form = element("form", "", {className: "form"});
  const input = select("Historical task configuration", inputs);
  const output = select("Its corresponding output table", outputs);
  input.input.required = output.input.required = true;
  form.append(input.wrapper, output.wrapper, element("button", "Confirm this pair"));
  submit(form, async () => {
    await api(intakeUrl(current, "pair"), {revision: current.intake.revision,
      input_id: input.input.value, output_id: output.input.value});
    await openProject(current.id);
  });
  return disclosure("Pair two files as a historical example", form);
}

function fileRepair(current, item) {
  const {resource, resource_id} = item;
  const state = current.intake;
  const isolated = resource.roles.some((role) => ISOLATED_ROLES.includes(role));
  const tools = element("div", "", {className: "stack"});
  if (!isolated) {
    const form = element("form", "", {className: "form"});
    const file = field(`Replacement for ${resource.name}`, {type: "file", required: true});
    form.append(file.wrapper, element("button", "Replace and keep local"));
    submit(form, async () => {
      await api(intakeUrl(current, "replace"), multipart({revision: state.revision, resource_id}, file.input.files));
      await openProject(current.id);
    });
    tools.append(disclosure("Replace this file", form));
  }
  const partition = element("form", "", {className: "form"});
  const options = [["", "Select an access role"], ...ROLE_OPTIONS.filter(([role]) => ISOLATED_ROLES.includes(role))];
  if (resource.roles.includes("operational_config")) options.push(["local", "Unclassified and local only"]);
  const role = select("Correct the access role", options);
  role.input.required = true;
  const matching = state.resources.filter((entry) => entry.sha256 === item.sha256).map((entry) => entry.resource_id);
  partition.append(element("small", `Applies to ${matching.length} identical ${matching.length === 1 ? "file" : "files"} in this intake. Earlier revisions stay in the project history.`),
    role.wrapper, element("button", "Save access correction"));
  submit(partition, async () => {
    await api(intakeUrl(current, "partition"), {revision: state.revision, resource_ids: matching,
      role: role.input.value === "local" ? null : role.input.value});
    await openProject(current.id);
  });
  tools.append(disclosure("Correct access classification", partition));
  return tools;
}

function addIntakeMaterials(current) {
  const form = element("form", "", {className: "form"});
  const files = field("Files", {type: "file", multiple: true});
  const folder = field("Folder", {type: "file", multiple: true});
  folder.input.setAttribute("webkitdirectory", "");
  const progress = element("p", "", {role: "status"});
  form.append(files.wrapper, folder.wrapper, progress, element("button", "Save selected materials locally"));
  submit(form, async () => {
    const incoming = [...selectedFiles(folder.input.files), ...selectedFiles(files.input.files)];
    if (!incoming.length) throw new Error("Select files or a folder to add.");
    const result = await stageIntakeFiles(intakeUrl(current, ""), incoming, {resources: current.intake.resources,
      onProgress: (done, total) => { progress.textContent = `Saving files locally (${done} of ${total})`; }});
    renderIntakeUploadFeedback(current.id, current.intake.intent.workflow_id, result);
    await openProject(current.id);
  });
  return form;
}

function learningMaterialSummary(current, busy, openSettings) {
  const report = current.learning_materials;
  if (!report) return element("p", current.materialError || "Material review is unavailable. Reload this workflow to retry.");
  const {counts, issues, pairs, stages} = report;
  const state = current.intake;
  const names = new Map(state.resources.map((item) => [item.resource_id, item.resource.source_path || item.resource.name]));
  const pending = state.pending_resource_ids.length;
  const remaining = Math.max(0, state.intent.limits.max_reasoning_calls - state.reasoning_calls);
  const minimum = Math.ceil(pending / 60);
  const section = element("div", "", {className: "stack"});
  section.append(element("p", `${counts.attached_resources} saved locally · ${counts.eligible_resources} eligible · ${pending} awaiting assessment`),
    element("p", `${counts.complete_pairs} complete eligible examples · ${state.assessed_resource_ids.length} previews processed · ${counts.recommendation_resources} recommendations returned`));
  if (pending || state.reasoning_calls) {
    section.append(element("p", `${pending ? `At least ${minimum} more ${minimum === 1 ? "call" : "calls"} for the selected files. ` : ""}${remaining} intake calls left.`));
  }
  if (minimum > remaining) {
    section.append(element("p", "This selection exceeds the remaining assessment budget."));
    if (!busy) {
      const settings = element("button", "Review assessment limit", {type: "button", className: "secondary"});
      settings.onclick = () => {
        openSettings();
        const limit = byId("intake-limits");
        if (!limit) return;
        limit.open = true;
        limit.scrollIntoView({block: "center"});
        limit.querySelector('input')?.focus({preventScroll: true});
      };
      section.append(settings);
    }
  }
  if (!state.intent.objective && !counts.complete_pairs) section.append(element("p", state.assessment && !pending ?
    "Before building, confirm a complete historical example or describe the research objective in Intake settings." :
    "HIKARI can assess eligible files before you confirm their roles or historical pairs."));
  const stageDetails = Object.entries(stages).map(([key, stage]) => {
    const title = {preview: "Intent assessment", recommendation: "File recommendations", workflow: "Workflow induction"}[key] || labelize(key);
    const details = [element("p", `${title} · ${stage.resource_count} files`), element("p", stage.description)];
    if (key === "workflow") details.push(element("p",
      `${stage.historical_input_source_bytes.toLocaleString()} bytes of original historical JSON before redaction · ${stage.output_records_profiled.toLocaleString()} CSV rows profiled · ${stage.representative_output_records.toLocaleString()} representative rows selected.`));
    const entry = element("li", "", {className: "material-stage"});
    entry.append(...details);
    return entry;
  });
  const payload = element("ul");
  payload.append(...stageDetails);
  section.append(disclosure("What is used at each stage", payload));
  if (issues.length) {
    const findings = element("ul");
    for (const issue of issues) {
      const finding = element("li", issue.message);
      const actions = element("div", "", {className: "button-row"});
      for (const source of issue.resources || []) {
        const id = source.resource_id;
        if (!id) continue;
        const edit = element("button", `Review ${names.get(id) || source.name}`, {type: "button", className: "secondary"});
        edit.onclick = () => {
          const target = byId(`material-${id}`);
          for (let detail = target; detail; detail = detail.parentElement) if (detail.tagName === "DETAILS") detail.open = true;
          target?.scrollIntoView({block: "center"});
          target?.querySelector("summary")?.focus({preventScroll: true});
        };
        actions.append(edit);
      }
      if (actions.childElementCount) finding.append(actions);
      findings.append(finding);
    }
    const review = disclosure(`Materials to check (${issues.length})`, findings);
    review.open = issues.some(({severity}) => severity === "error");
    section.append(review);
  }
  if (pairs.length) {
    const inventory = element("ul");
    for (const pair of pairs) {
      const status = {complete: "Ready for induction", duplicate: "Duplicate", blocked: "Only part eligible",
        incomplete: "Missing a partner", invalid: "Needs correction", excluded: "Kept local"}[pair.status] || labelize(pair.status);
      const entry = element("li", "", {className: "material-stage"});
      entry.append(element("strong", `${pair.pair} · ${status}`), list(pair.resource_ids.map((id) => names.get(id) || id)));
      const eligible = state.resources.filter((item) => pair.resource_ids.includes(item.resource_id) && item.resource.transfer_allowed);
      if (!busy && eligible.length && ["invalid", "incomplete", "blocked"].includes(pair.status)) {
        const form = element("form");
        form.append(element("button", "Keep this example local", {className: "secondary"}));
        submit(form, async () => {
          await api(intakeUrl(current, "transfer"), {revision: state.revision,
            resource_ids: eligible.map((item) => item.resource_id), transfer_allowed: false});
          await openProject(current.id);
        });
        entry.append(form);
      }
      inventory.append(entry);
    }
    const examples = disclosure(`Historical examples (${pairs.length})`, inventory);
    examples.open = pairs.length <= 8 || issues.some(({severity}) => severity === "error");
    section.append(examples);
  }
  if (!busy) {
    const editor = pairEditor(current);
    if (editor) section.append(editor);
  }
  return section;
}

function intakeTranscript(current, chat) {
  const state = current.intake;
  const transcript = [];
  const questions = new Map(Object.entries(state.response_questions || {}));
  for (const question of [...(state.assessment?.issues || []), ...state.unresolved]) {
    if (!questions.has(question.issue_id)) questions.set(question.issue_id, question.question);
  }
  const seen = new Set();
  const names = new Map(state.resources.map(({resource_id, resource}) => [resource_id, resource.source_path || resource.name]));
  const latestSaved = new Map(state.responses.map((reply) => [reply.issue_id, reply]));
  for (const reply of state.responses) {
    const question = questions.get(reply.issue_id);
    if (!seen.has(reply.issue_id) && question) transcript.push(intakeMessage("HIKARI", element("p", question)));
    seen.add(reply.issue_id);
    const linked = names.get(reply.resource_id);
    const label = {unknown: "I’m not sure.", defer: "Let’s come back to this.", out_of_scope: "Outside the task",
      resource: "Linked file", correct: "Correction"}[reply.disposition];
    const message = intakeMessage("You");
    if (label) message.append(element("p", linked ? label + " · " + linked : label));
    if (reply.text) message.append(element("p", reply.text));
    if (latestSaved.get(reply.issue_id) === reply && reply.text && ["confirm", "correct", "answer"].includes(reply.disposition)) {
      const edit = element("button", "Edit answer", {type: "button", className: "secondary"});
      edit.onclick = () => {
        const form = element("form", "", {className: "form"});
        const text = field("Your corrected decision", {tag: "textarea", rows: 3, required: true,
          maxLength: 4000, value: reply.text});
        form.append(text.wrapper, element("button", "Save correction"));
        submit(form, () => intakeAnswer(current, reply.issue_id, "correct", text.input.value));
        showIntakeDialog(question || "Edit answer", form);
      };
      message.append(edit);
    }
    if (reply.resource_id && chat.latest.get(reply.issue_id) !== reply && latestSaved.get(reply.issue_id) === reply) {
      message.append(element("p", "This file reference is outside the current assessment scope.", {className: "muted"}));
    }
    transcript.push(message);
  }
  return transcript;
}

function coverageMatrix(fields, cases, onInspect = null) {
  const wrap = element("div", "", {className: "table-wrap"});
  const table = element("table", "", {className: "example-matrix"});
  table.setAttribute("aria-label", "Demonstrated combinations");
  const distinct = (index) => [...new Set(cases.map((item) => item.values[index]))].sort();
  const columns = fields.length === 2 ? distinct(1) : [null];
  const head = table.createTHead().insertRow();
  head.append(element("th", labelize(fields[0]), {scope: "col"}));
  for (const column of columns) head.append(element("th", column === null ? "Examples" : labelize(column), {scope: "col"}));
  const body = table.createTBody();
  const byCase = new Map(cases.map((item) => [JSON.stringify(item.values), item]));
  for (const group of distinct(0)) {
    const row = body.insertRow();
    row.append(element("th", labelize(group), {scope: "row"}));
    for (const column of columns) {
      const values = column === null ? [group] : [group, column];
      const item = byCase.get(JSON.stringify(values));
      const cell = row.insertCell();
      if (!item) {
        cell.textContent = "—";
        cell.setAttribute("aria-label", "No paired example");
      } else if (onInspect) {
        const button = element("button", String(item.count), {type: "button", className: "secondary"});
        button.setAttribute("aria-label", `${item.count} paired ${item.count === 1 ? "example" : "examples"} for ${values.map(labelize).join(" and ")}`);
        button.onclick = () => onInspect(item.examples);
        cell.append(button);
      } else cell.textContent = item.count;
    }
  }
  wrap.append(table);
  return wrap;
}

function savedExampleScope(packageScope) {
  if (!packageScope?.cases.length) return null;
  return disclosure("Demonstrated workflow scope",
    element("p", `Supply ${packageScope.fields.map(labelize).join(" and ")} for each task. Choose an observed combination.`),
    coverageMatrix(packageScope.fields, packageScope.cases.map((item) => ({
      values: item.values, count: item.demonstration_ids.length,
    }))));
}

function exampleCoveragePanel(current, busy) {
  const coverage = current.learning_materials?.example_coverage;
  if (!coverage?.examples.length) return null;
  const {examples, missing_fields: missing, scope_fields: fields, available_fields: available} = coverage;
  const heading = element("p", `${examples.length} paired ${examples.length === 1 ? "example" : "examples"} · ${examples.reduce((total, item) =>
    total + item.output_rows, 0).toLocaleString()} output rows`);
  const sources = examples.filter((item) => item.source_fields.length || item.source_file_count).length;
  const reviews = examples.filter((item) => item.review_file_count || Object.keys(item.review_labels).length).length;
  const scope = panel("Example coverage", heading,
    element("p", `${sources} with source references or excerpts · ${reviews} with review labels or files`, {className: "muted"}));
  scope.classList.add("example-coverage");
  const detail = element("div", "", {className: "stack"});
  const showExamples = (selection) => {
    const list = element("div", "", {className: "stack"});
    for (const example of selection) {
      const item = element("div", "", {className: "stack"});
      const title = element("button", example.name, {type: "button", className: "secondary"});
      const preview = element("div", "", {className: "stack"});
      item.append(title, element("p", `${example.output_rows} output rows · ${example.output_fields.length} fields`), preview);
      if (example.source_fields.length) item.append(element("p", `Source fields · ${example.source_fields.map(labelize).join(", ")}`));
      for (const [name, labels] of Object.entries(example.review_labels)) {
        item.append(element("p", `${labelize(name)} · ${Object.entries(labels).map(([label, count]) =>
          `${labelize(label)} (${count})`).join(", ")}`));
      }
      title.onclick = async () => {
        title.disabled = true;
        preview.replaceChildren(element("p", "Loading example…", {role: "status"}));
        try {
          const item = await api(intakeUrl(current, "examples/" + encodeURIComponent(example.input_resource_id)),
            undefined, current.intake.intent.workflow_id);
          preview.replaceChildren(
            disclosure("Task input · " + item.input_name, element("pre", item.input_preview)),
            disclosure("Sample output · " + item.output_name, ...item.representative_rows.map((row) =>
              code({row: row.row_number, ...row.values}))),
            ...item.supporting_materials.map((source) => disclosure(source.name,
              element("pre", source.preview || "A linked file is available without a text preview."))));
          if (preview.firstElementChild) preview.firstElementChild.open = true;
        } catch (error) {
          preview.replaceChildren(element("p", error.message, {role: "alert"}));
        } finally {
          title.disabled = false;
        }
      };
      list.append(item);
    }
    detail.replaceChildren(element("h3", "Paired examples"), list);
    detail.querySelector("button")?.focus({preventScroll: true});
  };
  if (missing.length) scope.append(element("p", "Some examples omit a selected field. Update the scope fields before drafting.", {role: "status"}));
  if (fields.length && !missing.length) {
    const combinations = new Map();
    for (const example of examples) {
      const values = fields.map((name) => example.fields[name]);
      const key = JSON.stringify(values);
      if (!combinations.has(key)) combinations.set(key, {values, examples: [], count: 0});
      const item = combinations.get(key);
      item.examples.push(example);
      item.count++;
    }
    const cases = [...combinations.values()];
    scope.append(element("p", `HIKARI can draft for ${cases.length} demonstrated ${cases.length === 1 ? "combination" : "combinations"}.
      Each new task supplies ${fields.map(labelize).join(" and ")}.`));
    if (fields.length === 2) scope.append(element("p", `Rows show ${labelize(fields[0])}. Columns show ${labelize(fields[1])}.`, {className: "muted"}));
    scope.append(coverageMatrix(fields, cases, showExamples));
  } else {
    const inspect = element("button", "Inspect paired examples", {type: "button", className: "secondary"});
    inspect.onclick = () => showExamples(examples);
    scope.append(inspect);
  }
  scope.append(detail);
  if (!busy && (available.length || missing.length || !coverage.automatic)) {
    const settings = element("form", "", {className: "form"});
    const options = [["", "None"], ...[...new Set([...available, ...missing])].map((name) =>
      [name, labelize(name) + (missing.includes(name) ? " (missing)" : "")])];
    const first = select("First scope field", options);
    const second = select("Second scope field", options);
    first.input.value = fields[0] || "";
    second.input.value = fields[1] || "";
    settings.append(first.wrapper, second.wrapper, element("button", "Save scope fields"));
    submit(settings, async () => {
      await api(intakeUrl(current, "example-scope"), {
        revision: current.intake.revision, fields: [first.input.value, second.input.value].filter(Boolean),
      });
      await openProject(current.id);
    });
    if (!coverage.automatic) {
      const automatic = element("button", "Use suggested fields", {type: "button", className: "secondary"});
      automatic.onclick = async () => {
        try {
          await api(intakeUrl(current, "example-scope"), {revision: current.intake.revision, fields: null});
          await openProject(current.id);
        } catch (error) { notice(error.message); }
      };
      settings.append(automatic);
    }
    scope.append(disclosure("Change scope fields", settings));
  }
  return scope;
}

function designedColumns(design) {
  return [design.entity_id_column,
    ...design.fields.flatMap(({name, include_source}) => include_source ? [name, name + "_source"] : [name])].filter(Boolean);
}

function outputFieldsPanel(current, busy) {
  const state = current.intake;
  const section = panel("Output fields");
  if (!state.assessment || state.input_changed) {
    section.append(element("p", "Assess the latest materials to see which measurements HIKARI proposes."));
    return section;
  }
  const draft = state.output_design_draft;
  const confirmed = draft ? null : state.intent.output_design;
  const proposed = draft?.design || confirmed || state.assessment.output_design_proposal;
  if (!state.needs_output_design && !proposed) {
    section.append(element("p", "This workflow has no observation columns to define."));
    return section;
  }
  if (proposed) {
    const status = draft ? "Revised in chat · ready for review" :
      confirmed ? "Confirmed for this workflow" : "Suggested from your task and examples";
    section.append(element("p", status, {className: "tag"}),
      element("p", designedColumns(proposed).map(labelize).join(" · "), {className: "output-column-summary"}));
    if (proposed.scope_note) section.append(element("p", proposed.scope_note));
  } else {
    section.append(element("p", "Choose the observations the workflow should produce. You can map values to historical columns or name new fields."));
  }
  if (busy || state.pending_call) return section;
  const form = element("form", "", {className: "form"});
  const existing = new Set((current.learning_materials?.example_coverage.examples || []).flatMap((example) => example.output_fields));
  const options = element("datalist", "", {id: "historical-output-fields"});
  for (const name of existing) options.append(element("option", "", {value: name}));
  const historicalField = (label, value) => {
    const input = field(label, {value, maxLength: 180});
    input.input.setAttribute("list", options.id);
    return input;
  };
  const identifier = field("Entity identifier column", {
    value: proposed ? proposed.entity_id_column || "" : "entity_id", maxLength: 80,
    help: "Uses HIKARI’s resolved entity ID. Leave blank to omit.",
  });
  const historicalEntity = historicalField("Historical building or entity label column (optional)", proposed?.historical_entity_column || "");
  const scope = field("Output scope", {tag: "textarea", rows: 2, maxLength: 1500, value: proposed?.scope_note || "",
    help: "Describe what the workflow should report and any judgments outside the task."});
  const definitions = element("div", "", {className: "stack"});
  const rows = [];
  const add = element("button", "Add measurement", {type: "button", className: "secondary"});
  const refresh = () => { add.disabled = rows.length >= 24; };
  function addMeasurement(value = {}) {
    const container = element("fieldset", "", {className: "output-field-editor"});
    const name = field("Column name", {value: value.name || "", maxLength: 80, required: true});
    const type = select("Value type", [["string", "Text"], ["integer", "Whole number"], ["number", "Number"], ["boolean", "Yes or no"]]);
    type.input.value = value.data_type || "string";
    const historical = historicalField("Historical column (optional)", value.historical_column || "");
    const meaning = field("What this value measures", {value: value.description || "", maxLength: 500});
    const required = select("For a complete row", [["required", "Required"], ["optional", "Optional, if available"]]);
    const priorRequired = current.candidate?.package?.coverage_objective?.required_attributes || [];
    const defaultRequired = !confirmed || !current.candidate || priorRequired.includes(value.name);
    required.input.value = (value.required ?? defaultRequired) ? "required" : "optional";
    const source = check("Include a source column for this value");
    source.input.required = false;
    source.input.checked = value.include_source ?? true;
    const remove = element("button", "Remove measurement", {type: "button", className: "secondary"});
    const row = {container, name, type, historical, meaning, required, source};
    remove.onclick = () => { rows.splice(rows.indexOf(row), 1); container.remove(); refresh(); };
    container.append(name.wrapper, type.wrapper, historical.wrapper, meaning.wrapper, required.wrapper, source.wrapper, remove);
    rows.push(row);
    definitions.append(container);
    refresh();
  }
  for (const value of proposed?.fields || [{}]) addMeasurement(value);
  add.onclick = () => addMeasurement();
  const issues = state.unresolved.map((issue) => ({issue, option: check(issue.question)}));
  for (const {issue, option} of issues) {
    option.input.required = false;
    option.input.checked = draft?.out_of_scope_issue_ids.includes(issue.issue_id) ?? false;
  }
  form.append(options, identifier.wrapper, historicalEntity.wrapper, definitions, add, scope.wrapper);
  if (issues.length) {
    const box = element("fieldset");
    box.append(element("legend", "Questions outside this output scope"), ...issues.map(({option}) => option.wrapper));
    form.append(box);
  }
  form.append(element("button", confirmed ? "Save output field changes" : "Confirm output fields"));
  submit(form, async () => {
    await api(intakeUrl(current, "output-design"), {
      revision: state.revision,
      design: {
        entity_id_column: identifier.input.value || null,
        historical_entity_column: historicalEntity.input.value || null,
        fields: rows.map((row) => ({
          name: row.name.input.value, data_type: row.type.input.value, historical_column: row.historical.input.value || null,
          description: row.meaning.input.value, include_source: row.source.input.checked,
          required: row.required.input.value === "required",
        })),
        scope_note: scope.input.value,
      },
      out_of_scope_issue_ids: issues.filter(({option}) => option.input.checked).map(({issue}) => issue.issue_id),
    });
    await openProject(current.id);
  });
  if (proposed) {
    const edit = disclosure(confirmed ? "Edit output fields" : "Inspect or edit field mappings", form);
    section.append(edit);
  } else section.append(form);
  return section;
}

function resourceRequestMessage(current, request) {
  const attach = element("button", "Attach example or rule", {type: "button", className: "secondary"});
  attach.onclick = () => showIntakeDialog(request.description, intakeUpload(current, request));
  const content = element("div", "", {className: "stack intake-resource-request"});
  content.append(element("p", request.description), element("p", request.reason),
    element("p", request.minimum_scope, {className: "muted"}), attach);
  return content;
}

function feedbackEditor(current, busy, workspace, thread, section) {
  const state = current.intake;
  const latestOutputEdit = state.output_design_draft &&
    state.feedback_turns.findLast((turn) => turn.applied && turn.reply.edit?.kind === "output_design");
  const descriptions = {
    evidence_route: (edit) => evidenceRouteLabels[edit.route],
    resource_role: (edit) => {
      const resource = state.resources.find((item) => item.resource_id === edit.resource_id)?.resource;
      return (resource?.source_path || resource?.name || edit.resource_id) + " · " + labelize(edit.role);
    },
    example_scope: (edit) => edit.fields === null ? "Use suggested scope fields" :
      edit.fields.length ? edit.fields.map(labelize).join(" and ") : "Clear the scope fields",
    intent_text: (edit) => labelize(edit.field) + " · " + edit.value,
  };
  for (const turn of state.feedback_turns || []) {
    const turnLabel = stageNames[turn.stage] + (turn.step_id ? " · " + labelize(turn.step_id) : "");
    thread.append(intakeMessage("You", element("p", turnLabel, {className: "muted"}), element("p", turn.message)));
    const answer = intakeMessage("HIKARI", element("p", turn.reply.message));
    const edit = turn.reply.edit;
    if (edit?.kind === "output_design") {
      answer.append(element("p", "Updated the Output fields draft."));
      if (turn === latestOutputEdit && state.assessment && !state.input_changed) {
        const review = element("button", "Review output fields", {type: "button", className: "secondary"});
        review.onclick = () => workspace.select("outputs");
        answer.append(review);
      }
    } else if (edit) {
      answer.append(element("p", (turn.applied ? "Applied · " : "Proposed edit · ") + descriptions[edit.kind](edit)));
      const supportsEdit = edit.kind !== "evidence_route" || edit.route === "live";
      if (!supportsEdit && !turn.applied) answer.append(element("p", "Workbench runs use web discovery."));
      if (!turn.applied && turn.review_revision !== state.revision) {
        answer.append(element("p", "The workflow changed since this suggestion.", {className: "muted"}));
      }
      if (supportsEdit && !busy && !state.pending_call && !turn.applied && turn.review_revision === state.revision) {
        const confirm = element("form", "", {className: "button-row"});
        confirm.append(element("button", "Apply proposed edit"));
        submit(confirm, async () => {
          await api(intakeUrl(current, "apply-feedback"), {revision: state.revision, turn_id: turn.turn_id});
          await openProject(current.id);
        });
        answer.append(confirm);
      }
    }
    thread.append(answer);
  }
  if (busy || state.pending_call || (!state.assessment && !state.resources.length && !state.intent.objective)) return;
  const compose = element("form", "", {className: "form stage-chat-compose"});
  const key = workspaceKey(current);
  const pending = unsentFeedback.get(key);
  if (pending && state.feedback_turns.some((turn) => turn.review_revision > pending.revision)) unsentFeedback.delete(key);
  const message = field("Ask HIKARI or request a change", {tag: "textarea", rows: 3, maxLength: 2500, required: true,
    value: unsentFeedback.get(key)?.message || ""});
  const target = element("p", "", {className: "muted"});
  workspace.updateChatContext = () => {
    target.textContent = "Discussing " + stageNames[workspace.stage] + (workspace.step ? " · " + labelize(workspace.step) : "");
  };
  compose.append(target, message.wrapper,
    element("small", "Sending shares this message and selected workflow context with Codex.", {className: "muted"}),
    element("button", "Send to HIKARI"));
  submit(compose, async () => {
    await api(intakeUrl(current, "workflow-feedback"), {revision: state.revision, stage: workspace.stage,
      step_id: workspace.step, message: message.input.value, authorized: true});
    unsentFeedback.set(key, {message: message.input.value, revision: state.revision});
    await openProject(current.id);
  });
  section.append(compose);
}

function intakePanel(current, busy, workspace) {
  const state = current.intake;
  const hasExamples = Boolean(current.learning_materials?.example_coverage?.examples.length);
  const chat = intakeConversation(state, hasExamples);
  const section = panel("HIKARI conversation");
  section.id = "intake-chat";
  const thread = element("div", "", {className: "intake-thread"});
  thread.setAttribute("role", "log");
  thread.setAttribute("aria-label", "Intake conversation");
  const tools = element("div", "", {className: "button-row intake-chat-tools"});
  const nextStep = element("div", "", {className: "intake-next"});
  nextStep.id = "intake-next";
  section.append(thread, tools);
  let actionStage = "materials";

  const counts = current.learning_materials?.counts;
  if (state.resources.length) {
    const count = fileCount(state.resources.length);
    const note = counts?.eligible_resources ? " You selected " + fileCount(counts.eligible_resources) + " for assessment." : "";
    thread.append(intakeMessage("HIKARI", element("p", "I saved " + count + " in your local workspace." + note)));
  } else if (!state.assessment) {
    thread.append(intakeMessage("HIKARI", element("p", state.intent.objective ?
      "I have your research objective. I can assess it when you’re ready." :
      "Add past task examples or tell me what you want to produce.")));
  }
  if (state.assessment) {
    const findings = element("div", "", {className: "stack"});
    if (state.assessment.deliverables.length) findings.append(element("h3", "Proposed outputs"),
      list(state.assessment.deliverables.map(labelize)));
    if (state.assessment.requirements.length) findings.append(element("h3", "Scientific requirements"),
      list(state.assessment.requirements.map((item) => item.statement)));
    if (state.assessment.exploratory_objective) findings.append(element("h3", "Suggested search"),
      element("p", state.assessment.exploratory_objective));
    const checks = [...state.assessment.acceptance_checks, ...(state.assessment.completion_criteria || []),
      ...(state.assessment.variable_parameters || []), ...state.capability_gaps.map(labelize)];
    if (checks.length) findings.append(element("h3", "Checks and open details"), list(checks));
    if (chat.optional.length) {
      findings.append(element("h3", "Other scientific questions"));
      for (const question of chat.optional) findings.append(busy || state.pending_call ? element("p", question.question) :
        intakeQuestion(current, question, {latest: chat.latest.get(question.issue_id)}));
    }
    const detail = element("button", "Review findings", {type: "button", className: "secondary"});
    detail.onclick = () => showIntakeDialog("Assessment findings", findings);
    const opening = [element("p", state.assessment.understanding), detail];
    if (state.assessment.deliverables.length) opening.splice(1, 0, element("p", "Proposed result · " +
      state.assessment.deliverables.map(labelize).join(", ")));
    thread.append(intakeMessage("HIKARI", ...opening));
  }
  thread.append(...intakeTranscript(current, chat));
  if (state.feasibility_stale) thread.append(intakeMessage("HIKARI",
    element("p", "The intake changed. Check the workflow again when the affected material is ready.")));
  if (state.last_error) thread.append(intakeMessage("HIKARI", element("p", "The previous assessment needs attention. " + labelize(state.last_error)),
    ...(state.last_warnings?.length ? [list(state.last_warnings)] : [])));
  const status = element("div", "", {className: "job-status", hidden: true});
  status.id = "intake-job-status";
  status.setAttribute("role", "status");
  thread.append(status);

  const settings = element("div", "", {className: "stack"});
  const openSettings = () => showIntakeDialog("Intake settings", settings);
  const learning = element("section", "", {className: "material-review stack"});
  learning.append(learningMaterialSummary(current, busy, openSettings));
  if (!busy && current.learning_materials?.counts.eligible_resources) {
    const context = includePendingContext(current);
    if (context) learning.append(context);
  }
  const openFiles = () => workspace.select("materials");
  let permissions = null;

  if (!busy && !state.pending_call) {
    const pendingCount = state.pending_resource_ids.length;
    const pendingExclusions = state.output_design_draft?.out_of_scope_issue_ids || [];
    const nextQuestion = pendingExclusions.includes(chat.next?.issue_id)
      ? chat.remaining.find((issue) => !pendingExclusions.includes(issue.issue_id)) : chat.next;
    if (nextQuestion && !pendingCount) {
      const count = chat.remaining.filter((issue) => !pendingExclusions.includes(issue.issue_id)).length;
      const message = intakeMessage("HIKARI", element("p", "I have " + count +
        (count === 1 ? " required question remaining" : " required questions remaining") + " before I can proceed."),
      intakeQuestion(current, nextQuestion, {latest: chat.latest.get(nextQuestion.issue_id)}));
      message.id = "intake-current-question";
      thread.append(message);
    } else if (state.assessment && !state.input_changed && state.needs_output_design &&
        !state.needs_evidence_route && !workspace.currentDraft && !pendingCount) {
      const chooseFields = element("button", "Review output fields", {type: "button", className: "secondary"});
      chooseFields.onclick = () => workspace.select("outputs");
      thread.append(intakeMessage("HIKARI", element("p", "Confirm which columns the workflow should produce."), chooseFields));
    } else if (state.assessment && !state.input_changed && state.needs_evidence_route && !workspace.currentDraft && !pendingCount) {
      const showPlan = element("button", "Review the search plan", {type: "button", className: "secondary"});
      showPlan.onclick = () => workspace.select("plan");
      thread.append(intakeMessage("HIKARI",
        element("p", "I’ll plan how to find public evidence for the task."), showPlan));
    } else if (chat.required.length && !pendingCount) {
      thread.append(intakeMessage("HIKARI", element("p", "I’ve saved your decisions. I’ll reassess them before checking the workflow.")));
    } else if (state.assessment && !state.input_changed && !state.feasibility) {
      thread.append(intakeMessage("HIKARI", element("p", hasExamples ?
        "I have no required questions before checking a workflow for the covered examples." :
        "I have no required questions at this point.")));
    }
    for (const request of chat.requiredResources) {
      thread.append(intakeMessage("HIKARI", resourceRequestMessage(current, request)));
    }
    if (chat.extensionResources.length) {
      const extra = element("button", "See ways to extend coverage", {type: "button", className: "secondary"});
      extra.onclick = () => {
        const contents = element("div", "", {className: "stack"});
        contents.append(element("p", "These files could teach HIKARI additional cases or decisions."),
          ...chat.extensionResources.map((request) => resourceRequestMessage(current, request)));
        showIntakeDialog("Optional examples", contents);
      };
      tools.append(extra);
    }
  }

  const reviews = new Map((state.assessment?.resource_reviews || []).map((item) => [item.resource_id, item]));
  const pendingFiles = new Set(state.pending_resource_ids);
  const usefulness = {primary: "Primary material", supporting: "Useful context", skip: "Low relevance", uncertain: "Uncertain"};
  const materials = new Map();
  const resourceDetails = new Map((current.learning_materials?.resources || []).map((item) => [item.resource_id, item]));
  for (const item of state.resources) {
    const {name, roles, transfer_allowed: allowed} = item.resource;
    const isolated = roles.some((role) => ISOLATED_ROLES.includes(role));
    const review = allowed && !isolated && !pendingFiles.has(item.resource_id) ? reviews.get(item.resource_id) : null;
    const suggested = review?.suggested_role && ROLE_OPTIONS.find(([value]) => value === uploadRole(review.suggested_role));
    const assigned = roles.length ? ROLE_OPTIONS.find(([value]) => value === uploadRole(roles[0])) : null;
    const title = (item.resource.source_path || name) + (assigned ? ` · ${assigned[1]}` : suggested ? ` · Suggested: ${suggested[1]}` :
      review ? " · " + usefulness[review.usefulness] : "");
    const entry = disclosure(title, element("p", isolated ? "Isolated from reasoning" :
      (roles.map(labelize).join(", ") || (allowed ? "Automatic review" : "No role assigned")) +
      (allowed ? " · eligible for transfer" : " · local only")));
    entry.id = `material-${item.resource_id}`;
    if (review) {
      entry.append(element("p", [suggested && `HIKARI suggests ${suggested[1]}`, usefulness[review.usefulness], review.reason]
        .filter(Boolean).join(" · ")));
      if (suggested && isHistorical(suggested[0]) && !item.resource.pair) {
        entry.append(element("p", "Confirm this file’s partner under Pair two files as a historical example."));
      }
    } else if (allowed && !isolated) {
      entry.append(element("p", pendingFiles.has(item.resource_id) ?
        "Awaiting a file assessment." : "Preview assessed. No file recommendation was returned."));
    }
    if (!busy && !isolated) {
      const form = element("form", "", {className: "form"});
      const choice = select("Use this file as", ROLE_OPTIONS.filter(([role]) => !ISOLATED_ROLES.includes(role)));
      const suggestion = suggested?.[0];
      choice.input.value = uploadRole(roles[0]) ||
        (suggestion && !isHistorical(suggestion) && !ISOLATED_ROLES.includes(suggestion) ? suggestion : "");
      const pair = field("Historical pair name", {maxLength: 80, value: item.resource.pair});
      const syncPair = () => {
        pair.wrapper.hidden = !isHistorical(choice.input.value);
        pair.input.required = isHistorical(choice.input.value);
      };
      choice.input.onchange = syncPair;
      syncPair();
      form.append(choice.wrapper, pair.wrapper, element("button", "Save role"));
      submit(form, async () => {
        await api(intakeUrl(current, "classify"), {resource_id: item.resource_id, revision: state.revision,
          metadata: {name, roles: choice.input.value ? [intakeRole(choice.input.value)] : [],
            pair: isHistorical(choice.input.value) ? pair.input.value : "",
            transfer_allowed: allowed}});
        await openProject(current.id);
      });
      entry.append(disclosure("Correct file role", form));
    }
    if (!busy && !state.pending_call) entry.append(fileRepair(current, item));
    const metadata = resourceDetails.get(item.resource_id);
    const status = metadata?.category;
    const group = metadata?.issue_codes?.length ? "Needs attention" : isolated ? "Isolated materials" :
      !allowed ? "Local-only materials" : status === "historical" ? "Historical pair files" :
      status === "supporting" ? "Supporting materials" : "Files for assessment";
    if (!materials.has(group)) materials.set(group, []);
    materials.get(group).push(entry);
  }
  if (materials.size) {
    if (!busy && !state.pending_call) {
      permissions = folderEligibility(current);
      if (permissions) learning.append(permissions);
    }
    const groups = ["Needs attention", "Historical pair files", "Supporting materials", "Files for assessment",
      "Local-only materials", "Isolated materials"].filter((title) => materials.has(title)).map((title) => {
      const entries = materials.get(title);
      const group = disclosure(`${title} (${entries.length})`, ...entries);
      group.open = Boolean(state.assessment && entries.length <= 12 &&
        ["Supporting materials", "Files for assessment"].includes(title));
      return group;
    });
    const group = disclosure(`File assessment and roles (${state.resources.length})`,
      element("p", "Review HIKARI’s suggestions and correct any file roles that need changing."), ...groups);
    group.open = Boolean(state.assessment);
    group.classList.add("intake-resources");
    learning.append(group);
  }
  if (state.resources.length || current.materialError) {
    const files = element("button", "Review files", {type: "button", className: "secondary"});
    files.onclick = openFiles;
    tools.append(files);
  }
  if (!busy) {
    if (current.project_conventions.version !== state.project_conventions.version) {
      const adopt = element("button", "Adopt updated shared project rules", {type: "button"});
      adopt.onclick = async () => {
        try { await api(intakeUrl(current, "adopt-conventions"), {}); await openProject(current.id); }
        catch (error) { notice(error.message); }
      };
      settings.append(adopt);
    }
    if (!state.pending_call) {
      const add = element("button", "Add files", {type: "button", className: "secondary"});
      add.onclick = () => showIntakeDialog("Add files or a folder", addIntakeMaterials(current));
      tools.append(add);
      learning.append(disclosure("Attach one file with a specific role", intakeUpload(current)));
    }
    if (state.intent.allow_live_evidence) settings.append(disclosure("Explore evidence availability", explorationForm(current)));
    const edit = element("form", "", {className: "form"});
    const objective = field("What are you trying to produce or decide?", {tag: "textarea", rows: 3, value: state.intent.objective});
    const downstream = field("Downstream use", {value: state.intent.downstream_use});
    const context = field("Anything else HIKARI should know?", {tag: "textarea", rows: 3, value: state.intent.context});
    const fileLimit = field("Attachment limit", {type: "number", required: true,
      min: Math.max(1, state.resources.length), max: MAX_INTAKE_FILES, value: state.intent.limits.max_resources});
    const reasoningLimit = field("Maximum intake reasoning calls", {type: "number", required: true,
      min: Math.max(1, state.reasoning_calls), max: 12, value: state.intent.limits.max_reasoning_calls});
    const feasibilityLimit = field("Maximum feasibility checks", {type: "number", required: true,
      min: Math.max(1, state.feasibility_calls), max: 8, value: state.intent.limits.max_feasibility_calls});
    const exploratoryWeb = check("Enable live exploratory search during intake. Each search requires authorization.");
    exploratoryWeb.input.required = false;
    exploratoryWeb.input.checked = state.intent.allow_live_evidence;
    const outputs = element("fieldset");
    outputs.append(element("legend", "Choose the intended deliverables (optional)"));
    const types = ["observations", "scientific_audit", "acquisition_brief", "harmonization_package",
      "feasibility_assessment", "evidence_bundle", "other"].map((id) => {
      const option = check(labelize(id));
      option.input.required = false;
      option.input.checked = state.intent.desired_deliverables.includes(id);
      outputs.append(option.wrapper);
      return {id, selected: option.input};
    });
    const limits = disclosure("Limits", reasoningLimit.wrapper, feasibilityLimit.wrapper, fileLimit.wrapper);
    limits.id = "intake-limits";
    edit.append(objective.wrapper, downstream.wrapper, context.wrapper, outputs, exploratoryWeb.wrapper, limits,
      element("button", "Save corrected intent"));
    submit(edit, async () => {
      await api(intakeUrl(current, "revise"), {
        objective: objective.input.value, downstream_use: downstream.input.value, context: context.input.value,
        max_resources: fileLimit.input.valueAsNumber,
        max_reasoning_calls: reasoningLimit.input.valueAsNumber,
        max_feasibility_calls: feasibilityLimit.input.valueAsNumber,
        allow_live_evidence: exploratoryWeb.input.checked,
        desired_deliverables: types.filter((item) => item.selected.checked).map((item) => item.id),
      });
      await openProject(current.id);
    });
    settings.prepend(edit);
    const settingsButton = element("button", "Intake settings", {type: "button", className: "secondary"});
    settingsButton.onclick = openSettings;
    tools.append(settingsButton);
    const material = current.learning_materials;
    const materialsValid = material && !material.issues.some(({severity}) => severity === "error");
    const needsFileSelection = materialsValid && permissions && !material.counts.eligible_resources &&
      !state.pending_call && (!state.assessment || !state.intent.objective);
    const showFileChoices = () => {
      openFiles();
      permissions.open = true;
      const fileChoices = permissions.querySelector("form details");
      fileChoices.open = true;
      fileChoices.scrollIntoView({block: "center"});
      fileChoices.querySelector("summary").focus({preventScroll: true});
    };
    const canAssess = materialsValid && (state.intent.objective || material.counts.eligible_resources > 0);
    const scopeValid = !material?.example_coverage?.missing_fields.length;
    const hasLearningSource = scopeValid && (state.intent.objective || material?.counts.complete_pairs > 0);
    const built = current.candidate?.package.extensions?.scientific_intent?.feasibility_basis_sha256;
    const draftCurrent = built && built === state.feasibility?.basis_sha256 && !state.input_changed &&
      !packageScopeChanged(current, current.candidate.package);
    const suggested = state.output_design_draft?.design || state.assessment?.output_design_proposal;
    const excluded = new Set(state.output_design_draft?.out_of_scope_issue_ids || []);
    const canCheck = hasLearningSource && state.assessment && !state.input_changed &&
      !chat.required.some((issue) => !excluded.has(issue.issue_id)) &&
      !state.needs_evidence_route && (!state.needs_output_design || state.feasibility || suggested) &&
      state.feasibility_calls < state.intent.limits.max_feasibility_calls;
    const canBuild = hasLearningSource && !chat.required.length && !state.needs_evidence_route &&
      state.feasibility?.verdict === "pilot_ready" && state.readiness === "ready_for_candidate";
    const asking = !pendingFiles.size && chat.fresh.length > 0;
    const action = state.pending_call ? "recover" : !canAssess || draftCurrent ? "" :
      canBuild || canCheck ? "prepare" :
        !asking && state.input_changed && state.readiness !== "budget_exhausted" ? "advance" : "";
    actionStage = action === "prepare" && state.needs_output_design ? "outputs" :
      state.feasibility && !state.input_changed ? "readiness" :
      action === "prepare" || state.needs_evidence_route && !state.input_changed ? "plan" : "materials";
    const explanation = !materialsValid ? "Open Review files to resolve the file issues before assessment." :
      !canAssess ? "Enter a research objective or select files for assessment." :
      draftCurrent ? "Your workflow draft is ready for review." :
      !scopeValid ? "Update the selected fields in Example coverage before checking the workflow." :
      !hasLearningSource && state.assessment && !state.input_changed ?
        "Confirm a historical pair in Review files or add an objective in Intake settings so I can check the workflow." :
      state.readiness === "budget_exhausted" ? "Increase the assessment limit in Intake settings to continue." :
        state.assessment && !state.input_changed && state.feasibility_calls >= state.intent.limits.max_feasibility_calls ?
          "Increase the feasibility limit in Intake settings to check again." : "";
    if (needsFileSelection) {
      nextStep.append(element("h3", "Choose files to assess"), exampleSelection(current, showFileChoices));
    }
    if (explanation && !action && !needsFileSelection) nextStep.append(element("p", explanation));
    if (action) {
      const form = element("form", "", {className: "form"});
      const reassessing = action === "advance" && state.assessment && !pendingFiles.size && state.responses.length;
      const heading = {advance: reassessing ? "Review your answers" : state.assessment ? "Continue assessment" : "Assess the research task",
        prepare: "Prepare the workflow proposal", recover: "Resume intake"}[action];
      nextStep.append(element("h3", needsFileSelection ? "Assess the objective on its own" : heading));
      const auth = check(action === "prepare" ?
        "I authorize sending this intake, authorized historical task inputs, and selected output and supporting excerpts to Codex." :
        action === "advance" && pendingFiles.size ?
          `I authorize sending the intake and previews of ${fileCount(pendingFiles.size)} to Codex for assessment.` :
          "I authorize sending this objective, responses, and selected resource excerpts to Codex.");
      auth.input.required = action !== "recover";
      const assume = check("I acknowledge the documented provisional assumptions for a supervised pilot.");
      const hasAssumptions = state.unresolved.some((item) => item.severity === "pilot_compatible");
      if (action === "prepare" && state.needs_output_design) {
        form.append(element("p", "The proposal will use the fields shown above."));
        if (excluded.size) form.append(element("p", "It will also apply the scope exclusions proposed in chat."));
      }
      if (action !== "recover") form.append(element("p", auth.wrapper.textContent, {className: "muted"}));
      if (action === "prepare" && hasAssumptions) { assume.input.required = true; form.append(assume.wrapper); }
      const buttons = element("div", "", {className: "button-row"});
      buttons.append(element("button", {recover: "Recover interrupted intake",
        advance: state.assessment && pendingFiles.size ? "Continue file assessment" :
          pendingFiles.size ? "Assess files and intent" : reassessing ? "Reassess my answers" : "Assess scientific intent",
        prepare: current.candidate ? "Prepare revised proposal" : "Prepare proposal"}[action]));
      if (action === "advance" && pendingFiles.size && permissions) {
        const change = element("button", "Change file selection", {type: "button", className: "secondary"});
        change.onclick = showFileChoices;
        buttons.append(change);
      }
      form.append(buttons);
      submit(form, async () => {
        await api(intakeUrl(current, action), action === "recover" ? {} : {
          authorized: true, revision: state.revision, acknowledge_pilot_assumptions: assume.input.checked,
          use_suggested_fields: action === "prepare" && state.needs_output_design,
        });
        await openProject(current.id);
      });
      nextStep.append(form);
    }
  }
  feedbackEditor(current, busy, workspace, thread, section);
  settings.append(disclosure("Intake activity", list(state.history.map((item) =>
    item.revision + " · " + labelize(item.event)))));
  tools.hidden = !tools.hasChildNodes();
  return {section, learning, nextStep, actionStage};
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

function runForm(current, proposal = null, {onLaunch} = {}) {
  const pkg = proposal ? current.candidate.package : current.active_package;
  const form = element("form", "", {className: "form"});
  const guided = pkg.extensions?.scientific_intent;
  const objective = field("Scientific task", {tag: "textarea", rows: 2, required: true, value: pkg.objective, readOnly: !!guided});
  if (!proposal) form.append(objective.wrapper);
  const scope = pkg.extensions?.demonstration_scope;
  const caseOptions = proposal && scope?.cases.length ? select("Example scope",
    scope.cases.map(({values}, index) => [String(index), values.map(labelize).join(" · ")])) : null;
  if (caseOptions) {
    const firstCase = element("p");
    const renderCase = () => { firstCase.textContent = scope.cases[Number(caseOptions.input.value)].values.map(labelize).join(" · "); };
    renderCase();
    caseOptions.input.onchange = renderCase;
    form.append(panel("First run", firstCase,
      ...(scope.cases.length > 1 ? [disclosure("Choose a different example", caseOptions.wrapper)] : [])));
  }
  const scopedInputs = new Map();
  const parameters = pkg.task_variables.map((variable) => {
    const numeric = ["number", "integer"].includes(variable.data_type);
    const boolean = variable.data_type === "boolean";
    const scopeIndex = scope?.fields.indexOf(variable.input_path) ?? -1;
    if (caseOptions && scopeIndex >= 0) return null;
    const allowed = scopeIndex >= 0 ? [...new Set(scope.cases.map((item) => item.values[scopeIndex]))] : [];
    const input = scopeIndex >= 0
      ? select(labelize(variable.input_path), [["", "Select a demonstrated value"], ...allowed.map((value) => [value, labelize(value)])])
      : boolean ? select(labelize(variable.input_path), [["", "Select a value"], ["true", "Yes"], ["false", "No"]])
      : field(labelize(variable.input_path), {
        type: numeric ? "number" : "text",
        ...(numeric ? {step: variable.data_type === "integer" ? "1" : "any"} : {}),
        help: variable.description + (["array", "object"].includes(variable.data_type) ? " Enter JSON." : ""),
      });
    if (scopeIndex >= 0) scopedInputs.set(scopeIndex, input.input);
    input.input.required = variable.required;
    form.append(input.wrapper);
    return {variable, input: input.input};
  }).filter(Boolean);
  if (scopedInputs.has(0) && scopedInputs.has(1)) {
    const first = scopedInputs.get(0);
    const second = scopedInputs.get(1);
    first.addEventListener("change", () => {
      const allowed = new Set(scope.cases.filter(({values}) => !first.value || values[0] === first.value)
        .map(({values}) => values[1]));
      for (const option of second.options) option.disabled = Boolean(option.value && !allowed.has(option.value));
      if (second.value && !allowed.has(second.value)) second.value = "";
    });
  }
  const terms = field("Search terms", {placeholder: "sensor, precipitation", required: true,
    help: "HIKARI suggests terms from the saved workflow. You can adjust them for this run."});
  const domains = field("Allowed web domains (optional)", {placeholder: "example.org"});
  const auth = check("I authorize Codex reasoning on the approved task and evidence excerpts.");
  const web = check("I authorize Codex web search for this task, including follow-up queries.");
  const geocoding = check("I authorize sending source-backed place queries to Nominatim.");
  const contact = field("Geocoding User-Agent", {placeholder: "HIKARI/0.1 contact=researcher@example.org", required: true});
  const rounds = field("Maximum collection rounds", {type: "number", min: "1", max: proposal ? "1" : "4", value: proposal ? "1" : "2"});
  const tableSearch = check("Follow up on missing required fields (Table-as-Search)");
  tableSearch.input.required = false;
  const rowQuota = field("Complete rows to collect (optional)", {type: "number", min: "1", step: "1",
    help: "A row counts once all of its required fields have supporting evidence."});
  const coverage = pkg.coverage_objective;
  const tableAvailable = !proposal && Boolean(coverage?.required_attributes?.length || coverage?.entity_evidence_alternatives?.length);
  if (!proposal) {
    form.prepend(element("p", "HIKARI will search the web and collect evidence for this task."));
    rounds.wrapper.hidden = !coverage;
    form.append(terms.wrapper, domains.wrapper, rounds.wrapper);
    if (tableAvailable) form.append(tableSearch.wrapper, rowQuota.wrapper);
    form.append(auth.wrapper, web.wrapper);
    if (pkg.location_resolution_policy) form.append(geocoding.wrapper, contact.wrapper);
  }
  const showQuota = () => {
    rowQuota.wrapper.hidden = !tableAvailable || !tableSearch.input.checked;
    rowQuota.input.disabled = rowQuota.wrapper.hidden;
  };
  tableSearch.input.onchange = showQuota;
  showQuota();
  const searchPreview = element("p", "", {"aria-live": "polite"});
  if (proposal) {
    form.append(element("p", "HIKARI will search the web for this case and show the cited results for review."),
      searchPreview, disclosure("Search settings", terms.wrapper),
      element("p", "Starting the run authorizes Codex web search for this case and Codex reasoning on the task and selected evidence excerpts.", {className: "muted"}));
    form.append(element("button", current.active?.package_digest === current.candidate_digest ? "Run this proposal" : "Approve and run"));
  } else form.append(element("button", "Start supervised run"));
  const split = (value) => value.split(",").map((item) => item.trim()).filter(Boolean);
  const suggested = pkg.extensions?.initialization?.search_terminology || [];
  const showSearchTerms = () => {
    if (proposal) {
      searchPreview.textContent = "Search terms · " + (split(terms.input.value).join(" · ") || "Enter search terms in Search settings");
    }
  };
  let previousSuggestion = "";
  const suggestTerms = () => {
    if (terms.input.value !== previousSuggestion) return;
    const values = caseOptions ? scope.cases[Number(caseOptions.input.value)].values : [];
    const match = caseOptions ? current.learning_materials?.example_coverage?.examples.find(({fields}) =>
      scope.fields.every((name, index) => fields[name] === values[index])) : null;
    const context = [match?.fields.country, match?.fields.region, match?.fields.scientific_output]
      .filter((value) => typeof value === "string" && value.trim());
    const termsForRun = [...values.map(labelize), ...context, ...suggested];
    const fallback = (objective.input.value.split(/[.!?]/).find((part) => part.trim()) || pkg.objective).trim().slice(0, 180);
    previousSuggestion = [...new Set(termsForRun.length ? termsForRun : [fallback])].slice(0, 12).join(", ");
    terms.input.value = previousSuggestion;
    showSearchTerms();
  };
  suggestTerms();
  terms.input.addEventListener("input", showSearchTerms);
  objective.input.addEventListener("change", suggestTerms);
  caseOptions?.input.addEventListener("change", suggestTerms);
  let requestId = crypto.randomUUID();
  const submittedWorkflow = workflowRoute();
  submit(form, async () => {
    const terminology = split(terms.input.value);
    if (!terminology.length) throw new Error("Enter at least one search term.");
    const task = Object.create(null);
    if (caseOptions) {
      scope.fields.forEach((path, index) => setParameter(task, path, scope.cases[Number(caseOptions.input.value)].values[index]));
    }
    for (const {variable, input} of parameters) {
      if (!input.value.trim()) continue;
      const value = ["number", "integer", "boolean", "array", "object"].includes(variable.data_type)
        ? JSON.parse(input.value) : input.value;
      setParameter(task, variable.input_path, value);
    }
    const payload = {
      request_id: requestId, digest: proposal ? current.candidate_digest : current.active.package_digest, objective: objective.input.value,
      parameters: task, mode: "codex-web", terminology,
      allowed_domains: split(domains.input.value), rounds: Number(rounds.input.value) || 2,
      table_as_search: tableAvailable && tableSearch.input.checked,
      ...(!rowQuota.wrapper.hidden && rowQuota.input.value ? {row_quota: Number(rowQuota.input.value)} : {}),
      ...(proposal ? {proposal_review_digest: proposal.digest} : {}),
      authorized: proposal ? true : auth.input.checked,
      web_authorized: proposal ? true : web.input.checked,
      geocoding_authorized: geocoding.input.checked, geocoding_contact: pkg.location_resolution_policy ? contact.input.value : "",
    };
    const job = await api(projectUrl(current.id) + "/runs", multipart(payload, []), submittedWorkflow);
    requestId = crypto.randomUUID();
    sessionStorage.setItem(workspaceKey(current, submittedWorkflow), "runs");
    sessionStorage.setItem(runSelectionKey(current, submittedWorkflow), job.id);
    if (onLaunch) onLaunch(job);
    else if (route() === current.id && workflowRoute() === submittedWorkflow) {
      const destination = runnerHash(current.id, submittedWorkflow);
      if (proposal && current.active?.package_digest !== payload.digest) {
        sessionStorage.setItem("hikari-pending-approval:" + destination, job.id);
      }
      location.hash = destination;
    }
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
      if (job.result?.search_table || job.result?.row_quota_progress) node.append(renderSearchTable(job.result));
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
  const researchTable = element("div");
  const updateResearchTable = () => {
    const result = options.get(picker.input.value)?.job.result;
    researchTable.replaceChildren(...(result?.search_table || result?.row_quota_progress ? [renderSearchTable(result)] : []));
  };
  picker.input.onchange = () => { updateResearchTable(); open(); };
  node.append(picker.wrapper, researchTable, target);
  updateResearchTable();
  open();
  return node;
}

function renderSearchTable(result) {
  const snapshot = result.search_table;
  const quota = result.row_quota_progress;
  const section = panel("Research table");
  if (quota) {
    const remaining = quota.shortfall ? ` · ${quota.shortfall} short` : " · Quota met";
    section.append(element("p", `${quota.complete_rows} of ${quota.target} complete rows${remaining}`));
    if (result.stop_reason) section.append(element("p", readableState(result.stop_reason), {className: "muted"}));
  }
  if (!snapshot?.rows.length) {
    section.append(element("p", "No matching entities were recorded."));
    return section;
  }
  const table = element("table");
  const heading = element("tr");
  for (const name of ["Entity", ...snapshot.columns]) heading.append(element("th", name, {scope: "col"}));
  const head = element("thead");
  head.append(heading);
  const body = element("tbody");
  for (const item of snapshot.rows) {
    const row = element("tr");
    row.append(element("th", item.label, {scope: "row"}));
    for (const cell of item.cells) {
      const count = cell.evidence_fragment_ids.length;
      const required = cell.required ? " · required" : "";
      const status = readableState(cell.status) + required + (count ? ` · ${count} evidence` : "");
      const column = element("td");
      if (cell.value !== null && cell.value !== undefined) {
        const value = typeof cell.value === "object" ? JSON.stringify(cell.value) : String(cell.value);
        column.append(element("div", value + (cell.unit ? ` ${cell.unit}` : "")));
      }
      column.append(element("small", status));
      row.append(column);
    }
    body.append(row);
  }
  table.append(head, body);
  const scroll = element("div", "", {className: "table-wrap", tabindex: 0, "aria-label": "Research table"});
  scroll.append(table);
  section.append(scroll);
  return section;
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
  metadata.append(stateLabel(response.state), element("span", "Workflow v" + response.package_version,
    {className: "technical-readout"}));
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

let runnerRevision = 0;
let activeRunner = null;
let approvalPoll = null;

function cancelRunner() {
  runnerRevision += 1;
  clearTimeout(approvalPoll);
  if (activeRunner) clearTimeout(activeRunner.timer);
  activeRunner = null;
}

function renderWorkflowActivity(runner) {
  const {activity, job, preview} = runner;
  const run = activity?.run;
  const busy = activeStates.has(job?.state);
  const mode = job?.metadata?.mode || "codex-web";
  runner.controls.disabled = busy;
  const round = activity?.round_number ? `Round ${activity.round_number} of ${activity.round_limit}` : "";
  const progress = job?.result?.row_quota_progress;
  const running = run?.operations.find((operation) => operation.state === "running");
  const status = runner.connectionError ? "Connection interrupted. Retrying progress…" :
    busy ? running ? readableState(running.capability_id) : job.stage
    : job ? readableState(job.result?.state || job.state) : "Ready to configure";
  const reason = job?.result?.stop_reason;
  const summary = [round, progress ? `${progress.complete_rows} of ${progress.target} complete rows` : ""]
    .filter(Boolean).join(" · ");
  const statusKey = JSON.stringify([busy, status, summary, reason, job?.error]);
  if (runner.statusKey !== statusKey) {
    runner.statusKey = statusKey;
    const message = element("div", "", {className: "runner-status-text"});
    message.append(element("strong", status));
    if (summary || reason) {
      const details = element("span");
      if (summary) details.append(element("span", summary, {className: "technical-readout"}));
      if (reason) details.append((summary ? " · " : "") + readableState(reason));
      message.append(details);
    }
    if (job?.error) message.append(element("span", job.error));
    runner.status.replaceChildren(...(busy ? [busyEmblem()] : []), message);
  }
  const report = runDiagramReport({operations: run?.operations || preview.operations, mode, jobState: job?.state,
    persisted: Boolean(run), preparing: activity?.preparing});
  const graphKey = JSON.stringify(report);
  if (runner.graphKey !== graphKey) {
    runner.graphKey = graphKey;
    runner.graph.replaceChildren(workflowDiagram(report, {runtime: true}));
  }
  runner.results.hidden = !job || busy;
  if (job && !busy) {
    runner.results.textContent = run?.state === "requires_human_input" ? "Review observations" : "Open run history";
    runner.results.onclick = () => {
      sessionStorage.setItem(workspaceKey(runner.project, runner.workflowId), "runs");
      sessionStorage.setItem(runSelectionKey(runner.project, runner.workflowId),
        run?.run_id || job.result?.workflow_run_ids?.at(-1) || job.id);
    };
  }
}

async function pollWorkflowActivity(runner) {
  if (activeRunner !== runner || !runner.job || runner.polling) return;
  const jobId = runner.job.id;
  runner.polling = true;
  try {
    const activity = await api(projectUrl(runner.project.id) + "/jobs/" + encodeURIComponent(jobId) + "/activity",
      undefined, runner.workflowId);
    if (activeRunner !== runner || runner.job.id !== jobId) return;
    runner.job = activity.job;
    runner.activity = activity;
    runner.connectionError = false;
  } catch {
    if (activeRunner !== runner || runner.job.id !== jobId) return;
    runner.connectionError = true;
  } finally {
    runner.polling = false;
    if (activeRunner === runner && runner.job.id !== jobId) pollWorkflowActivity(runner);
  }
  renderWorkflowActivity(runner);
  if (runner.connectionError || activeStates.has(runner.job.state)) {
    runner.timer = setTimeout(() => pollWorkflowActivity(runner), 1500);
  }
}

async function openWorkflowRunner() {
  const ticket = runnerRevision;
  const address = location.hash;
  const target = byId("workflow-runner");
  target.replaceChildren(element("p", "Loading approved workflows…", {role: "status"}));
  try {
    let entries = await api("/api/workflows");
    if (runnerRevision !== ticket) return;
    const pendingKey = "hikari-pending-approval:" + address;
    const pending = sessionStorage.getItem(pendingKey);
    if (pending) {
      const [, projectId, workflowId = ""] = address.split("/");
      const job = await api(projectUrl(projectId) + "/jobs/" + encodeURIComponent(pending), undefined, workflowId);
      if (runnerRevision !== ticket) return;
      const hasApproval = () => entries.some((item) => item.project_id === projectId
        && item.workflow_id === workflowId && item.package_digest === job.metadata?.package_digest);
      if (!hasApproval() && activeStates.has(job.state)) {
        const status = element("div", "", {className: "runner-status", role: "status"});
        status.append(busyEmblem(), element("strong", job.stage));
        target.replaceChildren(status);
        approvalPoll = setTimeout(openWorkflowRunner, 1500);
        return;
      }
      sessionStorage.removeItem(pendingKey);
      if (!hasApproval() && job.state === "finished") entries = await api("/api/workflows");
      if (runnerRevision !== ticket) return;
      if (!hasApproval()) {
        target.replaceChildren(panel("Workflow approval", element("p", job.error || "Approval is unavailable for this workflow."),
          element("a", "Open project", {href: "#" + [projectId, workflowId].filter(Boolean).join("/")})));
        return;
      }
    }
    if (!entries.length) {
      target.replaceChildren(panel("Approved workflows", element("p", "Approve a workflow in its project to run it here."),
        element("a", "Load a project", {href: "#load"})));
      return;
    }
    const paths = new Map(entries.map((item) => [runnerHash(item.project_id, item.workflow_id), item]));
    const chosen = paths.has(location.hash) ? location.hash : paths.has(sessionStorage.getItem("hikari-approved-workflow"))
      ? sessionStorage.getItem("hikari-approved-workflow") : paths.keys().next().value;
    if (chosen !== location.hash) history.replaceState(null, "", chosen);
    sessionStorage.setItem("hikari-approved-workflow", chosen);
    const picker = select("Approved workflow", [...paths].map(([path, item]) => {
      const caption = item.workflow_id ? labelize(item.workflow_id) : item.name === item.project_name ? "Main workflow" : item.name;
      return [path, `${item.project_name} · ${caption} · v${item.package_version}`];
    }));
    picker.input.value = chosen;
    picker.input.onchange = () => { location.hash = picker.input.value; };
    const selected = paths.get(chosen);
    const {project_id: projectId, workflow_id: workflowId} = selected;
    const projectLink = "#" + [projectId, workflowId].filter(Boolean).join("/");
    const toolbar = element("section", "", {className: "panel runner-toolbar"});
    toolbar.append(picker.wrapper, element("a", "Open project", {href: projectLink}));
    const body = element("div", "", {className: "runner-layout"});
    body.append(element("p", "Loading workflow settings…", {role: "status"}));
    target.replaceChildren(toolbar, body);
    const [current, preview] = await Promise.all([
      api(projectUrl(projectId), undefined, workflowId), api(projectUrl(projectId) + "/run-preview", undefined, workflowId),
    ]);
    if (runnerRevision !== ticket) return;
    if (preview.package_digest !== current.active?.package_digest) throw new Error("The approved workflow changed. Reload Workflows to select its current version.");
    const settings = panel("Run settings");
    const controls = element("fieldset", "", {className: "runner-controls"});
    settings.append(controls);
    const graph = element("div");
    const status = element("div", "", {className: "runner-status", role: "status"});
    const results = element("a", "Open run history", {href: projectLink, className: "button secondary", hidden: true});
    const diagram = element("section", "", {className: "panel runner-progress"});
    diagram.append(status, graph, results);
    const job = current.jobs.find((item) => item.kind === "run" && item.metadata?.package_digest === preview.package_digest);
    const runner = {workflowId, project: current, preview, job, controls, graph, status, results};
    activeRunner = runner;
    const search = webRunApproval(current);
    if (packageScopeChanged(current, current.active_package)) {
      controls.append(element("p", "File permissions changed. Review and approve the workflow again in its project."));
    } else if (!search.allowed) {
      controls.append(element("p", "This version has no current web search approval."),
        element("a", "Review the web search plan in the project", {href: projectLink}));
    } else {
      controls.append(runForm(current, search.proposal, {
        onLaunch: (newJob) => {
          if (activeRunner !== runner) return;
          clearTimeout(runner.timer);
          runner.job = newJob;
          runner.activity = null;
          runner.connectionError = false;
          renderWorkflowActivity(runner);
          pollWorkflowActivity(runner);
        },
      }));
    }
    if (preview.errors.length) diagram.prepend(disclosure("Preview details", list(preview.errors)));
    body.replaceChildren(settings, diagram);
    renderWorkflowActivity(runner);
    if (runner.job) pollWorkflowActivity(runner);
  } catch (error) {
    if (runnerRevision === ticket) target.replaceChildren(panel("Workflows", element("p", error.message, {role: "alert"})));
  }
}

async function openProject(id) {
  const selectedWorkflow = workflowRoute();
  const data = await api(projectUrl(id));
  if (route() !== id || workflowRoute() !== selectedWorkflow) return;
  if (data.intake) {
    try {
      const report = await api(intakeUrl(data, "materials"));
      if (report.revision === data.intake.revision) data.learning_materials = report;
      else data.materialError = "The intake changed while reviewing files. Reload this workflow to review the latest materials.";
    } catch (error) { data.materialError = error.message; }
  }
  if (route() !== id || workflowRoute() !== selectedWorkflow) return;
  const newDraft = project?.id === id && project.intake?.intent.workflow_id === selectedWorkflow &&
    data.candidate_digest && data.candidate_digest !== project.candidate_digest;
  project = data;
  byId("project-name").textContent = data.name;
  byId("project-objective").textContent = data.intake?.intent?.objective || data.objective || data.candidate?.package.objective || "";
  const last = data.jobs[0];
  const busy = last && activeStates.has(last.state);
  watch(data.id, busy ? last : null);
  const columns = element("div", "", {className: "columns"});
  const primary = element("div", "", {className: "stack"});
  const secondary = element("div", "", {className: "stack"});
  const runLink = data.active_package && !packageScopeChanged(data, data.active_package)
    ? element("a", "Run approved workflow", {className: "button", href: runnerHash(data.id, selectedWorkflow)}) : null;
  const draft = data.candidate && workflowPanel(data, busy);
  if (data.intake) {
    columns.classList.add("staged-workspace");
    const progress = workflowStages(data);
    const workspace = {stage: progress.next, step: null, currentDraft: progress.currentDraft};
    const navigation = element("nav", "", {className: "workflow-stage-navigation"});
    navigation.setAttribute("aria-label", "Workflow stages");
    const stages = {};
    const buttons = {};
    workspace.select = (id) => {
      if (!stages[id]) return;
      workspace.stage = id;
      workspace.step = null;
      for (const [stage, node] of Object.entries(stages)) {
        node.hidden = stage !== id;
        if (stage === id) buttons[stage].setAttribute("aria-current", "step");
        else buttons[stage].removeAttribute("aria-current");
      }
      workspace.updateChatContext?.();
    };
    const intake = intakePanel(data, busy, workspace);
    stages.materials = panel("Materials", intake.learning);
    stages.coverage = exampleCoveragePanel(data, busy) ||
      panel("Example coverage", element("p", "Pair historical task inputs and outputs to see the cases they cover."));
    stages.outputs = outputFieldsPanel(data, busy);
    stages.plan = plannedWorkflowPanel(data, busy, workspace);
    stages.readiness = workflowReadinessPanel(data.intake.feasibility);
    stages.approval = element("section", "", {className: "stack"});
    stages.approval.append(draft || panel("Approval", element("p", "The compiled draft will appear here after it is built.")));
    if (runLink) stages.approval.append(runLink);
    if (intake.nextStep.hasChildNodes()) {
      const stage = stages[intake.actionStage];
      if (intake.actionStage === "materials") stage.insertBefore(intake.nextStep, intake.learning);
      else stage.append(intake.nextStep);
    }
    for (const {id, label, status} of progress.items) {
      const button = element("button", label, {type: "button", className: "secondary"});
      button.append(element("small", status));
      stages[id].id = "workflow-stage-" + id;
      button.setAttribute("aria-controls", stages[id].id);
      button.onclick = () => workspace.select(id);
      buttons[id] = button;
      navigation.append(button);
      primary.append(stages[id]);
    }
    const rail = element("ol", "", {className: "guided-progress", "aria-label": "Workflow progress"});
    const prepareStage = {materials: 0, coverage: 0, outputs: 1, plan: 2, readiness: 2, approval: 2};
    const activeRun = data.jobs.some((job) => job.kind === "run");
    const phase = activeRun && progress.currentDraft ? 3 : prepareStage[progress.next];
    ["Materials", "Questions and outputs", "Proposal", "Run"].forEach((label, index) => {
      const item = element("li", label, {className: index < phase ? "guided-progress-complete" : ""});
      if (index === phase) item.setAttribute("aria-current", "step");
      rail.append(item);
    });
    columns.append(rail);
    secondary.append(intake.section);
    secondary.append(disclosure("Workflow details", navigation));
    workspace.select(newDraft ? "approval" : progress.next);
  } else {
    if (runLink) primary.append(runLink);
    if (draft || busy || !data.intakes.length) primary.append(draft || workflowPanel(data, busy));
  }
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
  const artifactsButton = element("button", "Artifacts", {type: "button", className: "secondary"});
  const artifacts = artifactWorkbench({
    base: projectUrl(id) + "/artifacts", api: (url, value) => api(url, value, selectedWorkflow),
    scopeUrl: (url) => scopeUrl(url, selectedWorkflow), element, field, select, check, panel, disclosure, list, code, submit,
  });
  columns.id = "workflow-view";
  history.id = "runs-view";
  artifacts.view.id = "artifacts-view";
  workflowButton.setAttribute("aria-controls", columns.id);
  runsButton.setAttribute("aria-controls", history.id);
  artifactsButton.setAttribute("aria-controls", artifacts.view.id);
  const selectView = (view) => {
    sessionStorage.setItem(workspaceKey(data), view);
    columns.hidden = view !== "workflow";
    history.hidden = view !== "runs";
    artifacts.view.hidden = view !== "artifacts";
    workflowButton.setAttribute("aria-pressed", String(view === "workflow"));
    runsButton.setAttribute("aria-pressed", String(view === "runs"));
    artifactsButton.setAttribute("aria-pressed", String(view === "artifacts"));
    if (view === "artifacts") artifacts.load();
  };
  workflowButton.onclick = () => selectView("workflow");
  runsButton.onclick = () => selectView("runs");
  artifactsButton.onclick = () => selectView("artifacts");
  tabs.append(workflowButton, runsButton, artifactsButton);
  byId("project-body").replaceChildren(tabs, columns, history, artifacts.view);
  const savedView = sessionStorage.getItem(workspaceKey(data));
  selectView(["runs", "artifacts"].includes(savedView) ? savedView : "workflow");
  byId("project-body").className = "stack";
  showJob(busy || ["failed", "interrupted"].includes(last?.state) ? last : null);
  revealIntakeTurn();
  renderIntakeUploadFeedback(data.id, selectedWorkflow);
  if (draft && newDraft && !columns.hidden) {
    const heading = draft.querySelector("h2");
    heading.tabIndex = -1;
    heading.scrollIntoView({block: "start"});
    heading.focus({preventScroll: true});
  }
}

async function navigate() {
  notice();
  updateNavigation();
  cancelRunner();
  const selected = route();
  const isProject = !["start", "load", "workflows", "about"].includes(selected);
  for (const view of panels) byId(view).hidden = view !== (isProject ? "project" : selected);
  if (!isProject) {
    watch(null, null);
    renderIntakeUploadFeedback();
    if (selected === "load") await loadProjectLibrary();
    if (selected === "workflows") await openWorkflowRunner();
    return;
  }
  if (project?.id !== selected || (project?.intake?.intent.workflow_id || "") !== workflowRoute()) {
    byId("project-name").textContent = "Opening project…";
    byId("project-objective").textContent = "";
    byId("project-body").replaceChildren();
    showJob(null);
    watch(null, null);
  }
  try { await openProject(selected); }
  catch (error) { if (route() === selected) notice(error.message); }
}
window.addEventListener("hashchange", navigate);
byId("quit-hikari").onclick = async (event) => {
  if (!window.confirm("Quit HIKARI and stop any active jobs?")) return;
  const button = event.currentTarget;
  button.disabled = true;
  notice();
  try {
    await api("/api/app/quit", {});
  } catch (error) {
    notice(error.message);
    button.disabled = false;
    return;
  }
  watch(null, null);
  cancelRunner();
  window.removeEventListener("hashchange", navigate);
  button.closest(".site-chrome").hidden = true;
  for (const view of panels) byId(view).hidden = true;
  byId("quit-state").hidden = false;
  byId("quit-state").querySelector("h1").focus();
  window.close();
};
navigate();
