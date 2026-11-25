# Experimental Design

## Research treatments

The planned treatment ladder is T0 purpose-built OASIS control; T1 schema-only generalized framework; T2 raw few-shot demonstrations; T3 single-pass learned package; T4 iterative learned package; T5 human-authored package; and T6 adaptation augmented with negative examples, corrections, policies, or process demonstrations.

These are proposed experiments. The current repository implements only the substrate needed to express packages and run deterministic synthetic tasks. It does not implement or report treatment comparisons.

## Staged evaluation

Planned stages separately evaluate evidence-to-output extraction, multi-evidence synthesis, evidence validation, autonomous discovery, end-to-end acquisition, demonstration learning curves, and frozen cross-project transfer. Adaptation, development, and final test data must remain separated. Source-grouped splitting is required to reduce leakage.

## Metrics

Evaluation will distinguish scientific correctness, observation yield, evidence integrity, validation behavior, operational efficiency, and adaptation burden. Coverage and correctness must be reported jointly; universal abstention cannot count as success. Scientific comparability and noninferiority margins must be defined before final benchmarking.

## Current reproducible checks

The current tests cover typed contracts, backend failure modes, tool permissions, run recording, artifact deduplication, evidence relationships, lineage, project-package validation, generalized-source isolation, a deterministic end-to-end synthetic extraction, and an opt-in live Codex structured-output smoke test.

