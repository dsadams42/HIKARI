# General Multilingual Translation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make HIKARI's existing translation architecture operational with one installable local M2M-100 model supporting 100-language many-to-many translation.

**Architecture:** Extend the model catalog from one pair per artifact to provider strategies that can describe a many-to-many model. A pinned installer downloads and converts M2M-100 transactionally into CTranslate2 format, records its complete provenance, and reuses it on later launches. The workflow continues to preserve original, literal translation, interpretation, and review as separate records.

**Tech Stack:** Python 3.12, Pydantic 2, CTranslate2 4.9+, Transformers 4.x, Hugging Face Hub, SentencePiece, Lingua, SQLite, Pytest

**Spec:** `docs/superpowers/specs/2026-11-26-geocoding-document-intelligence-translation-design.md`

## Global Constraints

- Pin `facebook/m2m100_418M` to an immutable upstream revision and record its MIT license.
- Do not use `trust_remote_code`; do not download or update a model during ordinary scientific execution.
- Require explicit download authorization and display estimated transfer/temporary/final disk usage first.
- Store models outside the Git repository; verify manifests and directory digests on every activation.
- Preserve unsupported-route abstention and all existing translation/scientific-review boundaries.

## Review Focus

- An interrupted conversion must leave no active model and a later install must resume/restart safely; Task 2 tests transactional staging.
- A tampered installed tokenizer or model binary must fail activation before translation; Task 1 tests complete directory digest verification.
- ISO language tags that Lingua emits but M2M-100 does not support must abstain rather than map approximately; Task 3 tests explicit mapping.
- Long evidence requiring segmentation must retain deterministic ordering and scientific-token checks across segments; Task 3 tests reconstruction.
- Launcher startup must never contact Hugging Face after a valid model is installed; Task 4 tests a no-network second launch.

---

### Task 1: Many-to-many model catalog and installed manifest

**Files:**
- Modify: `src/hikari/multilingual/catalog.py`
- Modify: `src/hikari/multilingual/catalog.json`
- Modify: `src/hikari/multilingual/models.py`
- Test: `tests/multilingual/test_catalog.py`
- Test: `tests/security/test_multilingual_boundaries.py`

**Interfaces:**
- Produces catalog strategy `sentencepiece_pair` or `transformers_m2m100`, explicit `supported_languages`, tokenizer kind/config, quantization, conversion metadata, and immutable source revision.
- Produces `ModelStore.for_route(source, target)` resolving both legacy pair and many-to-many entries.
- Keeps existing pair-entry JSON backward compatible.

- [ ] **Step 1: Write failing schema/store tests** for one multi-route entry, route lookup, unsupported language, exact revision/license, duplicate coverage, unsafe files, tampering, legacy entries, and installed-manifest reload.
- [ ] **Step 2: Run focused tests** and observe failures from the pair-only schema.
- [ ] **Step 3: Implement discriminated catalog/manifest models and route resolution** without weakening digest/path checks.
- [ ] **Step 4: Run focused tests and type checks**; expect all pass.
- [ ] **Step 5: Commit** with `feat: support many-to-many translation models`.

### Task 2: Authorized pinned M2M-100 installer and converter

**Files:**
- Create: `src/hikari/multilingual/m2m100_installer.py`
- Modify: `src/hikari/multilingual/catalog.py`
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Test: `tests/multilingual/test_m2m100_installer.py`
- Test: `tests/security/test_multilingual_boundaries.py`

**Interfaces:**
- Produces `M2M100InstallPlan`, `M2M100Installer.plan()`, and `M2M100Installer.install(authorize_download: bool)`.
- Installer accepts injected snapshot downloader and converter for deterministic tests; production uses a pinned Hugging Face snapshot and CTranslate2 converter.

- [ ] **Step 1: Write failing installer/security tests** for transfer estimate, missing authorization, exact repo/revision allowlist, disabled remote code, staged download/conversion, tokenizer saving, quantization metadata, digest creation, atomic activation, interruption cleanup, and reuse of a valid installation.
- [ ] **Step 2: Run focused tests** and verify missing-installer failures.
- [ ] **Step 3: Add a `translation` optional dependency group and implement the transactional installer**; never make the multi-gigabyte model part of package installation or Git.
- [ ] **Step 4: Run focused tests and type checks**; expect all pass.
- [ ] **Step 5: Commit** with `feat: install pinned general translation model`.

### Task 3: M2M-100 CTranslate2 runtime strategy

