# HIKARI Phase IV Implementation and Verification Report

## Executive assessment

Phase IV extends HIKARI from demonstration-only onboarding to three convergent modes:
learn from examples, start from a scientific objective, or combine both. It also connects
the existing discovery, acquisition, execution, persistence, coverage, and gap components
into a durable multi-round replay collection loop.

The system is ready for supervised synthetic and approved public-data experimentation. It
is not scientifically validated, independently transfer-tested, equivalent to OASIS, or
authorized for unattended acceptance. Live Firecrawl verification remains externally blocked.

## Implemented and verified

### Initialization and formulation

- `ProjectInitializationRequest` represents demonstration, objective, and hybrid modes.
- Objective formulation uses one bounded, tool-free Codex request and a strict typed result.
- Trusted local code constructs the provisional package and knowledge ledger.
- Explicit objectives and user requirements remain authoritative; model-prior methodology
  remains tentative.
- Methodology alternatives, task variables, conditional requirements, capability gaps,
  conservative pilot policies, and targeted clarification questions are preserved.
- Clarification creates an immutable child package with human-confirmed ledger entries.
- Hybrid initialization retains knowledge provenance from both formulation and demonstrations.

### Collection and reviewed bootstrapping

- The replay coordinator persists rounds, objectives, acquired evidence, execution results,
  aggregate coverage, follow-up gaps, budgets, and terminal state.
- Interrupted runs resume from stored state without duplicate scientific observations.
- Budget exhaustion, no-new-information, unresolved-gap, and successful completion states
  remain distinguishable.
- Supervised pilots use existing execution, evidence, validation, and review services.
- Only accepted or corrected reviewed observations can be exported as paired demonstrations.
  Unreviewed model output is rejected as adaptation reference material.

### Operator surfaces

- The CLI exposes project initialization, collection start/resume/status, and pilot export.
- The Streamlit workbench exposes all three onboarding modes, package generation and
  inspection, persistent replay collection, evidence review, and reviewed-pilot export.
- The same package, ledger, compiler, evidence, and evaluation services are used in every mode.

### Acquisition and experiments

- Firecrawl v2 search, scrape, map, crawl-start, and crawl-status contracts are implemented;
  crawl polling is bounded and preserves provider metadata and acquired source content.
- O1-O4, D1, and H1 initialization contexts are isolated and budgeted.
- Actual treatment runs persist their complete returned scientific records rather than only
  aggregate evaluator metrics.
- The independent transfer protocol defines framework freeze, partitioning, isolation,
  invalidating changes, evaluator responsibilities, and required external materials.

## Actual Codex-backed results

### Scientific execution comparison

The T1 schema-only, T2 raw-demonstration, T3 single-pass learned-package, and T5 explicit-rule
reference treatments each received the same synthetic task, evidence, one reasoning call,
zero tools, and the same evaluator-owned reference. Every treatment returned:

- one supported `station-clear = 21.0 °C` record citing `fragment-clear`;
- one abstention for `station-ambiguous`; and
- no unsupported record.

Each treatment scored 1.0 for record correctness, field correctness, reference coverage,
correct coverage, provenance completeness, and appropriate abstention, with unsupported rate
0.0. Runtime ranged from approximately 3.0 to 3.7 seconds. The result is null/inconclusive:
the small task demonstrated the actual comparison path but no value from adaptation.

### Objective initialization comparison

An initial O1/O2 attempt failed because the provider's strict structured-output contract
requires every declared property to be present in `required`. HIKARI now persists failed
formulation results and converts local schemas to the provider's strict form while retaining
local validation. The formulation condition model was also restricted to the compiler's
allowlisted operators.

One repeated run then exposed a second strict contract weakness: parallel arrays allowed three
scientific interpretations but only two consequences. Trusted local validation rejected the
result. HIKARI now represents every interpretation and consequence as one paired object. The
latest retained run succeeded:

| Treatment | Valid package | Executable now | Assertions | Unresolved questions | Runtime |
|---|---:|---:|---:|---:|---:|
| O1 objective only | yes | yes | 21 | 3 | 56.8 s |
| O2 objective + context | yes | yes | 24 | 4 | 64.9 s |

Both packages proposed conservative policies and explicitly withheld claims of scientific
fitness. No independent scientist adjudicated either methodology; counts vary across runs and
are descriptive, not quality metrics.

## Verification

Executed from the isolated Phase IV worktree:

```powershell
uv run pytest -q
uvx ty check src
powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1
uv run python -m json.tool docs/phase_iv_completion_ledger.json
uv run python -m compileall -q src scripts
```

Results: 276 tests passed; five explicitly opt-in live integration tests were skipped; type
checking passed; 103 project-identity checks passed; the completion ledger parsed; source and
scripts compiled.

The actual experiment commands are:

```powershell
uv run python scripts/run_phase_iv_comparison.py
uv run python scripts/run_phase_iv_objective_comparison.py
```

They use bundled synthetic material, require the locally authenticated Codex CLI, explicitly
authorize that synthetic transfer, and regenerate ignored artifacts under `runs/phase-iv/`.

## External blockers and remaining scientific work

- Live Firecrawl: blocked by absent `FIRECRAWL_API_KEY`, absent explicit live-test
  authorization, and no approved request budget. No live result is claimed.
- Independent transfer: the framework and protocol are ready, but independently prepared
  benchmarks and domain-scientist adjudication have not been supplied.
- OASIS/PDT: the ingestion contract is ready; authorized grouped adaptation, development,
  and evaluator-held holdout bundles are still required.
- Comparative value: a larger discriminating T1/T2/T3/T4/T5 experiment is necessary. T4's
  refinement engine and actual Codex path exist, but the first Phase IV task had no failure
  for it to diagnose and improve.
- Scientific validation: model-based formulation and validation remain supervised aids, not
  independent scientific adjudication.

## Real OASIS readiness

The exact material contract is in `docs/oasis_demonstration_onboarding.md`. The owner supplies
paired historical JSON/CSV examples plus optional context/evidence, keeps development and
holdout references separate, provides source-family grouping and authorization information,
and defines adjudication and comparability criteria. The owner does not need to author a
HIKARI ontology, package, or workflow.
