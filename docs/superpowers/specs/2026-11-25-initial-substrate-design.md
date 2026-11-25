# HIKARI Initial Execution Substrate Design

## Intent

Build the smallest genuinely functioning, project-independent substrate that can execute a bounded reasoning task through interchangeable backends, preserve observable traces, represent scientific evidence, validate a project package, and demonstrate the path with synthetic evidence. This session establishes Milestone 0 and a narrow, testable slice of Milestones 1–3; it does not attempt autonomous discovery or demonstration learning.

## Governing constraints

- HIKARI naming supersedes generic names in the source brief.
- Generalized modules contain no PDT or OASIS scientific concepts.
- Codex is an initial backend, not a permanent dependency.
- Runtime Codex is a subprocess integration owned by HIKARI, separate from development-time Codex.
- External evidence is untrusted data and cannot alter instructions or permissions.
- Observable events are retained; hidden chain-of-thought is neither requested nor claimed.
- Deterministic validation and computation take precedence over model judgment.
- Live web acquisition and Firecrawl are deferred until credentials and transfer policy are explicitly available.

## Approaches considered

### Adopt a full orchestration framework

Deep Agents or LangGraph could provide graph state, checkpoints, delegation, and human-interrupt mechanics. For the first substrate this would import a broad abstraction surface before HIKARI’s contracts and experimental variables are stable. It remains an option when durable cyclic recovery or parallel fan-out becomes a demonstrated need.

### Assemble existing research agents

Firecrawl Web Agent and Jina DeepResearch demonstrate strong acquisition and iterative-research patterns, but their TypeScript stacks, hosted-service assumptions, generic answer orientation, and weaker scientific provenance contracts do not directly satisfy HIKARI’s research boundary.

### Lightweight custom substrate — selected

Use focused Python components with Pydantic contracts, JSON Schema validation, SQLite/JSONL persistence, a deterministic mock, and a subprocess-isolated Codex CLI adapter. This keeps experimental variables and failure modes inspectable and establishes stable contracts before adopting optional orchestration or acquisition dependencies.

## Component boundaries

```text
TaskDefinition + AgentDefinition + ProjectPackage
                     │
                     ▼
               ExecutionEngine
               /      |      \
      ReasoningBackend Tools  RunRecorder
        /       \               │
 MockBackend  CodexCliBackend   JSONL + manifest
                     │
                     ▼
              ReasoningResult

SourceArtifact → EvidenceFragment → Claim/Observation
                                      │
                                      ▼
                                  Derivation
                                      │
                                      ▼
                                ReviewDecision
```

## Initial interfaces

- `ReasoningBackend.reason(request) -> ReasoningResult` is synchronous for the first bounded runtime and carries structured output, validation, usage, failure, and trace metadata.
- `MockReasoningBackend` returns deterministic fixtures and exercises the same validation pathway.
- `CodexCliBackend` launches `codex exec` without a shell, uses read-only sandboxing, unique output/schema files, a timeout, JSONL event capture, and local output validation. Success requires process exit zero, a `turn.completed` event, nonempty JSON output, and schema validity.
- `ExecutionEngine` enforces the request budget, creates a run record, and records start/result/failure events without accepting model-generated permission changes.
- `ToolRegistry` exposes explicitly registered definitions and deterministic callables; no unrestricted dynamic import or code execution.
- Evidence models use stable identifiers and many-to-many references. An `ArtifactStore` hashes bytes, writes content atomically, and stores metadata in SQLite.
- `ProjectPackage` externalizes identity, ontology terms, output schema, evidence rules, agent definitions, workflow capabilities, knowledge rules with epistemic status, and unresolved questions. JSON is the first canonical serialization.

## Data and security decisions

- Python 3.12 is selected because a managed interpreter already exists locally; the global Anaconda interpreter requires activation-sensitive DLL paths.
- `.venv` is local and ignored; dependencies are pinned in `uv.lock`.
- Run artifacts live under ignored `runs/`; accepted fixtures and synthetic benchmarks remain versioned elsewhere.
- The initial demo is synthetic. Logging policy must be configurable before non-public data is used.
- Codex CLI ChatGPT authentication is reused by the child process without reading credentials. HIKARI never parses the auth store.
- Firecrawl is represented by a provider-neutral acquisition contract later; no credential, service call, or dependency is introduced in this slice.

## Verification strategy

Use test-first development. Unit tests cover contract validation, mock parity, tool allowlisting, run recording, evidence lineage, content deduplication, package validation, and Codex command/result parsing without live calls. One opt-in live test and CLI probe verify authenticated Codex execution. An end-to-end synthetic demo runs through the mock backend, writes an inspectable run record, and produces an evidence-linked observation.

## Deferred work

Workflow graphs, persistent resumption, Firecrawl/Crawl4AI adapters, discovery, adaptation loops, package optimization, spatial resolution, evaluation treatments, PDT ingestion, and local-model inference remain explicitly deferred.

