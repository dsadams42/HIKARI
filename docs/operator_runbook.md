# HIKARI v0.1 Local Operator Runbook

## Phase IX scientific collection diagnostics

Use the [Phase IX acceptance ledger](phase_ix_acceptance_ledger.json) to
distinguish controlled mechanism checks from preserved actual model executions
and pending scientific review. Reproduce the retained failure audit with
`uv run python scripts/report_phase_ix_diagnostics.py --check`.

For a scoped repeated collection, use `run-collection --terminology TERM` for
the recurring scientific concept. Add `--initial-terminology SEED` for a
reviewed public first-round query. For a fixed task roster, pass
`--reviewed-entity-labels ROSTER.json` with a JSON object mapping every
required entity ID in the approved coverage scope to its public name.
The names guide acquisition. Scientific attribution still comes from evidence
and validation. Archived objectives can use the equivalent
`initial_terminology` and `reviewed_entity_labels` properties.

Use `--provider codex-web-direct-http --authorize-codex-web
--authorize-publisher-http --codex-web-allowed-domain DOMAIN` with an explicitly
authorized package and a fresh collection ID for publisher-byte retrieval.
Set the request, result, byte and reasoning limits explicitly for a scientific
experiment. The same provider route is required at resume. Design and approve
any policy change before execution. Existing provisional web evidence retains
its original fidelity. The [Phase IX study readiness checklist](phase_ix_study_readiness.md)
records evaluation and scientific decision boundaries.

## Scope and safety boundary

This runbook operates the experimental research system on one workstation. It does not provide enterprise identity, remote multi-user access, unattended scientific acceptance, or production deployment. Bind the workbench to localhost. Use only synthetic or explicitly approved material. Codex and live acquisition transfers require separate, visible authorization.

## Reviewed workflow build

In **Describe**, review the objective, materials, and required output fields. **Prepare pilot proposal** runs the researcher, designer, and critic. Open **Public domain and regional research** to supply a public topic, publisher domains, and the output field IDs to check. When location affects discovery, add a country or region, its language code, and optionally known local search terms and the location task parameter. Select the separate public research authorization before submitting. Under **Review and approve → Compiled workflow and requirements**, inspect the methods, regional searches, supporting excerpts, and executable policies. A reviewed complete-row workflow asks for a row target and limits the allowed rounds and requests.

In **Review and approve**, select a node or arrow on the proposed Mermaid graph to open its comment box. The box appears beside the diagram on wider screens and below it on narrow screens. Press **Escape** to close it and return to the selected item. **Comment on the workflow** can request a missing operation. **Steps and connections** offers the same selections as a text list. Send the comment, inspect HIKARI’s reply and any revised plan, then explicitly apply the proposal. Build and approve a new workflow version before using the change in recurring runs. A request for complete-row follow-up can enable the bounded collection requirement. Set the numeric target at run launch.

If repeated follow-up for complete rows is a scientific requirement, select it in **Intake settings**. HIKARI then requires a discovery route and a typed collection policy even if the reviewer misses the requirement.

In **Compiled workflow and requirements**, open **What completes a result**
to check the cited fields and any alternative combinations. If the fields vary
by demonstrated task, inspect the rule for each binding. The example shows
which evidence is kept and what the next search targets. A development replay
shows the searches actually made against that corpus.

For an existing intake session with current feasibility, the equivalent CLI build is as follows.

```powershell
uv run hikari intake --workspace runs/intake build SESSION_ID --project-name "Scientific collection" --output runs/candidate --authorize-external-transfer
```

Use `--methods-replay PATH` for frozen methods research or `--authorize-methods-web` for bounded public methods search. Use both `--design-case CASE.json` and `--design-corpus CORPUS.json` to rehearse drafts on an authorized development corpus. The case supplies terminology, bound task parameters, and an optional expected stopping reason. `--max-design-revisions` accepts 0 through 5 and defaults to 5 revisions after the initial draft. `--single-pass` selects the legacy comparison treatment.

For counterexample-guided induction, open **Check drafts against development cases** when preparing a discovery workflow. Select the labeled cases and a separate replay evidence file. Choose a replay evidence route for a workflow with unresolved provisional pilot assumptions. The fitting runs use replay even when the recurring workflow is intended to use live search. Use a separate set of cases for independent evaluation.

```powershell
uv run hikari intake --workspace runs/intake build SESSION_ID --project-name "Scientific collection" --output runs/fitted-candidate --authorize-external-transfer --development-suite CASES.json --development-replay CORPUS.json
```

Use `partition: "development"` and one to three cases. Each case supplies task parameters, search terminology, a row target of at most three, and optional acceptable stops. Each expected entity and field has either an exact value, unit if applicable, and one or more source URI and quote pairs, or an abstention tied to evidence the draft must inspect. Keep reference labels in the cases file and place original sources in the replay corpus. Authorized excerpts and task inputs may reach Codex. The critic and designer receive failure categories and a diagnosis, while expected answers stay in the local scorer. See the [synthetic cases](../benchmarks/synthetic/reviewed_induction/station-development-suite.json).

Open **Compiled workflow and requirements** to see each draft's development results. CLI builds write the equivalent summary to `induction-review.json`, input fingerprints to `development-inputs.json`, and observed values, citations, and acquisition details to `development-N/case-M/evaluation.json`. Intermediate `candidate-attempt-N.json` files are diagnostic snapshots. Use `project-package.json` for the normal scientist approval process. A draft must pass all supplied cases before it can clear the development gate. Re-select the files when retrying a checked draft in the workbench.

Use `--research-scope SCOPE.json` with either research provider option to add a task-specific public scope. It accepts `topic`, `target_fields`, `publisher_domains`, and optional `localities` with `place`, `language`, and `search_terms`. For a reusable geographic workflow, set `task_parameter` to the bound input path such as `country`. An unresearched place is a preflight failure. To add a place within the approved scientific scope, use the same intake session, supply the new scope, and add `--refresh-research-from` with the approved CLI build directory containing the package and ledger. Write to a fresh output directory. The refresh uses the prior scientific method, and the existing approval remains selected until the new candidate is approved. Regional refresh is currently a CLI operation.

