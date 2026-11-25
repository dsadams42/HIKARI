<div align="center">

<img src="assets/branding/hikari-logo-light.svg" alt="HIKARI — Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence" width="720" />

### Generalized by design. Specialized through learning.

**Status:** Research and development · Phase II single-pass adaptation prototype

</div>

---

# HIKARI

**HIKARI** — **Harness for Inductive Knowledge Adaptation and Reconfigurable Intelligence** — is a new, independent experimental research project investigating demonstration-driven adaptation of generalized agentic systems for scientific information acquisition.

The following official description defines the intended research capability rather than a currently implemented system:

> HIKARI is an experimental agentic framework that learns project-specific scientific workflows from demonstrations of previously completed work, adapting a generalized execution architecture into specialized information acquisition systems without requiring bespoke software engineering for each application.

The project investigates whether scientific intelligence can be **generalized at the architectural level** and **specialized at the knowledge level**.

> HIKARI is in research and development. The repository now contains a tested single-pass project-adaptation prototype and controlled evidence foundations. It does not yet contain iterative adaptation, autonomous discovery, or scientific performance results.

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
| **Initial benchmark** | Planned — OASIS / Population Digital Twin |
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

This sequence remains the research model. The current implementation reaches a bounded first version of inductive project learning: paired JSON/CSV demonstrations are profiled, interpreted by runtime Codex, and converted by trusted local code into a validated candidate package and origin-aware knowledge ledger.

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

## Implemented foundation

The first technical increment provides:

- frozen top-level typed contracts plus defensive request snapshots and independent result validation;
- a common reasoning interface with deterministic mock and bounded noninteractive Codex CLI implementations;
- explicit tool registration and per-agent allowlist checks;
- collision-safe run identifiers, atomic terminal manifests, append-only JSONL events, and persisted agent/request/result snapshots;
- content-addressed source artifacts with SQLite metadata;
- generalized evidence, observation, derivation, review, and lineage objects;
- validated, digestible JSON/YAML project packages with visible epistemic status and unresolved knowledge;
- two distinct synthetic project packages and one offline end-to-end evidence-extraction demonstration.

Phase II additionally implements paired-folder ingestion, deterministic JSON/CSV profiling and representative sampling, a strict Codex-backed adaptation proposal, externalized knowledge ledgers, learned package generation, explicit capability gaps, controlled local evidence parsers, and grouped experimental-partition checks. One synthetic live adaptation integration test passes. This establishes technical feasibility of the adaptation pathway, not scientific correctness or generalization.

## Setup and validation

Python 3.12 and [`uv`](https://docs.astral.sh/uv/) are used for the reproducible development environment.

```powershell
uv sync --python 3.12 --extra dev
uv run pytest
uv run python -m hikari.demo --output-root runs --run-id synthetic-environmental
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

The live Codex integration test is opt-in because it invokes an authenticated external reasoning session:

```powershell
$env:HIKARI_RUN_LIVE_CODEX = "1"
uv run pytest tests/integration/test_live_codex.py -q
```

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

The deterministic demo writes an inspectable run directory containing a manifest, JSONL events, request, validated result, artifact, fragment, observation, SQLite metadata, and content-addressed source bytes.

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
│   ├── core/               # Contracts, execution, and recording
│   ├── evidence/           # Models, content store, and lineage
│   ├── projects/           # Package contract, loading, and comparison
│   └── tools/              # Explicit tool registry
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

Iterative refinement, Firecrawl and other live acquisition providers, multi-step scientific execution, evaluation scoring, PDT adaptation, OASIS comparison, and local-model inference remain unimplemented. The current live synthetic adaptation proves a bounded model-backed learning pathway and contract enforcement, not scientific effectiveness.

