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

The models support multiple fragments per observation, reuse of one fragment across observations, explicit missing values, conflict grouping, and transitive derivation lineage. Project extensions are stored in dedicated extension fields rather than added to generalized classes.

## Artifact persistence

`ArtifactStore` calculates a SHA-256 digest of source bytes, writes content under `objects/<prefix>/<digest>.bin`, and stores metadata in SQLite. Identical content bytes share one immutable object, while every retrieval receives a distinct artifact identifier and retains its own URI, time, publisher, and metadata. This is an initial local implementation, not a complete acquisition archive or W3C PROV implementation.

## Lineage guarantees and limits

The current `LineageGraph` deterministically reconstructs observation, derivation, evidence-fragment, and source-artifact dependencies. It rejects cycles and missing observation/fragment mappings during traversal. It does not yet persist every evidence object in SQLite, enforce database-level referential integrity across all identifiers, model probabilistic uncertainty, or serialize a formal provenance standard.
