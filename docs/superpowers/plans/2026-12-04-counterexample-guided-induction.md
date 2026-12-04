# Counterexample-guided induction

The guided builder will exercise each compilable draft against a small, frozen development suite. A local scorer compares the executed drafts with labeled expectations. The existing critic and designer receive only bounded failure categories. An automated pass clears the candidate for scientist review.

- [x] Define a development-only suite and grade value, unit, evidence, abstention, and optional stopping behavior.
- [x] Execute each case through the existing replay and scientific runtime in its own workspace. Keep references and detailed scores local.
- [x] Wire the score into the design loop. Run the entire suite on each compilable revision and record regressions. Retain the existing revision limit and approval gates.
- [x] Expose reproducible CLI and workbench inputs and document the isolation and evaluation protocol.
- [x] Verify a synthetic correction and negative controls with the real runtime and injected reasoning. Record observed results and limitations.
