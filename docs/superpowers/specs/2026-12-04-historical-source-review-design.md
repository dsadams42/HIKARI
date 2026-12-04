# Historical Demonstration Source Review Design

## Intent

Enable HIKARI to inspect evidence behind historical demonstration rows instead of seeing only
source URL columns and opaque artifact identifiers. Historical source material becomes portable,
claim-linked source packets stored in HIKARI's content-addressed artifact store and exposed to
reasoning through bounded excerpts.

Codex native web search is the initial live provider because it reuses the authenticated Codex
CLI. Firecrawl remains a provider-neutral future option; changing providers must not change the
source-packet, ingestion, adaptation, or review contracts.

## Selected architecture

Use archived-first source packets with bounded live review:

1. Each demonstration may include `evidence/source-manifest.json`,
   `evidence/source-evidence-index.json`, and files below `evidence/source_artifacts/`.
2. Ingestion validates safe relative paths, public URIs, identifiers, claim references, and
   declared SHA-256 hashes before storing source bytes in `ArtifactStore`.
3. Adaptation receives deterministic, size-bounded claim-linked excerpts rather than full pages.
4. Live review is an explicitly authorized preprocessing operation, not a browsing tool exposed
   to the adaptation model.
5. Current live retrievals append immutable recheck records and never replace historical evidence.

## Portable contracts

A source record contains a stable source ID, cited URI, optional canonical URI, local snapshot
path and hash, media type, retrieval time, provider, language, fidelity, status, and replacement
relationships. Fidelity is one of `original_bytes`, `normalized_source`, or
`model_mediated_provisional`.

A claim link contains demonstration/observation identity, field name, reported value and unit,
supporting quote, bounded excerpt, source ID, quote-location result, and review status. Source
packets record provenance; they do not decide scientific correctness.

Legacy demonstrations without source packets remain valid.

## Bounded adaptation context

For each demonstration, adaptation receives source/review counts and representative claim links
selected across fields and observations. Each entry includes source identity, URI, provider,
fidelity, retrieval time, field/value/unit, quote, excerpt, and review status. Deterministic limits
bound sources, claims, excerpt length, and total serialized characters. Full source bytes remain
in the artifact store and do not enter the model prompt by default.

## Live review

The source-review service consumes an explicitly authorized `AcquisitionProvider`, source packet,
and cumulative budget. It retrieves exact cited public URIs, stores returned content immutably,
locates supplied quotes deterministically, and writes recheck records. A failed retrieval may
trigger one bounded search for a moved source; alternatives remain human-review candidates.

Initial provider order:

1. `codex-web`, explicitly authorized and budgeted;
2. no automatic network fallback;
3. `firecrawl-v2` becomes selectable or primary after credentials are configured.

Codex-web content is always labeled `model_mediated_provisional` and requires human review. It is
not represented as a byte-exact historical snapshot.

## Corpus preparation

A provider-neutral command discovers source-like output columns and structured evidence references,
deduplicates URLs, and emits draft source manifests. A one-time OASIS adapter additionally maps item
or bundle identity, facility identity, direct/component field, value, unit, quote, all source URLs,
and QAQC disposition from the Germany demonstration corpus into the generic packet format.

## Workbench behavior

Historical-material review shows cited/archived/unavailable source counts, claim links,
quote-location results, fidelity, provider, and acquisition budgets. `Review cited sources live`
is off by default and requires explicit authorization. Codex web is the initial selection. The
operator can inspect failures and replacement candidates before adaptation.

## Governance and failure semantics

- Only public HTTP(S) sources may be reviewed live.
- Sensitive-query, domain, and budget checks remain active.
- Live review receives bounded citation/claim metadata, not the whole corpus.
- Credentials and complete prompts never enter artifacts or events.
- Holdout demonstrations are unavailable to adaptation and live review.
- Hash mismatch or unsafe manifest paths are hard ingestion errors.
- Live inaccessibility and absent quotes are review results, not silent deletion or proof that the
  historical claim was false.
- Replacement sources are new evidence and cannot inherit historical identity or review decisions.

## Acceptance

- Legacy ingestion remains compatible.
- Source manifests and artifacts are validated and preserved immutably.
- Adaptation receives bounded source packets rather than artifact IDs alone.
- Live review is disabled without authorization and records provisional Codex-web rechecks.
- Retrieval failure is visible and moved-source search is bounded.
- Firecrawl can satisfy the same service interface later.
- All six Germany OASIS demonstrations remain ingestible, every sourced output row is indexed,
  duplicate URLs are retrieved once, and HIKARI can identify the source/excerpt supporting a
  sampled historical value.

## Limitation

Codex web is model-mediated and cannot guarantee exact source bytes or stable rankings. The first
upgrade is therefore source-reviewed and provisionally archived where Codex supplied content, not
a complete byte-exact historical web archive.