Review `induction-review.json` and `candidate-workflow-review.json`. For CLI approval, supply the latter's `digest` and record the scientist's name and rationale.

```powershell
uv run hikari intake --workspace runs/intake approve --package runs/candidate/project-package.json --actor "Scientist" --rationale "Reviewed the method and compiled policy" --workflow-review-digest REVIEW_DIGEST --pilot
```

## Inventory audit and coverage-driven research

Use a normal supervised project run when starting from source documents and creating new
records. To audit an existing inventory, run that same workflow against independent
supporting documents for the entities and fields under review. Review the resulting
observations, then compare them with the original inventory sample:

```powershell
uv run hikari inventory audit --input inventory.csv --policy audit-policy.json --workspace runs/project --run-id reference-run --output audit.json
```

`audit-policy.json` can map identifiers and specify field comparison rules:

```json
{
  "record_id_field": "inventory_id",
  "entity_to_record": {"workflow-entity-a": "A"},
  "fields": [
    {"field": "reported_height_m", "observation_attribute": "height", "comparison": "numeric", "unit": "m", "tolerance": 0.5}
  ]
}
```

Without a mapping, the inventory identifier must equal the workflow entity identifier.
Numeric comparisons require the stored reference unit to equal the policy unit. Omit
`unit` for unitless values. `exact` retains type, and `normalized_text` compares case
and whitespace insensitively. An optional `row_schema` runs separate JSON Schema
checks on the original rows. CSV values retain their string types and leading zeros.
The report distinguishes confirmed, contradicted, insufficient-evidence, and
unchecked fields. It includes citations and suggested values for clear discrepancies.
The input remains untouched. A source with bytes identical to the baseline cannot
support its own audit. Verify scientific independence of other sources during review.

For gap-directed research, use your approved query engine to export one eligible and
labeled count per area and attribute. For example:

```csv
dataset_version,area_id,area_label,attribute,total_eligible,labeled,target_coverage
inventory-v1,north,North District,wall material,1000,200,0.8
```

```powershell
uv run hikari inventory plan --coverage coverage.csv --limit 5 --output coverage-plan.json
uv run hikari inventory brief --plan coverage-plan.json --replay-corpus replay.json --workspace runs/coverage --output acquisition-brief.json
```

The plan ranks by how many eligible records still need labels to meet the target.
`--gap-id` selects a specific gap. Without it, the brief researches the highest-ranked
gap. Both commands accept bounded UTF-8 CSV or JSON-array table inputs where a table
is required. Use a new filename for every output. A minimal replay fixture is:

```json
{
  "searches": {
    "wall material North District official report": [
      {"uri": "https://publisher.example/survey", "title": "North District wall material survey"}
    ]
  },
  "documents": {
    "https://publisher.example/survey": {
      "media_type": "text/plain",
      "content": "Each survey record reports observed wall material."
    }
  }
}
```

For authorized public search, replace `--replay-corpus replay.json` with
`--codex-web --authorize-external-transfer --allowed-domain publisher.example`,
using a real approved public publisher instead of the synthetic hostname. Only use
public area and attribute names. A brief allows up to three search calls, three source
retrieval calls and 2 MiB of returned content. Codex web excerpts are model-mediated
and need verification against the publisher. The brief reuses the provider and marks
the artifact's fidelity and the provenance archive.

To attach existing research, optionally add `--source-export source.json`,
`--holdings holdings.json`, and `--probe-output probe.json`. The source input accepts a
registry array or a single source with evidence. These are the JSON shapes used by
GBI's `gbi source export DEST --job JOB`, `gbi source show SOURCE_ID`, and
`gbi source probe PUBLIC_URL`. Use approved public-safe exports. Holdings use the
existing version-1 catalog, and `exclude_rediscovery` blocks listed URLs before retrieval.
Known download URLs are carried as access leads, with imported HEAD metadata when
the report confirms the exact endpoint. Probe history cannot approve a download or
verify current data content. The brief preserves retrieved documentation, relevant
excerpts, source identifiers, and access details for follow-up review.

These are CLI operations. Use a bounded sample for audits and an aggregate export for
coverage work across a large inventory. Direct S3 queries, spatial joining of acquired
data to the inventory, and orchestrated bulk acquisition require separate integration.

## Guided scientific intake

Open **New project**, name the project and describe what you need to produce or
decide. Add downstream use and context if you know them. Optional uploads can be
historical pairs, a baseline, a template, evidence or another scientific role.
Use **Start conversation** to save the intake locally. Open the workflow and
authorize **Assess scientific intent** when ready to submit its approved
scientific description and resource excerpts to Codex.

The intake conversation shows HIKARI's findings and how many required questions
remain. Choose a suggested interpretation, send your own decision, or explain
why a question falls outside the task. Use **Edit answer** to correct a saved
decision and **Reassess my answers** to authorize review of the changes. Attach a
requested file from the conversation. Use an aggregate or sample when it
satisfies the request. Isolated reference files stay out of reasoning. An
unclassified or local-only resource needs classification and transfer approval
before model use. Reassess when new information changes the task.

Use **Explore evidence availability** with a separately authorized public query
if exploratory search is enabled in Intake settings. Captures enter the intake
as local-only exploratory resources. Review and explicitly authorize selected
excerpts before another model call. Use the CLI for replay exploration.

Choose **Plan web search** and then prepare the workflow after intent assessment. The proposed
workflow diagram shows dependencies with arrows and labels each step by who or
what performs it. Review the written step details for required inputs, outputs,
and operator commands. Semantic AI review, when enabled, uses a fresh reasoning
request that may use the extraction model. Scientist review is a separate step
when the proposal includes it. Resolve blocking findings or follow the listed
operator handoff.
Select **Build my workflow** when the check supports a compiled pilot. Changes
to intent, resources, or shared conventions require a fresh check.
Review the candidate and any new scientific blockers from formulation. For a
reviewed discovery pilot, open the proposal in Chat to select the counting unit,
target, round limit, and total search and retrieval allowance before approval.
Use **Approve recurring runs** to approve a suitable package for repeated
supervised web runs. Workflows that were reviewed for supplied evidence or replay
need a new web search plan and approval to launch in the browser.
Existing evidence and review views
show draft output and support correction, acceptance, and export. Add another
workflow from **Workflows** to maintain separate versions under the same project.
Set shared conventions in the same panel and explicitly adopt a new version
before rebuilding an existing workflow.