**Files:**
- Modify: `src/hikari/multilingual/ctranslate2_provider.py`
- Create: `src/hikari/multilingual/language_map.py`
- Modify: `src/hikari/multilingual/service.py`
- Test: `tests/multilingual/test_m2m100_provider.py`
- Test: `tests/multilingual/test_preservation.py`
- Test: `tests/integration/test_multilingual_workflow.py`

**Interfaces:**
- Produces explicit ISO-639-to-M2M-100 mapping for the model's supported set.
- Adds `transformers_m2m100` runtime: source language selection, forced target prefix, bounded segmentation, deterministic reconstruction, and per-result provenance.
- Retains existing `sentencepiece_pair` runtime unchanged.

- [ ] **Step 1: Write failing runtime tests** using small injected tokenizer/translator fakes for direct many-to-many routes, unsupported tags, source/target equality, scripts, segmentation/reassembly, empty output, output budgets, preserved numbers/dates/units, and runtime cache reuse.
- [ ] **Step 2: Run focused tests** and observe missing-strategy failures.
- [ ] **Step 3: Implement language mapping and provider strategy dispatch** with no approximate language fallback.
- [ ] **Step 4: Run focused and existing multilingual integration tests plus type checking**; expect all pass.
- [ ] **Step 5: Commit** with `feat: run M2M-100 translations locally`.

### Task 4: Installer, launcher, CLI, and workbench experience

**Files:**
- Modify: `src/hikari/cli.py`
- Modify: `src/hikari/workbench/app_pages/diagnostics.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Modify: `Launch HIKARI.bat`
- Modify: `Launch HIKARI.command`
- Test: `tests/application/test_multilingual_cli.py`
- Test: `tests/workbench/test_multilingual_workbench.py`
- Test: `tests/application/test_launchers.py`

**Interfaces:**
- Produces `hikari models plan-install`, enhanced `models install`, `models verify`, and existing `translate-test` over many-to-many routes.
- Launcher checks only the local manifest/digest on routine startup; it offers installation when absent and never auto-downloads or auto-upgrades.

- [ ] **Step 1: Write failing CLI/workbench/launcher tests** for install plan, explicit approval, progress/status, valid-model skip, corrupt-model repair prompt, no-network second launch, supported-language listing, and diagnostic translation provenance.
- [ ] **Step 2: Run focused tests** and observe missing command/UI behavior.
- [ ] **Step 3: Implement guided installation and verification surfaces** with platform application-data defaults and no silent network calls.
- [ ] **Step 4: Run focused tests and Streamlit AppTest**; expect all pass.
- [ ] **Step 5: Commit** with `feat: activate general translation from HIKARI launchers`.

### Task 5: Real model installation and multilingual verification

**Files:**
- Modify: `tests/integration/test_live_local_translation.py`
- Create: `benchmarks/multilingual/general_translation_smoke.json`
- Create: `docs/artifacts/general_translation_verification.json`

**Interfaces:**
- Produces local installed M2M-100 model outside Git and a machine-readable verification report inside Git containing no model weights.
- Verifies Spanish, Russian, and Arabic to English plus English to French with numbers/units/dates and complete provider/model provenance.

- [ ] **Step 1: Extend the opt-in real-provider test** to require the pinned installed model and assert routes, nonempty outputs, model digest/revision, and preservation checks without asserting one brittle exact sentence.
- [ ] **Step 2: Run the installer with explicit authorization** after reviewing its transfer/disk plan; verify a clean transactional install.
- [ ] **Step 3: Run the actual local translation tests** and inspect original/translation/interpretation records; record observed failures honestly.
- [ ] **Step 4: Write the verification artifact** with model metadata, machine/runtime information, routes, dispositions, and limitations—not model weights or hidden reasoning.
- [ ] **Step 5: Commit** with `test: verify general local translation`.

### Task 6: Documentation, security regression, and full verification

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
- Documents model size/installation/update behavior, exact supported language scope, scientific limitations, repair/removal, and offline operation.

- [ ] **Step 1: Update docs and ledger** to distinguish architecture readiness, real model availability, observed smoke results, and unverified scientific quality.
- [ ] **Step 2: Run all multilingual/security/CLI/workbench tests** and confirm no secret, unrestricted download, remote code, silent update, or Git-tracked weight path.
- [ ] **Step 3: Run full `pytest -q`, `uvx ty check src`, `tests/verify-project.ps1`, JSON validation, and `git diff --check`**; expect green except explicitly authorization-gated external tests.
- [ ] **Step 4: Commit** with `docs: document operational multilingual translation`.
