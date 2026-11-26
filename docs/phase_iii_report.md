# HIKARI Phase III Implementation and Verification Report

**Release target:** HIKARI v0.1 — Integrated Experimental Research System  
**Report date:** 2026-11-25  
**Branch verified:** `feat/phase-iii-integrated-system`  
**Scientific status:** Integration-ready for approved synthetic and public-data experimentation; real PDT/OASIS equivalence is untested.

## 1. Executive summary

Phase III converted HIKARI from a project-learning substrate into an integrated experimental research system. A clean operator verification used the actual local workbench and Codex CLI to onboard four paired synthetic demonstrations, learn and approve a versioned package, apply it to an unseen task, preserve source evidence, produce six draft output fields, require human review, accept those fields, and export one schema-valid record with provenance.

The result establishes integrated executability. It does not establish scientific accuracy on real projects, independent cross-project generalization, improvement over raw demonstrations, or noninferiority to OASIS. Live Firecrawl is implemented but externally blocked because no credential, transfer authorization, or request budget is available.

## 2. Actual implementation status

Implemented and integration-tested:

- paired demonstration ingestion and deterministic profiling;
- bounded Codex and deterministic mock reasoning backends;
- single-pass and bounded iterative package adaptation;
- learned-package compilation and unseen-task variable binding;
- persistent, resumable, budgeted workflows;
- scientific evidence, observation, derivation, validation, review, correction, and lineage persistence;
- text, HTML, CSV, JSON, and text-PDF ingestion;
- restricted transformations and derivations;
- conservative entity and controlled spatial resolution operations with persistent
  decisions and explicit human-review escalation;
- layered validation, abstention, human review, and status-separated export;
- immutable package lifecycle;
- local/replay acquisition, Firecrawl provider implementation, deterministic discovery, coverage, and follow-up control;
- treatment isolation, record matching, metrics, reports, and six synthetic portfolios;
- a functional localhost operator workbench.

Blocked or not scientifically demonstrated:

- authorized live Firecrawl acquisition;
- real PDT/OASIS adaptation and comparison;
- independent frozen-framework transfer;
- actual scientific T1/T2/T3/T5 treatment comparison;
- model portability to a non-Codex backend;
- enterprise or distributed operation.

## 3. Current system architecture

```text
Paired demonstrations + optional context
                 │
                 ▼
 profiles → bounded adaptation → knowledge ledger + ProjectPackage versions
                                             │
unseen ScientificTask ───────────────────────┤
                                             ▼
                                  ProjectExecutionCompiler
                                             │
                                             ▼
 acquisition → parsing → extraction → transformation/synthesis
                                             │
                         entity/spatial resolution
                                             │
                                   validation → coverage
                                             │
                                             ▼
             SQLite workflow/scientific state + content-addressed artifacts
                                             │
                                             ▼
                        human review → export → evaluation
```

The adaptation subsystem, compiler, generalized execution subsystem, persistence subsystem, evaluation subsystem, and workbench remain separately testable. Project semantics reside in validated packages, not generalized source modules.

## 4. Repository structure

Key paths are:

```text
src/hikari/adaptation/       project learning and refinement
src/hikari/compiler/         package/task compilation
src/hikari/workflow/         persistent orchestration
src/hikari/evidence/         artifacts, parsers, evidence models
src/hikari/persistence/      transactional scientific repository
src/hikari/transformations/  trusted declarative rule engine
src/hikari/resolution/       entity and spatial services
src/hikari/validation/       technical/scientific validation
src/hikari/review/           review, correction, export
src/hikari/acquisition/      local, replay, Firecrawl providers
src/hikari/discovery/        search planning and ranking
src/hikari/coverage/         gap assessment and bounded follow-up
src/hikari/evaluation/       isolation, matching, metrics, reports
src/hikari/application/      integrated application services
src/hikari/workbench/        local Streamlit application
benchmarks/synthetic/        six synthetic project portfolios
tests/                       unit, integration, security, and UI tests
```

