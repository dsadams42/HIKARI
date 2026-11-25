# HIKARI Architecture

## Status key

- **Implemented:** present in the repository and covered by tests.
- **Tested live:** exercised against the installed external runtime.
- **Proposed:** part of the research design, not yet implemented.
- **Deferred:** deliberately outside the first substrate increment.

## Implemented substrate

```text
Validated ProjectPackage
          │
          ▼
AgentDefinition + ReasoningRequest ──► ExecutionEngine
          │                                 │
          │                      permission/budget boundary
          │                                 │
          ▼                                 ▼
MockReasoningBackend ◄──────── ReasoningBackend ────────► CodexCliBackend
          │                                 │
          └──────────► ReasoningResult ◄────┘
                              │
                              ▼
                  run manifest + JSONL events

SourceArtifact ─► EvidenceFragment ─► Observation ─► Derivation lineage
       │
       └──── content-addressed bytes + SQLite metadata
```

The implementation is deliberately small and synchronous. The generalized source contains no PDT or OASIS scientific logic. Project semantics live in validated project packages.

### Runtime boundaries

`ReasoningBackend` accepts an immutable `ReasoningRequest` and returns a `ReasoningResult`. Both the deterministic mock and the Codex CLI adapter use the same local JSON Schema validator. A Codex result succeeds only when the subprocess exits successfully, emits `turn.completed`, writes non-empty JSON, and passes local schema validation.

`ExecutionEngine` currently runs one bounded reasoning operation. It checks requested tools against both the agent allowlist and the explicit registry before backend invocation. Every run records the request, result, atomic manifest, and append-only observable events.

### Evidence boundaries

Retrieved content is untrusted data. `ArtifactStore` hashes bytes with SHA-256, stores one immutable object per digest, and records acquisition metadata in SQLite. Project-extensible Pydantic objects represent fragments, entities, claims, observations, derivations, review decisions, and collection tasks.

### Project boundary

`ProjectPackage` contains project identity, ontology, output schema, knowledge rules with epistemic status, agent definitions, workflow metadata, unresolved questions, and demonstration references. Stable digests make package content identifiable and comparable.

## Proposed systems

The adaptation loop, discovery/acquisition providers, multi-step orchestration, evaluation workbench, checkpoint/resume behavior, and project-package rollback remain proposed. They must build on the contracts above rather than introduce project logic into generalized modules.

## Dependency posture

The implemented runtime uses Python 3.12, Pydantic, JSON Schema, PyYAML, SQLite from the standard library, and the locally installed Codex CLI. The orchestration layer is custom. No external agent framework, crawler, hosted acquisition service, or graph database is a runtime dependency.

