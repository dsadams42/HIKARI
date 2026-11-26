# Multilingual Evidence Processing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add explicit local language detection, auditable evidence translation, terminology-aware interpretation, and multilingual workflow execution without coupling HIKARI to Codex or one language pair.

**Architecture:** Immutable multilingual records sit between parsed `EvidenceFragment` objects and bounded evidence extraction. Provider protocols isolate Lingua and CTranslate2 from HIKARI contracts; a typed project-package language policy controls routing, budgets, validation, and review, while original fragments remain authoritative. SQLite persistence, the existing workflow runtime, CLI, and Streamlit workbench expose the same records and provenance.

**Tech Stack:** Python 3.12, Pydantic 2, SQLite, Lingua, CTranslate2, SentencePiece-compatible model assets, Pytest, Streamlit 1.57+

**Spec:** `docs/superpowers/specs/2026-11-26-multilingual-evidence-processing-design.md`

## Global Constraints

- Preserve original evidence fragments unchanged; translations and interpretations are derived immutable records.
- Use BCP 47-compatible language tags throughout; no contract may assume Russian or English.
- Keep language identification, literal translation, scientific interpretation, and scientific validation distinct.
- Never download a model during a scientific run; installation is a separate explicit operator action.
- A selectable model requires an upstream revision, license, SHA-256 digest, supported route, and validated local path.
- Local providers are the default; future network providers must use explicit external-transfer authorization.
- Unsupported routes, failed preservation checks, and unresolved ambiguity must abstain or require review.
- Do not execute downloaded scripts or arbitrary model code.
- Keep all generated scientific observations in draft/review states under existing HIKARI policy.

## Review Focus

- Very short or numeric-only fragments must return an explicit indeterminate identification, not an invented language; Task 3 tests this.
- Mixed-language fragments without reliable spans must remain visibly ambiguous and require review; Task 3 tests this.
- Translation that drops a negative sign, decimal, date, coordinate, URL, or protected identifier must fail preservation validation; Task 3 tests this.
- A missing, corrupt, or wrong-language model asset must not start a workflow operation or leave partial records; Tasks 4 and 6 test this.
- Workflow interruption after translation must resume idempotently without a second translation record or reasoning call; Task 6 tests this.

---

### Task 1: Multilingual contracts and capability vocabulary

**Files:**
- Create: `src/hikari/multilingual/__init__.py`
- Create: `src/hikari/multilingual/models.py`
- Create: `src/hikari/multilingual/base.py`
- Create: `src/hikari/multilingual/testing.py`
- Modify: `src/hikari/core/capabilities.py`
- Modify: `src/hikari/core/capability_registry.py`
- Modify: `src/hikari/evidence/models.py`
- Modify: `src/hikari/evidence/__init__.py`
- Test: `tests/multilingual/test_contracts.py`
- Test: `tests/core/test_capability_registry.py`

**Interfaces:**
- Produces: `LanguageCandidate`, `LanguageSpan`, `LanguageIdentification`, `TranslationRequest`, `TranslationResult`, `TranslationRecord`, `TranslationInterpretation`, `PreservationCheck`, `TranslationDisposition`, `LanguageDetector`, `TranslationProvider`, `FakeLanguageDetector`, and `FakeTranslationProvider`.
- Produces: new capability identifiers `language_identification` and `evidence_translation`.
- Produces: backward-compatible `translation_record_ids` and `translation_interpretation_ids` on `Claim` and `Observation`.

- [ ] **Step 1: Write failing contract tests**

Add tests asserting valid BCP 47-style tags (`ru`, `es-419`, `zh-Hant`), rejection of malformed tags, immutable source-fragment references, provider/model metadata, separate literal and interpreted text, and deterministic fake-provider call records.

- [ ] **Step 2: Run the contract tests and verify failure**

Run: `pytest tests/multilingual/test_contracts.py tests/core/test_capability_registry.py -q`

Expected: FAIL because the multilingual package and capability identifiers do not exist.

