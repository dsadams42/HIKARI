<div align="center">

<img src="assets/branding/hikari-identity.jpg" alt="HIKARI — Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence" width="720" />

### Generalized by design. Specialized through learning.

**Status:** HIKARI v0.2 development candidate · Consolidated scientific research baseline

</div>

---

# HIKARI

**HIKARI** — **Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence** — is a new, independent experimental research project investigating demonstration-driven adaptation of generalized agentic systems for scientific information acquisition.

The following official description defines the intended research capability rather than a currently implemented system:

> HIKARI is an experimental agentic framework that learns project-specific scientific workflows from demonstrations of previously completed work, adapting a generalized execution architecture into specialized information acquisition systems without requiring bespoke software engineering for each application.

The project investigates whether scientific intelligence can be **generalized at the architectural level** and **specialized at the knowledge level**.

> HIKARI is in research and development. The repository contains an integrated experimental system spanning demonstration onboarding, Codex-backed adaptation, learned-package execution, evidence lineage, review, export, replay discovery, bounded refinement, comparative evaluation infrastructure, and a local operator workbench. Synthetic integration success is not proof of real-project generalization or OASIS equivalence.

## Project at a glance

| Attribute | Information |
|---|---|
| **Project** | HIKARI |
| **Full name** | Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence |
| **Project type** | Experimental agentic scientific research framework |
| **Research area** | Agentic artificial intelligence, knowledge induction, and scientific information acquisition |
| **Initial application** | Geospatial scientific information acquisition |
| **Core methodology** | Demonstration-driven project adaptation |
| **Architectural philosophy** | Generalized infrastructure with project-specific intelligence |
| **Initial reasoning backend** | Codex CLI, behind a replaceable interface; deterministic mock for tests |
| **Long-term reasoning backend** | Planned — model-agnostic, including locally hosted language models |
| **Initial benchmark** | OASIS / Population Density Table · Bounded comparative studies |
| **Development status** | Research and development |
| **Tagline** | Generalized by design. Specialized through learning. |

## Scientific motivation

Scientific projects accumulate substantial implicit knowledge in historical datasets, source evidence, accepted observations, derivations, and human review decisions. That knowledge is often operationally valuable but remains distributed across research artifacts rather than expressed as reusable computational behavior.

HIKARI investigates whether an adaptation process can recover and operationalize this knowledge from demonstrations of completed scientific work. The generalized framework is intended to supply foundational information-acquisition capabilities; project-specific knowledge is intended to determine how those capabilities are configured, composed, and governed for an individual research setting.

Neither the generalized framework nor its foundational capabilities should be intrinsically dependent on a particular scientific project.

## Core research philosophy

Rather than engineering intelligence independently for every scientific project, HIKARI asks whether intelligence can be generalized at the architectural level and specialized at the knowledge level.

This is more ambitious than conventional software reuse. **Reusability** enables the same component to be used again. **Reconfigurability** asks a common system to change its operational behavior, reasoning strategies, agent composition, and workflows in response to acquired project knowledge.

## Meaning of HIKARI

| Component | Meaning | Scientific significance |
|:---:|---|---|
| **H** | **Harness** | The generalized execution architecture and foundational capabilities. |
| **I** | **Inductive** | Learning underlying principles from specific demonstrations of previously completed work. |
| **K** | **Knowledge** | Explicit scientific semantics, relationships, rules, and policies learned from demonstrations. |
| **A** | **Adaptation** | Translating learned knowledge into project-specific configurations and capabilities. |
| **R** | **Reconfigurable** | Specializing a common architecture without rebuilding its foundational infrastructure. |
| **I** | **Intelligence** | The resulting agentic capability for autonomous scientific work. |

The name also carries two intentional associations. *Hikari* (光) is the Japanese word for **light**, representing the illumination of previously inaccessible knowledge and scientific information. It is also a subtle literary reference to the Hikari family in the *Mega Man Battle Network* franchise. That reference is etymological only: HIKARI has an original professional identity and is not a recreation, extension, or imitation of any fictional technology or franchise.

## Preliminary research concept

The current high-level research proposition is:

