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

  function historicalEpisode(preview) {
    const form = element("form", "", {className: "form"});
    const folder = field("Episode folder", {type: "file", multiple: true, required: true,
      help: "Choose one folder containing input.json, products.json, and the declared product files."});
    folder.input.setAttribute("webkitdirectory", "");
    form.append(folder.wrapper, begin("Inspect historical episode"));
    submit(form, async () => {
      const files = Array.from(folder.input.files);
      const root = files[0].webkitRelativePath.split("/")[0];
      const paths = files.map((file) => file.webkitRelativePath.slice(root.length + 1));
      const upload = new FormData();
      upload.append("metadata", JSON.stringify({paths}));
      for (const file of files) upload.append("files", file, file.name);
      await api(base + "/historical-episode", upload);
      await load();
    });
    const section = panel("Historical episode", form);
    if (!preview) return section;

    section.append(element("p", `${preview.products.length} products · ${preview.record_count} nested records · ${label(preview.authority)} · ${label(preview.reference_semantics)} reference`));
    for (const product of preview.products) {
      const fields = product.columns.map(({name, type}) => `${name} · ${label(type)}`);
      const details = [];
      if (product.primary_key.length) details.push(element("p", "Primary key " + product.primary_key.join(", ")));
      if (product.geometry_types.length) details.push(element("p", "Geometry " + product.geometry_types.join(", ")));
      if (fields.length) details.push(list(fields));
      section.append(disclosure(`${product.name} · ${label(product.kind)}`, ...details));
    }
    if (preview.relationships.length) {
      section.append(disclosure("Declared relationships", list(preview.relationships.map((link) => {
        const source = link.source_keys.length ? `${link.source} (${link.source_keys.join(", ")})` : link.source;
        const target = link.target_keys.length ? `${link.target} (${link.target_keys.join(", ")})` : link.target;
        return `${source} → ${target} · ${label(link.kind)}${link.cardinality ? " · " + label(link.cardinality) : ""}`;
      }))));
    }
    if (!preview.can_include) {
      section.append(element("p", "This episode can be inspected locally. Its profile is outside the formulation transfer limits."));
    }
    return section;
  }

  function proposal(snapshot) {
    const form = element("form", "", {className: "form"});
    const objective = field("Scientific objective", {tag: "textarea", rows: 3, required: true, maxLength: 1600,
      help: "Describe the intended result using scientific concepts and input names. Supply the actual files when running the workflow."});
    const inputs = portEditor("Input", snapshot.input_types, 20);
    const composition = snapshot.observation_candidate_available && check("Use this project's observation draft");
    const outputs = portEditor("Deliverable", snapshot.output_types, 24);
    const transfer = check("I authorize Codex to process this objective and the selected artifact types.");
    const history = composition && snapshot.historical_episode?.can_include &&
      check("I authorize Codex to use the inspected historical product schemas and declared relationships.");
    form.append(objective.wrapper);
    if (composition) {
      composition.input.required = false;
      composition.input.onchange = () => {
        inputs.group.hidden = inputs.group.disabled = composition.input.checked;
        if (history) {
          history.wrapper.hidden = !composition.input.checked;
          if (!composition.input.checked) history.input.checked = false;
        }
        transfer.wrapper.lastChild.textContent = composition.input.checked
          ? "I authorize Codex to process this objective, the observation schema, and the selected artifact types."
          : "I authorize Codex to process this objective and the selected artifact types.";
      };
      form.append(composition.wrapper);
    }
    form.append(inputs.group, outputs.group, transfer.wrapper);
    if (history) {
      history.input.required = false;
      history.wrapper.hidden = true;
      form.append(history.wrapper);
    }
    form.append(begin("Propose artifact workflow"));
    submit(form, async () => {
      const composed = Boolean(composition && composition.input.checked);
      await api(base + "/propose", {
        request_id: crypto.randomUUID(), objective: objective.input.value,
        inputs: composed ? {} : inputs.values(), deliverables: outputs.values(),
        authorized: transfer.input.checked, compose_observations: composed,
        ...(composed && history?.input.checked ? {
          historical_episode_id: snapshot.historical_episode.id, historical_products_authorized: true,
        } : {}),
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
      section.append(element("p", "Run this workflow through its approved scientific evidence route with an authorized acquisition provider."));
      return section;
    }
    const form = element("form", "", {className: "form"});
    const composed = Boolean(active.observation_handoff);
    const source = composed && field("Source evidence", {type: "file", accept: formats.join(","), multiple: true, required: true});
    const parameters = composed && active.required_parameters.length && field("Task parameters (JSON)", {
      tag: "textarea", rows: 3, required: true, maxLength: 16000,
      help: "Required fields: " + active.required_parameters.join(", "),
    });
    if (source) form.append(source.wrapper);
    if (parameters) form.append(parameters.wrapper);
    const fields = (composed ? [] : Object.entries(active.workflow.inputs)).map(([name, type]) => {
      const accept = type === "geographic_dataset" ? ".geojson,.json" :
        ["scientific_dataset", "source_document"].includes(type) ? formats.join(",") :
          ["data_dictionary", "scientific_document"].includes(type) ? ".txt,.md" :
            type === "raster_dataset" ? ".asc" : type === "coverage_summary" ? ".csv,.json" : ".json";
      const help = type === "reviewed_observations" ? "Supply the JSON reference to a completed reviewed run in this workspace." : undefined;
      const input = field(`${label(name)} · ${label(type)}`, {type: "file", accept, required: true, help});
      form.append(input.wrapper);
      return [name, input.input];
    });
    const transfer = active.requires_reasoning && check(composed
      ? "I authorize sending bounded excerpts of the supplied evidence to Codex for extraction and validation."
      : "I authorize sending bounded context from the supplied artifacts to Codex for the compiled assessment.");
    if (transfer) form.append(transfer.wrapper);
    form.append(begin(composed ? "Run with supplied evidence" : "Run with supplied datasets"));
    submit(form, async () => {
      const data = new FormData();
      data.append("metadata", JSON.stringify({request_id: crypto.randomUUID(), digest: active.digest,
        ...(transfer ? {reasoning_authorized: transfer.input.checked} : {}),
        ...(parameters ? {task_parameters: JSON.parse(parameters.input.value)} : {})}));
      if (source) {
        Array.from(source.input.files).forEach((file, index) => data.append(`source-${index + 1}`, file));
      } else {
        for (const [name, input] of fields) data.append(name, input.files[0]);
      }
      const job = await api(base + "/runs", data);
      selectedRun = job.id;
      await load();
    });
    section.append(form);
    return section;
  }

  function sourceReview(runId, transfer) {
    const counts = Object.entries(transfer.row_counts).map(([name, count]) => `${label(name)} · ${count} rows`);
    const excluded = Object.entries(transfer.omitted_by_disposition)
      .map(([reason, count]) => `${label(reason)} · ${count}`);
    const section = disclosure("Scientific observations and intermediate datasets", list([...counts, ...excluded]));
    if (transfer.excluded_observations?.length) {
      section.append(disclosure("Observations omitted from the datasets", code(transfer.excluded_observations)));
    }
    const reviewIds = transfer.required_review_observation_ids || transfer.observation_ids;
    if (!reviewIds.length) return section;
    const picker = select("Source observation", [
      ["", "Select an observation"], ...reviewIds.map((id) => [id, id]),
    ]);
    const record = element("div", "", {className: "stack", ariaLive: "polite"});
    const route = base.replace(/\/artifacts$/, "") + "/runs/" + encodeURIComponent(runId) + "/observations/";
    picker.input.onchange = async () => {
      const id = picker.input.value;
      record.replaceChildren();
      if (!id) return;
      const url = route + encodeURIComponent(id);
      const render = (detail) => {
        if (picker.input.value !== id) return;
        const {observation, status, evidence, validation, lineage} = detail;
        record.replaceChildren(element("p", `${label(observation.attribute_id)} · ${label(status)}`),
          code({value: observation.value, unit: observation.unit}),
          disclosure("Evidence, validation, and lineage", code({evidence, validation, lineage})));
        if (!["draft", "deferred"].includes(status)) return;
        const form = element("form", "", {className: "form"});
        const actor = field("Reviewer", {required: true, maxLength: 100});
        const rationale = field("Source review rationale", {tag: "textarea", rows: 2, required: true, maxLength: 2000});
        const decision = select("Source review decision", [["accept", "Accept observation"], ["reject", "Reject observation"]]);
        form.append(actor.wrapper, rationale.wrapper, decision.wrapper, begin("Record source review"));
        submit(form, async () => render(await api(url, {
          actor: actor.input.value, rationale: rationale.input.value, action: decision.input.value,
        })));
        record.append(form);
      };
      try { render(await api(url)); }
      catch (error) { if (picker.input.value === id) record.replaceChildren(element("p", error.message)); }
    };
    section.append(picker.wrapper, record);
    return section;
  }

  function inspect(runId, details) {
    const url = base + "/runs/" + encodeURIComponent(runId);
    const run = details.run;
    const section = panel("Artifact run", element("p", label(run.state)),
      disclosure("Operation states", list(run.workflow.operations.map((operation) =>
        `${label(operation.operation_id)} · ${label(run.operations[operation.operation_id].state)}`))));
    if (details.observation_materialization) section.append(sourceReview(runId, details.observation_materialization));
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
      if (!current) {
        sections.push(historicalEpisode(snapshot.historical_episode));
        sections.push(panel("Plan an artifact workflow", proposal(snapshot)));
      }
      if (snapshot.draft) {
        const draft = snapshot.draft;
        const diagram = compiledWorkflowDiagram({operations: draft.operations, evidence_mode: "local"});
        const review = panel("Compiled artifact workflow", element("p", draft.objective));
        if (diagram) review.append(diagram);
        if (draft.observation_handoff) {
          review.append(disclosure("Observation dataset views", code(draft.observation_handoff.datasets)));
        }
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