### CLI guided intake

Save a minimal `intent.json` such as:

```json
{
  "project_id": "stations",
  "workflow_id": "daily-measurements",
  "objective": "Extract explicitly stated daily mean air temperature from local station reports.",
  "downstream_use": "Join reviewed measurements to the station register."
}
```

```powershell
$intake = uv run hikari intake --workspace runs/intake start --intent intent.json | ConvertFrom-Json
$session = $intake.session_id
uv run hikari intake --workspace runs/intake advance $session --authorize-external-transfer
uv run hikari intake --workspace runs/intake show $session
uv run hikari intake --workspace runs/intake history $session
```

Save a response as JSON with `issue_id`, `disposition` and optional `text`,
`actor` and `resource_id`. A `confirm` or `correct` response records a scientific
decision. An `answer` provides context for interpretation. To attach a file,
provide a metadata JSON with `name`, `roles` and `transfer_allowed`. Historical
files use `historical_input` and `historical_output` with the same `pair` name.

```powershell
uv run hikari intake --workspace runs/intake respond $session --metadata response.json
uv run hikari intake --workspace runs/intake attach $session --metadata resource.json --file source.txt
uv run hikari intake --workspace runs/intake advance $session --authorize-external-transfer
uv run hikari intake --workspace runs/intake feasibility $session --authorize-external-transfer
uv run hikari intake --workspace runs/intake brief $session
uv run hikari intake --workspace runs/intake build $session --project-name Stations --output runs/candidate --authorize-external-transfer
uv run hikari intake --workspace runs/stations/daily-measurements approve --package runs/candidate/project-package.json --actor scientist --rationale 'Reviewed scientific scope and evidence requirements'
```

Use a fresh output directory for a build. To record a provisional pilot, add
`--acknowledge-pilot-assumptions` to the build and `--pilot` to approval and
`run-local`. For CLI recurring runs, use one execution workspace per workflow.
The task JSON uses the exact approved package objective with the declared
task parameters. For interrupted intake use `recover`; the interrupted call
still counts toward the budget. For replay exploration use:

```powershell
uv run hikari intake --workspace runs/intake explore $session --query 'public station reports' --replay-corpus replay.json
```

### Operator deliverables

The boundaries and feasibility tools are separately callable. The browser and
compiler expose packages requiring these operations as capability gaps.

```powershell
uv run hikari inventory boundaries --baseline old.geojson --candidate new.geojson --policy comparison.json --output boundary-report.json
uv run hikari inventory feasibility --policy prerequisites.json --evidence dated-claims.json --output feasibility-report.json
```

Boundary policy names baseline/candidate releases and the stable ID property,
with optional name, parent, level, dates and candidate-to-baseline field mappings.
The report preserves both input hashes and contains a staged GeoJSON layer,
candidate many-to-many correspondence and issues. Feasibility policy describes
the publication cutoff, observation window, areas, required quantities and units,
and optional methods. Evidence holds dated source claims and dataset metadata.
Add `--workspace` to cross-check citations in an existing scientific store.
An insufficient finding is a supported report outcome.

## 1. Install and verify

### Guided startup

For normal local operation, open the repository folder and double-click:

- `Launch HIKARI.bat` on Windows.
- `Launch HIKARI.command` on macOS.

The launcher displays every prerequisite action. If `uv` is missing, it downloads and runs
Astral's official platform installer. If Codex CLI is missing, it downloads and runs OpenAI's
official platform installer. It then verifies `codex login status`; an unauthenticated user is
sent through the interactive `codex login` flow. Existing Codex installations are not changed
silently: the launcher displays the version and asks before running `codex update`.

After authentication, the launcher synchronizes Python 3.12 dependencies, starts the browser
workbench at `http://127.0.0.1:8501`, and opens the default browser. A repeat launch
reopens the workbench when the configured port is already serving the same workspace.
Use **Quit HIKARI** in
the browser header to stop the server and interrupt active jobs. Quitting releases the
workspace lock for the next launch and closes the tab when the browser permits it. You can
also stop the server from the launcher terminal. Authorize any external transfer of scientific
materials within the workbench for each operation.

### Upload-first browser workbench

1. Open **New project** and name the project. Start with a research objective, past
   examples, or both. Drop files or folders, or use the browse controls. HIKARI
   suggests pairs for canonical `input.json`/`output.csv` files and unambiguous
   matching filenames. **Clear all files** empties the upload selection.
   Attach up to 480 files, each up to 8 MiB.
2. **Start conversation** saves a local draft and opens **Describe**. **Review file
   selection** opens **Review materials** with the suggested example pairs and
   context files. Use
   **Change selection** to inspect the filenames and choose which pairs or context
   files to include. **Assess these materials** in chat authorizes sending their
   bounded previews and task context to Codex. **Review all files and settings**
   opens the complete inventory and file controls. Development, holdout, and
   operational files stay in their separate access categories.
   After an assessment, **Add files** brings the new files into a Chat review.
   You can also ask HIKARI to re-review the uploads. Check the files you want
   included and select **Authorize and assess selected files**.
