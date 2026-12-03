# Guided web pilot failure and workflow testing

## What happened on December 2, 2026

An operator launched the reviewed stadium direct-count case from the OASIS-derived
test5 workflow. The workbench queued the run and Codex web search completed. It
returned four leads about stadium attendance or pedestrian measurements.
HIKARI scored all four leads zero, selected none, and did not retrieve any
documents. The run stopped before extraction, building identity resolution,
or scientific review with the message `scientific discovery found no evidence worth acquiring`.

We reproduced the outcome locally from the saved search response. The ranker
checked whole English terms and phrases against each title and snippet. Words
such as “stadium” and “German” did not match the submitted terms “stadiums” and
“Germany,” and German-language descriptions could miss all of the English terms.
The default discovery path also stopped after the first nonempty provider
response, even though no lead passed ranking. Those leads remain unverified.
For example, a turnstile study might document one entrance or an exit flow
without supporting the requested facility-wide or event-level count.

The compiled review had established that the operations could be wired
together. The mock-backed launch test had established that a suitable search
result could advance through retrieval and extraction. This live attempt
exercised the handoff from search to ranking on a demonstrated case and exposed
a failure at that handoff. Approval to run one pilot established permission
to execute it. The workflow still needed evidence of how it performs.

## Discovery correction

The revised discovery service tries another query when a nonempty result yields zero
selectable leads. Optional local terminology scouting uses phrases attested in seed
results and prioritizes scoped query variants. The discovery trace retains the lead
counts, screening decisions, and source excerpts used for the rewrite. Replay exercises
the full search-to-retrieval path. Retesting the authorized OASIS-derived pilot is a
separate experiment.

## Proposed test and revision loop

1. **Propose.** Use the supplied examples, context, and conversation to draft
   the workflow, expected outputs, proposed evidence route, and first case.
   Show what success on that case would look like before testing.
2. **Test.** Run the proposed workflow as a bounded pilot after the operator
   authorizes its evidence access. Record the package version, case,
   source-access mode, budget, stage outcomes, and evidence lineage. Use
   saved evidence or search responses to reproduce failures locally when available.
3. **Review the outcome.** Report where the attempt stopped in ordinary
   language. Distinguish empty provider results, rejected leads, retrieval
   failures, empty extraction, and unsupported observations. Preserve the
   relevant evidence, rejected candidates, and reasons for review.
4. **Propose a revision and retest.** Explain the observed failure and the
   proposed change. Keep the previous version and test record. Apply and retest
   changes within the operator-authorized scope and budget, asking when a
   revision changes the scientific objective, evidence access, or scope.
   Stop with the remaining issue when the attempt budget is exhausted or
   progress requires the scientist's judgment.
5. **Record tested approval.** Show what passed for the reviewed package
   version and cases, what remains untested, and which observations were
   reviewed against their sources. A scientist can then approve that version
   for the supported use. Keep approval traceable to the actual test record
   and require new evidence for materially changed versions or broader scope.

For this failure, the first regression case should require ranking to handle
language and word variants, try another bounded query when no lead qualifies,
and indicate why candidates were excluded. A separate evidence-stage test should
check that opening a promising lead still leaves the workflow responsible for
verifying the count, the facility, the observed population, and the time window.
Use a synthetic reproduction for the repository regression and an authorized
public-data pilot for live verification. This note records the observed failure
and the proposed development work.