## 5. Generalized capabilities

The registry exposes the full capability vocabulary while distinguishing executable
capabilities from proposed ones. Entity and spatial resolution are executable workflow
operations whose decisions persist with package, task, run, operation, and target
context. Unmatched or ambiguous identity and geography force scientific human review.
Discovery and acquisition run
at the provider boundary before the scientific workflow; the compiler no longer emits
false-success placeholder operations for those activities.

## 6. Project-package execution model

Packages retain identity, version, digest, ontology, output schema, invariants, task variables, conditional requirements, knowledge rules and epistemic status, agents, workflows, declarative rules, validation policy, coverage objective, unresolved requirements, and capability gaps. The compiler binds only declared task paths, rejects missing/mistyped/unknown parameters, evaluates allowlisted conditions, checks capability availability and approval, and emits an explicit operation graph.

## 7. Workflow orchestration model

The SQLite-backed runtime supports dependencies, conditional execution, bounded retries, reasoning/tool budgets, interruption checkpoints, human gates, cancellation, partial completion, safe resume, and stable operation identifiers. Restart tests reopen the application and complete without duplicating scientific records. No distributed worker infrastructure is included.

## 8. Scientific evidence infrastructure

SHA-256 content-addressed storage preserves original bytes while SQLite retains distinct acquisitions, artifacts, fragments, entities, claims, observations, derivations, validations, corrections, reviews, task/package/run associations, and many-to-many lineage. Transactions prevent failed operations from promoting partial scientific state. Filesystem object creation and SQLite metadata are not one atomic transaction, so an interruption may leave an unreferenced immutable object.

## 9. Transformation and derivation engine

Validated rules support typed conversion, normalization, dates, categories, units, identifiers, missingness, conditions, arithmetic, ratios, aggregation, weighted combinations, and multi-observation derivations. Arbitrary code and expressions are rejected. Repeated transformation/synthesis stages are idempotent for an already produced rule output. Derivations retain rule, inputs, units, assumptions, result, and evidence.

## 10. Entity and spatial resolution

Entity operations support stable identifiers, normalized aliases, similarity candidates,
conflicts, ambiguous abstention, and non-merging when evidence is insufficient. Spatial
operations validate WGS84 coordinates, calculate controlled distances, and perform
point-in-polygon association. Resolution decisions are persisted and visible in the
review workbench; unresolved decisions override automated support with a human-review
disposition. Canonical matches create normalized observations with derivation links to
the immutable raw observations, so synthesis and export use the resolved identity while
provenance retains the reported identity. Shared geography and spatial-review status
propagate into derived observations. External geocoding and general CRS transformation
are not implemented.

## 11. Scientific validation

Technical validation covers schema, types, evidence identifiers, units, ranges, calculations, constraints, and duplicates. Bounded semantic validation assesses support and interpretation when configured. Outcomes include supported draft, unsupported, conflicting, insufficient, additional acquisition, human review, unresolved, and rejected technical result. Automated validation never creates an authoritative scientific record.

## 12. Review and export

Accept, reject, correct, and defer are immutable human events. Corrections create separate draft observations and preserve originals. The workbench displays cited fragment content, source metadata, derivations, rules, and validation reports before review. Export is scoped to one workflow run and writes status-separated CSV/JSON plus scoped provenance and manifest files. Accepted records must satisfy the exact output schema preserved with that run's package version. A schema-aware splitter converts a model-returned composite record into field observations when the learned output schema makes that safe.

## 13. Acquisition-provider infrastructure

Local mode confines file access to an approved root. Replay mode deterministically reproduces search and retrieval with audited caches, hashes, duplicates, failures, and budgets. Live providers require a credential plus explicit HIKARI authorization. Retrieved content remains untrusted evidence.

## 14. Firecrawl status

The Firecrawl v2 adapter implements bounded search, scrape, map, and crawl-start requests through the common provider interface. Injected-transport tests verify contracts, caching, credential non-disclosure, authorization denial, sensitive-query rejection, literal local/private target rejection, and rejection of provider parameters that attempt to replace validated query, URL, limit, source, or format fields. Live verification is blocked; no external request was attempted.