3. Discuss what the files show and correct HIKARI’s interpretation in chat.
   If assessment fails, chat explains the failure and offers **Retry assessment**
   when the intake has calls remaining. The selected files stay saved.
   After your first reply, HIKARI gives the number of required questions and
   asks them one at a time. Look under the current question’s answer options
   for any supporting attachment request. Ask HIKARI to revise
   the objective and select **Use this objective** when the wording is right.
   **Review materials** shows example coverage. **Confirm output fields** holds column
   mappings. **Review and approve** shows the evidence route, readiness, and approval.
   Use the conversation to request changes.
   Once the evidence route is set, **Prepare pilot proposal** uses the proposed
   or confirmed fields to check feasibility and build the draft in Chat.
   Use **Output fields** to edit mappings before preparing the proposal.
   If preparation stops, Chat shows what needs to change. Answer the next
   scientific question in Chat. When a plan step is the remaining issue, use
   **Suggest a change to the plan** to request a specific revision.
   When Chat proposes updated steps, inspect the revised graph and choose
   **Use revised plan**. Prepare the new draft before approving it.
4. In Chat, review the test case, compiled graph, illustrative output, counting
   unit, and success target. **Approve and run pilot** authorizes the selected
   route within the displayed round, acquisition, and reasoning limits. A replay
   pilot takes an authorized replay corpus. Choose complete rows per entity or
   distinct cited observations. HIKARI checks coverage after each round and may
   search again for missing evidence. Use **Review results and citations** to
   inspect each round. Chat reports the stopping reason and remaining gaps.
   **Save workflow for reuse** requires reviewed, accepted evidence and the
   approved coverage policy. A scientist may explicitly save a numerical shortfall.
   Open the ribbon’s **Workflows** to run an approved version, follow its highlighted execution graph, and open **Run history and results** for review and export.

Use **Load project** to open projects that have a saved workflow draft or approved
workflow. The library opens the most recently saved workflow for each project.
Use **Archive** to move an entry to **Archived only**, where you can restore it.
An unfinished intake can be reopened from its original browser address.

To start the browser workbench manually, run
`uv run python -m hikari.workbench.browser.server --port 8501`. Add `--no-browser` for terminal
startup. Existing Streamlit projects and specialist pages remain available via the legacy
launcher option below. The new browser workbench stores its own project metadata alongside the
existing local project workspace. You can recover a saved scientific workflow through **Run
history** when it has a resumable state. If interruption happened before it was saved, start
another run. Collection-level recovery remains available through the CLI.

If macOS blocks the downloaded repository script, open **System Settings → Privacy & Security**
and approve the local script, or run `chmod +x "Launch HIKARI.command"` once. The macOS launcher
is implemented and statically checked but has not yet been executed in the current Windows-only
verification environment.

### Artifact workflows

In the browser, open a project and choose **Artifacts**. Describe the intended outcome, declare which resources you can supply, and select the expected deliverables. Review the brief and authorize bounded Codex processing when proposing a graph. Review the compiled operations, inputs, output bindings, and any capability gaps before approving a bounded pilot or recurring scientific use. Assign authorized files to the declared ports, run the workflow, and inspect its intermediate and terminal artifacts. Record a scientific decision and rationale before exporting accepted deliverables. Workbench execution currently supports local files and separately authorized reasoning. Use the CLI for replay acquisition.

The commands below run the synthetic coverage example from the recorded Codex rehearsal. Run from the repository root in PowerShell, using a fresh workspace for each repetition. The example needs no live provider or backend authorization.

```powershell
$example = 'examples/artifact-workflows/coverage'
$workspace = Join-Path 'runs' ('artifact-coverage-' + [guid]::NewGuid().ToString('N'))
$preview = uv run hikari artifacts preview --package "$example/package.json" --task "$example/task.json" | ConvertFrom-Json
$preview.operations | ConvertTo-Json -Depth 20
uv run hikari artifacts approve --workspace $workspace --package "$example/package.json" --task "$example/task.json" --graph-digest $preview.graph_digest --actor operator --rationale 'Reviewed the fictional coverage ranking graph.'
uv run hikari artifacts run --workspace $workspace --run-id garden --package "$example/package.json" --task "$example/task.json" --input "coverage_counts=$example/counts.csv" --max-operations 1
uv run hikari artifacts status --workspace $workspace --run-id garden
uv run hikari artifacts resume --workspace $workspace --run-id garden
uv run hikari artifacts status --workspace $workspace --run-id garden
uv run hikari artifacts review --workspace $workspace --run-id garden --accept --actor operator --rationale 'Checked the ranked gaps against the fictional counts.'
uv run hikari artifacts export --workspace $workspace --run-id garden --deliverable ranked_for_review --destination "$workspace/reviewed-coverage.json"
```

The example ranks Pollen West, Fern Yard, Orchid House, and Moss Bed. Add `--pilot` to preview, approve and run when establishing a bounded pilot. For a replay workflow, supply `--replay-corpus PATH --max-acquisition-requests N` on both launch and resume while acquisition remains pending. For a reasoning-enabled workflow, grant `--authorize-external-transfer` separately where the bounded task context can be shared and set `--max-reasoning-calls` on launch. `--reject` records a rejection and prevents export. Source datasets remain unchanged.

### Manual setup and verification

From the HIKARI repository root in PowerShell:

```powershell
uv sync --python 3.12 --extra dev
uv run pytest -q
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

Run these commands and use their current output as release evidence. Historical counts in
the completion ledgers identify the exact checkpoint at which they were recorded.

## 2. Start the legacy Streamlit workbench

The numbered legacy instructions below use the Streamlit view for existing projects and
specialist capabilities. Run this command when bypassing the legacy launcher option:

```powershell
uv run streamlit run src/hikari/workbench/app.py `
  --server.address=127.0.0.1 `
  --server.port=8501
```

Open `http://127.0.0.1:8501`. Workbench data defaults to `runs/workbench`. Set a project-scoped alternative before launch when needed:

```powershell
$env:HIKARI_WORKBENCH_ROOT = "C:\approved\hikari-workbench"
```

Do not aim this variable at a holdout-reference directory or an unrelated repository.

### Launcher options

Set these environment variables before opening the launcher when needed:

