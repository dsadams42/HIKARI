# Guided pilot blockers

## Current state

The December 3, 2026 workbench session reached a saved web pilot draft for
German facility occupancy. The scientist applied a revised discovery step that
uses local terminology and multiple query variants. Feasibility reported
`pilot_ready`. The next draft build exposed two approval blockers listed
below. The revised draft was never approved or run.

The earlier validation failure on an uncited proposed rule and the unplanned
transformation step were fixed. Those regressions are covered by
`tests/adaptation/test_induced_rules.py` and
`tests/workbench/test_browser_workspace.py`.

### Follow-up implementation

- Guided planning now exposes the available selection catalog and framework controls. An unavailable scientific operation is a feasibility finding and cannot become an executable step. A model echo of `human_review` preserves the single compiled scientist gate.
- Guided induction uses trusted aliases from eligible uploads to the ingested demonstration pair. Supporting context has its own ledger references. Rebuilding an affected draft keeps its prior candidate and records the lineage. Valid citations still require scientific review of the resulting rule.
- Chat decision suggestions stay pending until the scientist explicitly records the proposed or edited text. Previously auto-saved Chat decisions without a separate scientist response require confirmation again in reopened intake sessions.
- The reviewed pilot can use the collection coordinator for up to four rounds and ten total search and retrieval requests. The selected counting unit and target are recorded with the compiled review and budget. Pilot results show the stop reason, review status, and remaining coverage gaps. Replay tests cover a second round that supplies another cited observation, exhausted search, and acquisition budget exhaustion. Independent accounts of underlying source relationships and physical measurements still require review.

The original German facility case remains a historical failure record. Its revised live pilot and an actual live follow-up experiment remain unverified. The synthetic coverage cases and authority checks are executable with `uv run pytest -q tests/workbench/test_guided_capability_and_citations.py tests/workbench/test_guided_pilot_collection.py tests/coverage/test_pilot_coverage.py tests/workbench/test_browser_workspace.py`.

Verification on Windows passed 908 Python tests with 12 skips and 36 workbench JavaScript tests. The new pilot controls and explicit Chat confirmation were exercised in a headless browser at 1280 and 540 pixels.

## 1. Human review is reported as a missing capability

The checked workflow includes `human_review`. The compiler already provides
that gate, and the feasibility verifier recognizes it as a scientist review
step. When formulation echoes `human_review` as a required capability, assembly
can instead record a gap saying no generalized capability is registered. The
guided package carries that gap into approval.

Start with `src/hikari/initialization/formulation.py`,
`src/hikari/initialization/brief.py`, and
`src/hikari/initialization/workflow_feasibility.py`. Reproduce with a synthetic
formulation that declares `human_review` and a feasibility graph that includes
it. Preserve the built-in analyst gate and clear only its false capability gap.
Verify the compiled graph still contains a single human review operation and an
unavailable scientific tool still blocks approval.

## 2. Uploaded file IDs appear in demonstration citations

A proposed numeric validation rule returned identifiers for two historical
output uploads in `supporting_demonstration_ids`. Guided induction creates
demonstration IDs for validated input/output pairs. The rule therefore failed
binding with `unknown demonstration references`, and the compiled draft
reported `unsupported-scientific-rule`. A separate rule for the numeric output
field remained tentative and awaiting scientist review.

Start with the pair assembly in `src/hikari/initialization/guided.py`, the
formulation and adaptation requests, and `materialize_induced_methods` in
`src/hikari/adaptation/induced_rules.py`. Formulation currently passes an
empty set of demonstration IDs to the binder. Use the trusted association
between an eligible historical upload and its successfully ingested pair when
resolving a citation. Record supporting context as context provenance. Keep
unknown, unpaired, withheld, and isolated references ineligible for
demonstration support. A valid reference establishes provenance. Scientific
confirmation still requires review of the rule and its actual runtime behavior.

Reproduce with synthetic paired materials and a MockReasoningBackend reply
that cites a historical output upload. Check the resulting ledger references,
then add cases for a context upload, a withheld file, and an unknown ID. Verify
that the repaired draft can reach review through the normal workbench entry
point. Retain the original failed candidate and its lineage when rebuilding.

## 3. The guided pilot still runs one discovery round

The revised discovery step can scout local terms and try several queries
within its first round. The guided approval endpoint in
`src/hikari/workbench/browser/server.py` enforces one round, and the reviewed
live pilot in `src/hikari/workbench/browser/workspace.py` uses
`execute_discovery`. The recurring runner uses `CollectionCoordinator` in
`src/hikari/collection/service.py`.

After clearing the approval blockers, decide how to expose bounded follow-up
rounds in the reviewed proposal. Show the return to discovery and the stop
conditions before the operator authorizes a run. Bind the round and acquisition
budgets to that authorization. Reuse the collection coordinator where its
contracts fit. Check coverage using the case's agreed counting unit, deduplicate
across rounds, target missing evidence, and report a shortfall when the target
cannot be reached. Keep the analyst review gate. Exercise this first with
synthetic replay where round one falls short and round two contributes new
evidence. Also test target met, exhausted evidence, and budget exhaustion.

The current browser pilot tally in `_pilot_complete_rows` counts by entity.
It should be reconciled with the approved counting unit and coverage policy
before broadening pilot promotion. Include cases where distinct observations
share a facility, several observations cite the same claim, and a policy
requires independent source families or specific entities. Reuse the coverage
service's evidence aggregation where it matches the reviewed tally.

For the next authorized one-round smoke test, use one demonstrated direct-count
case with a target of one cited observation. Check the physical facility,
counted group, event or time window, and count against the original source.
That test establishes the one-round review path. The follow-up loop needs its
own test.

## Scientific confirmation boundary

Pre-publish review found another case to test before relying on Chat decisions
for scientific approval. In `src/hikari/initialization/workflow_feedback.py`,
a model-returned `confirm` can save the scientist's message as a response to
the active question. The brief assembly in `src/hikari/initialization/brief.py`
then uses saved confirmations as authoritative knowledge. An ambiguous message
or a follow-up question could be misclassified as confirmation by the model.
Use a mock that returns `confirm` for a question-only reply and verify that the
issue stays open until the scientist confirms it. Preserve conversational
clarification and make the saved decision visible in Chat.
