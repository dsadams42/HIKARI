# Browser workbench handoff

HIKARI currently serves its operator interface through Streamlit. The collection page in `src/hikari/workbench/app_pages/collection.py` calls the scientific workflow synchronously inside a spinner. The next interface should keep the browser responsive while work runs and make it easy to move from a run to a specific observation, its evidence, and a review decision. Use the [HIKARI identity](project_identity.md) for the visual design.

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

## First delivery

Use a synthetic replay or local-evidence run. Select a project package and start the run, observe progress, reload and reopen the same run, inspect and review one observation against its source, then export the reviewed result through the existing service. Check this flow at desktop and narrow widths and exercise an interrupted run or failed status request. Once that path works, add a package review screen that shows learned rules, unresolved questions, candidate versions, and approval status from the existing adaptation and package lifecycle records.
