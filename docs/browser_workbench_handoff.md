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

The guided workspace starts with a project name, a starting objective, and an
optional learning-material upload. **Start conversation** saves a local draft
and opens **Chat**. HIKARI acknowledges the upload
and describes the example pairs and context files suggested by local filenames
and roles. **Review file selection** opens **Learning materials**, where the
scientist can change the selection.
**Assess these materials** in chat authorizes Codex to receive the task context
and bounded previews of the selected files.
After an assessment, adding more files opens Chat with a selection for the new
uploads. A request to re-review brings back that selection. **Authorize and
assess selected files** makes the checked files eligible and starts assessment
using the existing consent and revision checks.

After assessment, chat describes what the files show and how the historical
work may have been done, and asks for feedback. If the examples cite public
URLs, Chat offers **Authorize source review** and then **Authorize evidence
linking** once excerpts are available. The scientist can skip either step.
Chat gives the number of required scientific questions and asks them one at
a time. An attachment request
appears with the question it helps answer. When Chat proposes a scientific answer
or scope decision, edit the text if needed and select **Confirm answer** or
**Confirm exclusion** to save it. Chat displays the exact saved decision.
**Working understanding** keeps the current
objective, file-linked observations, and open points visible. The scientist
can refine the objective in chat and save the proposed wording.
The workflow graph and the single launch action follow that discussion.
**Learning materials** holds file corrections, example coverage, and intake
settings. **Output fields** holds the proposed columns and historical mappings.
**Workflow** holds the plan, readiness, approval, runs, and artifacts.
After a guided build, **Episode preparation report** in Learning materials
shows the prepared pairs, declared authority, supervision coverage and
outstanding data issues. **Learning and candidate review** in Workflow
shows saved build dispositions, including stopped builds, and any candidate
families, development summaries, cost, disagreements and proposed probes.
The disclosures let the scientist choose a build from the current workflow.
After the evidence route is set, **Prepare pilot proposal** checks feasibility
and builds the proposed workflow in Chat. If the check blocks preparation,
Chat shows the findings and asks the next required scientific question. It
keeps the result visible until the intake changes or the scientist requests
a specific plan revision. The pilot card shows one case, the compiled graph,
an illustrative result, and the target for reviewed rows.
**Check drafts against development cases** accepts a frozen development
suite and evidence corpus with either fixed local inputs or replay discovery
through the reviewed route. It defaults to a single lineage. A scientist can
compare two or three predefined or task-conditioned families under the same
development cases. Expected answers remain in the evaluator. Candidate
comparison uses the frozen inputs and requires public methods search to be off.
When Chat proposes a change to the scientific steps, it shows a checked graph.
**Use revised plan** updates the plan and makes the earlier draft stale.
The scientist can then prepare a revised draft for approval.
**Approve and run pilot** authorizes one web discovery round. Chat reports the
results and provides access to the observation and citation reviewer.
**Retry pilot** repeats the selected case. **Save workflow for reuse** completes
review and promotes the pilot package for supervised reuse after at least one
complete, cited row is verified. The scientist may accept a verified shortfall.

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

Within a guided project, **Workflow** opens the plan and approval view, **Runs**,
and **Artifacts**. Runs keeps the historical package version
and run status visible above the operation rail, observation table, and evidence inspector.
The inspector sits beside the table on wide screens and below it on narrow screens. The
browser restores the selected run and observation within the current project and workflow.

## Composed scientific products

1. Prepare the project’s observation draft through the scientific workflow.
2. In **Review and approve**, open **Artifact workflows** and select **Use this project’s observation draft**. Enter
   the scientific objective for the products and name their expected artifact
   types. To inspect a historical multi-product example, choose an episode folder
   in **Historical episode**. The view profiles the folder locally. Review the
   schemas and declared relationships and authorize their use separately when
   requesting a proposal. See the [folder contract](multi_product_episode_contract.md).
3. Review the compiled workflow, named observation dataset views, bindings,
   and any missing scientific requirements. Approve when these describe the
   intended pilot.
4. For a workflow approved for supplied evidence, upload the source documents
   and provide any required task parameters. After execution, inspect the
   intermediate rows, excluded outcomes, observation evidence and lineage, and
   the generated artifacts. Review the source observations before accepting the
   deliverables. Download becomes available after the review and release checks.

A draft that requires discovery or a nonlocal evidence policy needs the
corresponding authorized scientific launch. The local Artifacts window accepts
one supplied evidence batch. Its historical upload stages one inspected episode
at a time.

For reproducible CLI execution of a composed local package, use `hikari
artifacts preview` and `hikari artifacts approve` with the intended task and
graph digest. Start the approved package with `hikari run-local` and the
source documents in the same lifecycle workspace. Use `hikari review` for the
observations and `hikari artifacts status`, `review`, and `export` for the
deliverables. For a frozen source corpus, include `--fixed-evidence` when
previewing and approving and pass the preparer’s `--fixed-evidence-manifest`
at launch. Machine-readable fields and reproduction commands are in the
[Phase V assessment](phase_v_composition_assessment.md).