- [ ] **Step 3: Implement the models and protocols**

Use these provider signatures:

```python
class LanguageDetector(Protocol):
    detector_id: str
    def identify(self, text: str, *, candidate_languages: tuple[str, ...] = ()) -> LanguageIdentification: ...

class TranslationProvider(Protocol):
    provider_id: str
    def supports(self, source_language: str, target_language: str) -> bool: ...
    def translate(self, request: TranslationRequest) -> TranslationResult: ...
```

Provider-specific scores must include a `score_description`; no field is named calibrated probability or confidence.

- [ ] **Step 4: Register capability definitions**

Add purposes and operations `identify`, `identify_spans`, `translate`, and `validate_preservation`. Keep provider/model availability separate from vocabulary registration.

- [ ] **Step 5: Run focused tests**

Run: `pytest tests/multilingual/test_contracts.py tests/core/test_capability_registry.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/hikari/multilingual src/hikari/core src/hikari/evidence tests/multilingual tests/core/test_capability_registry.py
git commit -m "feat: define multilingual evidence contracts"
```

### Task 2: Transactional multilingual persistence and lineage

**Files:**
- Modify: `src/hikari/persistence/repository.py`
- Modify: `src/hikari/persistence/lineage.py`
- Modify: `src/hikari/review/export.py`
- Test: `tests/persistence/test_multilingual_repository.py`
- Test: `tests/review/test_review_export.py`

**Interfaces:**
- Consumes: immutable multilingual records from Task 1.
- Produces: `ScientificTransaction.add_language_identification()`, `add_translation()`, and `add_translation_interpretation()`.
- Produces: `ScientificRepository.get_language_identification()`, `get_translation()`, `get_translation_interpretation()`, and fragment/observation lookup methods.
- Produces: `PersistedLineage.translation_ids` and `translation_interpretation_ids`.

- [ ] **Step 1: Write failing persistence tests**

Test atomic insertion, duplicate-idempotent insertion, conflicting-content rejection, foreign-key rejection for unknown fragments, correction through superseding records, application restart retrieval, and lineage reconstruction from an observation to translation and original artifact.

- [ ] **Step 2: Verify persistence tests fail**

Run: `pytest tests/persistence/test_multilingual_repository.py tests/review/test_review_export.py -q`

Expected: FAIL because the schema and repository methods are absent.

- [ ] **Step 3: Add normalized tables and transaction methods**

Create `language_identifications`, `translations`, and `translation_interpretations` tables plus observation/claim link tables. Store complete Pydantic JSON and indexed foreign keys. Use the repository's existing transaction and idempotency patterns.

- [ ] **Step 4: Extend lineage and export**

Export original fragment content, literal translations, interpretation records, model provenance, preservation checks, and review status without replacing existing evidence references.

- [ ] **Step 5: Run focused tests**

Run: `pytest tests/persistence/test_multilingual_repository.py tests/persistence/test_repository.py tests/review/test_review_export.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/hikari/persistence src/hikari/review tests/persistence tests/review/test_review_export.py
git commit -m "feat: persist multilingual evidence lineage"
```

### Task 3: Lingua detection and deterministic preservation validation

**Files:**
- Create: `src/hikari/multilingual/lingua_detector.py`
- Create: `src/hikari/multilingual/preservation.py`
- Modify: `pyproject.toml`
- Test: `tests/multilingual/test_lingua_detector.py`
- Test: `tests/multilingual/test_preservation.py`

**Interfaces:**
- Consumes: `LanguageDetector`, `LanguageIdentification`, `TranslationRequest`, and `PreservationCheck` from Task 1.
- Produces: `LinguaLanguageDetector.__init__(languages: tuple[str, ...] = ())` and `.identify(...)`.
- Produces: `validate_preservation(source: str, translated: str, *, protected_terms: tuple[str, ...] = ()) -> tuple[PreservationCheck, ...]`.

