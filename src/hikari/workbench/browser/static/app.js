import {compiledWorkflowDiagram, workflowDiagram} from "./workflow-diagram.mjs";
import {droppedFiles, hidesIntakeUpload, historicalExamplesForAssessment, intakeFolderGroups, intakeRole, intakeUploadPath, ISOLATED_ROLES,
  MAX_INTAKE_FILES, recommendedForAssessment, selectedFiles, stageUploads, suggestHistoricalPairs,
  validateIntakeUpload} from "./upload-files.mjs";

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
const panels = ["start", "load", "about", "project"];
const activeStates = new Set(["queued", "running"]);
const labelize = (key) => key.replace(/[_-]/g, " ");
const fileCount = (count) => `${count} ${count === 1 ? "file" : "files"}`;
const route = () => location.hash.slice(1).split("/")[0] || "start";
const workflowRoute = () => location.hash.slice(1).split("/")[1] || "";
const projectUrl = (id) => "/api/projects/" + encodeURIComponent(id);
const runUrl = (id, run) => projectUrl(id) + "/runs/" + encodeURIComponent(run);
const scopeUrl = (url, workflow = workflowRoute()) =>
  workflow && url.startsWith("/api/projects/")
    ? url + (url.includes("?") ? "&" : "?") + "workflow=" + encodeURIComponent(workflow) : url;
const files = [];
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
    try { await action(); }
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
    const selection = suggested.get(item) || item;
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
    const selection = suggested.get(item) || item;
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
    if (!pair || items.length !== 2 || new Set(items.map((item) => (suggested.get(item) || item).role)).size !== 2) {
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
  form.append(actor.wrapper, rationale.wrapper, scope.wrapper);
  const review = current.candidate_workflow_review;
  const acknowledgement = review?.requires_acknowledgement
    ? check("I reviewed the compiled graph and its differences from the preliminary plan.") : null;
  if (acknowledgement) {
    acknowledgement.input.required = true;
    form.append(acknowledgement.wrapper);
  }
  form.append(element("button", "Record approval", {type: "submit"}));
  submit(form, async () => {
    await api(projectUrl(current.id) + "/approve", {
      digest: current.candidate_digest, actor: actor.input.value, rationale: rationale.input.value,
      pilot: scope.input.value === "pilot",
      ...(acknowledgement?.input.checked ? {workflow_review_digest: review.digest} : {}),
    });
    await openProject(current.id);
  });
  return form;
}

