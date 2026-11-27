# Bounded Open-Source Architecture Review

**Reviewed:** 2026-11-25
**Method:** Static inspection of current repository code, manifests, tests, examples, documentation, release records, and licenses. No reviewed dependency was installed or executed.

## Decision summary

| Project | License / maintenance | HIKARI decision |
|---|---|---|
| Firecrawl Web Agent | MIT; active October 2026 security work | **Adapt patterns**, not runtime |
| Crawl4AI | Apache-2.0 label with additional attribution language; active November 2026 security release | **Candidate optional acquisition adapter** after license review |
| Jina node-DeepResearch | Apache-2.0; active November 2026 | **Design inspiration only** |
| Deep Agents | MIT; active November 2026 | **Design inspiration only** |
| LangGraph | MIT; active November 2026 | **Conditional future adoption** when durable branching/recovery is demonstrated necessary |
| DSPy | MIT; active November 2026 | **Adapt evaluation concepts; optional later dependency** after labeled fixtures exist |

The initial runtime will use a small explicit Python state machine with provider, persistence, and project-package interfaces. This minimizes hidden behavior during the feasibility experiments and leaves a clear migration path to LangGraph.

## Firecrawl Web Agent

The Node/TypeScript agent uses Deep Agents, LangChain, the Vercel AI SDK, Zod, `just-bash`, and an injectable Firecrawl toolkit for search, scrape, map, crawl, extraction, and browser operations. Its active agent gates formatting on nonempty acquired data and attempts schema-shape repair. Research skills encode triangulation and field-extraction guidance.

Useful patterns are the acquisition-tool boundary, restricted specialist roles, collection-before-formatting gate, and explicit output/usage/action reporting. HIKARI must replace prompt-only evidence guidance with typed provenance, enforce its own budgets, use run-local state, and perform full JSON Schema plus scientific validation. The active builder does not consistently forward the declared step limit; process-global Bash and skill-export behavior are unsuitable for the initial trust boundary.

