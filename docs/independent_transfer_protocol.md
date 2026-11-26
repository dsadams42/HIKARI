# Independent Frozen-Framework Transfer Protocol

## Purpose

This protocol tests whether HIKARI can specialize a fixed generalized system for
a scientific project that did not guide framework development. It is not a claim
that the current development-agent-authored synthetic portfolio is independent.

## Freeze record

Before receiving transfer materials, record:

- the Git commit and clean-worktree status;
- the digest of the capability registry and project-package contract;
- Python, Codex CLI, and dependency versions;
- runtime backend configuration and treatment budgets;
- the external-transfer and acquisition authorizations in force; and
- the evaluator implementation and preregistered matching criteria.

No generalized source under `src/hikari/`, capability-registry entry, evaluator,
or acceptance threshold may change during the frozen evaluation. Project-package
generation and authorized development-set refinement remain permitted because they
are the treatment under study. A missing operation is reported as a capability gap.

## Independent benchmark package

An independent benchmark provider should supply three physically separated bundles:

1. `adaptation/`: historical task inputs, corresponding outputs, optional context,
   and optional evidence that HIKARI may inspect;
2. `development/`: tasks, approved evidence, and evaluator-owned references that
   may be scored for bounded package refinement but are never placed in a runtime
   reasoning context; and
3. `holdout/`: unseen task inputs and approved evidence for execution, with reference
   outputs retained exclusively by the independent evaluator.

Each bundle needs a manifest containing stable item IDs, artifact hashes, source-family
IDs, publisher or provenance groups where applicable, and the intended partition.
The benchmark provider should separately document valid alternative outputs,
numerical tolerances, abstention expectations, and scientific review criteria.

## Isolation and contamination controls

- Group related tasks, sources, publishers, and derivative artifacts into one partition.
- Reject duplicate content hashes and source-family identifiers across partitions.
- Construct restricted runtime workspaces containing only treatment-authorized inputs.
- Keep reference outputs outside the repository and runtime-readable workspace.
- Record the exact context, package digest, artifacts, and tools exposed to every run.
- Do not rely on a prompt instruction as the holdout boundary.
- If operating-system isolation is unavailable, report the application-level boundary
  accurately and retain an independent evaluator process.

## Evaluation sequence

1. Validate the frozen record and benchmark manifests.
2. Execute the preregistered initialization treatments with comparable budgets.
3. Approve or reject candidate packages using the declared supervised procedure.
4. Run development tasks and, where authorized, bounded iterative refinement.
5. Freeze the selected package before holdout execution.
6. Execute holdout tasks without reference access.
7. Have the independent evaluator match records, calculate metrics, and adjudicate
   ambiguous or scientifically alternative outputs.
8. Publish failures, abstentions, capability gaps, human effort, and engineering
   interventions alongside aggregate metrics.

## Invalidating events

The round is no longer a zero-engineering frozen transfer if generalized code,
capability definitions, evaluator matching, or scientific reference outputs are
changed after benchmark disclosure. Any later improvement begins a new, explicitly
versioned evaluation round. Development-agent-authored fixtures and automated review
fixtures remain integration evidence and must not be relabeled independent scientific
adjudication.

## Materials still required externally

HIKARI is ready to ingest an independently prepared benchmark contract, but no
independent benchmark author, domain scientist, or adjudicated transfer bundle has
been supplied. This is an external-input blocker, not a passed transfer experiment.