function compiledReview(review) {
  const section = disclosure("Compiled workflow and requirements");
  section.open = true;
  const diagram = compiledWorkflowDiagram(review);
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
  const fieldNames = Object.keys(pkg.output_schema.properties || {});
  if (fieldNames.length) work.append(element("h3", "Expected output"), list(fieldNames.map((name) =>
    labelize(name) + (pkg.output_schema.required?.includes(name) ? " · Required" : ""))));
  if (pkg.task_variables.length) work.append(disclosure("Inputs for a new task",
    list(pkg.task_variables.map((item) => labelize(item.input_path) +
      (item.required ? " · Required · " : " · Optional · ") + item.description))));
  const review = current.candidate_workflow_review;
  if (review) work.append(compiledReview(review));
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
    if (!scopeChanged && !intakeChanged && (!approved || (pilotApproved && !provisional)) &&
        !review?.blockers.length &&
        !pkg.extensions?.scientific_intent?.intake_capability_gaps?.length &&
        !pkg.capability_gaps.some((gap) => !pkg.required_capabilities.includes(gap.capability_id))) {
      const approvePanel = disclosure("Approve this workflow", approval(current));
      approvePanel.open = !approved;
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

function intakeQuestion(current, question, disabled = false) {
  const state = current.intake;
  const latest = state.responses.findLast(({issue_id}) => issue_id === question.issue_id);
  const contents = element("div", "", {className: "stack"});
  const text = field("Your answer", {tag: "textarea", rows: 2, maxLength: 4000, required: true,
    value: latest?.text || ""});
  let answerSource = latest?.resource_id || null;
  let meaning;
  const save = async (disposition, response, resourceId = null) => {
    await api(intakeUrl(current, "respond"), {issue_id: question.issue_id, disposition, text: response, resource_id: resourceId});
    await openProject(current.id);
  };
  const available = current.intake.resources.filter((item) => item.resource.transfer_allowed && item.resource.roles.length &&
    !item.resource.roles.some((role) => ISOLATED_ROLES.includes(role)));
  contents.append(element("p", question.why), list(question.alternatives.map(
    (item) => item.interpretation + " — " + item.consequence
  )));
  if (question.provisional_assumption) contents.append(element("p", "Pilot assumption: " + question.provisional_assumption));
  for (const proposal of state.assessment?.proposed_resolutions || []) {
    if (proposal.issue_id !== question.issue_id) continue;
    contents.append(element("p", "A supplied resource suggests: " + proposal.proposed_answer),
      element("blockquote", proposal.supporting_excerpt));
    if (!disabled) {
      const confirm = element("form", "", {className: "button-row"});
      const edit = element("button", "Edit and confirm", {type: "button", className: "secondary"});
      edit.onclick = () => {
        text.input.value = proposal.proposed_answer;
        answerSource = proposal.resource_id;
        meaning.input.options[0].disabled = true;
        meaning.input.value = "confirm";
        text.input.focus();
      };
      confirm.append(element("button", "Confirm this interpretation"), edit);
      submit(confirm, () => save("confirm", proposal.proposed_answer, proposal.resource_id));
      contents.append(confirm);
    }
  }
  if (!disabled) {
    const form = element("form", "", {className: "form"});
    meaning = select("Use this answer as", [["answer", "Information for HIKARI to consider"],
      ["confirm", "A confirmed scientific requirement"], ["correct", "A correction to the interpretation"]]);
    if (latest?.disposition === "answer") meaning.input.value = "confirm";
    form.append(text.wrapper, meaning.wrapper, element("button", "Save answer"));
    submit(form, () => save(meaning.input.value, text.input.value, meaning.input.value === "answer" ? null : answerSource));
    contents.append(form);
    const other = element("form", "", {className: "form"});
    const disposition = select("Response", [["defer", "Defer"], ["unknown", "I do not know yet"],
      ["out_of_scope", "This is outside the task"], ["resource", "Point to a supplied resource"]]);
    const resource = select("Supplied resource", [["", "Select a resource"], ...available.map((item) =>
      [item.resource_id, item.resource.source_path || item.resource.name])]);
    const note = field("Additional note", {maxLength: 4000});
    disposition.input.onchange = () => {
      resource.wrapper.hidden = disposition.input.value !== "resource";
      resource.input.required = !resource.wrapper.hidden;
      note.input.required = disposition.input.value === "out_of_scope";
    };
    disposition.input.onchange();
    other.append(disposition.wrapper, resource.wrapper, note.wrapper, element("button", "Save response"));
    submit(other, () => save(disposition.input.value, note.input.value,
      disposition.input.value === "resource" ? resource.input.value : null));
    contents.append(disclosure("Defer or link a resource", other));
  }
  const label = latest?.disposition === "answer" ? " · answer saved, confirm if required" :
    question.severity === "blocking" ? " · required" : "";
  const entry = disclosure(question.question + label, contents);
  entry.open = question.severity === "blocking" && !latest;
  return entry;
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
  const heading = byId("intake-next")?.querySelector("h3");
  if (!heading) return;
  heading.tabIndex = -1;
  heading.scrollIntoView({block: "center"});
  heading.focus({preventScroll: true});
}

function exampleSelection(current, showFileChoices) {
  const resources = current.intake.resources;
  const examples = historicalExamplesForAssessment(resources);
  const view = element("div", "", {className: "form"});
  const choose = element("button", "Choose individual files", {
    type: "button", className: examples.length ? "secondary" : "",
  });
  choose.onclick = showFileChoices;
  if (!examples.length) {
    view.append(element("p", `${fileCount(resources.length)} saved locally. Choose the files to include in assessment.`), choose);
    return view;
  }
  const names = new Map(resources.map(({resource_id, resource}) => [resource_id, resource.source_path || resource.name]));
  const count = examples.length === 1 ? "1 historical example" : `${examples.length} historical examples`;
  const form = element("form", "", {className: "form"});
  const buttons = element("div", "", {className: "button-row"});
  buttons.append(element("button", `Use ${count}`), choose);
  form.append(
    element("p", `HIKARI found ${count} using ${fileCount(examples.length * 2)}. Confirm the selection here, then authorize assessment in the next step.`),
    disclosure("See the files in these examples", list(examples.map(({inputId, outputId}) =>
      `${names.get(inputId)} · ${names.get(outputId)}`))), buttons,
  );
  submit(form, async () => {
    let revision = current.intake.revision;
    try {
      for (const {inputId, outputId, needsPair} of examples) {
        if (!needsPair) continue;
        const updated = await api(intakeUrl(current, "pair"), {revision, input_id: inputId, output_id: outputId});
        revision = updated.revision;
      }
      await api(intakeUrl(current, "transfer"), {revision, transfer_allowed: true,
        resource_ids: examples.flatMap(({inputId, outputId}) => [inputId, outputId])});
    } finally {
      await openProject(current.id);
    }
    focusIntakeStep(current);
  });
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

function learningMaterialSummary(current, busy) {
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
        const limit = byId("intake-limits");
        if (!limit) return;
        limit.open = limit.parentElement.parentElement.open = true;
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

function intakePanel(current, busy) {
  const state = current.intake;
  const section = panel("Guided intake");
  if (state.last_error) section.append(element("p", "Previous call: " + labelize(state.last_error)));
  if (state.last_warnings?.length) section.append(list(state.last_warnings));
  const nextStep = element("div", "", {className: "intake-next"});
  nextStep.id = "intake-next";
  if (state.assessment) section.append(element("p", state.assessment.understanding));
  section.append(nextStep);
  if (state.assessment) {
    const assessment = disclosure("Assessment details", list(state.assessment.deliverables.map(labelize)));
    if (state.assessment.requirements.length) assessment.append(disclosure("Scientific requirements",
      list(state.assessment.requirements.map((item) => labelize(item.origin) + " · " + item.statement))));
    if (state.assessment.exploratory_objective) assessment.append(disclosure("Suggested exploratory search",
      element("p", state.assessment.exploratory_objective)));
    assessment.append(disclosure("Preflight",
      list(state.assessment.acceptance_checks),
      list(state.assessment.completion_criteria || []),
      list(state.assessment.variable_parameters || []),
      list(state.capability_gaps.map((item) => "Capability gap: " + labelize(item))),
      element("p", "A scientist reviews pilot results. Live provider access requires separate authorization.")));
    section.append(assessment);
  }
  if (state.feasibility) section.append(feasibilityPanel(state.feasibility));
  else if (state.feasibility_stale) section.append(element("p",
    "The intake or available tools changed. Check workflow feasibility again before building."));
  const learning = element("section", "", {className: "material-review stack"});
  learning.append(element("h3", "Review materials"), learningMaterialSummary(current, busy));
  const materialSettings = disclosure("Files and permissions", learning);
  materialSettings.open = Boolean(current.learning_materials?.issues.some(({severity}) => severity === "error"));
  let permissions = null;
  for (const question of state.questions) section.append(intakeQuestion(current, question, busy));
  const shown = new Set(state.questions.map((question) => question.issue_id));
  if (state.unresolved.some((item) => !shown.has(item.issue_id))) section.append(disclosure("Other unresolved decisions",
    ...state.unresolved.filter((item) => !shown.has(item.issue_id)).map((item) => intakeQuestion(current, item, busy))));
  for (const request of state.next_resource_requests) section.append(disclosure(request.description,
    element("p", request.reason), element("p", "Minimum scope: " + request.minimum_scope),
    list([...request.formats, ...request.alternatives, ...(request.access_constraints ? [request.access_constraints] : [])]),
    ...(busy ? [] : [intakeUpload(current, request)])));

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
  if (!busy) {
    if (current.project_conventions.version !== state.project_conventions.version) {
      const adopt = element("button", "Adopt updated shared project rules", {type: "button"});
      adopt.onclick = async () => {
        try { await api(intakeUrl(current, "adopt-conventions"), {}); await openProject(current.id); }
        catch (error) { notice(error.message); }
      };
      section.append(adopt);
    }
    if (!state.pending_call) learning.append(disclosure("Add files or a folder", addIntakeMaterials(current)),
      disclosure("Attach one file with a specific role", intakeUpload(current)));
    section.append(disclosure("Explore evidence availability", explorationForm(current)));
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
    const liveEvidence = check("Allow live evidence as an option for this workflow. Each run still requires separate authorization.");
    liveEvidence.input.required = false;
    liveEvidence.input.checked = state.intent.allow_live_evidence;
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
    edit.append(objective.wrapper, downstream.wrapper, context.wrapper, outputs, liveEvidence.wrapper, limits,
      element("button", "Save corrected intent"));
    submit(edit, async () => {
      await api(intakeUrl(current, "revise"), {
        objective: objective.input.value, downstream_use: downstream.input.value, context: context.input.value,
        max_resources: fileLimit.input.valueAsNumber,
        max_reasoning_calls: reasoningLimit.input.valueAsNumber,
        max_feasibility_calls: feasibilityLimit.input.valueAsNumber,
        allow_live_evidence: liveEvidence.input.checked,
        desired_deliverables: types.filter((item) => item.selected.checked).map((item) => item.id),
      });
      await openProject(current.id);
    });
    section.append(disclosure("Intake settings and scientific objective", edit));
    const material = current.learning_materials;
    const materialsValid = material && !material.issues.some(({severity}) => severity === "error");
    const needsFileSelection = materialsValid && permissions && !material.counts.eligible_resources &&
      !state.pending_call && (!state.assessment || !state.intent.objective);
    const showFileChoices = () => {
      materialSettings.open = permissions.open = true;
      const fileChoices = permissions.querySelector("form details");
      fileChoices.open = true;
      fileChoices.scrollIntoView({block: "center"});
      fileChoices.querySelector("summary").focus({preventScroll: true});
    };
    const canAssess = materialsValid && (state.intent.objective || material.counts.eligible_resources > 0);
    const hasLearningSource = state.intent.objective || material?.counts.complete_pairs > 0;
    const blockers = state.unresolved.filter((item) => ["blocking", "external_dependency"].includes(item.severity) &&
      ["before_candidate", "before_pilot"].includes(item.stage));
    const built = current.candidate?.package.extensions?.scientific_intent?.feasibility_basis_sha256;
    const draftCurrent = built && built === state.feasibility?.basis_sha256 && !state.input_changed &&
      !packageScopeChanged(current, current.candidate.package);
    const canCheck = hasLearningSource && state.assessment && !state.input_changed && !blockers.length &&
      state.feasibility_calls < state.intent.limits.max_feasibility_calls;
    const canBuild = hasLearningSource && state.feasibility?.verdict === "pilot_ready" && state.readiness === "ready_for_candidate";
    const action = state.pending_call ? "recover" : !canAssess || draftCurrent ? "" :
      canBuild ? "build" : canCheck ? "feasibility" :
        state.input_changed && state.readiness !== "budget_exhausted" ? "advance" : "";
    const explanation = !materialsValid ? "Resolve the learning-material findings below before starting assessment." :
      !canAssess ? "Enter a research objective or select files for assessment." :
      draftCurrent ? "Your workflow draft is ready for review." : blockers.length && !state.input_changed ?
        `Resolve ${blockers.length} scientific ${blockers.length === 1 ? "decision" : "decisions"} before checking feasibility.` :
      state.readiness === "budget_exhausted" ? "Increase the assessment limit in Intake settings to continue." :
        state.assessment && !state.input_changed && state.feasibility_calls >= state.intent.limits.max_feasibility_calls ?
          "Increase the feasibility limit in Intake settings to check again." : "";
    if (needsFileSelection) {
      nextStep.append(element("h3", "Choose files to assess"), exampleSelection(current, showFileChoices));
    }
    if (explanation && !action && !needsFileSelection) nextStep.append(element("p", explanation));
    if (action) {
      const form = element("form", "", {className: "form"});
      const heading = {advance: state.assessment ? "Continue assessment" : "Assess the research task",
        feasibility: "Check the proposed workflow", build: "Build a workflow draft", recover: "Resume intake"}[action];
      nextStep.append(element("h3", needsFileSelection ? "Assess the objective on its own" : heading));
      const auth = check(action === "build" ?
        "I authorize sending this intake, authorized historical task inputs, and selected output and supporting excerpts to Codex." :
        action === "advance" && pendingFiles.size ?
          `I authorize sending the intake and previews of ${fileCount(pendingFiles.size)} to Codex for assessment.` :
          "I authorize sending this objective, responses, and selected resource excerpts to Codex.");
      auth.input.required = action !== "recover";
      const assume = check("I acknowledge the documented provisional assumptions for a supervised pilot.");
      const hasAssumptions = state.unresolved.some((item) => item.severity === "pilot_compatible");
      if (action === "build") form.append(element("p", `${material.counts.complete_pairs} historical examples will be used in this draft. Review materials for the transfer details.`));
      if (action !== "recover") form.append(auth.wrapper);
      if (action === "build" && hasAssumptions) { assume.input.required = true; form.append(assume.wrapper); }
      const buttons = element("div", "", {className: "button-row"});
      buttons.append(element("button", {recover: "Recover interrupted intake",
        advance: state.assessment && pendingFiles.size ? "Continue file assessment" :
          pendingFiles.size ? "Assess files and intent" : "Assess scientific intent",
        feasibility: state.feasibility ? "Recheck workflow feasibility" : "Check workflow feasibility",
        build: current.candidate ? "Build a revised workflow" : "Build my workflow"}[action]));
      if (action === "advance" && pendingFiles.size && permissions) {
        const change = element("button", "Change file selection", {type: "button", className: "secondary"});
        change.onclick = showFileChoices;
        buttons.append(change);
      }
      form.append(buttons);
      submit(form, async () => {
        await api(intakeUrl(current, action), action === "recover" ? {} : {
          authorized: auth.input.checked, revision: state.revision, acknowledge_pilot_assumptions: assume.input.checked,
        });
        await openProject(current.id);
      });
      nextStep.append(form);
    }
  }
  section.append(materialSettings);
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
  showJob(busy || ["failed", "interrupted"].includes(last?.state) ? last : null);
  watch(data.id, busy ? last : null);
  const columns = element("div", "", {className: "columns"});
  const primary = element("div", "", {className: "stack"});
  const secondary = element("div", "", {className: "stack"});
  if (data.active_package && !busy && !packageScopeChanged(data, data.active_package)) primary.append(panel("New scientific task",
    element("p", "Runs use approved workflow v" + data.active_package.package_version, {className: "muted"}),
    runForm(data)));
  const draft = data.candidate && workflowPanel(data, busy);
  const built = data.candidate?.package.extensions?.scientific_intent?.feasibility_basis_sha256;
  const readyToReview = draft && built && built === data.intake?.feasibility?.basis_sha256 &&
    !data.intake.input_changed && !packageScopeChanged(data, data.candidate.package);
  if (readyToReview) primary.append(draft, disclosure("Intake and materials", intakePanel(data, busy)));
  else {
    if (data.intake) primary.append(intakePanel(data, busy));
    if (draft || busy || (!data.intake && !data.intakes.length)) primary.append(draft || workflowPanel(data, busy));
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
  renderIntakeUploadFeedback(data.id, selectedWorkflow);
  if (readyToReview && newDraft && !columns.hidden) {
    const heading = draft.querySelector("h2");
    heading.tabIndex = -1;
    heading.scrollIntoView({block: "start"});
    heading.focus({preventScroll: true});
  }
}

async function navigate() {
  notice();
  updateNavigation();
  const selected = route();
  const isProject = !["start", "load", "about"].includes(selected);
  for (const view of panels) byId(view).hidden = view !== (isProject ? "project" : selected);
  if (!isProject) {
    watch(null, null);
    renderIntakeUploadFeedback();
    if (selected === "load") await loadProjectLibrary();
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
navigate();