- [ ] **Step 1: Add the optional local multilingual dependencies**

Add a `multilingual` optional dependency group containing compatible major-version ranges for `lingua-language-detector`, `ctranslate2`, and its tokenizer dependency. Keep base installation usable without model inference.

- [ ] **Step 2: Write failing detector tests**

Cover English, Spanish, Russian, Arabic, and Chinese text; candidate-language restriction; short/numeric-only indeterminate results; mixed Russian/English text; provider/version metadata; and no network access.

- [ ] **Step 3: Write failing preservation tests**

Cover retained and dropped numbers, negative signs, decimals, units, ISO dates, coordinates, URLs, identifiers, citation markers, protected Cyrillic names, and deterministic repeatability.

- [ ] **Step 4: Run tests and verify failure**

Run: `pytest tests/multilingual/test_lingua_detector.py tests/multilingual/test_preservation.py -q`

Expected: FAIL because the implementations do not exist.

- [ ] **Step 5: Implement detection and validation**

Normalize tags at the adapter boundary, expose Lingua scores with their documented semantics, and return an explicit indeterminate/review-required result for insufficient or mixed text without reliable segmentation.

- [ ] **Step 6: Run focused tests**

Run: `pytest tests/multilingual/test_lingua_detector.py tests/multilingual/test_preservation.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add pyproject.toml src/hikari/multilingual tests/multilingual
git commit -m "feat: detect languages and validate translations"
```

### Task 4: Licensed model catalog and CTranslate2 provider

**Files:**
- Create: `src/hikari/multilingual/catalog.py`
- Create: `src/hikari/multilingual/ctranslate2_provider.py`
- Create: `src/hikari/multilingual/catalog.json`
- Test: `tests/multilingual/test_catalog.py`
- Test: `tests/multilingual/test_ctranslate2_provider.py`
- Test: `tests/integration/test_live_local_translation.py`

**Interfaces:**
- Consumes: `TranslationProvider`, `TranslationRequest`, and `TranslationResult` from Task 1.
- Produces: `ModelCatalogEntry`, `InstalledModel`, `ModelCatalog`, `ModelStore`, and `CTranslate2TranslationProvider`.
- Produces: `ModelStore.register_local(entry_id: str, path: Path) -> InstalledModel` and `install(entry_id: str, *, authorize_download: bool) -> InstalledModel`.
- Produces: `CTranslate2TranslationProvider.translate(request: TranslationRequest) -> TranslationResult`.

- [ ] **Step 1: Write failing catalog tests**

Require source/target tags, immutable revision, license, expected SHA-256, artifact URL, model format, and size. Test path traversal, missing metadata, wrong digest, unauthorized download, partial download cleanup, corrupt archive, and no downloaded-code execution.

- [ ] **Step 2: Write failing provider tests with an injected runtime**

Test supported and unsupported routes, UTF-8 text, direct-route metadata, deterministic model selection, runtime errors, empty output, and preservation of request identifiers. Inject tokenizer and translator factories so deterministic tests do not require model downloads.

- [ ] **Step 3: Run tests and verify failure**

Run: `pytest tests/multilingual/test_catalog.py tests/multilingual/test_ctranslate2_provider.py -q`

Expected: FAIL because catalog and provider implementations do not exist.

- [ ] **Step 4: Implement model store and provider**

Use atomic temporary downloads, SHA-256 validation before extraction, destination containment checks, and manifest persistence. Accept only CTranslate2 directories with declared tokenizer files. Lazy-load one translator per immutable model digest.

- [ ] **Step 5: Add opt-in real-model verification**

The integration test reads installed catalog routes and skips with an explicit reason unless two licensed routes from different language/script families are present. For each present route, assert non-empty translation, persisted model digest, and passed numeric/date preservation fixtures. Never count this skip as model verification.

- [ ] **Step 6: Run focused deterministic tests**

