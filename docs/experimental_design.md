# Experimental Design

## Research treatments

The treatment ladder is T0 purpose-built OASIS control; T1 schema-only generalized framework; T2 raw few-shot demonstrations; T3 single-pass learned package; T4 iterative learned package; T5 explicit-rule reference package; and T6 adaptation augmented with negative examples, corrections, policies, or process demonstrations.

The legacy workbench enforces the context distinction for T1, T2, T3, and T5 and accepts a common bounded executor. References are evaluator-owned and are excluded from the treatment request. Attribute T5 to its actual author, including when the benchmark author supplied the package. T4 package-level refinement runs as a separate bounded loop over development results. The legacy application-level comparative service executes the four context treatments, matches their returned records, calculates correctness, coverage, provenance and cost metrics, and writes JSON and Markdown reports. Its controlled executor fixture verifies the evaluation path.

For controlled evidence studies, the [study runner](controlled_study_runner.md) invokes actual
compiled execution and bounded Codex, imports a documented external T0 capture, and stores each
task and replicate independently. The original context-only comparison and treatment IDs remain
available for their existing uses. T6 and native skill generation remain separate study designs.

## Iterative refinement

T4 starts from an immutable approved package, evaluates development tasks, preserves categorized failure evidence, and asks the bounded reasoning backend for one package-only revision. Trusted code parses and validates the candidate, checks project identity, contract compatibility, demonstration retention, capability availability, and prohibited epistemic self-promotion. The candidate is evaluated independently and accepted only when predefined correct-coverage improvement, correctness, provenance, and unsupported-output safeguards are met. A regression or invalid candidate is rejected without replacing the prior package. The selected package is frozen before holdout evaluation.

The live integration test confirms that the installed Codex CLI can propose a valid bounded revision through this pathway. Its evaluator is a controlled synthetic fixture, so that test demonstrates reasoning integration and lifecycle behavior, not scientific learning performance.

## Staged evaluation

Planned stages separately evaluate evidence-to-output extraction, multi-evidence synthesis, evidence validation, autonomous discovery, end-to-end acquisition, demonstration learning curves, and frozen cross-project transfer. Adaptation, development, and final test data must remain separated. Source-grouped splitting is required to reduce leakage.

## Metrics

Order- and runtime-identifier-independent record matching now supports project-defined composite keys, field comparisons, and numerical tolerances. Duplicate keys fail rather than being paired arbitrarily. Implemented metrics include field and record correctness, reference coverage, correct coverage, provenance completeness, unsupported-output rate, abstention agreement, reasoning calls, tool calls, and runtime. Machine-readable JSON and human-readable Markdown reports associate results with treatments, dataset partitions, and package digests. Scientific comparability and noninferiority margins must still be defined before final benchmarking.

Provenance completeness is the share of predicted records with a nonempty citation array
where every ID uniquely resolves to evidence supplied to that treatment. Evaluator-owned
reference records can declare the required supporting fragments in `evidence_fragment_ids`.
For an annotated reference, support requires a correct record and all required citations.
The unsupported rate counts invalid citations and failed evaluator checks across all
predicted records. The report counts records with resolvable citations and no evaluator
annotation as support unassessed. Treatment-generated support flags play no role in scoring.
Comparison matching reserves citation IDs and support flags for evidence assessment.
Every annotated fragment must be available to at least one treatment. The report records
scoring version 2 so these metrics can be identified alongside historical results.

### Acquisition-provider experiment

Codex native web search and Firecrawl are separate acquisition treatments. The provider
comparison service sends identical evaluator-approved queries and result limits to each selected
provider, preserves raw candidate URLs and failures, and reports unique/duplicate candidates,
evaluator-declared relevant-source recall, requests, results, bytes, and runtime. Provider corpora
and ranking behavior can differ, so this comparison does not treat identical queries as identical
evidence access and does not combine discovery relevance with T1-T5 scientific correctness.

## Isolation foundation

