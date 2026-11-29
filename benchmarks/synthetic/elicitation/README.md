# Synthetic elicitation portfolio

`portfolio.json` contains five motivating workflow types and one extra laboratory
assessment. The entries contain fictional objectives, demonstrations, resource extracts,
and scripted scientist answers. Keep each scenario separate. For guided treatments,
disclose answers and resources in response to a relevant request. The fixed-questionnaire
entries specify material available to that treatment.

Use `treatment_context` from `hikari.evaluation.elicitation` to construct each treatment's
authorized view and record its information exposures. A benchmark coordinator controls
revelation and sends only the selected view to the runtime. Keep the portfolio and
`_references/elicitation/rubrics.json` outside the runtime filesystem. Pass only the
authorized content to reasoning. The reference file is reserved for evaluation after a
run. It includes expected pilot characteristics and held-out task descriptions. It does
not contain empirical scientific observations or independent scoring.

An evaluator normalizes each run to `ElicitationTrace` using the rubric's identifiers.
Record time, reasoning calls, classifications, questions asked, and exposures from
the actual run. Optional scientific-execution counts require separate adjudication.
Choose uniform normalization rules before scoring across treatments. Then score the
JSON array of traces:

```powershell
uv run python -m hikari.evaluation.elicitation --references benchmarks/synthetic/_references/elicitation/rubrics.json --traces runs/elicitation-traces.json --output runs/elicitation-comparison.json
```

For a selected subset, supply a reference file containing only the traced scenarios.
The report compares disclosure hashes and budgets, and lists interpretation,
ambiguity, question, resource, and operation findings per trace. Hand-authored
fixtures and mocked traces establish integration behavior. Record a frozen worktree
version before running a transfer benchmark and obtain separately prepared cases and
adjudication for independent claims.

## Authorized live capture for an objective-driven scenario

Run capture workspaces outside the repository. The script transfers only selected
fictional material to Codex. It performs one assessment for I0 and up to two for
I4. Both treatments use the same starting context for the example below. I0
does not disclose an answer or resource. I4 allows one documented follow-up.

```powershell
$evaluationRoot = Join-Path $env:LOCALAPPDATA 'Hikari-elicitation-example'
uv run python benchmarks/synthetic/elicitation/capture_live.py --scenario assess-post-event-presence --treatment I0 --workspace (Join-Path $evaluationRoot 'event-I0') --authorize-codex
uv run python benchmarks/synthetic/elicitation/capture_live.py --scenario assess-post-event-presence --treatment I4 --workspace (Join-Path $evaluationRoot 'event-I4') --authorize-codex
```

Read the displayed I4 question IDs. Select the question about the meaning of the
population quantity and substitute its ID for `REPLACE_WITH_QUESTION_ID`:

```powershell
uv run python benchmarks/synthetic/elicitation/capture_live.py --scenario assess-post-event-presence --treatment I4 --workspace (Join-Path $evaluationRoot 'event-I4') --decision REPLACE_WITH_QUESTION_ID=quantity-answer --authorize-codex
```

If HIKARI displays an event-evidence request that accepts exploratory evidence,
add `--resource revised-report=exploratory_evidence` to the same follow-up call.
The capture will reject an attachment without a matching open resource request.

`round-1.json` and `round-2.json` preserve structured outputs, logged disclosure,
and observed calls and runtime. The capture script cannot see scoring rubrics.
An evaluator can inspect the captures after completion and construct the trace file
for the scorer. A treatment run that stops at a clarification stage is informative
about intake. It does not establish scientific execution quality.