```text
Scientific demonstrations
          ↓
Inductive knowledge learning
          ↓
Project-specific adaptation
          ↓
Generalized execution architecture
          ↓
Reconfigurable scientific intelligence
```

This sequence remains the research model. The current implementation executes the complete sequence on controlled synthetic material: paired JSON/CSV demonstrations are profiled, interpreted by runtime Codex, converted by trusted local code into an inspectable package, applied to an unseen task, and carried through evidence-backed draft output, human review, and provenance export.

## Initial application and long-term scope

The first application is expected to involve open-source scientific information discovery, collection, extraction, synthesis, and validation in the geospatial sciences. The long-term architectural vision is intentionally broader than any single scientific domain or acquisition methodology.

## Relationship to OASIS

HIKARI is independent from **OASIS**, the Occupancy Assessment and Spatial Intelligence System developed for scientific information acquisition within the Population Digital Twin project.

- HIKARI is not a new version of OASIS.
- HIKARI is not an extension of the OASIS codebase.
- HIKARI does not inherit OASIS-specific scientific assumptions.
- OASIS is expected to become a purpose-built experimental benchmark and control, not HIKARI's architectural foundation.

## Prospective publication

Preliminary working title:

> **HIKARI: Demonstration-Driven Adaptation of Generalized Agentic Systems for Scientific Information Acquisition**

This is a prospective publication title. It does not indicate that the proposed architecture has been implemented or experimentally validated.

## Implemented v0.1 research system

The first technical increment provides:

- frozen top-level typed contracts plus defensive request snapshots and independent result validation;
- a common reasoning interface with deterministic mock and bounded noninteractive Codex CLI implementations;
- explicit tool registration and per-agent allowlist checks;
- collision-safe run identifiers, atomic terminal manifests, append-only JSONL events, and persisted agent/request/result snapshots;
- content-addressed source artifacts with SQLite metadata;
- generalized evidence, observation, derivation, review, and lineage objects;
- validated, digestible JSON/YAML project packages with visible epistemic status and unresolved knowledge;
- two distinct synthetic project packages and one offline end-to-end evidence-extraction demonstration.

Phase II added paired-folder ingestion, deterministic profiling, bounded Codex-backed adaptation, knowledge ledgers, package generation, capability gaps, controlled parsing, and experimental partitions.

Historical demonstrations may also carry portable source packets. Preparation treats
nonempty output cells as candidate claims and records row-associated public citations
without assuming that every cited source supports every value. A separately authorized,
backend-neutral semantic-linking step compares those candidates with bounded archived
source segments. Linking selects a deterministic, cross-field and cross-observation
sample, processes up to four citation scopes per model request, and checkpoints every
completed batch so an interrupted corpus can resume without repeating prior work. Only
deterministically verified links expose exact quotes and bounded excerpts to adaptation;
ambiguous, unsupported, unavailable, and unresolved candidates remain explicit. The
reported `ready`, `partial`, or `unavailable` state describes operational evidence-linking
coverage, not scientific correctness or approval. Legacy JSON/CSV pairs without packets
remain valid.

Current public sources can be rechecked through an explicitly authorized, budgeted
preprocessing action. Codex web is the initial provider and its returned content is
always labeled `model_mediated_provisional`; it never replaces the historical citation
or counts as a byte-exact historical archive. Source retrieval and semantic linking have
independent authorization gates. Firecrawl can later implement the same provider-neutral
review contract without changing demonstration or adaptation schemas.

Phase III adds:

- a learned-package execution compiler with task-variable binding and conditional requirements;
- persistent resumable workflows with explicit failure, budget, checkpoint, and human-gate states;
- transactional evidence, observation, derivation, validation, review, correction, and lineage records;
- text, HTML, CSV, JSON, and page-aware text-PDF ingestion;
- restricted declarative transformation and derivation rules;
- conservative entity and controlled WGS84 spatial resolution operations with
  persisted decisions and review escalation for unresolved identity or geography;
- layered technical/scientific validation and explicit abstention;
- immutable package lifecycle, human review, CSV/JSON export, and provenance manifests;
- local, replay, explicitly authorized Codex-web, and credential-gated Firecrawl acquisition providers;
- deterministic discovery, coverage assessment, and bounded gap follow-up;
- isolated treatment evaluation and bounded iterative package refinement;
- six synthetic project portfolios and a thin localhost Streamlit workbench.

