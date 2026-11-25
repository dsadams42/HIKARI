# Experimental Design

## Research treatments

The planned treatment ladder is T0 purpose-built OASIS control; T1 schema-only generalized framework; T2 raw few-shot demonstrations; T3 single-pass learned package; T4 iterative learned package; T5 human-authored package; and T6 adaptation augmented with negative examples, corrections, policies, or process demonstrations.

These are proposed experiments. The current repository implements T3's initial single-pass adaptation mechanism and the contracts needed for other treatments, but no comparative treatment result is reported.

## Staged evaluation

Planned stages separately evaluate evidence-to-output extraction, multi-evidence synthesis, evidence validation, autonomous discovery, end-to-end acquisition, demonstration learning curves, and frozen cross-project transfer. Adaptation, development, and final test data must remain separated. Source-grouped splitting is required to reduce leakage.

## Metrics

Evaluation will distinguish scientific correctness, observation yield, evidence integrity, validation behavior, operational efficiency, and adaptation burden. Coverage and correctness must be reported jointly; universal abstention cannot count as success. Scientific comparability and noninferiority margins must be defined before final benchmarking.

## Isolation foundation

`ExperimentalManifest` assigns whole experimental items to adaptation, development, or holdout partitions. Every item requires one or more grouping identifiers. Construction fails if any group crosses partitions, and runtime views omit reference-output paths. This prevents accidental row-level/source-family leakage at the contract boundary. Independent reference material must still be stored outside runtime-accessible workspaces; the current manifest is not an OS security sandbox.

## Current reproducible checks

The current tests additionally cover paired ingestion, duplicate detection, JSON/CSV profiling and representative sampling, secret redaction, prompt-injection boundaries, holdout rejection before reasoning, strict adaptation schemas, origin-aware ledgers, capability gaps, learned-package assembly, controlled evidence parsing, grouped split leakage, and opt-in live Codex project adaptation. Correctness metrics, record matching, baselines, and treatment comparisons remain unimplemented.