`ExperimentalManifest` assigns whole experimental items to adaptation, development, or holdout partitions. Construction fails when a group, artifact hash, or source-family identifier crosses partitions. Input references must be relative and traversal-free, and runtime views omit reference-output paths.

`RestrictedRuntimeWorkspace` copies only the selected partition's authorized input artifacts into a dedicated runtime tree. All runtime path resolution is boundary checked; parent traversal, absolute external paths, symbolic links, and Windows junction/reparse escapes are denied and audited. This is an enforced HIKARI tool boundary, not an operating-system sandbox. Runtime reasoning must receive only these constructed inputs and restricted tools; independent references remain in an evaluator-owned process and directory.

## Synthetic portfolio

The repository contains six explicitly synthetic projects under
`benchmarks/synthetic`: environmental monitoring, dataset inventory,
infrastructure inventory, renewable-energy potential, ecological literature, and
historical land use. Each contains four paired adaptation demonstrations, three
development tasks, three holdout-input tasks, optional project context, mixed
text/HTML/CSV/JSON/PDF sources, a replay corpus, duplicate and irrelevant search
results, conflicting material, and malicious embedded instructions. Evaluator
references reside under `benchmarks/synthetic/_references`, outside each runtime
input tree.

Ecology and land use are marked frozen-transfer-designated, but their fixtures were
generated by the development agent. They are useful regression and integration
assets and must not be described as independently authored generalization tests.

## Current reproducible checks

The current tests additionally cover paired ingestion, duplicate detection, JSON/CSV profiling and representative sampling, secret redaction, prompt-injection boundaries, holdout rejection before reasoning, strict adaptation schemas, origin-aware ledgers, capability gaps, learned-package assembly, controlled evidence parsing, grouped/artifact/source-family leakage, path traversal, Windows junction escape, treatment context separation, record matching, metrics, and report generation. Integrated application tests compile unseen tasks, ingest and persist multiple sources, perform a declarative derivation, validate and assess coverage, survive an application restart, pass through a human gate, review records, export provenance, and execute cached discovery. An opt-in actual Codex test produced a cited synthetic observation through this path. These are integration results, not comparative scientific findings.

## Phase IV initialization treatments and actual development results

Initialization treatments are O1 objective only, O2 objective plus context, O3 objective,
context, and exploratory evidence, O4 reviewed-pilot bootstrapping, D1 demonstration-driven,
and H1 hybrid. Treatment context construction prevents information from a richer mode from
appearing in a simpler mode and enforces per-treatment reasoning budgets.

An actual bounded Codex O1/O2 run on the development-agent-authored sensor-dataset scenario
produced structurally valid, currently executable provisional packages for both treatments.
In the latest retained run, O1 had 21 assertions and three unresolved questions; O2 had 24
assertions and four unresolved questions. An intervening run exposed and rejected mismatched
parallel interpretation/consequence arrays; the wire contract now represents each alternative
and consequence as one inseparable object. These counts are variable and descriptive, not
quality scores; no independent scientist adjudicated the proposed methodology.

An actual bounded Codex T1/T2/T3/T5 run on a deliberately small environmental measurement
task produced one correct supported temperature and one appropriate abstention in every
treatment. Record correctness, field correctness, correct coverage, provenance completeness,
and abstention agreement were all 1.0; unsupported-output rate was 0.0 under the original scorer.
The result shows the
evaluation and reasoning path function, but the task was not discriminating: learned-package
adaptation provided no measured improvement over schema-only or raw-demonstration execution.
# Scientific intent treatments

I0 objective, I1 demonstrations, I2 objective and demonstrations, I3 fixed
questionnaire, I4 guided intake, and I5 guided intake with reviewed pilots describe
information and elicitation treatments. Keep these separate from execution
treatments. Record exposure by treatment and score consequential ambiguity and
burden together. Reserve evaluator references outside runtime contexts. The
[synthetic portfolio and scoring commands](../benchmarks/synthetic/elicitation/README.md)
cover the initial I0/I4 comparison and its limitations.