Phase IV adds:

- demonstration-driven, objective-driven, and hybrid onboarding through one shared
  project-package and knowledge-ledger architecture;
- bounded project formulation with methodology alternatives, targeted clarification,
  provisional policy, capability-gap reporting, and immutable human responses;
- supervised pilot execution and conversion of reviewed outputs, corrections, evidence,
  and rationale into standard adaptation demonstrations;
- a persistent restartable multi-round replay loop joining discovery, acquisition,
  scientific execution, evidence persistence, coverage assessment, and gap follow-up;
- CLI and workbench access to the three onboarding modes, repeated collection, and
  reviewed-pilot export;
- bounded Firecrawl crawl-job polling with authorization and request-budget boundaries;
- a separately authorized Codex native-web provider and a provider-neutral Codex-versus-Firecrawl comparison workbench;
- objective-initialization and scientific-treatment experiment runners with persisted
  actual outputs; and
- a frozen-framework independent transfer protocol and expanded OASIS onboarding contract.

The controlled document-ingestion layer now accepts strictly decoded CSV/TSV and common
spreadsheet formats (`.xls`, `.xlsx`, `.xlsm`, `.xlsb`, and `.ods`), extracts positioned PDF
words and heuristic candidate tables, and can preserve an optional OCR-derived PDF alongside
the original. Spreadsheet formulas and macros are never executed. Candidate tables and OCR
text remain review-bound; OCR requires the optional Python extra plus an operator-installed
Tesseract executable.

Forward and reverse geocoding are available through a provider-neutral interface whose first
adapter is Nominatim. Public lookups require explicit authorization and an identifying
User-Agent, are cached, limited to at most one request per second, and preserve OpenStreetMap
attribution. Results are derived candidates and are never silently promoted to authoritative
coordinates or administrative regions. No live Nominatim request has yet been verified.
An explicitly configured package can assess source-backed place queries against its location
scope and persist the results for review. The operator authorizes each workflow's geocoding
separately. Packages without a location policy or an available provider surface a capability gap.

Projects can also archive a known public URL, require exact supporting quotes for selected
attributes, keep a search history across collection rounds, and declare alternative sets of
supported attributes that complete an entity. These tools reuse the existing evidence store,
parsers, discovery providers, and collection coordinator.

Multilingual evidence processing is an explicit optional capability. HIKARI identifies
source language locally, preserves the original fragment as the citation authority, creates
a separately traceable literal translation, checks scientific tokens such as numbers, dates,
units, coordinates, URLs, and identifiers, and can attach a separately reviewed terminology
interpretation. Translation providers are replaceable; the initial implementation uses
Lingua and a pinned, MIT-licensed M2M-100 418M model converted to CTranslate2 int8. The
bundled catalog describes 100 exact language codes and 9,900 directed routes. Model weights
remain outside Git and are downloaded only after the operator reviews a resource plan and
passes explicit authorization; subsequent launches verify and reuse the local installation.

Spatial coverage planning is also an explicit, package-governed capability. A project may
declare a WGS84 study polygon, a metre-based projected EPSG analysis CRS, a metric square-cell size,
minimum supported observations per cell, an optional maximum distance to a supported
observation, and weighted priority zones. Trusted local code projects the polygon, creates a
stable vector grid, assigns supported/provisional observations conservatively, ranks missing
cells, and carries the selected cell bounds and centroid into the next bounded discovery
objective. The resulting report is visible in collection status and the local workbench.
This is a sampling-plan diagnostic: a satisfied grid does **not** establish statistical
representativeness, source quality, scientific validity, or exhaustive geographic coverage.
Antimeridian-crossing and polar study areas, raster analysis, and terrain/network routing are
not supported by this planner. Geocoding is a separate explicitly authorized capability rather
than an implicit behavior of the coverage planner.

An actual Codex-backed operator verification onboarded four synthetic demonstrations, generated and approved a learned package, executed an unseen task, reviewed six evidence-backed fields, and exported one accepted record with provenance. This is integration evidence, not a scientific performance claim.

