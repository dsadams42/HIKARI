# Generated development probes

An evidence-removal probe tests whether a frozen package proposes a value when
the matched development replay supplies no measurement evidence. Its source
case must contain at least one supported expectation. Every supported
expectation must cite exact text from the same reachable plain-text source.
The generator locates that source using the frozen replay's search table and
rejects sources with a recorded retrieval error.

The probe preserves the source task's parameters, terminology, and row target.
It replaces the source's search results with a record under a reserved `.invalid`
URI and drops all other original documents and search metadata. The title
comes from task terminology and the record contains only a fixed statement
of absent content. The private reference requires abstention for the entity
and field pairs supported in the control. Its scope is partial and leaves
unlisted outputs unassessed. Single-pass completion, exhausted search, and
the bounded collection-round limit are admissible stops when the extraction
backend successfully inspected the record.

## Generate a probe locally

```sh
hikari generate-development-probe \
  --development-suite benchmarks/synthetic/reviewed_induction/station-development-suite.json \
  --development-replay benchmarks/synthetic/reviewed_induction/station-replay.json \
  --case 1 --output runs/development-probe
```

Generation makes no reasoning calls. It writes a private `development-suite.json`,
the `design-replay-corpus.json` used for execution, and a `generated-probe.json`
receipt. The receipt identifies the mutation and records the source case,
reference origin, and suite and corpus digests. Suite digests hash normalized
model JSON and corpus digests hash replay bytes. The output directory must be new.

## Evaluate a matched pair

```sh
hikari evaluate-generated-development-probe \
  --workspace runs/probe-workspace \
  --package first-package.json --package second-package.json \
  --development-suite benchmarks/synthetic/reviewed_induction/station-development-suite.json \
  --development-replay benchmarks/synthetic/reviewed_induction/station-replay.json \
  --case 1 --output runs/probe-comparison --authorize-external-transfer
```

Supply one to three distinct frozen packages for the same project. The CLI
uses the configured execution reasoning backend. For in-process offline
experiments, callers can supply a backend to `evaluate_generated_development_probe`.
The evaluator runs the selected source case and its generated probe under
separate replay and persistence directories for every package. Each case uses
the standard development replay budgets and production workflow handlers.
Reference outcome, citations, and stop expectations stay in the local evaluator.

`probe-comparison.json` records each package's digest, control and probe scores,
provider requests, reasoning calls, and whether extraction inspected the record.
A failed control or an uninspected record makes the pair inconclusive. For an
interpretable pair, an abstention passes and a draft value for a targeted pair
fails, including a draft routed for human review. A stop mismatch alone leaves
the abstention result inconclusive. The probe discriminates
between candidates when at least one interpretable pair passes and another
fails. A comparative result does not select, adapt, approve, or replace a package.

## Provenance and limits

Generated cases declare a deterministic reference origin. The separate
adjudicated-probe manifest can identify a submitter-declared `observed_historical`
case that still requires a distinct adjudication identifier. Existing submitted
probes default to `adjudicated`. Evaluation observations come from development
replay in both routes. Keep both suites and their matched replay corpora with
the comparison receipt.

Whole-corpus replacement tests abstention when the sole retrievable record
contains no source material. A candidate unable to reach the record yields
no evidence about its abstention behavior. Workflow-level identity checks can
prevent an ungrounded proposal from becoming a draft observation. The score
therefore describes the package's execution, including those checks. The
procedure covers a single source and total evidence removal. Testing ambiguous
identities, conflicting measurements, temporal conditions, or compatible and
incompatible units needs separate controlled cases with a defensible reference.
Treat these development results as diagnostic evidence within the supplied
replay environment.