| Variable | Effect |
| --- | --- |
| `HIKARI_SKIP_CODEX_UPDATE=1` | Do not ask whether to run `codex update`. |
| `HIKARI_SKIP_BROWSER=1` | Start without opening the default browser. |
| `HIKARI_WORKBENCH_PORT=8502` | Bind to another localhost port from 1024 through 65535. |
| `HIKARI_LAUNCHER_DRY_RUN=1` | Print the planned launch without downloads, login, updates, synchronization, browser, or server. |
| `HIKARI_LEGACY_WORKBENCH=1` | Start the previous Streamlit interface for existing projects and specialist views. Its first-run email prompt is disabled. |

An unavailable network may prevent first-time prerequisite installation. If a Codex update fails
but the existing executable still passes its version check, the launcher warns and continues.
Failed installation, authentication, dependency synchronization, or an unusable Codex executable
stops startup rather than opening a partially functional workbench.

## 3. Create and onboard a project

1. Open **Demonstration onboarding** and choose **Learn from examples**, **Start with an objective**, or **Combine both**.
2. Enter a lowercase project identifier using letters, numbers, hyphens, or underscores.
3. Upload one historical JSON task input and its corresponding CSV output.
4. Optionally answer: **Is there anything else you would like HIKARI to know about your project?**
5. Select **Add demonstration pair** and inspect the deterministic profile.
6. Repeat for each paired task. Diversity is more useful than near-duplicate examples.

For objective-driven initialization, answer **What scientific information are you trying
to acquire, and what do you ultimately intend to do with it?** and optionally **Is there
anything else you would like HIKARI to know about your project?** Supporting materials are
treated as untrusted scientific context. Hybrid mode accepts both an objective and paired
examples. All modes converge on the same package and knowledge-ledger contracts.

For demonstration or hybrid modes, the workbench creates paired folders, content hashes,
stable demonstration identifiers, content-addressed artifacts, a collection manifest, and
profiles. It rejects malformed or ambiguous pairs rather than silently ingesting them.

## 4. Begin adaptation

1. Open **Adaptation and packages**.
2. Select the project and confirm its name.
3. Review the transfer statement. Check authorization only for synthetic or approved demonstration summaries.
4. Select **Begin bounded adaptation**. Objective mode performs bounded formulation;
   demonstration mode performs single-pass adaptation; hybrid mode consolidates both.
5. Inspect the generated report, package knowledge, explicit/inferred origins, unresolved requirements, task variables, and capability gaps.

Runtime Codex receives bounded structured requests without native shell, browser, app, plugin, or unrestricted tool access. A generated package is still a candidate; adaptation does not authorize scientific policy.

Objective formulation may produce clarification questions. Resolve decisions that affect
scientific meaning before authoritative use. Conservative provisional policies can support
only a supervised pilot. Reviewed pilot observations can later be exported as paired
demonstrations; unreviewed model output is rejected from that path.

## 5. Approve a package for supervised experimentation

1. In the package library, inspect the selected immutable version and digest.
2. Enter a local reviewer identifier and rationale.
3. Select **Approve and select for supervised experimentation**.

Approval confirms use in a supervised experiment. It does not convert tentative assertions into human-confirmed scientific facts, and all generated observations remain draft.

## 6. Launch a scientific task

In the browser, open **Workflows** and select a previously approved workflow. Configure
the task inputs, review the suggested search terms, and authorize the run. HIKARI uses
Codex web search to find public sources. Historical examples and supporting files
uploaded during intake help define the work.
The diagram highlights the operation in progress and shows when scientific review is
ready. Refreshing the page restores the latest run for the selected approved version.
Select **Review observations** to open the existing review and evidence workspace.

For controlled experiments, the CLI and the legacy **Scientific collection** workspace support:

- **Local** for uploaded text, HTML, CSV, JSON, or text-based PDF evidence.
- **Replay** for a controlled cached discovery corpus.
- **Codex web** for bounded live public search through the locally authenticated Codex CLI. This mode requires its own authorization checkbox and can be constrained to allowed domains.

For local execution:

1. Enter a stable task identifier, objective, and task-parameter JSON object.
2. Upload approved evidence.
3. Authorize Codex transfer when applicable.
4. Select **Launch supervised task**.

For replay discovery, select the synthetic corpus and provide comma-separated terminology and optional preferred source categories. Replay requests are cached and audited; they are never labeled live.

For Codex web discovery, provide terminology, optional allowed domains, explicit Codex-web authorization, acquisition limits, and the separate Codex evidence-transfer authorization. Search results are live. Retrieved content is a provisional citation-backed model representation, not a byte-exact page snapshot, and every resulting observation remains subject to review.

The browser workbench enables local terminology scouting on its authorized Codex-web
route. For CLI collections, use `run-collection --scout-local-terminology`. To inspect
search queries, suggested terms, and screening decisions before retrieval, run this
authorized public search preview with up to two queries.

```text
uv run hikari discover-sources --workspace runs/local-terms-preview --provider codex-web --authorize-codex-web --codex-web-allowed-domain bundesliga.com --scout-local-terminology --terminology stadiums --geography Germany --max-queries 2 --max-acquisition-requests 3 --max-acquisition-results 12
```

The preview writes one JSON result to standard output and skips retrieval. The discovery
service reserves a retrieval request under the configured budget so its selection matches
the integrated workflow's. For a replay preview, use `--provider replay --replay-corpus`
with a corpus file. The optional `terminology_suggestions` mapping supplies suggestions
by seed query. Collection status includes search attempts and suggestions. Standalone
discovery runs in the browser save `execution/runs/<run-id>/discovery.json` in the project
workspace even when every lead is screened out.

### Table-as-Search for recurring collection

Use a package approved for recurring execution with required fields or evidence
alternatives in its coverage objective. In guided **Output fields**, choose **Required**
or **Optional, if available** for each measurement. Build and approve the new workflow
version to use those choices. In the browser Workflows tab, enable **Follow up on
missing required fields (Table-as-Search)** and set the collection
round limit to at least two. Set **Complete rows to collect** to use a quota. A row
contributes once every required field is supported. Optional fields are collected from
available evidence. The run history shows complete rows against the target, any
shortfall and the stop reason, and a research table with evidence status
for each required field. Open the associated acquisition round to inspect and review
the underlying observations.

