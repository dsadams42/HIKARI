# Current Limitations and Blockers

## Implemented but narrow

- The engine executes one synchronous reasoning request; it does not yet schedule dependency graphs, retry tasks, resume interrupted runs, or perform multi-agent delegation. Run-ID reuse is rejected rather than resumed.
- The mock backend is deterministic but not a scientific model. The Codex adapter is tested live against CLI 0.147.0, whose behavior and implicit harness capabilities are experimental dependencies.
- JSON Schema validation proves structural conformity, not scientific truth.
- `scientific_validation` remains a known but unimplemented capability and is blocked by the current engine rather than inferred from schema conformance.
- Artifact bytes and acquisition metadata are persisted, but all evidence objects are not yet stored transactionally in a relational schema.
- Project packages are authored fixtures. No demonstration ingestion or knowledge-induction loop is implemented.

## Deferred integrations

- Firecrawl is not integrated. No credential is present, and no live acquisition call was attempted.
- No web search, crawler, document parser, local inference server, DSPy optimizer, LangGraph runtime, or graph database is included.
- No PDT data or OASIS source code was inspected, imported, or required.

## Experimental unknowns

- Whether latent scientific policies can be recovered reliably from positive demonstrations remains untested.
- The amount and diversity of demonstrations required for useful specialization is unknown.
- Codex harness effects must be separated from HIKARI architecture effects in later experiments.
- Scientific adjudication procedures, noninferiority margins, external-data-transfer authorization, and project-owner-provided benchmark materials remain future inputs.

## Security boundary still to prove

External evidence is treated as untrusted context. Codex transfer is blocked unless explicitly authorized; the subprocess is ephemeral and read-only, and its native shell, code-host, browser, app, plugin, hook, image, and goal surfaces are disabled. The current live smoke test confirms no prohibited tool event occurred. OS-level process/container isolation beyond Codex's sandbox, acquisition-tool prompt-injection tests, secret redaction, provider rate limiting, and sandboxed generated extensions require separate implementation and evaluation.
