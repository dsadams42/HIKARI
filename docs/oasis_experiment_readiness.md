# OASIS Experiment Readiness

Status date: 2026-11-26

HIKARI is ready to receive authorized OASIS demonstration bundles and begin an intake,
profiling, adaptation, and supervised execution rehearsal. It is not yet possible to call a
run a formal comparative experiment until the scientific controls and external materials below
are supplied and frozen.

## Verified software path

- The exact paired-folder JSON/CSV input shape documented in
  [`oasis_demonstration_onboarding.md`](oasis_demonstration_onboarding.md) was ingested without
  issues using two synthetic examples.
- Actual Codex-backed adaptation of that collection produced a structurally valid project package
  executable with the current capability registry, together with a knowledge ledger and an
  adaptation report.
- Bounded Codex web acquisition returned public USGS and EPA candidates and retained acquisition
  events, citations, hashes, budgets, and provisional-source warnings.
- A public USGS Annual NLCD source completed task binding, extraction, entity-resolution
  abstention, semantic validation, human review, workflow resumption, and schema-driven export.
- Exported provenance connected the reviewed record to its observations, fragments, source
  artifact, workflow run, and project-package digest.
- Missing license information remained `null`; it was not inferred from general knowledge.

Generated rehearsal artifacts are intentionally ignored by Git and can be found under
`runs/oasis-readiness/` in the executing workspace.

## Materials required from the OASIS experiment owner

1. An adaptation bundle containing multiple diverse `input.json` and corresponding `output.csv`
   pairs. Optional project context may be supplied once at the collection root.
2. A separate development bundle containing tasks, approved execution evidence where available,
   and reference outputs that may be used for package refinement.
3. A separate holdout bundle whose reference outputs are never placed in a runtime-accessible
   workspace. Execution inputs and approved evidence may be exposed only according to the frozen
   protocol.
4. A grouping table identifying related tasks, duplicated records, source families, publishers,
   geographic clusters, and other leakage risks across partitions.
5. Written authorization describing which materials may be transferred to Codex and, separately,
   which queries or sources may be sent to an acquisition provider.
6. A scientific adjudication note defining the reviewer process, disagreement resolution,
   acceptable alternatives, and whether historical OASIS outputs are references or adjudicated
   ground truth.
7. Prespecified matching keys, numerical tolerances, evidence-support rules, abstention scoring,
   provider budgets, and practical comparability or noninferiority margins.

Original historical source documents are optional for initial adaptation. They are strongly
recommended for evidence-support and provenance experiments and are necessary whenever a formal
claim depends on determining whether an OASIS output was actually supported by its source.

## Recommended staged OASIS sequence

1. Run read-only intake validation and deterministic profiling locally.
2. Review the data-transfer report before authorizing any Codex reasoning.
3. Execute single-pass adaptation on the adaptation partition and inspect explicit, abstracted,
   inferred, conditional, and unresolved knowledge separately.
4. Resolve high-impact scientific questions and approve a package for supervised experimentation.
5. Run local or cached-evidence extraction tasks before enabling autonomous live discovery.
6. Refine packages only against the development partition and freeze the selected package.
7. Execute T0 through T5 as applicable under comparable evidence, model, tool, and budget
   conditions. Treat Codex web and Firecrawl as separate acquisition-provider treatments.
8. Evaluate holdout results in an independent process that does not expose references to HIKARI.

## Remaining external or scientific dependencies

- Firecrawl cannot be live-verified or compared without its own API key, transfer authorization,
  and request budget. Codex web is operational independently of Firecrawl.
- Public-data review so far was performed by the development agent, not an independent scientist.
- Existing synthetic comparisons were intentionally small and did not demonstrate an adaptation
  advantage. The OASIS design must include discriminating tasks and prespecified analysis.
- The current live source representation is model-mediated and provisional. Use Firecrawl or
  another byte-preserving provider when archival snapshots are required, and preserve provider
  choice as an experimental variable.

## Readiness decision

**Ready now:** OASIS material preflight, paired demonstration ingestion, deterministic profiling,
Codex-backed candidate adaptation, package inspection, supervised cached/local execution, and
development-pipeline rehearsal.

**Not ready without external inputs:** confirmatory OASIS comparison, independent scientific
claims, provider noninferiority conclusions, or evidence-support scoring against withheld sources.
