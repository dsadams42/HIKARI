# Current Limitations and Blockers

## Implemented but narrow

- The engine executes one synchronous reasoning request; it does not yet schedule dependency graphs, retry tasks, resume interrupted runs, or perform multi-agent delegation. Run-ID reuse is rejected rather than resumed.
- The mock backend is deterministic but not a scientific model. The Codex adapter is tested live against CLI 0.147.0, whose behavior and implicit harness capabilities are experimental dependencies.
- JSON Schema validation proves structural conformity, not scientific truth.
- `scientific_validation` remains a known but unimplemented capability and is blocked by the current engine rather than inferred from schema conformance.
- Artifact bytes and scientific evidence metadata are persisted transactionally in SQLite plus content-addressed storage, but filesystem object creation and SQLite metadata are not one atomic transaction; interruption can leave an unreferenced immutable object.
- Single-pass adaptation is implemented, but it has been exercised live only on a small synthetic environmental domain. This is not evidence of scientific correctness or cross-project generalization.
- Learned packages are generated and validated but are not yet bound to a complete multi-step observation/derivation/review execution pathway.
- CSV profiling currently reads a complete table into process memory before representative sampling; LLM context is bounded, but very large-file streaming remains unimplemented.
- PDF parsing is explicitly unsupported. Text, HTML, CSV, and JSON parsing is deterministic and narrow.

## Deferred integrations

- The Firecrawl v2 adapter is implemented and deterministic injected-transport tests pass. No credential or explicit live-authorization flag is present, so no live request was attempted and live acquisition remains blocked rather than verified.
- Direct live-URI checks reject literal private/local targets but are not a substitute for network-layer egress policy against DNS rebinding.
- No web search, crawler, PDF parser, local inference server, DSPy optimizer, LangGraph runtime, or graph database is included.
- No PDT data or OASIS source code was inspected, imported, or required.

## Experimental unknowns

- Whether latent scientific policies can be recovered reliably from real positive demonstrations remains untested.
- The amount and diversity of demonstrations required for useful specialization is unknown.
- Codex harness effects must be separated from HIKARI architecture effects in later experiments.
- Scientific adjudication procedures, noninferiority margins, external-data-transfer authorization, and project-owner-provided benchmark materials remain future inputs.

## Security boundary still to prove

External evidence and historical prompts are treated as untrusted context. Codex transfer is blocked unless explicitly authorized; secret-like JSON fields and CSV columns plus common text assignments are redacted; adaptation has no tools; the subprocess is ephemeral and read-only; and native shell, code-host, browser, app, plugin, hook, image, and goal surfaces are disabled. Tests cover malicious historical instructions, redaction, and mixed/holdout partition rejection. Pattern screening cannot identify every form of controlled scientific data. OS-level process/container isolation beyond Codex's sandbox, provider rate limiting, and sandboxed generated extensions require separate implementation and evaluation.
