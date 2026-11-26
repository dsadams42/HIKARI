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
- project invariants, typed task variables, and conditional requirements;
- knowledge-ledger references and explicit generalized-capability gaps.
- optional typed declarative rules using a closed transformation and derivation operator vocabulary.
- an optional typed language policy defining working/output languages, expected sources,
  approved routes, translation scope and budgets, glossary, protected terms, ambiguity review,
  unsupported-language behavior, and epistemic status.

Supported rule states additionally include `experimentally_supported` and `contradicted`. Demonstration-supported, tentative, and conflicting rules must retain at least one supporting demonstration identifier. The richer scientific knowledge ledger separately records origin, contradictory examples, alternative interpretations, confirmation requirements, revision history, and associated package versions.

The single-pass adapter produces a strict intermediate proposal. Trusted HIKARI code, rather than the reasoning model, derives and validates the executable package. Known but unimplemented requirements can remain declared while agent execution is limited to implemented capabilities; both conditions are visible in the adaptation report. Unknown requirements become capability gaps and cannot be smuggled into the controlled capability vocabulary.

Packages may only declare identifiers from HIKARI's controlled foundational-capability vocabulary, and agents may only reference capabilities declared by their package. At execution time, the engine separately rejects an agent capability that is known but not yet implemented by that runtime. Packages declare a contract version and an independent project-package version. They receive a canonical SHA-256 content digest; comparisons report changed top-level sections. JSON and YAML loading are implemented.

Declarative rules cannot contain Python, shell commands, or arbitrary expressions. The trusted rule engine supports explicit type, unit, date, category, text, and identifier normalization; missing-value coalescing; allowlisted arithmetic; weighted combinations; and aggregations. It uses Pint for dimensional validation and retains package-declared output-unit labels, input values, units, assumptions, evidence fragments, rule version, and observation dependencies. Missing inputs do not produce a value. Dimensional mismatches and division by zero fail explicitly. Pint 0.26.x is used under its BSD-3-Clause license; see the [official package record](https://pypi.org/project/Pint/).

A language policy requires both multilingual capability identifiers. Adaptation and formulation
may propose languages, routes, and terminology, but cannot select provider executables, local
model paths, downloads, or tool permissions. Demonstration-supported policies retain their
support status; objective-only model proposals remain tentative. Provider/model availability is
validated independently at execution time.

The current executable subset requires automatic detection, direct source-to-working-language
routes, preservation of original names, and `all_text_fragments` scope. Other policy values are
rejected during package validation instead of being accepted but ignored. A configured preferred
detector/provider must match the runtime, and missing installed routes surface as capability gaps.

## Lifecycle and reproducibility

Registered package content is immutable: changing scientific content requires a new version, and revisions retain a parent digest. The lifecycle distinguishes candidate, validated, executable, approved-for-supervised-experimentation, frozen-for-evaluation, superseded, and rejected states. Approval is a package-level execution decision; it does not erase tentative or unresolved assertion-level epistemic status.

An explicit active-package selection controls new supervised runs. Rollback changes that selection without rewriting history. Execution, adaptation, and evaluation run identifiers can be associated with the exact immutable package digest, allowing a later process to reproduce the configuration even after newer packages become active.

## Synthetic packages

`examples/projects/environmental-monitoring.json` and `examples/projects/dataset-inventory.json` are deliberately different, explicitly synthetic packages. They validate through the same generalized loader and demonstrate domain isolation. They are fixtures, not learned packages or scientific findings.

## Deferred contract features

Package directories split across ontology, discovery, extraction, derivation, validation, workflow, and ledger files are deferred until the adaptation loop demonstrates a need. Cryptographic signatures, enterprise identity-backed approval, scientific appropriateness adjudication of mathematically valid rules, and iterative adaptation-history selection are not yet implemented.
