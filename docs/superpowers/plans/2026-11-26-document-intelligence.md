# Document Intelligence and Spreadsheet Parsing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add safe encoding-aware tabular ingestion, common workbook parsing, PDF layout/table extraction, and optional OCR with complete derived-artifact lineage.

**Architecture:** The existing `DocumentIngestor` becomes a bounded pipeline over focused parser/provider modules. Original artifacts remain immutable; OCR outputs and layout/table structures are derived records linked to their source. Python-calamine handles workbooks, pdfplumber handles text-layer layout/tables, and OCRmyPDF/Tesseract remains an optional diagnosed provider.

**Tech Stack:** Python 3.12, Pydantic 2, pypdf 7, pdfplumber 0.11+, python-calamine 0.9+, optional OCRmyPDF 17/Tesseract 5, SQLite, Pytest, Streamlit 1.57+

**Spec:** `docs/superpowers/specs/2026-11-26-geocoding-document-intelligence-translation-design.md`

## Global Constraints

- Never execute PDF actions, attachments, JavaScript, workbook macros/formulas, embedded objects, or external links.
- Preserve original bytes and distinguish original, OCR-derived, layout-derived, and cell-derived evidence.
- Fail or mark incomplete when decoding/parsing quality is insufficient; never silently guess scientific content.
- Bound file bytes, pages, pixels, sheets, rows, columns, cells, runtime, and output bytes.
- OCR system binaries/languages are diagnosed and operator-installed, not silently installed with privilege.

## Review Focus

- Sparse workbooks declaring extreme used ranges must hit budgets before materializing millions of cells; Task 2 tests this.
- UTF-16 without a BOM or uncertain legacy encodings must not be silently misdecoded; Task 1 tests explicit failure/review.
- OCR on a mixed PDF must not duplicate an existing text layer; Task 4 tests skip-text behavior and deduplication.
- A visual table with merged headers must retain warnings instead of presenting a confident flat schema; Task 3 tests table quality.
- OCR or workbook parser failure after artifact preservation must not commit partial derived evidence; Task 4 tests transactionality.

---

### Task 1: Encoding-aware delimited text parsing

**Files:**
- Create: `src/hikari/evidence/decoding.py`
- Modify: `src/hikari/evidence/parsing.py`
- Modify: `src/hikari/evidence/models.py`
- Test: `tests/evidence/test_delimited_parsing.py`
- Test: `tests/security/test_document_boundaries.py`

**Interfaces:**
- Produces: `TextDecodingPolicy`, `DecodedText`, `DelimitedTextPolicy`, and `decode_text(content, policy)`.
- Extends `ParseResult` with encoding, delimiter, replacement-count, and parse-quality metadata without breaking existing payloads.

- [ ] **Step 1: Write failing tests** for UTF-8, UTF-8 BOM, UTF-16 LE/BE BOM, CSV/TSV/semicolon delimiters, quoted newlines, malformed rows, declared Windows-1252, undeclared invalid bytes, delimiter ambiguity, and size/field limits.
- [ ] **Step 2: Run focused tests** and observe failures from current UTF-8-only decoding.
- [ ] **Step 3: Implement strict BOM/declared decoding and bounded delimiter sniffing**; never guess an undeclared legacy encoding as complete.
- [ ] **Step 4: Run focused tests, existing parsing tests, and type checks**; expect all pass.
- [ ] **Step 5: Commit** with `feat: parse encoded delimited evidence safely`.

### Task 2: Spreadsheet parser and evidence locations

**Files:**
- Create: `src/hikari/evidence/spreadsheets.py`
- Modify: `src/hikari/evidence/parsing.py`
- Modify: `src/hikari/evidence/models.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Test: `tests/evidence/test_spreadsheets.py`
- Test: `tests/security/test_document_boundaries.py`

**Interfaces:**
- Produces: `SpreadsheetPolicy`, `WorkbookParseReport`, `SheetParseReport`, and `parse_workbook(artifact, content, policy)`.
- Adds cell locations carrying sheet, one-based row/column, original scalar type, and formula/cached-value warnings.

- [ ] **Step 1: Write failing fixtures/tests** for XLS, XLSX, XLSM, XLSB, and ODS; multiple/hidden sheets; dates, booleans, blanks, merged cells, formula text/cached values; malformed/password files; macros/external links; and all budgets.
- [ ] **Step 2: Run focused tests** and verify unsupported-media failures.
- [ ] **Step 3: Add pinned python-calamine dependency and implement byte-stream parsing** with `from_filelike`, iterative bounded rows, stable fragments, metadata, and explicit unsupported behavior.
- [ ] **Step 4: Run focused/existing parsing tests and type checks**; expect all pass.
- [ ] **Step 5: Commit** with `feat: ingest common scientific spreadsheets`.

### Task 3: PDF layout and candidate table extraction

**Files:**
- Create: `src/hikari/evidence/pdf_layout.py`
- Modify: `src/hikari/evidence/models.py`
- Modify: `src/hikari/evidence/parsing.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Test: `tests/evidence/test_pdf_layout.py`
- Test: `tests/security/test_document_boundaries.py`

