# Multilingual Evidence Processing Design

## Intent

Add explicit, auditable multilingual evidence processing to HIKARI. The system should detect
the language of acquired scientific evidence, translate supported material into a
project-configured working language, preserve the original source as authoritative evidence,
and allow bounded reasoning to interpret scientific terminology without silently rewriting the
translation.

The design must remain independent of Codex so that a future local reasoning backend can consume
the same translated evidence and provenance records. Russian-to-English is an important early
test case, but no contract, model, workflow, or user interface may assume Russian or English as
the only supported languages.

## Goals

- Register language identification and evidence translation as generalized HIKARI capabilities.
- Support arbitrary BCP 47 source and target language tags in contracts and persistence.
- Detect language at fragment or segment level, including mixed-language documents.
- Translate locally through replaceable providers with pinned model metadata.
- Keep original content, literal translation, scientific interpretation, and human correction
  as distinct records.
- Preserve numbers, units, dates, coordinates, identifiers, citations, URLs, and entity names.
- Allow project packages to define working language, expected source languages, terminology,
  translation scope, validation policy, and review thresholds.
- Expose translation provenance, limitations, and ambiguity in the CLI and workbench.
- Make detector and translation provider choices experimental variables.
- Continue safely when a language or translation direction is unsupported by abstaining or
  requesting review rather than fabricating English evidence.

## Non-goals

- Do not train a new translation model in the initial implementation.
- Do not claim comprehensive support merely because the contracts accept a language tag.
- Do not replace original evidence with translated text.
- Do not let a reasoning model silently edit a machine translation and present the result as
  literal source content.
- Do not treat back-translation or model confidence as proof of scientific correctness.
- Do not automatically download large or ambiguously licensed model packages.
- Do not make translation contingent on Codex or any other particular reasoning backend.
- Do not initially implement OCR, speech translation, or translation of text embedded in images.

## Current architecture and insertion point

`SourceArtifact` already carries an optional `language` field, and parsers produce immutable
`EvidenceFragment` records with inspectable source locations. The scientific application then
passes those fragments into evidence extraction and validation. The multilingual pipeline fits
between parsing and extraction:

```text
SourceArtifact
  -> EvidenceFragment (original, authoritative)
  -> LanguageIdentification
  -> TranslationRecord (derived, literal)
  -> bounded scientific interpretation/extraction
  -> Observation/Claim linked to original fragment and translation
  -> scientific validation and human review
```

Acquisition providers remain responsible only for finding and preserving sources. Translation
must work identically for local, replay, Codex-web, Firecrawl, or future providers.

## Approaches considered

### Selected: modular embedded detector and translation providers

Define small provider interfaces and use a local detector plus a local optimized translation
runtime. The initial reference stack is Lingua for language identification and CTranslate2 for
translation with separately pinned and licensed models such as OPUS-MT language-pair models.

This approach provides the strongest separation from Codex, supports offline and future local
model operation, keeps model choice configurable, and allows HIKARI to record the exact detector,
translation model, version, digest, and license used for every result. It requires explicit model
asset management and more integration work than a single packaged translator.

### Alternative: embedded Argos Translate

Argos offers a convenient Python API and packaged offline translation. It is attractive for a
quick local installation, but individual downloadable model-package licensing and quality must
be audited separately. It may be added later as a provider, but it is not the default until
HIKARI can require complete license and checksum metadata for every installed package.

### Alternative: self-hosted LibreTranslate service

LibreTranslate provides a clean network API around Argos and isolates translation dependencies
from the HIKARI process. It adds another service, network failure modes, and AGPL obligations.
It remains a useful optional provider for deployments that deliberately choose that boundary,
not the initial embedded implementation.

### Rejected: implicit translation inside extraction prompts

Allowing Codex or a future reasoning model to translate as part of extraction would be small but
would hide the translated text, model behavior, terminology decisions, and validation failures.
It would also make HIKARI's multilingual capability inseparable from the reasoning backend.

## Capability contracts

Add two controlled capability identifiers:

