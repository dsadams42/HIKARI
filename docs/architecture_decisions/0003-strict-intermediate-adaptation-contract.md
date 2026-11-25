# ADR 0003: Strict intermediate contract for project adaptation

**Status:** Accepted for Phase II single-pass adaptation  
**Date:** 2026-11-25

## Decision

Runtime Codex returns a strict `AdaptationProposal`, not an executable `ProjectPackage`. The proposal contains scientific interpretations, typed task variables, structured conditions, controlled capability identifiers, unresolved questions, and descriptive unknown capability gaps. HIKARI-owned deterministic code validates this proposal, constructs stable identifiers, filters invalid demonstration references, derives the historical output schema, creates the knowledge ledger, assembles the package, and records capability status.

Historical prompts are redacted and passed as untrusted context. The adaptation call receives no tools. Only collections explicitly marked `adaptation` may cross this boundary.

## Rationale

The model is appropriate for bounded semantic interpretation but must not define executable contracts, permission boundaries, epistemic authority, or experimental partitions. A strict intermediate contract makes failure inspectable and keeps package semantics independent of a transient Codex session. It also permits a future reasoning backend to replace Codex without changing package validation.

## Consequences

The first adapter is deliberately single-pass and cannot express arbitrary executable code. Unsupported operations become capability gaps. Model hypotheses remain non-authoritative and require review. This is less flexible than free-form code generation and substantially easier to audit experimentally.
