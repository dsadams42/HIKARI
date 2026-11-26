# HIKARI v0.1 Local Operator Runbook

## Scope and safety boundary

This runbook operates the experimental research system on one workstation. It does not provide enterprise identity, remote multi-user access, unattended scientific acceptance, or production deployment. Bind the workbench to localhost. Use only synthetic or explicitly approved material. Codex and live acquisition transfers require separate, visible authorization.

## 1. Install and verify

From the HIKARI repository root in PowerShell:

```powershell
uv sync --python 3.12 --extra dev
uv run pytest -q
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

The release verification recorded 229 passing deterministic tests, five skipped opt-in live integrations, and 103 project-identity checks.

## 2. Start the workbench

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

## 3. Create and onboard a project

1. Open **Demonstration onboarding**.
2. Enter a lowercase project identifier using letters, numbers, hyphens, or underscores.
3. Upload one historical JSON task input and its corresponding CSV output.
4. Optionally answer: **Is there anything else you would like HIKARI to know about your project?**
5. Select **Add demonstration pair** and inspect the deterministic profile.
6. Repeat for each paired task. Diversity is more useful than near-duplicate examples.

The workbench creates the paired folders, content hashes, stable demonstration identifiers, content-addressed artifacts, collection manifest, and profiles. It rejects malformed or ambiguous pairs rather than silently ingesting them.

## 4. Begin adaptation

1. Open **Adaptation and packages**.
2. Select the project and confirm its name.
3. Review the transfer statement. Check authorization only for synthetic or approved demonstration summaries.
4. Select **Begin bounded adaptation**.
5. Inspect the generated report, package knowledge, explicit/inferred origins, unresolved requirements, task variables, and capability gaps.

Runtime Codex receives bounded structured requests without native shell, browser, app, plugin, or unrestricted tool access. A generated package is still a candidate; adaptation does not authorize scientific policy.

## 5. Approve a package for supervised experimentation

1. In the package library, inspect the selected immutable version and digest.
2. Enter a local reviewer identifier and rationale.
3. Select **Approve and select for supervised experimentation**.

Approval confirms use in a supervised experiment. It does not convert tentative assertions into human-confirmed scientific facts, and all generated observations remain draft.

## 6. Launch a scientific task

Open **Scientific collection** and choose:

- **Local** for uploaded text, HTML, CSV, JSON, or text-based PDF evidence.
- **Replay** for a controlled cached discovery corpus.
- **Live** only when an acquisition provider is explicitly configured and authorized. The current workbench blocks live mode otherwise.

For local execution:

1. Enter a stable task identifier, objective, and task-parameter JSON object.
2. Upload approved evidence.
3. Authorize Codex transfer when applicable.
4. Select **Launch supervised task**.

For replay discovery, select the synthetic corpus and provide comma-separated terminology and optional preferred source categories. Replay requests are cached and audited; they are never labeled live.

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

## 9. Run controlled evaluation infrastructure

Open **Experimental workbench** to inspect the six synthetic portfolio manifests. The current button executes the T1/T2/T3/T5 protocol, matching, metric, and report pipeline using controlled executor outputs. It verifies experiment plumbing only and must not be reported as a scientific treatment comparison.

Actual treatment executors, evaluator-owned references, and preregistered comparison criteria are required before scientific conclusions.

## 10. Diagnose status

Open **Settings and diagnostics** to inspect Codex availability, provider authorization presence, the capability registry, the Phase III ledger, storage location, and security boundaries. Credential values are never displayed.

CLI inspection is also available:

```powershell
uv run hikari status --workspace .\runs\my-run --run-id run-001
uv run hikari resume --workspace .\runs\my-run --run-id run-001
```

Run `uv run hikari --help` for complete argument requirements.

## 11. Common failures and recovery

- **Codex blocked:** confirm the CLI is installed and authenticated; then explicitly authorize only approved transfer material.
- **Package not executable:** inspect missing task variables, unavailable capabilities, blocking unresolved requirements, and approval state.
- **Partial workflow:** inspect the failed operation. Correct the external condition where safe, then use the resume command only for retryable or human-gated states.
- **PDF incomplete:** image-only, mixed, malformed, or complex-layout PDFs are flagged. Do not treat partial extraction as complete evidence.
- **Export rejected:** accepted fields may be incomplete or violate the package schema. Correct review state or package policy; do not bypass validation.
- **Firecrawl blocked:** no live request is attempted without a credential, explicit authorization, and a bounded budget.
- **Holdout access denied:** this is expected. Evaluation references belong to the evaluator process and must not be copied into runtime workspaces.

## 12. Prepare real OASIS demonstrations

Follow [`oasis_demonstration_onboarding.md`](oasis_demonstration_onboarding.md). Supply paired historical JSON configurations and CSV outputs plus optional context. Keep development and independent references separate. Do not manually build an ontology or HIKARI workflow, and do not provide real materials until their external-processing authorization is established.

