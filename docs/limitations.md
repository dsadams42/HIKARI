# Current Limitations and Blockers

## Implemented but narrow

- The engine executes one synchronous reasoning request; it does not yet schedule dependency graphs, retry tasks, resume interrupted runs, or perform multi-agent delegation.
- The mock backend is deterministic but not a scientific model. The Codex adapter is tested live against CLI 0.147.0, whose behavior and implicit harness capabilities are experimental dependencies.
- JSON Schema validation proves structural conformity, not scientific truth.
- Artifact bytes and metadata are persisted, but all evidence objects are not yet stored transactionally in a relational schema.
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

External evidence is treated as untrusted context in the Codex prompt, and the initial subprocess is read-only and ephemeral. Tool-mediated acquisition, prompt-injection testing, secret redaction, provider rate limiting, and sandboxed generated extensions require separate implementation and evaluation.