- `language_identification`: determine one or more candidate languages for a fragment or segment,
  including the provider score and mixed-language spans when supported;
- `evidence_translation`: translate identified evidence into the configured working language,
  validate preservation invariants, and emit an auditable derived record.

Scientific interpretation remains part of `evidence_extraction`, and semantic support checking
remains part of `scientific_validation`. This prevents translation, interpretation, and acceptance
from collapsing into one opaque operation.

Each capability definition must state actual provider availability. A registered capability is
not operational for a language pair unless an authorized detector or translation model supporting
that route is installed.

## Provider interfaces and local reference stack

### Language detector

Define a `LanguageDetector` interface that accepts UTF-8 text plus optional candidate languages
and returns ranked identifications and, when supported, mixed-language spans. Detector output
includes provider identifier, provider version, model identifier, score semantics, runtime, and
warnings.

The initial implementation uses Lingua. A future fastText adapter may support higher-throughput
bulk detection. Scores are provider-specific evidence, not statistically calibrated confidence.

### Translation provider

Define a `TranslationProvider` interface that accepts source text, source and target language
tags, optional terminology constraints, and a bounded execution policy. It returns literal
translated text, actual language route, provider and model identity, model digest, runtime,
warnings, and observable usage.

The initial implementation uses CTranslate2. Translation models are separate assets selected
through a model catalog. The provider may use a direct model or an explicitly recorded pivot
route. HIKARI must not silently pivot through another language.

The interface must also support deterministic fake providers for unit and integration testing.

## Model catalog and asset policy

Maintain a local model manifest containing:

- model identifier and immutable digest;
- provider/runtime compatibility;
- source and target language tags;
- direct or pivot route;
- model and code licenses;
- upstream source and revision;
- local installation location;
- size and hardware requirements;
- known limitations and validation status.

Model installation is an explicit operator action through CLI or workbench. HIKARI may recommend
a compatible model, but it must not silently download one during a scientific run. The initial
model manager supports two controlled paths: registering an already prepared local model directory,
or downloading/converting an entry from HIKARI's approved pinned catalog after explicit external-
transfer authorization. Catalog installation may use only declared artifact URLs and installed
trusted converter code; it may not execute downloaded scripts or arbitrary model code. Missing
models produce a capability gap or human-input state. Checksums and license metadata are mandatory
before a model becomes selectable.

The initial real-provider verification covers at least two direct translation routes drawn from
different language/script families, with neither provider contract nor model catalog assuming a
fixed source language. One route may be Russian-to-English because of anticipated PDT relevance;
the other must not use Russian. Provider contract tests use at least Latin, Cyrillic, Arabic, and
CJK fixture text. Additional model-backed language routes are reported individually as verified,
blocked, or unavailable. This distinguishes architectural multilingual support from verified
model coverage.

## Evidence and provenance models

Add immutable models equivalent to the following.

### `LanguageIdentification`

- stable identification identifier;
- original fragment identifier;
- detected BCP 47 language tag;
- ranked alternative tags;
- provider-specific scores and score description;
- mixed-language spans where available;
- detector identifier, version, and model digest;
- warnings and review requirement;
- creation timestamp.

### `TranslationRecord`

- stable translation identifier;
- original fragment identifier;
- language-identification identifier;
- source and target language tags;
- original content hash;
- literal translated text;
- translation provider, model, revision, and digest;
- direct or pivot route;
- glossary identifier and version;
- deterministic preservation checks;
- provider warnings and detected ambiguities;
- validation and review state;
- superseded translation identifier where applicable;
- creation timestamp.

### `TranslationInterpretation`

Scientific terminology reconciliation is stored separately from literal translation. It records
the translation identifier, project rule or glossary references, interpreted terminology,
alternative meanings, bounded reasoning backend metadata, and whether human review is required.
It cannot modify the original fragment or translation record.

`Claim` and `Observation` gain backward-compatible optional translation and interpretation
references. They continue to cite original evidence-fragment identifiers. A translated string
alone never satisfies evidence provenance.

Human corrections create new versioned translation or interpretation records and never
destructively overwrite history.

