# Project Package Contract

## Purpose

A project package is the portable boundary between project adaptation and the generalized framework. It externalizes project-specific scientific knowledge so that generalized source code remains unchanged.

## Implemented minimum contract

The current single-file JSON/YAML package contains:

- semantic version, stable project identifier, name, and objective;
- required generalized capabilities;
- a project ontology payload;
- a Draft 2020-12 output schema;
- knowledge rules with epistemic status and supporting demonstrations;
- validated agent definitions;
- workflow metadata;
- unresolved questions and competing hypotheses;
- demonstration identifiers and extension metadata.

Supported rule states are `explicitly_provided`, `human_confirmed`, `supported_by_demonstrations`, `tentatively_inferred`, `conflicting_evidence`, and `unresolved`. Demonstration-supported, tentative, and conflicting rules must retain at least one supporting demonstration identifier.

Packages may only declare identifiers from HIKARI's controlled foundational-capability vocabulary, and agents may only reference capabilities declared by their package. At execution time, the engine separately rejects an agent capability that is known but not yet implemented by that runtime. Packages receive a canonical SHA-256 content digest; comparisons report changed top-level sections. JSON and YAML loading are implemented.

## Synthetic packages

`examples/projects/environmental-monitoring.json` and `examples/projects/dataset-inventory.json` are deliberately different, explicitly synthetic packages. They validate through the same generalized loader and demonstrate domain isolation. They are fixtures, not learned packages or scientific findings.

## Deferred contract features

Package directories split across ontology, discovery, extraction, derivation, validation, workflow, and ledger files are deferred until the adaptation loop demonstrates a need. Version rollback, migrations, signatures, full executable derivation validation, and adaptation-history storage are not yet implemented.
