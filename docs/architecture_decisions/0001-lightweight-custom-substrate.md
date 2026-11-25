# ADR 0001: Start with a lightweight custom execution substrate

- **Status:** Accepted for the initial prototype
- **Date:** 2026-11-25

## Context

HIKARI must isolate the scientific value of project adaptation from model and orchestration effects. The reviewed frameworks offer useful capabilities but also bring broad dependency surfaces, provider assumptions, and generic agent behaviors before HIKARI’s core contracts are experimentally stable.

## Decision

Implement v0 as a small Python 3.12 substrate with Pydantic contracts, JSON Schema validation, a synchronous backend interface, a deterministic mock, a bounded `codex exec` adapter, an explicit tool registry, JSONL run events, SQLite metadata, and content-addressed local evidence storage.

Keep provider, persistence, project-package, and execution boundaries explicit so LangGraph or another orchestrator can later replace the state machine without replacing scientific contracts. Adopt acquisition providers only behind an interface.

## Consequences

### Positive

- Experimental variables and failure modes remain inspectable.
- Mock and live reasoning share one path.
- Project knowledge remains externalized.
- Dependencies and data transfers stay minimal.
- Evidence and budget semantics are owned by HIKARI.

### Negative

- HIKARI initially implements its own narrow execution and persistence mechanics.
- Parallel fan-out, durable graph resumption, and multi-party human interrupts are deferred.
- A later orchestrator migration will require adapter work.

## Revisit triggers

Reconsider LangGraph when experiments require durable cyclic recovery, concurrent branches, replay/forks, or multiple human interrupts and the cost of maintaining those mechanics exceeds the dependency cost.