Run: `pytest tests/multilingual/test_catalog.py tests/multilingual/test_ctranslate2_provider.py -q`

Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add src/hikari/multilingual tests/multilingual tests/integration/test_live_local_translation.py
git commit -m "feat: add local translation model providers"
```

### Task 5: Project-package language policy and compilation

**Files:**
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/compiler/compiler.py`
- Modify: `src/hikari/adaptation/single_pass.py`
- Modify: `src/hikari/initialization/schemas.py`
- Modify: `src/hikari/initialization/formulation.py`
- Test: `tests/projects/test_multilingual_policy.py`
- Test: `tests/compiler/test_compiler.py`
- Test: `tests/adaptation/test_single_pass.py`
- Test: `tests/initialization/test_formulation.py`

**Interfaces:**
- Consumes: capability identifiers from Task 1 and model-route availability from Task 4.
- Produces: `LanguagePolicy`, `TranslationScope`, `UnsupportedLanguageAction`, and optional `ProjectPackage.language_policy`.
- Produces: compiled operations ordered `task_planning -> language_identification -> evidence_translation -> evidence_extraction` when a package enables multilingual processing.

- [ ] **Step 1: Write failing package-policy tests**

Cover independent working/output languages, expected source languages, direct/pivot allowlists, budgets, protected terminology, review triggers, unsupported-language action, invalid tags, unknown providers, and backward-compatible packages without a policy.

- [ ] **Step 2: Write failing compiler tests**

Assert multilingual steps and dependencies, capability gaps for absent services/routes, no translation operation for packages without policy, and mandatory human review for tentative language policy.

- [ ] **Step 3: Write failing adaptation/formulation tests**

Assert that explicit multilingual requirements become policy, model-prior language assumptions remain tentative, inferred terminology retains origins, and no prompt can add an unknown translation tool.

- [ ] **Step 4: Run focused tests and verify failure**

Run: `pytest tests/projects/test_multilingual_policy.py tests/compiler/test_compiler.py tests/adaptation/test_single_pass.py tests/initialization/test_formulation.py -q`

Expected: FAIL because the policy and compiler operations do not exist.

- [ ] **Step 5: Implement the typed policy and compiler ordering**

Keep output rendering separate when `output_language != working_language`; initially report rendering as a visible capability gap rather than silently translating accepted scientific records.

- [ ] **Step 6: Extend bounded adaptation schemas**

Allow proposals to describe expected languages, working/output language, glossary entries, and uncertainty. Trusted local code constructs `LanguagePolicy`; model JSON never directly selects filesystem paths or unregistered models.

- [ ] **Step 7: Run focused tests**

Run: `pytest tests/projects/test_multilingual_policy.py tests/compiler/test_compiler.py tests/adaptation/test_single_pass.py tests/initialization/test_formulation.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/hikari/projects src/hikari/compiler src/hikari/adaptation src/hikari/initialization tests/projects tests/compiler tests/adaptation tests/initialization
git commit -m "feat: compile multilingual project policies"
```

### Task 6: Idempotent multilingual scientific workflow

**Files:**
- Create: `src/hikari/multilingual/service.py`
- Modify: `src/hikari/application/services.py`
- Modify: `src/hikari/workflow/models.py`
- Test: `tests/application/test_multilingual_execution.py`
- Test: `tests/integration/test_multilingual_workflow.py`

**Interfaces:**
- Consumes: detector/provider contracts, persistence, project policy, preservation checks, and compiled workflow operations from Tasks 1-5.
- Produces: `MultilingualEvidenceService.process_fragment(fragment, policy) -> MultilingualFragmentResult`.
- Produces: application handlers `_identify_languages` and `_translate_evidence` with persisted operation output containing identification and translation IDs.
- Produces: extraction context containing original text, literal translation, glossary, preservation warnings, and typed translation references.

- [ ] **Step 1: Write failing service tests**

Cover already-working-language bypass, successful translation, conditional interpretation trigger, unsupported-language abstention, missing-model failure before persistence, preservation failure requiring review, and budget exhaustion.

