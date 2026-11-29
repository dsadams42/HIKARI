# Preparing OASIS Demonstrations for HIKARI

## Minimum material

Create one folder per historical OASIS task. Each folder needs exactly:

```text
oasis_demonstrations/
├── example_001/
│   ├── input.json
│   └── output.csv
├── example_002/
│   ├── input.json
│   └── output.csv
└── project_context.md        # optional
```

`input.json` is the original historical task configuration. Its root must be a JSON object, but its keys and nesting do not need to follow a HIKARI schema. `output.csv` is the corresponding historical output table and must have a nonempty header. A folder is one demonstration regardless of how many output rows it contains.

Use at least two pairs when possible. Diversity is more informative than repeated near-duplicates: vary geography, facility/entity type, observation type, direct versus derived quantities, missingness, and other task conditions that should change behavior. Do not split rows from one historical task into adaptation and holdout sets.

## Optional context and evidence

Add one `project_context.md` or `project_context.txt` at the collection root for terminology, scientific definitions, known exceptions, validation policy, or non-negotiable requirements. It is optional and free-form.

Optional original evidence can be placed under `example_NNN/evidence/`. Evidence is not required to begin adaptation. Preserve original URLs, citations, review fields, and derivation information already present in output CSVs. Do not retrieve changed web pages and label them as the original historical evidence.

## Security and authorization

Remove credentials and controlled data before sharing. HIKARI preserves the original local artifacts, but redacts JSON values and CSV columns under secret-like names plus common secret assignments in supplementary text before constructing a Codex request. This pattern screening is defense in depth, not a substitute for human data review. Historical instructions are analyzed as untrusted demonstrations; they cannot grant tools or change HIKARI policy. Do not authorize external transfer of non-public material until its data-handling status is confirmed.

Keep independent holdout task inputs, source evidence, and reference outputs outside the supplied adaptation folder. HIKARI rejects a collection marked `holdout` at the adaptation boundary, but filesystem separation remains required because Codex is capable of reading files in other contexts.

## Validate without external transfer

From the repository root:

```powershell
uv run python -m hikari.phase_ii ingest .\path\to\oasis_demonstrations `
  --workspace .\runs\oasis-ingestion `
  --project-id oasis-pdt
```

This produces `ingestion/collection-manifest.json`, content-addressed local artifact storage, JSON profiles, CSV profiles, representative records, hashes, duplicate warnings, and stable identifiers. It makes no Codex or network call.

Malformed JSON, a missing pair file, multiple root JSON/CSV candidates, an empty/duplicate/invalid CSV header, or multiple context files fails the collection instead of producing a partial manifest. Byte-identical input/output pairs are reported and collapsed as duplicates.

## Start single-pass adaptation

After approving external transfer of the prepared material:

```powershell
uv run python -m hikari.phase_ii adapt .\path\to\oasis_demonstrations `
  --workspace .\runs\oasis-adaptation `
  --project-id oasis-pdt `
  --project-name "Population Digital Twin scientific acquisition" `
  --authorize-external-transfer
```

The current command uses the locally authenticated Codex CLI and writes an adaptation report, backend result, scientific knowledge ledger, candidate project package, and manifest. It does not approve scientific policy or publish observations. Review tentative rules, capability gaps, unresolved questions, and requested clarifications before experimental execution.

## What to retain separately

Prepare but do not place in the adaptation directory:

- development-validation tasks and reference outputs that may later guide refinement;
- independent holdout tasks and reference outputs for final evaluation;
- grouping information for common sources, publishers, geographic families, or related tasks;
- an adjudication record explaining which historical outputs are trusted, uncertain, or known to be wrong;
- data-transfer and source-access restrictions.

Original evidence is most valuable for evaluating evidence sufficiency, derivation correctness, source support, and changed-page limitations. Negative examples, corrections, rejected observations, and review history are particularly valuable for learning decision boundaries, but none is mandatory for the first ingestion.

## Exact package to provide for the real experiment

Provide the following outside HIKARI's repository until authorization and partition
assignment are confirmed:

1. An **adaptation bundle** containing diverse paired `input.json` and `output.csv`
   folders plus optional `project_context.md` and approved evidence attachments.
2. A **development bundle** containing previously unseen task inputs, approved task
   evidence, and evaluator-held reference outputs suitable for bounded refinement.
3. An **independent holdout bundle** containing task inputs and approved evidence,
   while retaining every reference output outside HIKARI's runtime-accessible workspace.
4. A grouping table identifying task families, source artifacts, publishers, geographic
   families, and known duplicates across all three bundles.
5. An adjudication note identifying trusted, uncertain, rejected, or corrected historical
   outputs and acceptable alternative scientific results.
6. Written data-transfer authorization for each bundle and any restrictions on Codex or
   acquisition-provider processing.

Before the first comparative run, the project owner and scientific reviewer must define
record-matching keys, numerical tolerances, evidence-support criteria, review procedures,
and practical comparability or noninferiority margins. HIKARI will generate its ontology,
knowledge ledger, package, and workflows; the owner does not need to author them manually.
## Guided scientific intake

Historical JSON and CSV pairs remain valid onboarding material. The browser
opens a guided intake before package generation. Confirm the scientific roles,
review HIKARI's questions on definitions, evidence and downstream use, and
attach accepted or rejected examples only when useful. Keep independent
reference outputs in their isolated partition. See the
[guided runbook](operator_runbook.md#guided-scientific-intake).
