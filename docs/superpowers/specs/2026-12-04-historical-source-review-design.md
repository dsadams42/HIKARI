# Generalized Historical Evidence Linking Design

## Intent

HIKARI must learn scientific acquisition and validation behavior from historical
demonstrations without receiving hidden project semantics through application code. A
historical task and output table show what was produced; cited source material shows how
the output was supported. HIKARI will reconstruct those relationships through a generic,
claim-first evidence-linking process.

The framework must not understand OASIS, PDT, facility bundles, occupancy leads, formula
arguments, or any other benchmark-specific artifact structure. Project specialization
must arise from demonstrations and evidence, not from a privileged translator.

## Goals

- Convert arbitrary historical output rows into project-neutral candidate claims.
- Preserve cited public sources and optional supplied source snapshots immutably.
- Use a backend-neutral reasoning step to propose claim-to-passage relationships.
- Verify proposed relationships deterministically before they enter adaptation context.
- Represent unsupported, partial, ambiguous, and multi-source evidence honestly.
- Keep adaptation context bounded while preserving full artifacts outside the prompt.
- Support experiments that distinguish genuine induction from output imitation.

## Non-goals

- Reconstruct hidden project semantics from project-specific execution artifacts.
- Treat a cited URL as proof that every value in its row is supported.
- Let the adaptation model browse freely or mutate historical evidence.
- Prove scientific correctness solely because a passage contains the same number.
- Add Firecrawl in this increment; Codex web remains the initial acquisition provider.
- Build a universal ontology of scientific claims, units, or evidence types.

## Anti-goals

The implementation has failed if HIKARI source code contains benchmark-specific field
names, artifact names, evidence-group names, formula concepts, or facility logic. Renaming
project-specific concepts to generic labels without removing their assumptions also counts
as failure.

## Approaches considered

### Selected: claim-first semantic linking

Generate candidate claims from historical output cells, then ask the configured reasoning
backend which reviewed source passages support each candidate. Validate every proposed
source, segment, quote, value, and unit reference deterministically. This preserves output
identity, bounds the problem, and makes linking accuracy independently measurable.

### Rejected: document-first extraction

Extract every possible claim from every source and reconcile the result against historical
outputs. This can discover information omitted from the table, but it is more expensive,
creates many task-irrelevant claims, and weakens the experimental focus on explaining known
historical outputs.

### Rejected: citation-only induction

Give adaptation rows, URLs, and excerpts without explicit links. This is simpler, but it
forces evidence matching and workflow induction into one opaque inference call, making
failure diagnosis and scientific evaluation substantially weaker.

## Architectural boundary

The generalized path is:

```text
Historical task + output table
              |
              v
Deterministic candidate-claim generation
              |
              +---- row-associated public citations
              v
Archived/reviewed source segments
              |
              v
Backend-neutral semantic evidence linker
              |
              v
Deterministic link verification
              |
              v
Generic historical source packet
              |
              v
Bounded adaptation context
```

Project-specific execution traces are not parsed by this path. They may remain among the
historical materials as opaque files, but they cannot provide claim links or project
semantics to adaptation.

## Generic source discovery

Preparation examines every output column for public HTTP(S) URI values. It does not require
a column to be named `source_url`. Multiple URLs may be represented as separate values, a
delimited string, or a serialized list. URLs are normalized conservatively, deduplicated,
and associated with the row in which they appeared.

Optional source snapshots may be supplied through the portable source manifest. Otherwise,
an explicitly authorized acquisition provider may recheck exact cited URLs. Current Codex
web results remain `model_mediated_provisional`; they cannot impersonate original historical
bytes. Firecrawl may later implement the same acquisition interface.

## Candidate-claim generation

Every non-empty, non-URL scalar output cell becomes a candidate claim. Candidate identity is
derived from demonstration ID, stable row position or row fingerprint, and column name. The
framework does not decide whether a column is a measurement, entity identity, classification,
status, or metadata before linking.

Each candidate contains:

- demonstration and observation identity;
- row index or stable row fingerprint;
- field name;
- reported value;
- optional unit when a deterministic adjacent-unit relationship is available;
- deterministic type/profile metadata.

Empty cells, nested binary values, and source URI cells do not become claims. Framework-level
ingestion metadata added by HIKARI itself is excluded. Project-specific exclusion lists are
not permitted in core code.

## Packet contracts

The packet separates scientific assertions from provenance relationships.

`HistoricalSource` records cited URI, canonical URI, snapshot path and hash, media type,
retrieval time, provider, language, fidelity, and review status.

`HistoricalCandidateClaim` records the row/field/value assertion independently of any source.

`HistoricalCitationScope` records that one or more cited sources appeared in the same
historical row as a set of candidate claims. It narrows what the linker may inspect but does
not assert that any source supports any claim.

`HistoricalEvidenceLink` records:

- claim ID and source ID;
- exact supporting quote;
- source segment ID and bounded surrounding excerpt;
- relationship status: `supported`, `partially_supported`, `ambiguous`, or `unsupported`;
- value and unit comparison results;
- deterministic verification status;
- reasoning-provider metadata without hidden reasoning text.

A claim may have zero, one, or several evidence links. Multi-source support is represented
directly rather than collapsing multiple URLs into one citation field. Unsupported and
ambiguous claims remain visible and cannot be promoted into verified adaptation evidence.