On the CLI, add `--table-as-search` to `run-collection` and optionally add `--row-quota 25`.
Use `--geography` and `--period`
to keep those terms in scoped follow-up queries, and `--scout-local-terminology` to
enable vocabulary scouting. `collection-status` shows the queries, progress flag, and
table snapshot for each round. Resume a paused run using `resume-collection` and the
original evidence route. The usual provider approvals and cumulative acquisition
limits apply.

```text
uv run hikari collection-status --workspace runs/research --collection-id my-collection
```

If the active package contains a spatial coverage policy, collection status also shows its
policy/version, analysis CRS, covered/provisional/gap counts, compact vector grid, ranked next
cells, exact centroids/bounds, warnings, selected target, and round history. HIKARI chooses only
cells defined by the approved package; source text cannot expand the study boundary. Review the
sampling design before execution. A fully covered grid means only that the declared cell rule
was met—it does not prove statistical representativeness or scientific completeness.

Workflow results distinguish completion, human review, partial completion, blocked operations, terminal failure, and exhausted budgets. A partial result is not a successful task.

## 7. Inspect evidence and review observations

Open **Evidence and review**:

1. Select an observation.
2. Inspect its exact scientific record, cited fragment content and location, source
   metadata, derivation and rule details, validation reports, and reconstructed
   artifact/fragment/operation/package lineage.
3. Choose **Accept**, **Reject**, **Correct**, or **Defer**.
4. Supply a reviewer identifier and scientific rationale.
5. For a correction, enter a valid JSON value and unit. HIKARI creates a separate replacement observation and preserves the original.

Review events are immutable. Terminal decisions cannot be overwritten. A corrected replacement remains draft until separately accepted.

## 8. Export scientific records

Select **Export status-separated records and provenance**. HIKARI writes separate CSV and JSON files for accepted, draft, rejected, corrected, and unresolved records, plus a provenance manifest and export manifest. Accepted records must satisfy the active project output schema.

Never combine reviewed and unreviewed files without retaining their status.

## 9. Run comparative experiments

Open **Experimental workbench** to inspect the synthetic portfolio and run controlled
protocol checks. For actual bounded Codex development experiments from PowerShell:

```powershell
uv run python scripts/run_phase_iv_comparison.py
uv run python scripts/run_phase_iv_objective_comparison.py
```

These commands explicitly authorize transfer of the bundled synthetic material and write
machine-readable results under `runs/phase-iv/`. They are development-agent-authored
synthetic experiments, not independent scientific evaluation. The workbench's controlled
button remains a protocol/plumbing check unless its configured executor is explicitly an
actual reasoning treatment.

The **Acquisition provider comparison** section can run the same approved queries through Codex web and, when separately credentialed and authorized, Firecrawl. It writes independent JSON and Markdown provider metrics and never displays credential values.

Actual treatment executors, evaluator-owned references, and preregistered comparison criteria are required before scientific conclusions.

## 10. Use the Phase IV CLI

Inspect exact arguments before execution:

```powershell
uv run hikari initialize-project --help
uv run hikari run-collection --help
uv run hikari resume-collection --help
uv run hikari collection-status --help
uv run hikari export-pilot-demonstration --help
uv run hikari models --help
uv run hikari translate-test --help
```

`initialize-project` accepts the three onboarding modes. `run-collection` owns persistent
multi-round replay or Codex-web execution; `resume-collection` continues an interrupted or
incomplete run without duplicating prior observations. Pilot export succeeds only after review.

For a fixed-evidence experiment, construct `FrozenEvidenceCorpus.prepare(evidence, preparer=...,
scope=..., declaration=...)` from the exact ordered `EvidenceInput` records used by the
study. Pass it to `ResearchApplication.execute_fixed_evidence` or serialize it to JSON for
`run-local --fixed-evidence-manifest`. Use the same evidence source URIs and metadata when
preparing the manifest and starting the run. HIKARI checks the source-byte and input-metadata
hashes and records the declaration, selected package digest, and task parameters with the run
and export provenance. Local workbench uploads record a local operator declaration when the
operator selects supplied files. The declaration records how evidence entered the workflow.
Existing reasoning-transfer permissions still apply.

Use distinct task and run IDs for separate runs of one approved package. HIKARI assigns internal
observation IDs scoped to the run and retains model-local identifiers for provenance and rule
binding. Use the persisted observation ID shown in the workbench or run output for review and
correction. Guided collection retains the approved scientific objective between rounds. Missing
components change discovery queries, and attempted provider requests are recorded even if the
following workflow cannot start. Compatible observations from earlier rounds of the same
collection can support approved calculations. Conflict flags reopen review while preserving the
earlier evidence and decision. Inspect round queries, state, gaps, and stop reasons with
`collection-status`.

Collection defaults to deterministic follow-up. To allow a bounded Codex planning call for a
consequential gap, pass `--strategy reasoning_assisted` to `run-collection` with the existing
explicit reasoning-transfer authorization. Replay remains available for acquisition. The
selected strategy persists across `resume-collection`.

For guided approval, review the preliminary proposal and the separate compiled workflow. The
workbench requests explicit acknowledgment when they differ materially. CLI users can inspect
`candidate-workflow-review.json` and pass its digest to
`hikari intake --workspace <workspace> approve --workflow-review-digest <digest>` along
with the package, actor, and rationale.

For a package with `coverage_objective.spatial_policy`, the ordinary replay commands are also
the spatial workflow commands. The replay corpus must contain search results whose query terms
can satisfy the initial and follow-up objectives:

```powershell
uv run hikari run-collection `
  --workspace .\runs\spatial-replay `
  --package .\projects\spatial\project-package.json `
  --task .\tasks\spatial-task.json `
  --collection-id spatial-replay-001 `
  --terminology "regional monitoring measurement" `
  --provider replay `
  --replay-corpus .\corpora\spatial-replay.json `
  --authorize-external-transfer `
  --max-rounds 3 `
  --max-rounds-per-call 1 `
  --max-follow-up-objectives 2

uv run hikari collection-status `
  --workspace .\runs\spatial-replay `
  --collection-id spatial-replay-001