## 15. Autonomous discovery

Project terminology, geography, time, source categories, domains, attributes, and budgets determine deterministic queries and source ranking. Relevance and authority are distinct signals. Duplicate sources and malicious embedded instructions are handled without granting authority. A replay scenario discovered, acquired, parsed, extracted, and cited evidence without receiving the target document directly.

## 16. Gap-driven collection

Package-defined coverage spans entities, attributes, evidence count, source diversity, geography, time, derivation components, supported observations, and conflicts. The bounded loop emits targeted follow-up objectives and stops on satisfaction, no new information, budget exhaustion, maximum iterations, block, or human clarification. The current integrated application performs one replay discovery round; focused follow-up tests use a controlled acquisition callback.

## 17. Iterative adaptation

T4 refinement accepts development results only, categorizes failures, requests one package-only revision, validates identity/contract/demonstration/capability/epistemic boundaries, evaluates the candidate, and accepts or rejects it under explicit criteria. Actual Codex proposed a valid revision in opt-in integration testing; controlled evaluator scores are not scientific improvement evidence.

## 18. Evaluation infrastructure

T1 schema-only, T2 raw-demonstration, T3 learned-package, and T5 explicit-rule contexts are enforced. References remain evaluator-owned. Matching supports stable/composite keys, numerical tolerances, unmatched records, and order independence. Reports include correctness, coverage, provenance, unsupported outputs, abstention, runtime, calls, partitions, and package associations.

## 19. Operator workbench

The seven-page Streamlit application covers project status, paired onboarding, adaptation, package approval, local/replay collection, evidence and lineage inspection, accept/reject/correct/defer, export, controlled evaluation, capability/provider status, and the completion ledger. It contains no exclusive scientific business logic and binds to localhost by default.

## 20. Synthetic project portfolio

Environmental monitoring, scientific dataset inventory, infrastructure inventory, renewable energy potential, ecological literature, and historical land use each contain four adaptation pairs, three development tasks, three holdout inputs, mixed-format sources, context, replay corpus, and evaluator references. All are clearly synthetic and agent-authored.

## 21. Synthetic development results

Environmental and energy scenarios executed extraction, multi-source derivation, validation, coverage, restart, review, and export. One actual Codex workbench run learned an environmental package and executed an unseen task. These are integration results rather than estimates of scientific accuracy.

## 22. Integration challenge results

The same application services executed environmental extraction and renewable-energy derivation without generalized-code changes. All compiler-inserted generalized capabilities now have runtime integration coverage. No independent infrastructure-domain or energy-domain performance estimate is claimed.

## 23. Frozen-framework transfer results

Not independently executed. Ecology and land-use fixtures are transfer-designated but were created by the development agent. They support regression only. An independent author or project owner is required for a defensible frozen transfer evaluation.

## 24. Treatment comparisons

The controlled T1/T2/T3/T5 run produced reproducible reports from actual executor outputs supplied by the test harness. It proves protocol and metric plumbing. No claim is made that the learned package outperforms another treatment.

## 25. Scientific failure categories

The system records semantic error, missing knowledge, conditional-rule error, transformation, derivation, evidence insufficiency, discovery, entity, spatial, validation strictness, reasoning limitation, capability gap, operational failure, and benchmark ambiguity. The operator verification exposed Unicode transport, missing runtime capability handlers, duplicate derivation execution, and record-export representation defects; all received regression tests.

## 26. Architectural capability gaps

Remaining gaps include OCR, comprehensive PDF tables/layout, external geocoding, general CRS transforms, advanced uncertainty propagation, actual scientific treatment executors in the UI, dynamic multi-round replay integration, crawl polling/cancellation, local-model testing, and enterprise authorization.

## 27. Project-specific engineering interventions

