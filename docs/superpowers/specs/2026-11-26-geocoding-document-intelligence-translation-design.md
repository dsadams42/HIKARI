# Geocoding, Document Intelligence, and General Translation Design

**Date:** 2026-11-26

**Status:** Proposed for approval

## Intent

Extend HIKARI's generalized tool pool with provider-neutral forward and reverse geocoding,
auditable OCR and PDF layout/table extraction, broader tabular-file ingestion, and an immediately
installable general-purpose local translation model. These capabilities support scientific
information acquisition without embedding any PDT-, OASIS-, or other project-specific logic.

The central constraint remains scientific defensibility: original inputs stay authoritative,
derived OCR/translation/geocoding products retain provenance, uncertain results remain uncertain,
and no external or model-generated result silently becomes confirmed project knowledge.

## Goals

- Add forward and reverse geocoding through a replaceable provider interface whose first adapter is
  Nominatim.
- Comply with the public OpenStreetMap Nominatim usage policy when that endpoint is selected.
- Add deterministic layout and table extraction for machine-generated PDFs.
- Add optional OCR for scanned and mixed-content PDFs while preserving both original and derived
  artifacts.
- Parse CSV, TSV, UTF-8/UTF-8-BOM/UTF-16 text tables and common spreadsheet formats with stable
  sheet/row/column locations.
- Activate general-purpose local multilingual translation through the existing translation,
  persistence, policy, and review architecture.
- Make every external binary, model, provider, authorization, budget, quality warning, and
  scientific limitation inspectable through the CLI and workbench.

## Non-goals

- Bulk or systematic geocoding against the public Nominatim server.
- Address autocomplete.
- Treating a geocoder result as proof of entity identity or geographic truth.
- Handwriting recognition or guaranteed OCR of degraded scans.
- Guaranteed reconstruction of arbitrary visual PDF tables.
- Executing spreadsheet macros, formulas, embedded objects, or external workbook links.
- Claiming universal or scientifically validated translation quality.
- Automatically accepting OCR-, translation-, or geocoding-derived scientific observations.

## Selected approach

Use small provider interfaces around existing, maintained components:

1. A Nominatim HTTP adapter behind a generalized geocoding service.
2. The existing `pypdf` parser for baseline PDF inspection, `pdfplumber` for positioned text and
   machine-generated tables, and optional OCRmyPDF/Tesseract for scanned content.
3. Native delimited-text parsing plus `python-calamine` for XLS/XLSX/XLSM/XLSB/ODS workbooks.
4. Meta M2M-100 418M converted to CTranslate2 for a single many-to-many local translation route
   covering 100 languages and 9,900 directions.

This preserves HIKARI's provider boundaries, keeps normal local/text workflows lightweight, and
allows future providers to replace Nominatim, OCRmyPDF, pdfplumber, calamine, or M2M-100 without
changing project-package semantics.

### Alternatives considered

**Large document-understanding framework.** Docling or Unstructured could provide more formats in
one dependency family. Rejected for the initial implementation because it adds a large opaque
surface, makes exact evidence locations harder to reason about, and duplicates current ingestion
and provenance infrastructure.

**Hosted document and translation APIs.** These may perform better on difficult documents.
Rejected as the default because credentials, cost, external transfer, and data-governance
requirements conflict with a portable local research substrate. Future adapters remain possible.

**Pair-specific OPUS/Marian translation models.** These are smaller and may outperform a general
model for selected pairs. Retained as an optional future route, but not selected as the default
because a scientist should not need to install a new model for every common language pair.

**NLLB-200 distilled 600M.** It covers more languages, but its model license is noncommercial.
M2M-100 418M has lower language coverage but a permissive MIT model license and direct documented
CTranslate2 support, making it the safer default for an independent reusable framework.

## Capability contracts

Add the following generalized capabilities or operations to the registry:

- `geocoding`: `forward_geocode`, `reverse_geocode`, `rank_candidates`, `cache_lookup`.
- `document_parsing`: existing text/HTML/CSV/JSON/PDF parsing plus typed parse-quality results.
- `document_ocr`: `inspect_availability`, `ocr_pdf`, `preserve_derived_artifact`.
- `document_layout_extraction`: `extract_positioned_text`, `extract_pdf_tables`.
- `spreadsheet_parsing`: `inspect_workbook`, `extract_sheets`, `extract_cells`.