uv run hikari resume-collection `
  --workspace .\runs\spatial-replay `
  --collection-id spatial-replay-001 `
  --provider replay `
  --replay-corpus .\corpora\spatial-replay.json `
  --authorize-external-transfer `
  --max-rounds-per-call 2
```

The first command intentionally stops after one round; status exposes the ranked missing cell
and stored next objective; resume continues from that objective. Scientific extraction still
uses Codex and therefore requires explicit external-transfer authorization. In the workbench,
open **Scientific collection**, select an approved spatial package and Replay or Codex web,
launch the bounded run, then inspect **Spatial coverage** and **Ranked spatial targets**. The
map is a report projection, not a GIS editing surface.

### Local multilingual evidence

Install the optional local dependencies without downloading any translation model:

```powershell
uv sync --python 3.12 --extra dev --extra translation
uv run hikari models list --workspace .\runs\workbench
```

The bundled catalog contains the pinned MIT-licensed M2M-100 418M entry. First inspect the
estimated download, temporary, and final storage requirements. Installation is a one-time,
explicitly authorized action; it never occurs during ordinary launch or scientific execution:

```powershell
uv run hikari models plan-install `
  --workspace .\runs\workbench `
  --entry-id m2m100-418m-int8

uv run hikari models install `
  --workspace .\runs\workbench `
  --entry-id m2m100-418m-int8 `
  --authorize-download

uv run hikari models verify --workspace .\runs\workbench
```

`install` fetches an immutable allowlisted snapshot, converts it locally, and activates only a
complete directory. A valid existing model is reused without network access. `register` remains
available for separately reviewed legacy pair-model directories. Scientific execution never
downloads or updates models.

Test a registered route without creating observations:

```powershell
uv run hikari translate-test `
  --workspace .\runs\workbench `
  --source-language es `
  --target-language en `
  --text "La estación informó 12 mg/L."
```

Learned packages containing a language policy automatically enable the local detector and
installed provider for `run-local`. Use the same `--catalog` and optional `--model-store`
arguments for execution and resume. The original source remains authoritative; literal
translations, interpretation records, preservation failures, provider/model digests, and
review requirements remain distinct in provenance.

At runtime HIKARI rechecks the active catalog metadata, managed path, required files, tokenizer
paths, and installed-directory digest before loading a model. Abstained evidence never enters
extraction. Any failed numeric, date, unit, coordinate, URL, identifier, or protected-term check
keeps the derived text review-bound; it cannot silently become an accepted scientific value.

Example bounded Codex-web collection arguments:

```powershell
uv run hikari run-collection `
  --workspace .\runs\approved-live `
  --package .\projects\example\project-package.json `
  --task .\tasks\public-task.json `
  --collection-id public-live-001 `
  --terminology "public land cover dataset" `
  --provider codex-web `
  --codex-web-allowed-domain usgs.gov `
  --authorize-codex-web `
  --authorize-external-transfer `
  --max-acquisition-requests 4 `
  --max-acquisition-results 8
```

For original publisher evidence, select `--provider codex-web-direct-http` and supply
both `--authorize-codex-web` and `--authorize-publisher-http`. Use
`--codex-web-allowed-domain` for each authorized publisher hostname. The direct
HTTP route checks the exact hosts of the selected URL and its redirects. It
honors robots policy and preserves the response bytes within the acquisition
budget. Choose a byte allowance that fits the original document. Search and
retrieval share the same budget and receipt log. A denied or failed direct
retrieval produces a failure receipt. For a composed package, use
`--collection-evidence-route codex-web-direct-http` when previewing and
approving the collection graph. Any package evidence-route restrictions apply,
and an active collection must resume with its original route.

## 11. Diagnose status

Open **Settings and diagnostics** to inspect Codex availability, provider authorization presence, the capability registry, the Phase III ledger, storage location, and security boundaries. Credential values are never displayed.

CLI inspection is also available:

```powershell
uv run hikari status --workspace .\runs\my-run --run-id run-001
uv run hikari resume --workspace .\runs\my-run --run-id run-001
```

Run `uv run hikari --help` for complete argument requirements.

Inspect or preserve a scientific document without starting a reasoning run:

```powershell
uv run hikari documents status --workspace .\runs\workbench
uv run hikari documents inspect --workspace .\runs\workbench --path .\evidence\table.xlsx
```

Ordinary launch includes spreadsheet and PDF-layout dependencies. OCR is optional and requires
`uv sync --extra ocr` plus a separately installed Tesseract executable. OCR never replaces the
original artifact.

Archive a known public source with an explicit hostname allowlist:

```powershell
uv run hikari documents fetch --workspace .\runs\workbench `
  --url "https://example.org/report.pdf" --allowed-domain example.org `
  --authorize-external-transfer
```

Pass the returned `artifact_id` to `run-local --evidence-artifact <artifact-id>` from the
same workspace. The saved artifact preserves the response bytes and retrieval metadata.
Each fetch creates a fresh snapshot. Reuse an artifact ID to run against the same bytes again.
Quote-required attributes show the submitted excerpt and the validation result in Evidence
Review. A reviewer can correct the excerpt and review the replacement observation.

Run one explicitly authorized, review-only geocoding lookup:

```powershell
uv run hikari geocode forward `
  --workspace .\runs\workbench `
  --query "approved public place name" `
  --user-agent "HIKARI/0.1 contact=you@example.org" `
  --authorize-external-transfer