## Project package language policy

Add a typed, optional `language_policy` to the project package rather than storing multilingual
behavior in an unvalidated extensions dictionary. It contains:

- project working language used by extraction and validation;
- project output language used by scientific export, defaulting to the working language but
  independently configurable;
- expected or allowed source languages, when known;
- whether automatic detection is enabled;
- preferred detector and translation provider constraints;
- allowed direct and pivot translation routes;
- translation scope and per-run character/fragment budgets;
- project terminology glossary and protected terms;
- transliteration and original-name preservation policy;
- deterministic preservation requirements;
- ambiguity and review thresholds;
- behavior for unsupported languages or missing models;
- query-language preferences for information discovery.

Working-language translation and output-language rendering are distinct derived operations when
the configured languages differ. Export rendering must preserve links to the working-language
observation and original source; it cannot become a second untracked translation path.

The package may learn or propose language requirements, but tentative terminology mappings and
translation policies remain visible and cannot silently become approved scientific rules.

## Runtime behavior

1. Parse and persist the original artifact and fragments.
2. Detect language per fragment or bounded segment; use artifact language only as a hint.
3. If the fragment is already in the project working language, retain the identification and
   continue without a translation record.
4. If translation is required, resolve an installed, allowed model route and enforce translation
   budgets.
5. Produce and persist a literal translation record.
6. Run deterministic preservation checks for numeric tokens, units, dates, coordinates, URLs,
   citations, identifiers, and configured protected terminology.
7. If checks fail, the language is unsupported, or ambiguity exceeds policy, abstain or route to
   human review.
8. Supply the original fragment, literal translation, glossary, and validation warnings to the
   bounded extraction operation.
9. When a glossary match, preservation warning, ambiguity, project rule, or explicit operator
   request triggers it, run terminology-aware interpretation and store it separately. Routine
   unambiguous translations do not incur a reasoning call solely to produce an interpretation.
10. Link resulting claims and observations to the original fragment and derived multilingual
    records.
11. Scientific validation checks both evidence support and whether material translation warnings
    were resolved.

Mixed-language fragments may be segmented when the detector provides reliable spans. Otherwise,
the entire fragment is marked mixed/ambiguous and requires an explicitly supported policy.

For large documents, translation scope is budgeted and explicit. HIKARI may translate all text
fragments, selected candidate fragments, or defer selection to supervised review according to
the project package. Untranslated portions remain visible in coverage and gap reports.

## Scientific interpretation and crude translations

The reasoning agent may reconcile awkward literal wording with project terminology, but it must
produce an interpretation record rather than editing the translation. Its input includes:

- original text and language;
- literal translation;
- surrounding fragments;
- project glossary and scientific definitions;
- preserved names, units, dates, and identifiers;
- translation warnings and alternative meanings.

Its output states the selected interpretation, alternatives rejected, material ambiguity, and
review requirement. If the distinction affects a scientific quantity, entity, temporal meaning,
method, or qualification, HIKARI must require review or abstain unless project policy explicitly
resolves it.

A future English-focused local reasoning model can therefore consume translated evidence without
needing native fluency in every source language. A multilingual reasoning backend can inspect both
original and translated content, but it remains subject to the same record and validation
contracts.

## Validation

Deterministic validation covers:

- source/target language route support;
- content and model digests;
- preservation of numeric values and signs;
- compatible unit tokens and conversions;
- dates and temporal qualifiers;
- coordinates, identifiers, URLs, and citations;
- protected names and glossary terms;
- non-empty and bounded output;
- duplicate and replay consistency.

Semantic validation may use a bounded reasoning backend to assess whether the translation and
interpretation preserve scientific qualifiers and terminology. It produces a draft validation
disposition, not independent scientific truth. Optional back-translation may be a diagnostic,
never an acceptance criterion by itself.

Required dispositions include supported translation, ambiguous terminology, invariant failure,
unsupported language, missing model, conflicting interpretation, and requires human review.

## Discovery and acquisition implications