Sources: [commit](https://github.com/firecrawl/web-agent/commit/ad4bedca12ddcd1c50635e2d37abb1eedb920703), [agent](https://github.com/firecrawl/web-agent/blob/ad4bedca12ddcd1c50635e2d37abb1eedb920703/agent-core/src/agent.ts), [schema validation](https://github.com/firecrawl/web-agent/blob/ad4bedca12ddcd1c50635e2d37abb1eedb920703/agent-core/src/schema-validate.ts), [tools](https://github.com/firecrawl/web-agent/blob/ad4bedca12ddcd1c50635e2d37abb1eedb920703/agent-core/src/tools.ts), [research skill](https://github.com/firecrawl/web-agent/blob/ad4bedca12ddcd1c50635e2d37abb1eedb920703/agent-core/src/skills/definitions/deep-research/SKILL.md), [license](https://github.com/firecrawl/web-agent/blob/ad4bedca12ddcd1c50635e2d37abb1eedb920703/LICENSE).

## Crawl4AI

Crawl4AI offers Python async HTTP/browser acquisition, bounded BFS/DFS/best-first traversal, adaptive coverage heuristics, Markdown/HTML/link/media output, deterministic CSS/XPath/regex extraction, and optional LLM extraction. It is a strong technical fit for a future local adapter, but Playwright/Patchright/Chromium, networking/parser packages, and a pinned LiteLLM fork make it a substantial dependency.

The November 2026 release addressed tenant isolation, SSRF, sitemap bounds, and dependencies. HIKARI would explicitly enable robots handling, isolate browser sessions, constrain redirects and networks, and separate deterministic extraction from external inference. The repository license appends prominent attribution requirements for distribution, publication, public use, and research acknowledgement; legal/reuse review is required before adoption.

Sources: [commit](https://github.com/unclecode/crawl4ai/commit/4e4bab5d44a7557eb403f137ec589833368a3e38), [security](https://github.com/unclecode/crawl4ai/blob/4e4bab5d44a7557eb403f137ec589833368a3e38/SECURITY.md), [crawler](https://github.com/unclecode/crawl4ai/blob/4e4bab5d44a7557eb403f137ec589833368a3e38/crawl4ai/async_webcrawler.py), [configuration](https://github.com/unclecode/crawl4ai/blob/4e4bab5d44a7557eb403f137ec589833368a3e38/crawl4ai/async_configs.py), [deterministic extraction](https://github.com/unclecode/crawl4ai/blob/4e4bab5d44a7557eb403f137ec589833368a3e38/docs/md_v2/extraction/no-llm-strategies.md), [license](https://github.com/unclecode/crawl4ai/blob/4e4bab5d44a7557eb403f137ec589833368a3e38/LICENSE).

## Jina node-DeepResearch

Jina’s loop uses typed search/read/reflect/answer actions, unresolved-question queues, optional parallel planning, evaluation, repair, token counters, and citation matching. These are useful patterns for gap-driven discovery and explicit insufficient-evidence exits.

HIKARI will not adopt the runtime. It is a TypeScript answer-generation system with multiple hosted-service transfers, can answer without research unless configured otherwise, attaches citations after synthesis, and includes in-process evaluation of model-generated JavaScript. HIKARI instead binds immutable evidence fragments to claims before synthesis.

Sources: [commit](https://github.com/jina-ai/node-DeepResearch/commit/5ece300e77c84c871f4f46a5ab13414ab53aae9f), [loop](https://github.com/jina-ai/node-DeepResearch/blob/5ece300e77c84c871f4f46a5ab13414ab53aae9f/src/agent.ts), [citations](https://github.com/jina-ai/node-DeepResearch/blob/5ece300e77c84c871f4f46a5ab13414ab53aae9f/src/tools/build-ref.ts), [code sandbox](https://github.com/jina-ai/node-DeepResearch/blob/5ece300e77c84c871f4f46a5ab13414ab53aae9f/src/tools/code-sandbox.ts), [license](https://github.com/jina-ai/node-DeepResearch/blob/5ece300e77c84c871f4f46a5ab13414ab53aae9f/LICENSE).

## Deep Agents

Deep Agents wraps LangChain agent construction with filesystem, delegation, memory, skill, and context-compaction middleware. Backends support graph-state, store, and composite persistence; checkpointers support recovery; selected tools can be interrupted for approval. Its research example and evaluation catalog provide useful role and evaluation patterns.

The runtime already brings LangGraph/LangChain, provider integrations, broad tool surfaces, and host-execution options. HIKARI will adapt isolated-role/tool concepts but keep this harness out of v0 so evidence, budgets, and experimental variables remain explicit.

Sources: [commit](https://github.com/langchain-ai/deepagents/commit/2cc7901e46371840500d5e7ad4b6c45b96bd3de5), [graph assembly](https://github.com/langchain-ai/deepagents/blob/2cc7901e46371840500d5e7ad4b6c45b96bd3de5/libs/deepagents/deepagents/graph.py), [backends](https://github.com/langchain-ai/deepagents/tree/2cc7901e46371840500d5e7ad4b6c45b96bd3de5/libs/deepagents/deepagents/backends), [eval catalog](https://github.com/langchain-ai/deepagents/blob/2cc7901e46371840500d5e7ad4b6c45b96bd3de5/libs/evals/EVAL_CATALOG.md), [license](https://github.com/langchain-ai/deepagents/blob/2cc7901e46371840500d5e7ad4b6c45b96bd3de5/libs/deepagents/LICENSE).

## LangGraph

LangGraph provides typed state, reducers, conditional edges, cycles, subgraphs, parallel steps, checkpoint replay/forks, namespaced memory, and human interrupts. It is the strongest future orchestration candidate when HIKARI needs durable parallel fan-out, resumption, or multiple concurrent approvals.

Adoption is deferred. Replay can repeat downstream side effects, interrupt resumption reruns nodes, and checkpoint serialization requires strict trust controls. HIKARI first needs stable node contracts, idempotency, provenance, recorded model responses, and deterministic replay fixtures.

Sources: [commit](https://github.com/langchain-ai/langgraph/commit/3e3dbd42c5329dd404669ccd923c005c814bee3a), [StateGraph](https://github.com/langchain-ai/langgraph/blob/3e3dbd42c5329dd404669ccd923c005c814bee3a/libs/langgraph/langgraph/graph/state.py), [runtime](https://github.com/langchain-ai/langgraph/blob/3e3dbd42c5329dd404669ccd923c005c814bee3a/libs/langgraph/langgraph/pregel/main.py), [interrupt API](https://github.com/langchain-ai/langgraph/blob/3e3dbd42c5329dd404669ccd923c005c814bee3a/libs/langgraph/langgraph/types.py), [serializer](https://github.com/langchain-ai/langgraph/blob/3e3dbd42c5329dd404669ccd923c005c814bee3a/libs/checkpoint/langgraph/checkpoint/serde/jsonplus.py), [license](https://github.com/langchain-ai/langgraph/blob/3e3dbd42c5329dd404669ccd923c005c814bee3a/libs/langgraph/LICENSE).

## DSPy

DSPy offers provider abstraction, typed signatures, composable modules, bounded ReAct, evaluation, few-shot trace selection, instruction/demonstration optimization, and feedback-driven GEPA. HIKARI will adapt its metric-first optimization discipline and consider DSPy only after stable labeled fixtures and frozen splits exist.

Optimization remains nondeterministic across hosted models even with seeds. HIKARI will record splits, seeds, provider/model versions, and caches, keep optimization offline, and avoid untrusted cloudpickle program artifacts.

Sources: [commit](https://github.com/stanfordnlp/dspy/commit/644e1a93d52805fe19b796750e63e6590e2ae905), [LM adapter](https://github.com/stanfordnlp/dspy/blob/644e1a93d52805fe19b796750e63e6590e2ae905/dspy/clients/lm.py), [evaluation](https://github.com/stanfordnlp/dspy/blob/644e1a93d52805fe19b796750e63e6590e2ae905/dspy/evaluate/evaluate.py), [optimizers](https://github.com/stanfordnlp/dspy/tree/644e1a93d52805fe19b796750e63e6590e2ae905/dspy/teleprompt), [license](https://github.com/stanfordnlp/dspy/blob/644e1a93d52805fe19b796750e63e6590e2ae905/LICENSE).

## Local multilingual components

The optional translation extra pins `lingua-language-detector` 2.x, `ctranslate2` 4.x,
`sentencepiece` 0.2.x, Transformers 4.x, and Hugging Face Hub. Installed package metadata
identifies Lingua as Apache-licensed, CTranslate2 as MIT, and SentencePiece as Apache-2.0.
HIKARI adopts these as replaceable local adapters, not as scientific ground truth.

Lingua supplies offline identification, including candidate values and mixed-language spans.
CTranslate2 supplies local transformer inference; SentencePiece supplies model tokenization.
HIKARI owns route authorization, catalog metadata, checksums, provenance, budgets, preservation,
abstention, and review. Translation-model licenses remain separate from library licenses and
must be recorded per catalog entry.

No external model repository is automatically trusted or downloaded. The checked-in catalog
contains Meta's MIT-licensed `facebook/m2m100_418M`, pinned to immutable revision
`55c2e61bbf05dfb8d7abccdc3fae6fc8512fd636`. Hugging Face Hub is used only by the explicitly
authorized installer; Transformers is used for trusted local conversion/tokenizer loading,
and CTranslate2 runs the converted int8 model locally. Remote model code is disabled. The
model supplies 100 exact language codes but does not make its output scientifically authoritative.

## Document and geocoding components

HIKARI uses `python-calamine` as a replaceable Rust-backed reader for common workbook formats
without invoking Excel, macros, or generated code. `pdfplumber` supplies positioned PDF words
and ruled-table candidates; `pypdf` remains the conservative page-text classifier. OCRmyPDF is
an optional adapter and delegates recognition to operator-installed Tesseract. These components
provide parsing mechanics, not scientific interpretation or acceptance.

Nominatim is accessed through HIKARI's provider-neutral geocoding protocol. The public service
adapter enforces identifying User-Agent, caching, attribution, one-request-per-second pacing,
no autocomplete, and no systematic bulk geocoding. A self-hosted or alternative provider can
replace it without changing scientific observation or spatial-resolution contracts.