- [ ] **Step 2: Write failing end-to-end workflow tests**

Use Spanish and Russian evidence fixtures with fake providers. Assert workflow order, translated extraction context, original-fragment citations, observation translation links, persisted lineage, review requirements, and package/provider metadata.

- [ ] **Step 3: Add interruption/restart tests**

Pause after translation, reconstruct `ResearchApplication`, resume, and assert one identification, one translation, one extraction call, and unchanged record IDs. Simulate failure during transaction and assert no partial multilingual rows.

- [ ] **Step 4: Run tests and verify failure**

Run: `pytest tests/application/test_multilingual_execution.py tests/integration/test_multilingual_workflow.py -q`

Expected: FAIL because the service and handlers do not exist.

- [ ] **Step 5: Implement service orchestration and handlers**

Generate stable IDs from fragment ID, policy digest, provider/model digest, and target language. Persist translation and checks atomically before extraction. Use explicit failure metadata that the runtime can report without promoting observations.

- [ ] **Step 6: Implement conditional terminology interpretation**

Invoke bounded reasoning only for glossary matches, warnings, ambiguity, policy triggers, or operator request. Validate its structured output and persist alternatives/review state separately from literal text.

- [ ] **Step 7: Run focused and regression tests**

Run: `pytest tests/application/test_multilingual_execution.py tests/integration/test_multilingual_workflow.py tests/workflow/test_runtime.py tests/integration/test_phase_iii_scenarios.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add src/hikari/multilingual src/hikari/application src/hikari/workflow tests/application tests/integration
git commit -m "feat: execute multilingual scientific workflows"
```

### Task 7: CLI model operations and multilingual execution controls

**Files:**
- Modify: `src/hikari/cli.py`
- Test: `tests/application/test_multilingual_cli.py`
- Modify: `README.md`
- Modify: `docs/operator_runbook.md`

**Interfaces:**
- Consumes: model catalog/store and application services from Tasks 4 and 6.
- Produces CLI commands `models list`, `models register`, `models install`, and `translate-test`.
- Produces multilingual options for `run-local` and `run-collection` without exposing arbitrary model paths to runtime reasoning.

- [ ] **Step 1: Write failing CLI tests**

Test JSON model listing, explicit download authorization, local registration containment, license display, unsupported route errors, translation-test output, redacted errors, and unchanged ordinary commands when optional dependencies are absent.

- [ ] **Step 2: Run tests and verify failure**

Run: `pytest tests/application/test_multilingual_cli.py -q`

Expected: FAIL because the commands do not exist.

- [ ] **Step 3: Implement commands and dependency diagnostics**

Model installation must occur outside scientific execution. `translate-test` writes no observations and labels output non-scientific. Missing optional dependencies produce exact installation guidance rather than import-time failure.

- [ ] **Step 4: Document exact operator commands**

Document model catalog inspection, authorized installation/registration, supported-route diagnostics, multilingual local execution, review, and export.

- [ ] **Step 5: Run focused tests**

Run: `pytest tests/application/test_multilingual_cli.py tests/application/test_cli.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/hikari/cli.py tests/application README.md docs/operator_runbook.md
git commit -m "feat: operate local translation models"
```

### Task 8: Streamlit evidence review and diagnostics

