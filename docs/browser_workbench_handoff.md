# Browser workbench handoff

HIKARI's original Streamlit collection page in `src/hikari/workbench/app_pages/collection.py` calls the scientific workflow synchronously inside a spinner. The loopback browser workbench in `src/hikari/workbench/browser/` implements the upload-first experience and a library for reopening saved projects. The [operator runbook](operator_runbook.md) covers the default launcher and the legacy Streamlit option. Follow the [Handheld Futurism package](../design/handheld-futurism/README.md) for the interface and the [HIKARI identity](project_identity.md) for the project branding.

## OASIS implementation reference

The following paths are relative to an authorized OASIS checkout. They describe the browser behavior and server boundaries to use as a reference.

| OASIS source | Pattern to adapt |
| --- | --- |
| `src/pdt_observer/app_ui.py`, `static/app.css`, and `static/app.js` under `src/pdt_observer/` | The Starlette app serves an HTML shell with separate CSS and JavaScript assets. The stylesheet owns layout, breakpoints, and reduced motion. JavaScript tracks the active workspace and selected run and updates individual panels through JSON requests. |
| `src/pdt_observer/app.py`, `app_routes_harvest.py`, `jobs.py`, and `app_runtime.py` | `POST /api/harvest/run` can queue a background job, persist its record, and return its ID and initial state immediately. `GET /api/runs/{run_id}/status` can report the saved job before the run manifest exists. OASIS keeps active task and subprocess handles in memory and reads job records separately. |
| `src/pdt_observer/static/app.js` | `startPolling` checks immediately and then every 1.5 seconds. `pollCurrentRun` refreshes status, log, dialogue, and workflow detail for the selected run, enables actions according to run state, and stops on completion. The review table refreshes when a review stage finishes. |
| `src/pdt_observer/app_routes_qaqc.py`, `app_routes_geometry.py`, `app_routes_samples.py`, `app_routes_exports.py`, and `tabular.py` | Results have dedicated review screens. The table supports row-level inspection, Geometry Studio lets reviewers inspect and correct location evidence, and sample approval and export are explicit actions. Adapt the evidence and review interactions to the active HIKARI project package. |

## HIKARI integration

- Use a small, loopback-first Starlette app with separate browser assets as the starting point. A run-start request should return a stable ID quickly, and status, activity, and results should be readable independently. Reopen the same run after a browser refresh. Scope each poll to the selected run, allow only one in flight, and stop on terminal status. Surface recoverable failures and use the existing resume paths where applicable.
- Put server-side orchestration behind the existing contracts. `ResearchApplication` in `src/hikari/application/services.py` owns local and discovery execution, resume, review, and export. For repeated discovery, use `CollectionCoordinator` and `CollectionStore` in `src/hikari/collection/`. Read existing workflow state through `WorkflowStore` in `src/hikari/workflow/` and observations and evidence through `ScientificRepository` in `src/hikari/persistence/repository.py`. Keep any new job bookkeeping distinct from scientific workflow state. Preserve budget and resume semantics and prevent duplicate launches for the same run.
- Take review labels and field definitions from the project package where available. Show the original source, quoted excerpt, citation, and validation flags alongside the proposed value. Record the reviewer and rationale through the existing review service. Keep package approval, external provider permissions, and export eligibility under the existing server-side checks. See the [operator runbook](operator_runbook.md) and [project-package contract](project_package_contract.md).

## Browser verification

Inject a synthetic provider on the Codex web route to exercise the browser without external requests. Select an approved workflow, authorize search, and confirm the run starts without uploads. Observe search and extraction progress, reload the run, and open an observation for scientific review. Check the view at desktop and narrow widths and verify that a version approved only for local or replay use cannot launch a web run.

## Upload-first onboarding

The drop zone accepts paired historical JSON/CSV examples, downstream requirements, and
supporting materials. Filename matches suggest demonstration pairs and ambiguous files require
a role selection. **Build my workflow** saves the draft and makes the project available in **Load project**.
The open project exposes the proposed workflow, clarification or revision, approval, task
inputs derived from the active package, run history, and evidence-backed review. Previous
workflow versions and research records retain their immutable identifiers.

The guided workspace follows OASIS's single launch action and transition into progress.
It opens on the next decision, with chat alongside the current proposal and graph.
**Workflow details** holds the material inventory, example coverage, output mappings,
planning, readiness, and approval controls. **Prepare proposal** checks feasibility
and builds the draft. **Approve and run** authorizes web discovery for one reviewed
case and opens the Workflows tab. The task stays in analyst review until the
observations are reviewed.

## Run review layout

Use the top-level **Workflows** tab to select an approved workflow and configure a run.
HIKARI discovers evidence through authorized web search. Projects can still use
historical examples and supporting material to teach HIKARI the work during intake.
Older approvals for supplied evidence or replay remain inspectable and require a
reviewed web search plan to launch in this tab.
The progress diagram begins with a compile-only preview and then shows dependencies
and activity from the saved scientific run. Acquisition is shown as a separate preparation
step. Multi-round collections show the current round. The latest run for the selected
approved version is restored after refresh, with a link to scientific review when ready.

Open projects still have separate Workflow and Runs views. Runs keeps the historical package version
and run status visible above the operation rail, observation table, and evidence inspector.
The inspector sits beside the table on wide screens and below it on narrow screens. The
browser restores the selected run and observation within the current project and workflow.