No PDT/OASIS logic was added. Synthetic project semantics remain in demonstrations, packages, benchmark fixtures, and evaluator references. Generalized fixes discovered during integration—UTF-8 backend transport, complete capability-handler coverage, composite record splitting, idempotent rule output, and entity-ID export—apply across projects.

## 28. Security and isolation results

Tests reject prompt authority in source content, secret-like transfer fields, unauthorized Codex/provider calls, malformed model output, traversal, absolute external paths, symbolic links, Windows junction/reparse escape, and group/artifact/source-family partition leakage. Holdout references are absent from runtime views. This is a HIKARI/tool boundary, not a full OS sandbox.

## 29. Recovery results

An interrupted workflow reopened from SQLite, rehydrated immutable package and evidence resources, completed, and retained consistent lineage without duplicate records. Failed operations preserve partial artifacts without reporting task success.

## 30. Actual Codex-backed results

- Initial live single-pass environmental adaptation passed.
- Live iterative revision proposal passed against controlled scores.
- Live Phase III extraction produced a cited synthetic nitrogen observation.
- The complete workbench verification used Codex for adaptation and unseen-task extraction and exported an accepted record.

These results depend on Codex CLI 0.147.0 and its harness behavior.

## 31. Mock-only results

Deterministic mock tests verify contracts, retries, failures, composite splitting, transformations, validation, coverage, replay, review, export, metrics, and isolation. Mock success is not scientific learning evidence.

## 32. External blockers

Live Firecrawl requires an authorized credential and request budget. Real OASIS/PDT experiments require approved materials, transfer policy, task splits, adjudication, and predefined comparison margins.

## 33. Known limitations

See [`limitations.md`](limitations.md). Most importantly: synthetic fixtures are not independent; the same model may extract and validate; source authority is not truth; PDF OCR/layout is incomplete; HIKARI is local and supervised; and real scientific performance remains unknown.

## 34. Deviations from the specification

- Firecrawl live verification is blocked rather than passed.
- The UI experiment button verifies controlled treatment plumbing rather than executing full scientific treatments.
- Frozen transfer remains unexecuted because independent fixtures are unavailable.
- Gap follow-up is fully bounded in the coverage service but not yet a dynamic multi-round replay workflow in the operator application.

These deviations are reported, not concealed.

## 35. Installation and test commands

```powershell
uv sync --python 3.12 --extra dev
uv run pytest -q
uvx ty check src/hikari/workbench src/hikari/application/services.py
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
```

## 36. Launch the workbench

```powershell
uv run streamlit run src/hikari/workbench/app.py `
  --server.address=127.0.0.1 `
  --server.port=8501
```

See [`operator_runbook.md`](operator_runbook.md).

## 37. Reproduce experiments

Use the synthetic manifests under `benchmarks/synthetic`, keep `_references` evaluator-owned, and use the workbench's controlled evaluation page or `ComparativeExperimentService`. Actual scientific comparison requires treatment executors and preregistered criteria; do not infer results from the infrastructure fixture.

## 38. Supply OASIS demonstrations

Follow [`oasis_demonstration_onboarding.md`](oasis_demonstration_onboarding.md): paired `input.json`/`output.csv` folders plus optional context/evidence. Keep development and independent references outside adaptation material.

## 39. Recommended next experiments

1. Author an independent frozen transfer fixture and freeze the current generalized commit.
2. Implement actual T1/T2/T3/T5 scientific executors on one synthetic task and preregister matching/tolerances.
3. Run an authorized bounded public-data Firecrawl task and preserve it for replay.
4. Integrate multi-round replay acquisition directly with coverage follow-up.
5. Prepare approved OASIS demonstrations, grouped splits, adjudication, and practical noninferiority margins.

## 40. Release-readiness assessment

HIKARI v0.1 is implementation-ready for supervised synthetic experiments and preparation of approved real-project onboarding. It is not production-ready and not yet scientifically validated against OASIS. The release should be described as an integrated experimental research system with one external live-provider blocker and several explicitly documented scientific unknowns.