An actual Phase IV Codex comparison found no difference among T1 schema-only, T2 raw
demonstrations, T3 learned package, and T5 explicit-rule execution on a small synthetic
temperature task: all produced the same correct cited record and appropriate abstention.
The latest actual O1 objective-only and O2 objective-plus-context run produced provisional,
executable packages with three and four unresolved scientific questions respectively. These
are bounded, variable development results, not independent validation of methodology quality
or generalized scientific value.

## Episode-based induction experiments

Prepare whole-task episodes from historical CSV, JSON, or Parquet products and
their task inputs. The research CLI compares guided strategies, whole-episode
counts, and declared supervision in repeated runs on a frozen development
corpus. Candidate archives show scientific disagreements and suggest evidence
that could resolve them. Use the separate study runner to score frozen treatment
captures with evaluator-owned references. [Learning architecture](docs/learning_architecture.md)
[Experiment protocol](docs/episode_induction_experiment_protocol.md)
[Controlled study runner](docs/controlled_study_runner.md)

## Setup and validation

Python 3.12 and [`uv`](https://docs.astral.sh/uv/) are used for the reproducible development environment.

For ordinary local use, start HIKARI by double-clicking the platform launcher in the
repository root:

- **Windows:** `Launch HIKARI.bat`
- **macOS:** `Launch HIKARI.command`

The guided launcher installs `uv` or Codex CLI from their official installers when missing,
checks Codex authentication, asks before updating an existing Codex CLI, synchronizes the
Python environment, and opens the localhost workbench. It never stores credentials or grants
scientific-data transfer authorization. Windows execution is tested; the macOS launcher is
implemented and statically verified but still requires execution on a real Mac before official
platform support is claimed.

The manual setup and validation path remains available:

```powershell
uv sync --python 3.12 --extra dev --extra documents --extra multilingual
uv run pytest
uv run python -m hikari.demo --output-root runs --run-id synthetic-environmental
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

Enable local multilingual evidence processing and inspect approved routes:

```powershell
uv sync --python 3.12 --extra dev --extra translation
uv run hikari models list --workspace .\runs\workbench
uv run hikari models plan-install --workspace .\runs\workbench --entry-id m2m100-418m-int8
```

Use `hikari models install --entry-id m2m100-418m-int8 --authorize-download` for the
one-time pinned installation after checking the plan. `hikari models verify` revalidates the
manifest and complete directory digest without network access. `hikari translate-test` is a
non-scientific diagnostic: it writes no observation and is not scientific validation.

Launch the local operator workbench:

```powershell
uv run python -m hikari.workbench.browser.server --port 8501
```

Use **Get started** to drop historical examples, downstream requirements, and supporting
documents onto one page. **Build my workflow** opens a saved project tab with its draft,
approval controls, task inputs, run history, and evidence review. See the
[operator runbook](docs/operator_runbook.md) for the browser and legacy workflows.

Launcher behavior can be adjusted before startup with:

- `HIKARI_SKIP_CODEX_UPDATE=1` — skip the update question.
- `HIKARI_SKIP_BROWSER=1` — start without opening a browser.
- `HIKARI_LEGACY_WORKBENCH=1` — open the previous Streamlit workbench.
- `HIKARI_WORKBENCH_PORT=<1024-65535>` — select another localhost port.
- `HIKARI_LAUNCHER_DRY_RUN=1` — print the planned startup without installation,
  authentication, updates, synchronization, browser launch, or server startup.

The live Codex integration test is opt-in because it invokes an authenticated external reasoning session:

```powershell
$env:HIKARI_RUN_LIVE_CODEX = "1"
uv run pytest tests/integration/test_live_codex.py -q
```

Codex native web search is a separate opt-in transfer path. This bounded check performs one public USGS search with at most two results:

```powershell
$env:HIKARI_RUN_LIVE_CODEX_WEB = "1"
uv run pytest tests/integration/test_live_codex_web.py -q
```

The collection CLI selects it with `--provider codex-web` and requires both `--authorize-codex-web` for search/acquisition and `--authorize-external-transfer` for Codex scientific extraction. Use `--codex-web-allowed-domain` to constrain results.

Validate a demonstration folder without any external transfer:

```powershell
uv run python -m hikari.phase_ii ingest .\examples\phase_ii\environmental_monitoring `
  --workspace .\runs\phase-ii-ingestion `
  --project-id environmental-monitoring
```

Run explicit, externally authorized single-pass adaptation:

```powershell
uv run python -m hikari.phase_ii adapt .\examples\phase_ii\environmental_monitoring `
  --workspace .\runs\phase-ii-adaptation `
  --project-id environmental-monitoring `
  --project-name "Synthetic Environmental Monitoring" `
  --authorize-external-transfer
```

See [`docs/oasis_demonstration_onboarding.md`](docs/oasis_demonstration_onboarding.md) before preparing real OASIS material.

Run the Phase IV synthetic development comparisons (these invoke the authenticated Codex
CLI and transfer only bundled synthetic material):

```powershell
uv run python scripts/run_phase_iv_comparison.py
uv run python scripts/run_phase_iv_objective_comparison.py
```

The CLI also supports supervised local execution and recovery. Run `uv run hikari --help` for the exact commands. Scientific execution that uses Codex requires the explicit `--authorize-external-transfer` flag.

## Repository contents

```text
HIKARI/
├── README.md
├── AGENTS.md
├── PLANS.md
├── pyproject.toml
├── assets/
│   └── branding/           # Editable SVG masters and PNG previews
├── examples/
│   ├── projects/           # Two synthetic project packages
│   └── synthetic/          # Approved synthetic source evidence
├── src/hikari/
│   ├── backends/           # Mock and bounded Codex CLI reasoning
│   ├── compiler/           # Learned package and unseen-task compiler
│   ├── workflow/           # Persistent resumable runtime
│   ├── evidence/           # Parsing, content store, and lineage
│   ├── persistence/        # Transactional scientific records
│   ├── adaptation/         # Single-pass and iterative project learning
│   ├── acquisition/        # Local, replay, Codex-web, and Firecrawl providers
│   ├── evaluation/         # Isolation, matching, metrics, and reports
│   └── workbench/          # Local Streamlit operator application
├── benchmarks/synthetic/   # Six explicitly synthetic project portfolios
├── docs/
│   ├── index.html          # Standalone project landing page
│   ├── architecture.md
│   ├── evidence_model.md
│   ├── experimental_design.md
│   └── project_package_contract.md
└── tests/                  # Unit, integration, isolation, and branding checks
```

## View the landing page

Open [`docs/index.html`](docs/index.html) directly in a modern web browser. No server, build process, package installation, or external network connection is required.

On Windows PowerShell:

```powershell
Start-Process .\docs\index.html
```

For local HTTP previewing from the repository root, any simple static file server may be used, but it is optional.

## Development boundary

The authoritative identity reference is [`docs/project_identity.md`](docs/project_identity.md), the governing research specification is [`docs/research_brief.md`](docs/research_brief.md), and implemented architecture is documented in [`docs/architecture.md`](docs/architecture.md).

Bounded studies demonstrated source-backed evidence extraction and execution of generalized scientific workflows, including authorized deterministic calculations and justified withholding. Independent source-first review distinguished supported observations from incomplete products. The mutation pilot applied and executed two typed configuration edits. Reproducible learning improvement, generalization, and production scientific validation remain unestablished. Human scientific adjudication remains pending.

The historical protocols, publication-safe results, and reproduction instructions are available for [Experiment 001](benchmarks/phase_ix/experiment_001/README.md), [Experiment 002](benchmarks/phase_ix/experiment_002/README.md), [Experiment 003](benchmarks/phase_ix/experiment_003/README.md), and [Experiment 004](benchmarks/phase_ix/experiment_004/README.md). The [independent Experiment 003 review](benchmarks/phase_ix/experiment_003/independent_evaluation/README.md), [comparative audit](audits/oasis_hikari_comparative_2026-12-06/executive_summary.md), and [scientific realignment assessment](docs/scientific_realignment/assessment.md) describe the evidence and limitations of this checkpoint.