Because the current branch has not been merged, the packet may move directly to schema
version 2 rather than preserving the provisional conflated claim-link format.

## Source normalization and segmentation

Reviewed text is normalized without changing the archived bytes. A deterministic segmenter
produces stable segment IDs from source hash and character boundaries. Segments retain their
exact source offsets and a bounded amount of neighboring context. Tables and structured
documents preserve row or cell boundaries where the existing parser exposes them.

The linker receives only candidate claims for one historical row and a bounded set of
segments from that row's cited sources. Deterministic lexical and numeric retrieval selects
likely segments before the model call; it does not decide support.

## Semantic evidence linking

The linker uses HIKARI's existing `ReasoningBackend` interface and strict structured output.
It does not receive web-search tools. Its input contains:

- candidate claim IDs, fields, values, and optional units;
- exact source and segment IDs;
- bounded segment text;
- instructions to abstain when support is absent or unclear.

Its output proposes zero or more evidence links using only supplied identifiers and exact
quotes. Calls are batched by historical row and bounded by source, segment, character, and
claim limits. A malformed response receives at most one repair attempt using validation
errors and the same bounded material.

## Deterministic verification

No proposed link enters the verified packet unless:

- claim, source, and segment IDs were supplied to the linker;
- the quote occurs in the identified archived segment after conservative normalization;
- the segment belongs to the identified source;
- numeric values, dates, and units do not contradict deterministic parsing;
- the link does not change the historical output value;
- all schema and cardinality constraints pass.

Textual semantic compatibility remains a model judgment and is labeled accordingly.
Numeric coincidence alone is insufficient; the linker must identify the subject and relation
expressed by the passage. Failed verification produces an auditable unresolved result, not a
silently repaired or invented citation.

## Bounded adaptation context

Adaptation receives representative verified and unresolved claims selected deterministically
across fields and observations. Each selected entry includes source identity, fidelity,
field/value/unit, exact quote, bounded excerpt, relationship status, and verification status.

Full source bytes remain in the artifact store and do not enter the induction prompt by
default. Current limits remain configurable, and truncation is explicit. A later incremental
adaptation feature may request additional claim groups by field or observation; this design
does not increase every prompt indiscriminately.

## Workbench and CLI behavior

The historical-source workflow is displayed as three distinct operations:

1. Prepare candidate claims and cited-source records locally.
2. Review cited sources through an explicitly authorized acquisition provider.
3. Link claims to reviewed evidence through the configured reasoning backend.

The Workbench reports candidate, linked, unsupported, ambiguous, unavailable-source, and
verified-link counts. External source acquisition and external reasoning transfer remain
explicitly authorized and budgeted. Preparation alone requires no network or model call.

## Governance and failure semantics

- Holdout demonstrations are unavailable to source review, linking, and adaptation.
- Only public HTTP(S) citations may be reviewed live.
- Exact archived bytes and current provisional rechecks remain distinguishable.
- Credentials, complete prompts, and hidden reasoning are never stored in packets.
- Unreachable sources leave associated claims unresolved.
- Missing quotes and unsupported values are evidence-linking outcomes, not ingestion errors.
- Replacement sources are new evidence and cannot inherit historical citation identity.
- Technical model failure cannot manufacture a link; affected claims remain unresolved.
- Human corrections create new review records and never overwrite original proposals.

## Experimental evaluation

Evaluate three conditions using the same development and holdout partitions:

1. Historical task configurations and outputs only.
2. Outputs plus citation metadata, without source contents.
3. Outputs, reviewed source contents, and generalized claim-first evidence linking.

The removed project-specific translator is not an experimental condition and is not retained
as an upper-bound path.

Measure:

- evidence-link precision and recall against a manually reviewed sample;
- exact-quote validity;
- supported, ambiguous, and unsupported claim rates;
- appropriate abstention;
- induction of evidence requirements and acquisition strategies;
- held-out workflow execution quality;
- token use and latency by preparation, linking, and adaptation stage.

## Migration from the provisional branch

- Delete structured project-artifact parsing and its CLI format option.
- Remove tests that encode project-specific evidence schemas.
- Regenerate the Germany packets from output tables and cited sources only.
- Introduce separate candidate-claim and evidence-link models.
- Add source segmentation, bounded retrieval, linker requests, and deterministic validation.
- Update adaptation context to consume verified evidence links.
- Preserve legacy demonstrations without source packets.
- Keep the existing source acquisition, artifact storage, authorization, and provider seams.

## Acceptance criteria

- No generalized source file contains benchmark-specific artifact or field knowledge.
- Arbitrary synthetic projects can generate candidate claims from output tables.
- One claim can be supported by multiple sources, and one source can support multiple claims.
- Invalid identifiers, absent quotes, and contradictory values fail closed.
- Unsupported claims remain visible and do not enter verified adaptation evidence.
- Source acquisition and semantic linking are independently authorized and budgeted.
- Adaptation receives bounded, claim-linked evidence with explicit truncation.
- The Germany demonstrations can be regenerated without reading project-specific execution
  artifacts.
- Comparative adaptation experiments can measure whether evidence linking improves learned
  acquisition and validation behavior.

## Known limitation

Semantic evidence linking remains model-mediated. Deterministic checks can prove that a quote
exists and that identifiers and parsed values are consistent, but they cannot fully prove that
the passage scientifically entails the claim. Human-reviewed evaluation remains necessary.
