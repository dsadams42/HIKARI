# Phase II Adaptation Foundations Design

## Intent

Deliver the smallest inspectable path from scientist-friendly paired JSON/CSV demonstrations to a candidate project package and adaptation report. Preserve originals and experimental partitions, perform deterministic profiling before reasoning, and keep every learned assertion traceable to its origin.

## Scope of this implementation slice

This slice implements Phase II-A completely enough for OASIS-shaped inputs and establishes the first bounded Phase II-B pathway. It adds synthetic paired demonstrations for both required domains, but only environmental monitoring is used for the initial live adaptation smoke test. Controlled document execution, scientific adjudication, multi-step orchestration, and iterative refinement remain subsequent slices.

## Approaches considered

1. **Manifest-first onboarding:** require users to author a formal manifest. Rejected because it transfers system complexity to scientists.
2. **Filename heuristics across a flat folder:** minimal preparation, but associations become ambiguous and unsafe. Rejected as the default.
3. **Paired folders with generated manifests:** each demonstration folder contains one recognized input and output; optional project context/evidence sits alongside them. Selected because association is obvious, validation is deterministic, and richer formats can be added without an OASIS schema.

## Architecture

- `hikari.demonstrations.models` defines immutable artifact, profile, demonstration, collection, partition, and ingestion-status contracts.
- `hikari.demonstrations.ingestion` discovers paired folders, preserves artifacts in a collection-local content store, rejects malformed/duplicate pairings, and writes a generated manifest.
- `hikari.demonstrations.profiling` deterministically profiles recursive JSON and streamed CSV, selecting representative rows with explicit reasons.
- `hikari.adaptation.ledger` models origin/status/scope/support/revisions without probabilistic confidence claims.
- `hikari.adaptation.single_pass` constructs one bounded backend request and validates an `AdaptationReport` plus candidate `ProjectPackage`.
- Existing project packages gain task variables, conditional rules, ledger references, and capability gaps through backward-compatible defaults.

## Security and isolation

Historical instructions are serialized as quoted demonstration data inside the adaptation request. They never become system instructions or tools. Collections have an explicit partition. Holdout collections cannot be passed to adaptation. External reasoning remains blocked unless the existing Codex backend receives explicit transfer authorization. No reference output outside the selected collection is discoverable by the adapter.

## Validation strategy

All deterministic components are test-first. Backend adaptation uses the production `ReasoningBackend` interface; deterministic tests use the mock backend, while an opt-in live test proves actual Codex structured adaptation. Candidate packages and ledger assertions are locally validated after backend return. Synthetic fixtures prove stable/variable key separation, missingness and rare-category sampling, duplicate detection, malformed-pair reporting, partition enforcement, and capability-gap visibility.

## Non-goals

This slice does not claim scientific correctness, evidence discovery, PDF parsing, workflow resumption, iterative improvement, or OASIS adaptation. It does not promote candidate policies to human-confirmed status.
