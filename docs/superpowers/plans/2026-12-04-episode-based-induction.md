# Episode-based induction implementation plan

The first implementation connects three independently testable units. The current
guided single-pass and reflective paths are pinned at Git commit
`ce73d2392e4fc4eb59596e4876186b6ec628628b` and remain available through the same
entry points. See the [architecture](../../learning_architecture.md).

1. Derive and persist a versioned episode manifest from validated input/output
   pairs. Record product size, supervised relationships, origin, reference
   semantics and explicitly missing information. Reuse the artifact store and
   existing partition models. Expose a local CLI and attach a receipt to
   guided builds. Test deterministic IDs, legacy pairs and partition rejection.
2. Add an opt-in, bounded candidate strategy to the existing guided CLI. Reuse
   the compiler, independent replay scorer, and scientist approval. Freeze one
   development suite and evidence corpus for all families. Compare candidate
   behavior, retain the lineage and treat unresolved ties as decisions for a
   scientist. Test both scoring and receipt binding.
3. Exercise the changes with deterministic synthetic cases through the real
   compiler and execution service. Test a previously unexamined development
   probe with a pre-established reference and recheck the cumulative suite.
   Preserve partition boundaries throughout. Record exactly what used injected
   reasoning and distinguish these runs from a live scientific evaluation.
4. Assess available OASIS supervision locally and map the next experiments to
   existing study and run contracts. Record the audit, remaining designs,
   empirical claims, and outstanding validation in the repository. Leave the
   baseline and ordinary Workbench onboarding available.

Check failure cases involving mixed partitions, weak or missing reference
labels, current source rechecks, duplicate behavior and failed candidates.
Candidate selection and configuration freezing never confer scientific
approval.
