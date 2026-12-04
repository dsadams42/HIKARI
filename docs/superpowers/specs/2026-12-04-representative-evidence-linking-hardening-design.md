# Representative Evidence Linking Hardening Design

## Intent

HIKARI should verify enough representative historical evidence to support project
adaptation without exhaustively adjudicating every cell in a historical output table.
The current generic preparation remains intentionally broad, but semantic linking must
be bounded, resumable, and aligned with the evidence adaptation can consume.

## Goals

- Select a deterministic, diverse claim sample across fields and observations.
- Prioritize already verified links without narrowing selection to project-specific names.
- Batch several citation scopes into one reasoning request.
- Persist progress after every batch and skip completed batches on rerun.
- Report operational evidence readiness without implying scientific sufficiency.
- Ensure adaptation prioritizes the same representative verified evidence.

## Non-goals

- Do not infer PDT, OASIS, formula, facility, or other benchmark-specific semantics.
- Do not mark every output cell as scientifically important.
- Do not make model concurrency mandatory.
- Do not equate operational linking completeness with scientific correctness.

## Chosen Approach

Create one shared deterministic selector used by linking and adaptation. It selects at
most 32 claims per demonstration with a greedy balance across field names and observation
IDs. Claims with verified links rank first; remaining claims are chosen for diversity.

The linker groups up to four citation scopes per request. Stable batch identifiers include
the selected claim IDs, scope IDs, and source content hashes. After each terminal batch,
HIKARI merges valid links into the source packet and atomically writes a checkpoint. A
rerun skips a batch only when its stable identifier is present in the compatible
checkpoint.

Readiness is operational and explicit:

- `ready`: all planned batches completed and the configurable minimum verified claims and
  observations were reached.
- `partial`: some work completed or some verified evidence exists, but the operational
  threshold or batch completion condition was not reached.
- `unavailable`: no representative claim obtained verified evidence.

Defaults are eight verified representative claims and two represented observations,
bounded downward when the demonstration contains fewer candidates or observations.

## Alternatives Considered

1. **Exhaustive row-by-row linking.** Scientifically cautious but too slow and wasteful;
   rejected after the live corpus pass.
2. **Concurrent exhaustive linking.** Improves wall time but not reasoning cost and may
   overload a local backend; deferred.
3. **Representative batched linking.** Chosen because it reduces both calls and unused
   evidence while preserving genericity and inspectability.

## Compatibility

Existing schema-v2 packets remain valid. Checkpoint and readiness files are additive.
Legacy demonstrations without source packets remain loadable. Existing verified links are
preserved and prioritized.

## Failure Behavior

Malformed or contradictory model output remains fail-closed. A terminal failed batch is
checkpointed with its validation errors so an interrupted corpus does not repeat work
silently. Source or candidate changes produce new batch identifiers and invalidate stale
completion records naturally.

