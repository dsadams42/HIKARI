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

## Layered validation

Technical and scientific validity are represented separately. Deterministic validation checks evidence-reference integrity, declared value types, unit dimensionality, authoritative ranges, and allowed categories. An explicitly missing value remains technically well-formed when it has a missing reason; it proceeds to an insufficient-evidence disposition rather than becoming a malformed record. Tentative constraints can generate warnings and human review but cannot reject or approve an observation.

Scientific validation has explicit dispositions for supported draft, unsupported, conflicting, insufficient evidence, additional acquisition, human review, unresolved interpretation, and technical rejection. Optional semantic support assessment uses one bounded, schema-validated reasoning request with no tools and treats cited content as untrusted data. Model support never makes a record authoritative: even a supported result remains a draft requiring human review. Backend failure also requires review rather than default acceptance.

## Human review and export

Human decisions are immutable events containing the reviewer identifier, rationale, timestamp, prior state, and resulting state. Acceptance and rejection are terminal. Deferral can be resolved later. Correction creates a new draft observation in the same transaction as the correction event while retaining the original observation and its complete lineage; the corrected observation requires its own explicit acceptance.

Scientific export separates draft, accepted, rejected, corrected-history, and unresolved records. Accepted records are checked against the project output schema before export. CSV and JSON data are accompanied by a portable provenance manifest containing lineage, package and workflow identifiers, review history, and corrections. Reviewed and unreviewed observations are therefore never silently mixed.

## Controlled evidence parsing

`DocumentIngestor` provides one preservation-and-parsing interface for plain text, visible HTML text, bounded delimited text, common scientific spreadsheets, JSON scalar values, and PDFs. Text fragments retain character offsets, HTML fragments identify the visible-document section, table fragments retain sheet/table/row/column and scalar type, JSON fragments retain JSON Pointer sections, and PDF fragments retain page numbers and optional bounding boxes. Every fragment identifier is derived from the artifact, location, and content. UTF-8, BOM-declared UTF-16, and explicitly declared allowlisted encodings are supported; undeclared legacy encodings and ambiguous delimiters fail closed.

PDF parsing uses `pypdf` for conservative page text and `pdfplumber` for positioned words and ruled-table candidates. HIKARI records document metadata, page extraction reports, image presence, warnings, and a conservative classification. Candidate tables are heuristic and require review. Optional OCRmyPDF/Tesseract processing is restricted to image-only or unextractable PDFs, retains the original artifact, writes a separately hashed derived PDF, and records processing lineage. OCR system dependencies are never installed by ordinary launch or scientific workflow code.

The dependency is a pure-Python, BSD-3-Clause maintained library. The current contract is documented by the [pypdf text-extraction guide](https://pypdf.readthedocs.io/en/latest/user/extract-text.html) and [pypdf package record](https://pypi.org/project/pypdf/).

## Artifact persistence

`ArtifactStore` calculates a SHA-256 digest of source bytes, writes content under `objects/<prefix>/<digest>.bin`, and stores metadata in SQLite. Identical content bytes share one immutable object, while every retrieval receives a distinct artifact identifier and retains its own URI, time, publisher, and metadata. Reads verify the stored bytes against the recorded digest and fail explicitly after tampering.

`ScientificRepository` provides the Phase III transactional metadata boundary. It persists package and task associations, artifacts, fragments, entities, claims, observations, derivations, validations, reviews, corrections, adaptation runs, and evaluation runs. SQLite foreign keys protect evidence and derivation references. Observation writes accept stable idempotency keys: replaying identical content is harmless, while reusing a key for different scientific content fails. Corrections create new observations and append history rather than overwriting the original.

## Lineage guarantees and limits

The in-memory `LineageGraph` and repository-backed lineage traversal deterministically reconstruct observation, derivation, evidence-fragment, and source-artifact dependencies. Persisted lineage additionally retains the project-package digest, workflow run, and scientific rule identifiers. It rejects cycles and missing observation/fragment mappings during traversal and remains reconstructable after application restart.

The scientific repository does not yet make filesystem payload creation and SQLite metadata insertion one indivisible transaction; an interrupted artifact write may leave an unreferenced content object, which is safe but requires later garbage collection. Formal W3C PROV serialization and probabilistic uncertainty propagation remain deferred.

## Multilingual provenance

`LanguageIdentification` records the source fragment, detector/version, candidates,
mixed-language spans, score semantics, warnings, and indeterminate state. Scores are
provider-relative, not calibrated probabilities. `TranslationRecord` links the original
fragment and identification to literal translated text, provider/model digests, route,
preservation checks, warnings, disposition, and review state. `TranslationInterpretation` is a
separate optional record for glossary-aware terminology, alternatives, and warnings; it cannot
replace the original fragment or literal translation.

Claims and observations may cite translation and interpretation identifiers alongside original
evidence fragments. SQLite link tables preserve these relationships, repository traversal
reconstructs them after restart, and provenance export includes the full records. A missing
model fails before batch persistence; a failed preservation check persists as a review-requiring
warning instead of silently accepting an altered quantity.

The operational general provider uses a pinned M2M-100 model locally through CTranslate2.
Its literal output remains a derived aid: the original fragment is retained as the citation
authority, exact model revision and installed-directory digest are recorded, and every
translation is subject to deterministic scientific-token checks and human review. Exact
two- or three-letter model codes are supported; regional tags are not silently collapsed to
another language route.