`language_identification` and `evidence_translation` remain the existing capability identifiers;
the change makes a real general model installable and executable instead of creating a second
translation architecture.

Project packages may require and configure these capabilities, but agents only receive operations
explicitly approved by the compiled workflow. Provider availability remains a runtime check.

## Geocoding design

### Provider-neutral records

Define immutable request, candidate, and resolution records containing:

- stable request and result identifiers;
- forward query or reverse coordinate;
- project/task/workflow identifiers;
- provider identifier, endpoint, and response timestamp;
- provider object identifier and source type;
- display name and structured address components;
- latitude, longitude, bounding box, and optional provider geometry;
- category/type, provider importance, attribution, and license text;
- normalized request digest and raw-response content hash;
- selection method, ambiguity, uncertainty, and review requirement;
- cache status and any warnings.

The geocoder returns candidates. The existing entity/spatial resolution layer decides whether a
candidate may be associated with a scientific entity. Similar names alone never authorize a merge.

### Nominatim adapter

The adapter supports `/search` and `/reverse` using `jsonv2` or `geocodejson`, a configurable base
URL, explicit timeout, bounded result count, preferred languages, optional bounded view box, and
structured query fields. It never uses the debug/details endpoint.

When configured for `https://nominatim.openstreetmap.org`, HIKARI enforces:

- at most one request per second across the local application;
- a project-configured identifying User-Agent and optional contact address;
- persistent caching keyed by normalized request and provider endpoint;
- single-threaded requests;
- visible OpenStreetMap attribution and license metadata;
- no autocomplete;
- no systematic grid, complete-POI, or recurring bulk queries;
- an explicit external-transfer authorization gate;
- rejection of confidential or policy-blocked query material.

The endpoint is configuration, not hardcoded scientific policy, so a self-hosted Nominatim or
another provider can replace the public service without rebuilding HIKARI.

### Failure behavior

Network errors, timeouts, rate limits, malformed responses, zero candidates, and ambiguous
candidates are explicit outcomes. HIKARI may retry within a bounded policy but must never fabricate
coordinates or silently select a low-confidence candidate.

## Document intelligence design

### Layered PDF pipeline

1. Preserve and hash the original PDF.
2. Inspect it with the current `pypdf` parser, retaining page count, metadata, images, extracted
   text, completeness, and warnings.
3. Use `pdfplumber` for positioned words, lines, rectangles, and table candidates on pages with a
   usable text layer.
4. If approved policy requires OCR for image-only or incomplete pages, invoke an OCR provider with
   page, pixel, runtime, language, and output-size budgets.
5. Preserve the OCR output as a derived artifact linked to the original, never as a replacement.
6. Run the normal parser and layout/table extractor over the derived searchable PDF.
7. Persist OCR engine/version/languages, invocation settings, page outcomes, warnings, and quality
   indicators.

OCRmyPDF is the initial orchestration provider and Tesseract is the initial OCR engine. The Python
extra can install OCRmyPDF, but system OCR binaries and language packs remain explicit operator
assets. The launcher and diagnostics detect them and provide platform-specific instructions; they
do not silently install privileged system software.

### Layout and tables

Extend evidence locations with an optional page-space bounding box and introduce immutable table
metadata. A table cell fragment retains:

- original or derived artifact identifier;
- page number;
- stable table identifier;
- row and column coordinates;
- bounding box where available;
- extraction method and settings digest;
- raw cell text;
- table-level completeness and warnings.

Table extraction is a candidate reconstruction, not a guarantee that visual semantics are correct.
Merged headers, spanning cells, footnotes, absent ruling lines, OCR errors, and reading-order
ambiguity produce warnings or human-review requirements. The system never silently flattens a
failed table into authoritative records.

## Delimited text and spreadsheet design

### Text encodings and delimiters

Support:

- UTF-8 and UTF-8 with BOM;
- UTF-16 LE/BE when a BOM is present;
- project- or user-declared legacy encodings;
- CSV, TSV, and semicolon-delimited text through bounded delimiter sniffing.

Undeclared byte streams that cannot be decoded safely do not silently fall back to a guessed legacy
encoding. An optional detector may propose an encoding with recorded diagnostics, but low-certainty
results require review or an explicit override. Parser output records the selected encoding,
delimiter, header interpretation, malformed-row warnings, and replacement-character count.

