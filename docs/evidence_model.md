# Generalized Evidence Model

## Implemented objects

| Object | Role |
|---|---|
| `SourceArtifact` | Immutable acquired source metadata and content hash. |
| `EvidenceFragment` | A cited portion of an artifact with page, section, table, row/column, character, or spatial location. |
| `Entity` | A project-typed subject without embedding domain types in core code. |
| `Claim` | A direct or interpreted source assertion tied to fragments. |
| `Observation` | A structured value, context, uncertainty, missingness, conflict group, and supporting fragments. |
| `Derivation` | A rule-governed output observation with explicit input observations and assumptions. |
| `ReviewDecision` | Accepted, rejected, unresolved, or human-review state with rationale. |
| `CollectionTask` | An acquisition objective and observable execution history. |

The models support draft, requires-review, accepted, rejected, corrected, and unresolved review states; multiple fragments per observation; reuse of one fragment across observations; explicit missing values; conflict grouping; and transitive derivation lineage. Project extensions are stored in dedicated extension fields rather than added to generalized classes.

## Controlled evidence parsing

Phase II deterministic parsers produce fragments for plain text, visible HTML text, CSV cells, and JSON scalar values. Text fragments retain character offsets, HTML fragments identify the visible-document section, CSV fragments retain table/row/column, and JSON fragments retain JSON Pointer sections. Every fragment identifier is derived from the artifact, location, and content. UTF-8 decoding and structural parse failures are explicit.

PDF parsing is not implemented. A PDF remains a preserved `SourceArtifact`, but HIKARI raises an incomplete-parser error rather than claiming that its evidence was inspected.

## Artifact persistence

`ArtifactStore` calculates a SHA-256 digest of source bytes, writes content under `objects/<prefix>/<digest>.bin`, and stores metadata in SQLite. Identical content bytes share one immutable object, while every retrieval receives a distinct artifact identifier and retains its own URI, time, publisher, and metadata. Reads verify the stored bytes against the recorded digest and fail explicitly after tampering.

`ScientificRepository` provides the Phase III transactional metadata boundary. It persists package and task associations, artifacts, fragments, entities, claims, observations, derivations, validations, reviews, corrections, adaptation runs, and evaluation runs. SQLite foreign keys protect evidence and derivation references. Observation writes accept stable idempotency keys: replaying identical content is harmless, while reusing a key for different scientific content fails. Corrections create new observations and append history rather than overwriting the original.

## Lineage guarantees and limits

The in-memory `LineageGraph` and repository-backed lineage traversal deterministically reconstruct observation, derivation, evidence-fragment, and source-artifact dependencies. Persisted lineage additionally retains the project-package digest, workflow run, and scientific rule identifiers. It rejects cycles and missing observation/fragment mappings during traversal and remains reconstructable after application restart.

The scientific repository does not yet make filesystem payload creation and SQLite metadata insertion one indivisible transaction; an interrupted artifact write may leave an unreferenced content object, which is safe but requires later garbage collection. Formal W3C PROV serialization and probabilistic uncertainty propagation remain deferred.
