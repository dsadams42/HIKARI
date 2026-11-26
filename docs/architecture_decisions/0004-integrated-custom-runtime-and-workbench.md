# ADR 0004: Integrated custom runtime and thin local workbench

**Status:** Accepted for HIKARI v0.1  
**Date:** 2026-11-25

## Decision

Retain HIKARI's lightweight custom execution compiler, SQLite-backed workflow runtime, scientific repository, and application services. Expose them through a thin localhost Streamlit workbench rather than adopting a large agent platform or placing scientific logic in the frontend.

## Rationale

The research requires explicit package versions, bounded operation graphs, evidence lineage, interruption recovery, experiment isolation, and transparent failures. The existing custom substrate implements these contracts without inheriting an external framework's hidden state or project semantics. Streamlit supplies an accessible local scientific interface while all consequential behavior remains callable through Python services or the CLI.

## Consequences

- Backend and UI remain independently testable.
- The workbench requires Streamlit 1.57 or newer and binds to localhost by default.
- Enterprise identity, remote access, and distributed workers remain deferred.
- New runtime capabilities must register executable handlers and tests; a registry label alone is insufficient.

