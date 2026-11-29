# 0006. Preserve scientific intent as a versioned adaptation input

## Decision

Use an append-only SQLite intake history and an inspectable scientific task
brief. Feed the brief into existing demonstration, objective, and hybrid
adaptation. Store scientific decisions in the existing knowledge ledger and
link the brief by digest from the resulting package. Use workflow-scoped
lifecycle stores in the browser alongside the existing project scope.
Version and explicitly confirm shared project conventions separately.

## Alternatives

A chat-only history would be easier to build but would leave the project without
replayable reasoning inputs or stage-specific scientific approvals. A new
project/workflow persistence schema would simplify cross-workflow querying but
would migrate legacy packages and runs before the elicitation contract has
been evaluated. Scoped stores let the browser retain independent approval,
run, evidence and review histories using the current lifecycle.

Typed report utilities use operator interfaces with their own input contracts.
The compiler reports missing automatic adapters. This keeps observation exports
distinct from audit, crosswalk and feasibility outputs and prevents a candidate
from silently substituting one deliverable for another.

## Consequences

Shared conventions are pinned to the exact policy version in the brief.
Adoption and package regeneration are explicit. Capability availability,
scientific decisions and authorization can block different phases. A local
identifier records a scientist's action and provides no institutional
authentication. Cross-workflow analytics and formal semantic conflict checking
remain follow-up work.