**Interfaces:**
- Produces: `BoundingBox`, `PdfLayoutPolicy`, `PdfTable`, `PdfTableCell`, `PdfLayoutResult`, and `extract_pdf_layout(artifact, content, policy)`.
- Extends `EvidenceLocation` with optional page-space bounding box and stable table/cell coordinates.

- [ ] **Step 1: Write failing rendered-PDF tests** for positioned words, ruled/unruled candidate tables, multiple tables/pages, merged headers, empty/image-only pages, malformed PDFs, and page/object/table limits.
- [ ] **Step 2: Run focused tests** and verify missing-layout failures.
- [ ] **Step 3: Add pinned pdfplumber dependency and implement layout/table extraction** with settings digests, stable IDs, quality warnings, and no claim of comprehensive semantics.
- [ ] **Step 4: Run focused tests plus current PDF parser tests and type checks**; expect all pass.
- [ ] **Step 5: Commit** with `feat: extract PDF layout and candidate tables`.

### Task 4: Optional OCR provider and derived-artifact persistence

**Files:**
- Create: `src/hikari/ocr/models.py`
- Create: `src/hikari/ocr/base.py`
- Create: `src/hikari/ocr/ocrmypdf_provider.py`
- Create: `src/hikari/ocr/__init__.py`
- Modify: `src/hikari/evidence/ingestion.py`
- Modify: `src/hikari/persistence/database.py`
- Modify: `src/hikari/persistence/models.py`
- Modify: `src/hikari/persistence/repository.py`
- Modify: `pyproject.toml`
- Test: `tests/ocr/test_ocrmypdf_provider.py`
- Test: `tests/persistence/test_document_processing.py`
- Test: `tests/integration/test_ocr_ingestion.py`

**Interfaces:**
- Produces: `OcrPolicy`, `OcrAvailability`, `OcrRequest`, `OcrResult`, `OcrProvider`, and `OcrMyPdfProvider`.
- Produces: persisted `DocumentProcessingRecord` linking original and derived artifact IDs, engine/version/languages/settings/warnings.
- Extends `DocumentIngestor` with optional `ocr_provider` and a policy-controlled two-stage parse.

- [ ] **Step 1: Write failing provider/persistence/integration tests** using an injected deterministic OCR provider, plus opt-in real OCR fixtures for image-only and mixed PDFs, missing binary/language, timeout, output limit, duplicate text, interruption, and restart lineage.
- [ ] **Step 2: Run focused tests** and observe missing-provider/migration failures.
- [ ] **Step 3: Implement provider diagnostics, bounded OCRmyPDF API execution, derived artifact storage, atomic processing records, and downstream layout parsing**; do not auto-install binaries.
- [ ] **Step 4: Run focused tests, real OCR test when dependencies exist, and type checks**; report actual versus skipped provider evidence accurately.
- [ ] **Step 5: Commit** with `feat: add auditable OCR document processing`.

### Task 5: Capability, workflow, CLI, and workbench integration

**Files:**
- Modify: `src/hikari/core/capabilities.py`
- Modify: `src/hikari/core/capability_registry.py`
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/compiler/compiler.py`
- Modify: `src/hikari/application/services.py`
- Modify: `src/hikari/cli.py`
- Create: `src/hikari/workbench/app_pages/documents.py`
- Modify: `src/hikari/workbench/app.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Modify: `Launch HIKARI.bat`
- Modify: `Launch HIKARI.command`
- Test: `tests/application/test_document_tools_cli.py`
- Test: `tests/integration/test_document_workflow.py`
- Test: `tests/integration/test_document_multilingual_workflow.py`
- Test: `tests/workbench/test_document_workbench.py`

**Interfaces:**
- Produces capabilities `document_parsing`, `document_ocr`, `document_layout_extraction`, and `spreadsheet_parsing` with compiler ordering before language/extraction.
- Produces CLI `documents status` and `documents inspect`; launcher diagnostics report optional OCR availability without repeated installation.

- [ ] **Step 1: Write failing capability/package/compiler/workflow/CLI/workbench tests** for conditional OCR, workbook/table fragments reaching extraction, OCR-derived multilingual fragments flowing through identification/translation, provider absence as an explicit capability gap, and original/derived evidence inspection.
- [ ] **Step 2: Run focused tests** and verify missing-integration failures.
- [ ] **Step 3: Implement thin integration surfaces** and preserve existing simple parsing behavior when new policies are absent.
- [ ] **Step 4: Run focused tests and Streamlit AppTest**; expect all pass without new warnings.
- [ ] **Step 5: Commit** with `feat: integrate document intelligence tools`.

### Task 6: Documentation and verification

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture.md`
- Modify: `docs/evidence_model.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/open_source_review.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/phase_iv_completion_ledger.json`

**Interfaces:**
- Documents exact supported formats, optional system dependencies, security limits, launcher behavior, and tested limitations.

- [ ] **Step 1: Update docs and ledger** distinguishing deterministic parsing, provider-backed OCR, and scientific effectiveness.
- [ ] **Step 2: Run all document/OCR/security/workbench tests and inspect representative artifacts** for source locations and lineage.
- [ ] **Step 3: Run full `pytest -q`, `uvx ty check src`, `tests/verify-project.ps1`, JSON validation, and `git diff --check`**; expect green except accurately gated live OCR skips.
- [ ] **Step 4: Commit** with `docs: document expanded evidence ingestion`.