```

Use `geocode reverse --latitude <value> --longitude <value>` for reverse lookup. Public
Nominatim is cached and limited to one request per second. It must not be used for autocomplete
or bulk/systematic geocoding; every result remains a candidate requiring review.

For an approved package with `location_resolution_policy`, the workbench asks for
geocoding authorization when launching a task. The CLI options
`--authorize-geocoding-transfer --geocoding-user-agent "HIKARI/0.1 contact=you@example.org"`
apply to `run-local`, `resume`, `run-collection`, and `resume-collection`. Set a positive
`--max-tool-calls` for CLI collection runs that use geocoding. The workflow looks up
validated location text and stores the resulting assessments alongside the source observation
for review.

## 12. Common failures and recovery

- **Codex blocked:** confirm the CLI is installed and authenticated; then explicitly authorize only approved transfer material.
- **Package not executable:** inspect missing task variables, unavailable capabilities, blocking unresolved requirements, and approval state.
- **Partial workflow:** inspect the failed operation. Correct the external condition where safe, then use the resume command only for retryable or human-gated states.
- **PDF incomplete:** image-only, mixed, malformed, or complex-layout PDFs are flagged. Do not treat partial extraction as complete evidence.
- **OCR unavailable:** install both the optional OCR Python extra and Tesseract, or retain the explicit image-only/unextractable state for human processing.
- **Geocoding blocked:** supply per-call authorization and a truthful identifying User-Agent. Do not bypass sensitive-query denial, rate limits, attribution, or review.
- **Export rejected:** accepted fields may be incomplete or violate the package schema. Correct review state or package policy; do not bypass validation.
- **Firecrawl blocked:** no live request is attempted without a credential, explicit authorization, and a bounded budget.
- **Codex web blocked:** confirm `codex` is installed and authenticated, then provide the per-run authorization flag or checkbox. An empty result with a recorded runtime error is a failed acquisition, not evidence that no relevant public source exists.
- **Holdout access denied:** this is expected. Evaluation references belong to the evaluator process and must not be copied into runtime workspaces.

## 13. Prepare real OASIS demonstrations

Follow [`oasis_demonstration_onboarding.md`](oasis_demonstration_onboarding.md). Supply paired historical JSON configurations and CSV outputs plus optional context. Keep development and independent references separate. Do not manually build an ontology or HIKARI workflow, and do not provide real materials until their external-processing authorization is established.

### Prepare and verify historical source evidence

Prepare portable source packets before adaptation when historical output tables contain
public HTTP(S) citations. HIKARI scans every cell for public URLs rather than requiring
project-specific source-column names. It creates candidate claims from other nonempty
scalar cells and records row-level citation scopes without asserting support:

```powershell
uv run hikari review-demonstration-sources `
  --workspace runs/historical-source-review `
  --demonstrations PATH_TO_DEMONSTRATIONS `
  --prepare-only
```

This writes `evidence/source-manifest.json` and
`evidence/source-evidence-index.json` beside each pair. Preparation reads only the paired
historical output table for claim and citation discovery. It does not read project traces,
execution artifacts, formula definitions, or benchmark-specific evidence structures.
Inspect the candidate-claim, citation-scope, and source counts before continuing.

To recheck the exact cited public URLs through the authenticated Codex CLI, add explicit
authorization and cumulative limits:

```powershell
uv run hikari review-demonstration-sources `
  --workspace runs/historical-source-review `
  --demonstrations PATH_TO_DEMONSTRATIONS `
  --authorize-codex-web `
  --max-acquisition-requests 50 `
  --max-acquisition-results 100 `
  --max-acquisition-bytes 25000000
```

After the material readback, Chat reports the number of public source URLs in the
selected historical examples. **Authorize source review** lets Codex web retrieve
them within the displayed request, result, and byte budgets. **Learning materials**
also provides source counts and custom budgets under **Historical source review**. Codex-web
content is model-mediated provisional evidence requiring human review. It is stored as a
current recheck below `evidence/source_artifacts/`; it does not overwrite or impersonate
the original historical source. An inaccessible URL remains visible as a review result.
Moved-source search is bounded to one attempt when enabled and uses terms from the public citation URL.

After source review, authorize the configured reasoning backend separately to compare
candidate claims with bounded source segments:

```powershell
uv run hikari link-demonstration-sources `
  --workspace runs/historical-source-review `
  --demonstrations PATH_TO_DEMONSTRATIONS `
  --authorize-reasoning-transfer
```

The linker may propose only supplied claim, source, and segment IDs. Deterministic checks
reject invented identifiers, quotes absent from the archived segment, source-scope
mismatches, and numeric contradictions. Verified links preserve exact quotes and offsets.
Ambiguous, unsupported, unavailable, and unresolved candidates remain visible and do not
enter adaptation as supporting evidence.

Linking is representative rather than exhaustive. By default HIKARI selects at most 32
claims per demonstration while balancing fields and observations, then reviews up to four
citation scopes per reasoning call. It writes
`evidence/source-linking-checkpoint.json` after every terminal batch. Rerunning the command
skips compatible completed batches; a changed source content hash reopens only batches
that used that source. The Workbench reports:

- `ready` when all representative batches completed and the bounded verified-evidence
  threshold was reached;
- `partial` when some representative evidence verified but the threshold was not reached;
- `unavailable` when no representative claim obtained verified support.

These states measure operational preparation for adaptation. They do not establish that
the historical observation, induced project knowledge, or scientific method is correct.
Those claims still require the later validation, evaluation, and scientist-review gates.
After the sources are retrieved, Chat asks separately for **Authorize evidence linking**
and reports how many links were verified. You can skip either step and continue preparing
the workflow from the uploaded examples. If you link or refresh evidence after drafting,
prepare the draft again before approval. HIKARI reuses a review across planning edits while the authorized example pairs
and transfer scope still match. Existing archived snapshots remain available alongside any
live rechecks. A changed live snapshot removes links to its earlier contents until the
affected claims are reviewed again. For a separate portable corpus prepared by
the CLI, use `initialize-project --demonstrations` with that corpus. Guided
`intake build` resolves reviews stored for the same intake and authorized pairs.

Firecrawl is not yet selected by this command. A future Firecrawl provider must satisfy
the same acquisition and source-review interfaces, retain explicit credentials and
transfer authorization, and preserve the same fidelity distinctions.



## Episode-based induction experiments

Use the [episode induction protocol](episode_induction_experiment_protocol.md)
to prepare a local episode manifest, compare candidate workflows and incorporate
adjudicated development failures. The existing guided default and single-pass
CLI remain available. The scientist approves and runs the selected package
through the existing lifecycle.
