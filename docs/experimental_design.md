# Experimental Design

## Research treatments

The treatment ladder is T0 purpose-built OASIS control; T1 schema-only generalized framework; T2 raw few-shot demonstrations; T3 single-pass learned package; T4 iterative learned package; T5 explicit-rule reference package; and T6 adaptation augmented with negative examples, corrections, policies, or process demonstrations.

The workbench now enforces the context distinction for T1, T2, T3, and T5 and accepts a common bounded executor. References are evaluator-owned and are not a treatment request field. T5 must be labeled according to its actual author; a benchmark-author-defined package is not described as independent human specialization. T4 package-level refinement is implemented as a separate bounded loop over development results. T0, T6, and a direct-Codex diagnostic remain to be integrated. No comparative scientific result is reported yet.

## Iterative refinement

T4 starts from an immutable approved package, evaluates development tasks, preserves categorized failure evidence, and asks the bounded reasoning backend for one package-only revision. Trusted code parses and validates the candidate, checks project identity, contract compatibility, demonstration retention, capability availability, and prohibited epistemic self-promotion. The candidate is evaluated independently and accepted only when predefined correct-coverage improvement, correctness, provenance, and unsupported-output safeguards are met. A regression or invalid candidate is rejected without replacing the prior package. The selected package is frozen before holdout evaluation.

The live integration test confirms that the installed Codex CLI can propose a valid bounded revision through this pathway. Its evaluator is a controlled synthetic fixture, so that test demonstrates reasoning integration and lifecycle behavior, not scientific learning performance.

## Staged evaluation

Planned stages separately evaluate evidence-to-output extraction, multi-evidence synthesis, evidence validation, autonomous discovery, end-to-end acquisition, demonstration learning curves, and frozen cross-project transfer. Adaptation, development, and final test data must remain separated. Source-grouped splitting is required to reduce leakage.

## Metrics

Order- and runtime-identifier-independent record matching now supports project-defined composite keys, field comparisons, and numerical tolerances. Duplicate keys fail rather than being paired arbitrarily. Implemented metrics include field and record correctness, reference coverage, correct coverage, provenance completeness, unsupported-output rate, abstention agreement, reasoning calls, tool calls, and runtime. Machine-readable JSON and human-readable Markdown reports associate results with treatments, dataset partitions, and package digests. Scientific comparability and noninferiority margins must still be defined before final benchmarking.

## Isolation foundation

`ExperimentalManifest` assigns whole experimental items to adaptation, development, or holdout partitions. Construction fails when a group, artifact hash, or source-family identifier crosses partitions. Input references must be relative and traversal-free, and runtime views omit reference-output paths.

`RestrictedRuntimeWorkspace` copies only the selected partition's authorized input artifacts into a dedicated runtime tree. All runtime path resolution is boundary checked; parent traversal, absolute external paths, symbolic links, and Windows junction/reparse escapes are denied and audited. This is an enforced HIKARI tool boundary, not an operating-system sandbox. Runtime reasoning must receive only these constructed inputs and restricted tools; independent references remain in an evaluator-owned process and directory.

## Current reproducible checks

The current tests additionally cover paired ingestion, duplicate detection, JSON/CSV profiling and representative sampling, secret redaction, prompt-injection boundaries, holdout rejection before reasoning, strict adaptation schemas, origin-aware ledgers, capability gaps, learned-package assembly, controlled evidence parsing, grouped/artifact/source-family leakage, path traversal, Windows junction escape, treatment context separation, record matching, metrics, and report generation. Comparative scientific treatment execution remains pending the integrated synthetic application service.