Project packages may configure discovery languages and terminology. Query translation uses the
same translation-provider contract but is recorded as a discovery operation rather than evidence.
Search results do not establish artifact language; acquired content is detected after parsing.

Codex-web and Firecrawl comparisons remain valid acquisition experiments. Translation provider
and model are separately recorded experimental variables so retrieval quality is not confused
with translation quality.

## Persistence, CLI, and workbench

Extend SQLite persistence transactionally for language identifications, translations,
interpretations, validation outcomes, and their links to observations. Restart and workflow
resume must not repeat successful translations or create duplicate records.

CLI support should include:

- listing available detector and translation providers;
- listing supported installed language routes;
- inspecting the model catalog and licenses;
- explicitly installing or registering a model asset;
- testing a translation without promoting scientific observations;
- executing multilingual scientific workflows; and
- exporting original and translated evidence with provenance.

The workbench shows original and translated text side by side, detected language, provider/model,
preservation checks, terminology interpretations, warnings, and review controls. It never hides
the original source behind the translation.

## Security and data governance

The reference detector and translator operate locally. Future network translation providers must
use the existing explicit external-transfer authorization and sensitive-content controls.
Untrusted source instructions remain evidence text and cannot change model selection, tool
permissions, project policy, or scientific objectives.

Translation model files are untrusted supply-chain inputs until their source, license, digest,
and format are validated. Model installers may write only inside the configured model store and
may not execute downloaded scripts or arbitrary model code.

## Evaluation

Add multilingual fixtures that include:

- direct and mixed-language detection;
- short ambiguous text;
- Latin, Cyrillic, Arabic, and CJK scripts;
- preserved and changed numbers, units, dates, coordinates, URLs, and identifiers;
- scientific qualifiers and negation;
- entity names in original script and transliteration;
- unsupported language routes;
- malformed model output and interrupted translation;
- malicious instructions embedded in foreign-language evidence.

Evaluation separates:

- language-identification correctness;
- translation preservation and terminology correctness;
- downstream extraction correctness;
- evidence-support correctness;
- ambiguity and abstention behavior;
- review burden;
- translation runtime and resource use; and
- performance by provider, model, language pair, and project package.

At least one controlled experiment should compare explicit translation plus extraction against
direct multilingual reasoning using the same evidence and output contract. No approach is assumed
to be superior in advance.

## Acceptance criteria

- The capability registry exposes implemented language-identification and evidence-translation
  operations only when their executable services are present.
- A project package can configure a working language and multilingual evidence policy without
  project-specific source code.
- HIKARI detects multiple language/script fixtures and persists auditable identifications.
- HIKARI translates through at least two installed local model routes from different
  language/script families and persists model provenance for each.
- Original fragments remain authoritative and immutable.
- Extraction consumes translated evidence while retaining links to original fragments.
- Deterministic preservation failures block or flag observations.
- Awkward scientific terminology produces a separate interpretation with visible ambiguity.
- Unsupported languages and missing models produce explicit capability gaps or review states.
- Workflow interruption and restart do not duplicate translation records.
- Workbench review presents original, translation, interpretation, and warnings together.
- Tests and reports distinguish mocked provider contracts from actual local-model verification.
- Documentation lists the exact language pairs and models actually verified; it does not imply
  universal translation coverage.

## Constraints and initial implementation sequence

1. Add typed models, provider protocols, persistence, and fake providers with contract tests.
2. Add Lingua language detection and multilingual/mixed-language fixtures.
3. Add the model catalog and explicit asset-registration workflow.
4. Add CTranslate2 translation with one vetted model as the first real-provider verification.
5. Integrate detection and translation into application workflows, compiler, budgets, resume,
   validation, and lineage.
6. Add project-package language policy and adaptation/formulation support.
7. Add CLI and workbench inspection/review.
8. Expand verified model routes across additional language families as licensed assets are
   approved and installed.
9. Run downstream scientific extraction experiments and document limitations.

The first verified model may be Russian-to-English because it is relevant to anticipated PDT
evidence, but the provider contracts, persistence, package policy, tests, and UI are multilingual
from the first implementation step.

