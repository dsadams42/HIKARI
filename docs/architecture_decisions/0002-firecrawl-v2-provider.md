# ADR 0002 — Firecrawl v2 behind a bounded acquisition provider

**Status:** Accepted for experimental integration  
**Date:** 2026-11-25

## Context

HIKARI requires search, single-document retrieval, site mapping, and bounded crawling without allowing a hosted acquisition service to own scientific objectives, source ranking, evidence policy, budgets, or stopping criteria. Live transfers also require explicit authorization and credential protection.

The current official [Firecrawl v2 OpenAPI specification](https://docs.firecrawl.dev/api-reference/v2-openapi.json) declares `https://api.firecrawl.dev/v2` as the server and bearer authentication. It defines synchronous `POST /search`, `POST /scrape`, and `POST /map` operations, plus asynchronous crawl creation through `POST /crawl` and crawl status resources. Search accepts a bounded `limit` from 1 through 100 and typed source categories. Map accepts an explicit link limit. The API documents rate-limit, payment, authentication, timeout, and provider-error responses. The scrape endpoint also documents an `x-request-id` idempotency mechanism for applicable operations.

## Decision

Implement a dependency-light Firecrawl v2 adapter behind HIKARI's provider-neutral acquisition interface.

- The adapter uses bearer authentication but never stores or returns the credential.
- Every live call requires an explicit `external_transfer_authorized` flag and a cumulative HIKARI request/result/byte budget.
- Search queries containing common credential-assignment patterns are rejected before transfer.
- Direct retrieval accepts public HTTP(S) targets only and rejects localhost, local names, and literal non-global IP addresses.
- Search and scrape responses are cached locally with request parameters, provider metadata, timestamps, hashes, and audit events for deterministic replay.
- `x-request-id` uses HIKARI's stable request identifier.
- HIKARI, not Firecrawl, owns query planning, relevance and authority ranking, source selection, scientific validation, gap assessment, and stopping.
- Replay and local modes remain fully operational without Firecrawl.

## Current verification status

Injected-transport tests verify v2 search/scrape request construction, credential non-disclosure, authorization denial, persistent cache reuse, provider parsing, budgets, sensitive-query rejection, and direct SSRF guards. Deterministic replay discovery is integration tested against a controlled corpus.

The environment inspection found no `FIRECRAWL_API_KEY`, custom API URL, or HIKARI live-authorization flag. No paid or live request was attempted. Live public-data verification is therefore blocked, not passed.

## Limitations

- DNS rebinding and hostnames that resolve to private addresses require network-layer egress controls in addition to the adapter's literal-host checks.
- The initial crawl method starts bounded jobs; complete asynchronous polling, pagination, cancellation, and replay will be finalized before crawl is used in an integrated live scenario.
- Firecrawl content remains untrusted evidence and receives no instruction authority.