### Workbooks

Use `python-calamine` to read XLS, XLSX, XLSM, XLSB, and ODS into typed cell fragments without
executing workbook behavior. Retain workbook, sheet, row, and column locations and distinguish
formula text from cached values where the format exposes them. Enforce configurable maximum file
size, sheet count, row count, column count, and total cell count.

Macros are never executed. External links are never followed. Embedded objects are not treated as
inspected evidence. Password-protected, malformed, over-budget, unsupported, or partially parsed
workbooks fail or return incomplete status explicitly.

## General-purpose translation activation

### Default model

Add an approved catalog recipe for `facebook/m2m100_418M` pinned to an immutable upstream revision.
The model card identifies an MIT license and 100-language, many-to-many coverage. CTranslate2
documents direct M2M-100 conversion.

The operator flow is:

1. Install the `translation` optional dependency group containing CTranslate2, SentencePiece,
   Transformers conversion support, and model-download tooling.
2. Run a model installation command with explicit network authorization.
3. Download the pinned upstream snapshot without `trust_remote_code`.
4. Verify the upstream revision and expected file manifest.
5. Convert to CTranslate2 with deterministic settings and CPU-friendly quantization.
6. Save the tokenizer assets beside the converted model.
7. Compute and record the installed directory digest, license, source revision, conversion version,
   quantization, supported language set, and installation timestamp.
8. Perform a local smoke translation before marking the model available.

No model is downloaded implicitly during scientific execution. Installation is resumable and
transactional. A failed or interrupted conversion cannot become the active model.

### Provider changes

The existing CTranslate2 provider currently assumes one SentencePiece source/target pair per
catalog entry. Extend the catalog and provider strategy to support a many-to-many model with:

- one installed model covering an explicit set of ISO 639 language tags;
- a tokenizer kind and tokenizer configuration stored in the model manifest;
- source-language selection;
- forced target-language token/prefix generation;
- bounded input segmentation and output length;
- direct route checks against the model's supported language set;
- per-result model/revision/digest/quantization provenance.

Existing pair-specific model entries remain backward compatible.

### What “functional” means

After one authorized installation, a local HIKARI run can identify and translate supported
evidence between any supported M2M-100 language pair without Codex, an API key, or a network call.
The implementation must exercise real local translations from at least three language/script
families into English and one English-to-non-English route.

This does **not** mean:

- every language is covered;
- every detected language maps cleanly to a model tag;
- translation quality is uniform across language pairs;
- scientific terminology is necessarily correct;
- short, mixed-language, OCR-corrupted, or highly specialized passages are reliable;
- a preservation check proves semantic equivalence.

HIKARI therefore keeps the original fragment, literal translation, terminology interpretation,
warnings, model provenance, and human correction separate. Unsupported routes abstain. Material
ambiguity or failed scientific-token preservation requires review.

### Resource expectations

M2M-100 requires a substantial one-time download and temporary conversion space. The installer
must report the estimated transfer and disk requirement before proceeding. CPU operation is the
portable default; GPU acceleration may be configured later but is not required. Models are stored
outside the Git repository and never committed.

## Application integration

### Workflow

The compiler orders operations as applicable:

`acquisition → parsing/OCR/layout/spreadsheet extraction → language identification → translation → evidence extraction → entity/geographic resolution → transformation/synthesis → validation → coverage → review`

OCR, translation, and geocoding remain conditional operations. They execute only when the project
package, task, evidence, provider availability, authorization, and budgets allow them.

### CLI and workbench

Add diagnostics and operator controls for:

- Nominatim endpoint, User-Agent, authorization, cache, rate-limit status, and attribution;
- forward and reverse diagnostic lookups that do not promote observations;
- OCRmyPDF/Tesseract availability, versions, installed OCR languages, and a diagnostic parse;
- PDF layout/table inspection and warnings;
- workbook and delimited-text inspection;
- M2M-100 transfer estimate, installation, verification, supported languages, and diagnostic
  translation;
- provenance links from derived OCR, table, geocoding, and translation records to originals.

The workbench never exposes unrestricted filesystem paths, raw provider credentials, or hidden
holdout materials.

