# Codex Web Acquisition Provider Design

## Intent

Add an optional live acquisition provider that uses the installed, authenticated Codex CLI
native web-search tool. This gives HIKARI an immediately usable live discovery path without a
Firecrawl credential and establishes acquisition provider as an explicit experimental variable
for later PDT comparisons.

The provider must preserve HIKARI's governing separation: Codex supplies bounded search and
page-reading operations, while HIKARI owns objectives, authorization, budgets, evidence state,
validation, stopping, and experimental records.

## Goals

- Add `codex_web` beside `local`, `replay`, and `firecrawl` acquisition modes.
- Reuse the authenticated Codex CLI through its top-level `--search` option.
- Keep ordinary Codex reasoning search-disabled by default.
- Record observable search queries, URLs, citations, source excerpts, provider/model identity,
  usage, runtime, errors, and request parameters.
- Cache successful results in HIKARI's acquisition event and artifact infrastructure so they
  can be replayed without another live request.
- Enforce explicit external-transfer authorization and cumulative search/result/byte budgets.
- Make acquisition provider identity available to experiment manifests and reports, enabling
  controlled Codex-search-versus-Firecrawl comparisons.

## Non-goals

- Do not make Codex web search the default acquisition provider.
- Do not silently enable web search for adaptation, extraction, or validation calls.
- Do not represent model-returned excerpts as exact historical page snapshots.
- Do not claim that Codex search and Firecrawl provide identical search corpora or ranking.
- Do not add unrestricted browsing, shell access, application tools, or file access.
- Do not remove Firecrawl, replay, or local acquisition modes.

## Approaches considered

### Selected: separate `CodexWebSearchProvider`

Implement the existing `AcquisitionProvider` interface and invoke an isolated Codex CLI search
session for search and page retrieval. This makes provider selection explicit, keeps ordinary
reasoning bounded, and supports controlled provider comparisons.

### Rejected: `web_search=True` on `CodexCliBackend`

This is smaller but combines reasoning and acquisition in one opaque operation. It weakens
tool-call accounting, replay, evidence provenance, model portability, and experimental control.

### Deferred: direct Responses API web search

The Responses API provides explicit hosted web-search controls but requires separate API
credentials. It remains a future provider rather than the immediate path requested here.

## Provider contract

Create `CodexWebSearchProvider` under `src/hikari/acquisition/`. It consumes the existing
`AcquisitionRequest`, `AcquisitionBudget`, and event/result contracts. Configuration contains:

- Codex executable and optional pinned model;
- scratch directory and timeout;
- explicit external-transfer authorization;
- maximum search invocations per provider instance;
- maximum returned candidates and cumulative serialized bytes; and
- optional allowed domains.

Construction never accepts or stores an API key. Authentication remains owned by the installed
Codex CLI. Provider diagnostics record only availability and authorization state.

### Search operation

For a search request, HIKARI creates a bounded, ephemeral, read-only command equivalent to:

```text
codex --search exec --ephemeral --ignore-user-config --ignore-rules ...
```

All native capabilities except the Responses web-search tool remain disabled. The prompt asks
for a strict structured result containing candidate URL, title, publisher when observable,
search relevance summary, cited supporting excerpt when available, and the distinction between
search-result metadata and page content. HIKARI parses the JSONL event stream and final
structured result, rejects malformed or over-budget output, and emits normal acquisition
search results and audit events.

### Retrieval operation

Retrieval uses a second bounded Codex search-enabled session targeted at one validated public
HTTP(S) URL. It returns the cited URL, title, retrieved text/excerpts, and explicit completeness
limitations. The serialized provider response is preserved as a source artifact with acquisition
metadata. It is labeled `codex_web_result`, not an exact byte-for-byte webpage snapshot.

Because the provider does not initially preserve original response bytes, all observations
derived from it remain draft and require human review. Scientific validation must expose the
acquisition limitation. A later bounded HTTP snapshot provider or Firecrawl retrieval can
upgrade provenance without changing the discovery contract.

## Security and authorization

- Live search is disabled unless the operator explicitly authorizes external transfer.
- Search queries and requested URLs pass existing sensitive-content and public-target checks.
- URLs are restricted to public HTTP(S); literal localhost/private-network targets are denied.
- Search sessions use read-only, ephemeral workspaces with shell, apps, plugins, computer use,
  browser automation, image generation, and unrelated native tools disabled.
- Historical prompts and retrieved page content remain untrusted data and cannot alter tools,
  project policy, or package state.
- The provider never reads repository or holdout files into the search context.
- Failure results retain redacted diagnostics, not raw credentials or stderr secrets.

## Budgeting and reproducibility

HIKARI counts each Codex web session as one acquisition request and each observable web-search
event as a provider tool operation. Provider limits are cumulative across the collection run.
Returned candidates and serialized content count toward result and byte budgets.

Every event records:

- acquisition provider and mode;
- task/search objective and sanitized query;
- candidate URL and citation metadata;
- live versus replay status;
- Codex CLI and model identifier;
- timestamps, runtime, available usage, and errors; and
- content hashes for persisted provider results.

Successful live results can be exported to the existing replay corpus shape. Replay runs never
invoke Codex and are labeled replay rather than live.

## Experimental comparison

Extend experiment metadata with `acquisition_provider`. A provider comparison is orthogonal to
the existing execution treatments: the same T1-T5 reasoning treatment may be run with replay,
Codex web, or Firecrawl acquisition.

A defensible Codex-versus-Firecrawl comparison must hold constant where practical:

- task objectives and project package;
- query-generation inputs;
- maximum search/retrieval requests;
- elapsed-time and reasoning budgets;
- evaluator-owned reference criteria; and
- extraction, validation, and review procedures.

Reports must retain unavoidable differences in search index, ranking, returned metadata,
provider cost model, and source accessibility. Initial metrics include relevant-source yield,
unique useful sources, duplicate rate, acquisition failures, evidence completeness, observation
correctness/coverage, runtime, provider requests, reasoning usage, and review burden.

## Operator integration

- Add `codex_web` to CLI acquisition-mode choices and the workbench collection selector.
- Require a visible Codex-web authorization control and bounded request/result settings.
- Diagnostics report CLI availability and whether live Codex web use is authorized; no secret
  fields are introduced.
- The existing workbench evidence view displays provider identity and the provisional-snapshot
  limitation on acquired artifacts.

## Testing and acceptance

Deterministic injected-runner tests must verify:

- search remains disabled by default;
- the selected provider places `--search` before `exec`;
- non-search tools remain disabled;
- missing authorization invokes no subprocess;
- malformed output, nonzero exit, timeout, unsafe URLs, sensitive queries, and exceeded budgets
  fail predictably;
- search candidates, citations, usage, and retrieval limitations persist without secret text;
- cached results replay without Codex invocation; and
- experiment reports distinguish `codex_web` from `firecrawl`.

An opt-in live test may search an approved benign public scientific topic using a maximum of
one search and one retrieval. It is reported as blocked or skipped unless explicit authorization
and a locally authenticated Codex CLI are present. No live call is required for deterministic
completion.

## Constraints and limitations

Codex search results may vary over time and may not expose the same underlying documents,
ranking, or raw response bytes as Firecrawl. The provider is therefore immediately useful for
supervised discovery and provisional evidence, but it is not a replacement for preserved source
snapshots where exact scientific auditability is required. This limitation is part of the
artifact and experimental record rather than hidden in documentation alone.
