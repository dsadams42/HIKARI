import {compiledWorkflowDiagram} from "./workflow-diagram.mjs";

export function artifactWorkbench({base, api, scopeUrl, element, field, select, check, panel, disclosure, list, code, submit}) {
  const view = element("section", "", {className: "stack"});
  const busy = (job) => job && ["queued", "running"].includes(job.state);
  const label = (value) => value.replace(/[_-]/g, " ");
  const begin = (name) => element("button", name, {type: "submit"});
  let timer;
  let selectedRun;
  let generation = 0;

  function portEditor(title, types, limit) {
    const group = element("fieldset");
    const rows = [];
    const content = element("div", "", {className: "stack"});
    const add = element("button", "Add " + title.toLowerCase(), {type: "button", className: "secondary"});
    group.append(element("legend", title === "Input" ? "Resources you can supply" : "Expected deliverables"), content, add);
    function addPort() {
      const holder = element("div", "", {className: "form"});
      const name = field(title + " name", {pattern: "[a-z][a-z0-9]*((?:-|_)[a-z0-9]+)*", maxLength: 80, required: true});
      const type = select(title + " type", types.map((item) => [item, label(item)]));
      const remove = element("button", "Remove " + title.toLowerCase(), {type: "button", className: "secondary"});
      const row = {name, type};
      remove.onclick = () => {
        holder.remove();
        rows.splice(rows.indexOf(row), 1);
        add.disabled = false;
        add.focus();
      };
      if (title === "Input") name.input.value = `input_${rows.length + 1}`;
      else name.input.value = `deliverable_${rows.length + 1}`;
      holder.append(name.wrapper, type.wrapper, remove);
      content.append(holder);
      rows.push(row);
      add.disabled = rows.length >= limit;
      return name.input;
    }
    add.onclick = () => addPort().focus();
    addPort();
    return {group, values: () => {
      const entries = rows.map(({name, type}) => [name.input.value, type.input.value]);
      const result = Object.fromEntries(entries);
      if (Object.keys(result).length !== entries.length) throw new Error(`${title} names must be distinct.`);
      return result;
    }};
  }

  function proposal(snapshot) {
    const form = element("form", "", {className: "form"});
    const objective = field("Scientific objective", {tag: "textarea", rows: 3, required: true, maxLength: 1600,
      help: "Describe the intended result using scientific concepts and input names. Supply the actual files when running the workflow."});
    const inputs = portEditor("Input", snapshot.input_types, 20);
    const outputs = portEditor("Deliverable", snapshot.output_types, 24);
    const transfer = check("I authorize Codex to process this objective and the selected artifact types.");
    form.append(objective.wrapper, inputs.group, outputs.group, transfer.wrapper, begin("Propose artifact workflow"));
    submit(form, async () => {
      await api(base + "/propose", {
        request_id: crypto.randomUUID(), objective: objective.input.value, inputs: inputs.values(), deliverables: outputs.values(),
        authorized: transfer.input.checked,
      });
      await load();
    });
    return form;
  }

  function approval(draft) {
    const form = element("form", "", {className: "form"});
    const actor = field("Reviewer", {required: true, maxLength: 100});
    const rationale = field("Approval rationale", {tag: "textarea", rows: 2, required: true, maxLength: 2000});
    const pilot = select("Approval scope", [["pilot", "Bounded pilot"], ["recurring", "Recurring supervised workflow"]]);
    form.append(actor.wrapper, rationale.wrapper, pilot.wrapper, begin("Approve artifact workflow"));
    submit(form, async () => {
      await api(base + "/approve", {digest: draft.digest, actor: actor.input.value, rationale: rationale.input.value,
        pilot: pilot.input.value === "pilot"});
      await load();
    });
    return form;
  }

  function launch(active, formats) {
    const section = panel(active.pilot ? "Run bounded artifact pilot" : "Run approved artifact workflow",
      element("p", "Package " + active.package_version));
    if (active.requires_provider) {
      section.append(element("p", "This workflow requires an authorized acquisition provider. This view can run workflows on supplied datasets only."));
      return section;
    }
    const form = element("form", "", {className: "form"});
    const fields = Object.entries(active.workflow.inputs).map(([name, type]) => {
      const accept = type === "geographic_dataset" ? ".geojson,.json" :
        ["scientific_dataset", "source_document"].includes(type) ? formats.join(",") :
          ["data_dictionary", "scientific_document"].includes(type) ? ".txt,.md" :
            type === "raster_dataset" ? ".asc" : type === "coverage_summary" ? ".csv,.json" : ".json";
      const help = type === "reviewed_observations" ? "Supply the JSON reference to a completed reviewed run in this workspace." : undefined;
      const input = field(`${label(name)} · ${label(type)}`, {type: "file", accept, required: true, help});
      form.append(input.wrapper);
      return [name, input.input];
    });
    const transfer = active.requires_reasoning && check("I authorize sending bounded context from the supplied artifacts to Codex for the compiled assessment.");
    if (transfer) form.append(transfer.wrapper);
    form.append(begin("Run with supplied datasets"));
    submit(form, async () => {
      const data = new FormData();
      data.append("metadata", JSON.stringify({request_id: crypto.randomUUID(), digest: active.digest,
        ...(transfer ? {reasoning_authorized: transfer.input.checked} : {})}));
      for (const [name, input] of fields) data.append(name, input.files[0]);
      const job = await api(base + "/runs", data);
      selectedRun = job.id;
      await load();
    });
    section.append(form);
    return section;
  }

  function inspect(runId, details) {
    const url = base + "/runs/" + encodeURIComponent(runId);
    const run = details.run;
    const section = panel("Artifact run", element("p", label(run.state)),
      disclosure("Operation states", list(run.workflow.operations.map((operation) =>
        `${label(operation.operation_id)} · ${label(run.operations[operation.operation_id].state)}`))));
    const outputs = details.artifacts.filter((artifact) => artifact.producing_operation);
    if (outputs.length) section.append(element("h3", "Generated artifacts"));
    for (const artifact of outputs) {
      const title = `${label(artifact.artifact_type)} · ${label(artifact.producing_operation)}`;
      const record = disclosure(title, list(["SHA-256 " + artifact.content_hash,
        "Input artifacts " + artifact.input_ids.join(", ")]));
      record.addEventListener("toggle", async () => {
        if (!record.open || record.querySelector("pre") || record.getAttribute("aria-busy") === "true") return;
        record.setAttribute("aria-busy", "true");
        try {
          const response = await api(url + "/items/" + encodeURIComponent(artifact.artifact_id));
          record.append(code(response.data));
        } catch (error) {
          record.append(element("p", error.message));
        } finally {
          record.removeAttribute("aria-busy");
        }
      });
      section.append(record);
    }
    if (run.state === "requires_human_input" && Object.keys(details.deliverables).length) {
      const form = element("form", "", {className: "form"});
      const actor = field("Reviewer", {required: true, maxLength: 4000});
      const rationale = field("Review rationale", {tag: "textarea", rows: 2, required: true, maxLength: 4000});
      const decision = select("Decision", [["true", "Accept deliverables"], ["false", "Reject deliverables"]]);
      form.append(actor.wrapper, rationale.wrapper, decision.wrapper, begin("Record review"));
      submit(form, async () => {
        await api(url + "/review", {actor: actor.input.value, rationale: rationale.input.value, accepted: decision.input.value === "true"});
        await load();
      });
      section.append(form);
    }
    if (details.review) section.append(element("p", `${details.review.accepted ? "Accepted" : "Rejected"} by ${details.review.actor}`));
    if (run.state === "completed" && details.review?.accepted === true) {
      for (const name of Object.keys(details.deliverables)) {
        section.append(element("a", "Download " + label(name), {className: "button secondary",
          href: scopeUrl(url + "/export/" + encodeURIComponent(name))}));
      }
    }
    return section;
  }

  async function load() {
    clearTimeout(timer);
    const revision = ++generation;
    try {
      const snapshot = await api(base);
      if (revision !== generation || !view.isConnected) return;
      const current = snapshot.jobs.find(busy);
      const latestProposal = snapshot.jobs.find((job) => job.kind === "artifact-propose");
      const sections = [];
      if (current) {
        const progress = element("p", current.stage);
        progress.setAttribute("role", "status");
        sections.push(panel("Artifact workflow progress", progress));
      }
      if (latestProposal?.result?.unresolved?.length) {
        sections.push(panel("Unresolved requirements", list(latestProposal.result.unresolved)));
      }
      if (snapshot.jobs[0]?.error) sections.push(panel("Operation needs attention", element("p", snapshot.jobs[0].error)));
      if (!current) sections.push(panel("Plan an artifact workflow", proposal(snapshot)));
      if (snapshot.draft) {
        const draft = snapshot.draft;
        const diagram = compiledWorkflowDiagram({operations: draft.operations, evidence_mode: "local"});
        const review = panel("Compiled artifact workflow", element("p", draft.objective));
        if (diagram) review.append(diagram);
        review.append(disclosure("Bindings and scientific configuration", code(draft.workflow)));
        if (draft.blocking.length) review.append(list(draft.blocking));
        if ((draft.digest !== snapshot.active?.digest || snapshot.active?.pilot) && !current && !draft.blocking.length) {
          review.append(approval(draft));
        }
        sections.push(review);
      }
      if (snapshot.active && !current) sections.push(launch(snapshot.active, snapshot.supported_formats));
      const runs = snapshot.jobs.filter((job) => job.kind === "artifact-run" && job.state === "finished");
      if (runs.length) {
        const picker = select("Saved artifact run", runs.map((job) => [job.id, `${job.updated_at.slice(0, 19).replace("T", " ")} · ${label(job.result.state)}`]));
        picker.input.value = runs.some((job) => job.id === selectedRun) ? selectedRun : runs[0].id;
        picker.input.onchange = () => { selectedRun = picker.input.value; load(); };
        sections.push(panel("Saved artifact runs", picker.wrapper));
        const visibleRun = picker.input.value;
        const result = await api(base + "/runs/" + encodeURIComponent(visibleRun));
        sections.push(inspect(visibleRun, result));
      }
      if (revision !== generation || !view.isConnected) return;
      view.replaceChildren(...sections);
      if (current && !view.hidden) timer = setTimeout(load, 600);
    } catch (error) {
      if (revision === generation && view.isConnected) view.replaceChildren(panel("Artifacts", element("p", error.message)));
    }
  }

  return {view, load};
}