## Persistence and reproducibility

Persist geocoding requests/results, derived OCR artifacts, OCR events, layout/table records,
decoding metadata, workbook parse reports, model manifests, and translation records using the
existing SQLite/content-addressed-store patterns. Repeated requests with identical policy and input
digests are idempotent. Provider/model changes produce new derived records rather than overwriting
history.

Exports include original source identifiers, derived-artifact relationships, table/cell locations,
geocoding attribution, translation provenance, warnings, and review status.

## Security and governance

- Treat geocoding queries as external transfers; prohibit sensitive or unauthorized location text.
- Do not send a collection grid or perform systematic reverse lookup against public Nominatim.
- Restrict endpoints to HTTPS unless an explicitly approved local/self-hosted endpoint is used.
- Bound HTTP response bytes and reject redirects to disallowed hosts.
- Run OCR under time, page, pixel, language, and output limits.
- Never execute PDF actions, JavaScript, attachments, spreadsheet macros, formulas, or external
  links.
- Protect against decompression bombs, oversized sheets, extreme sparse ranges, malformed archives,
  and path traversal.
- Pin model source and revision; disable remote code; hash installed model assets.
- Preserve holdout and external-transfer boundaries across all new operations.

## Testing and acceptance

### Geocoding

- Deterministic replay tests cover forward/reverse success, ambiguity, no match, malformed response,
  timeout, rate-limit behavior, caching, attribution, and prohibited systematic use.
- An opt-in live test performs one bounded forward and one reverse lookup against public Nominatim
  only with explicit authorization and an identifying User-Agent.
- Entity resolution consumes candidates without silently approving ambiguous results.

### Documents and spreadsheets

- Fixtures cover text, HTML, UTF-8/BOM/UTF-16 CSV/TSV, XLS/XLSX/XLSM/XLSB/ODS, positioned PDF text,
  ruled and unruled tables, image-only PDFs, mixed PDFs, malformed files, and over-budget inputs.
- A scanned fixture produces a derived OCR artifact and page-aware evidence fragments when the OCR
  provider is available.
- Original artifacts and derived records reconstruct full lineage after restart.
- Formula, macro, external-link, and embedded-object behavior is never executed.

### Translation

- Unit tests retain deterministic fake providers for contracts and failure behavior.
- An actual installed M2M-100 model translates at least Spanish, Russian, and Arabic evidence into
  English and English into French, preserving model provenance and scientific-token checks.
- Unsupported, mixed, over-budget, invariant-breaking, and ambiguous inputs abstain or require
  review as configured.
- Interrupted installation and translation resume without corrupt or duplicate active records.

### System

- CLI and workbench expose all new diagnostics and provenance.
- Full deterministic tests, type checking, project verification, and security tests pass.
- Live Nominatim, real OCR, and real translation results are reported separately from mock/replay
  infrastructure tests.

## Known limitations after implementation

- Public Nominatim remains unsuitable for bulk geocoding and can change or withdraw access.
- OSM coverage, naming, boundaries, and tags vary geographically; results require scientific review.
- OCR quality depends on scan resolution, language packs, orientation, noise, and document layout.
- pdfplumber works best on machine-generated PDFs and cannot guarantee table semantics.
- Calamine extracts workbook values/structure but does not reproduce Excel's complete calculation or
  rendering behavior.
- M2M-100 covers 100 languages, not all languages, and quality varies by pair and domain.
- A general translation model may mishandle rare scientific terminology; glossary interpretation
  and review remain necessary.
- None of these tools establishes independent scientific validity.

## References informing the selection

- Nominatim public usage policy: https://operations.osmfoundation.org/policies/nominatim/
- Nominatim search/reverse API: https://nominatim.org/release-docs/latest/api/Search/
- OCRmyPDF runtime dependencies: https://ocrmypdf.readthedocs.io/en/stable/maintainers.html
- Tesseract language installation: https://tesseract-ocr.github.io/tessdoc/Installation
- pdfplumber table extraction: https://github.com/jsvine/pdfplumber/blob/stable/README.md
- python-calamine: https://pypi.org/project/python-calamine/
- CTranslate2 Transformers/M2M-100 support: https://opennmt.net/CTranslate2/guides/transformers
- M2M-100 model card: https://huggingface.co/facebook/m2m100_418M