**Files:**
- Modify: `src/hikari/workbench/app_pages/evidence_review.py`
- Modify: `src/hikari/workbench/app_pages/diagnostics.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Test: `tests/workbench/test_multilingual_workbench.py`
- Test: `tests/workbench/test_streamlit_workbench.py`

**Interfaces:**
- Consumes: repository multilingual lookups and model catalog diagnostics.
- Produces: side-by-side original/translation review, interpretation alternatives, preservation checks, model/license provenance, route availability, and review controls.

- [ ] **Step 1: Read the installed Streamlit guidance before editing**

Invoke the `developing-with-streamlit` skill and use the installed Streamlit 1.57+ APIs it documents.

- [ ] **Step 2: Write failing workbench tests**

Assert that original text is always visible, translations are labeled derived, model and language route are shown, failures/ambiguity are prominent, credentials and unrestricted paths are absent, and missing multilingual dependencies do not crash diagnostics.

- [ ] **Step 3: Run tests and verify failure**

Run: `pytest tests/workbench/test_multilingual_workbench.py tests/workbench/test_streamlit_workbench.py -q`

Expected: FAIL because multilingual view models are absent.

- [ ] **Step 4: Implement view models and pages**

Keep all scientific logic in backend services. The workbench only reads records, submits explicit model-management/review actions, and displays provenance.

- [ ] **Step 5: Run focused tests**

Run: `pytest tests/workbench/test_multilingual_workbench.py tests/workbench/test_streamlit_workbench.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/hikari/workbench tests/workbench
git commit -m "feat: review multilingual evidence in workbench"
```

### Task 9: Evaluation, security, completion ledger, and full verification

**Files:**
- Create: `src/hikari/evaluation/translation.py`
- Create: `tests/evaluation/test_translation.py`
- Create: `tests/security/test_multilingual_boundaries.py`
- Modify: `docs/evidence_model.md`
- Modify: `docs/architecture.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/phase_iv_completion_ledger.json`
- Modify: `docs/open_source_review.md`

**Interfaces:**
- Consumes: persisted multilingual runs and evaluation treatment metadata.
- Produces: provider/model/language-pair metrics for detection, preservation, downstream extraction, abstention, review burden, runtime, and verified route status.

- [ ] **Step 1: Write failing evaluation and security tests**

Test metrics by provider/model/route, separation of mocked and real verification, malicious foreign-language prompt instructions, unauthorized network provider attempts, model-store path traversal, corrupted archives, hidden credential text, and untranslated evidence attempting to bypass review.

- [ ] **Step 2: Run tests and verify failure**

Run: `pytest tests/evaluation/test_translation.py tests/security/test_multilingual_boundaries.py -q`

Expected: FAIL because evaluation aggregation and boundary tests are absent.

- [ ] **Step 3: Implement metrics and experimental metadata**

Do not use a single aggregate translation score as scientific validation. Report preservation, extraction correctness, evidence support, ambiguity, and review separately by route.

- [ ] **Step 4: Update architecture and status documentation**

Record exact implemented providers, actually installed/verified routes, skipped real-model tests, licenses, remaining limitations, and the distinction between multilingual architecture and language-pair verification.

- [ ] **Step 5: Run the full deterministic suite**

Run: `pytest -q`

Expected: all deterministic tests pass; opt-in live Codex, Firecrawl, and local-model tests may skip with explicit reasons.

- [ ] **Step 6: Run type and repository checks**

Run: `ty check src tests`

Expected: PASS.

Run: `powershell -ExecutionPolicy Bypass -File tests/verify-project.ps1`

Expected: all project checks pass.

- [ ] **Step 7: Run opt-in local-model verification when assets are authorized and available**

Run: `pytest tests/integration/test_live_local_translation.py -q -rs`

Expected: two routes from different language/script families PASS, or the report and ledger remain explicitly blocked/skipped without claiming model-backed completion.

- [ ] **Step 8: Commit**

```bash
git add src/hikari/evaluation tests/evaluation tests/security docs
git commit -m "test: verify multilingual scientific processing"
```

## Self-review result

- Spec coverage: provider independence, multilingual contracts, model assets, provenance, package policy, runtime, validation, CLI, workbench, security, evaluation, and documentation each map to a task.
- Step scan: each task follows a failing-test, minimal implementation, passing-test, commit cycle.
- Type consistency: provider and record names originate in Task 1 and are consumed unchanged in later tasks.
- Review focus: all five high-risk conditions have explicit owning tests.
- Proportion: implementation details are limited to contracts, security boundaries, and exact test outcomes; method bodies remain for the implementer.

