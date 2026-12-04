# Task completion and evidence follow-up Implementation Plan

> **For agentic workers:** Use the executing-plans skill to implement and verify the following steps.

**Goal:** Have guided induction propose which evidence completes a task and show how the compiled workflow handles partial results.

**Architecture:** Extend the reviewed collection policy with optional completion rules for demonstrated task bindings. Keep the existing coverage objective and collection coordinator as the runtime owners of evidence matching, missing fields, and stopping. Use the same table and gap logic for a local check during design review, and report replay execution separately.

**Tech Stack:** Python, Pydantic, pytest, browser workbench JavaScript.

**Spec:** [Reviewed induction ADR](../../architecture_decisions/0007-reviewed-induction.md)

## Review focus

- A task binding selects exactly one configured rule and cannot silently use a different example's fields.
- Output fields explicitly marked required continue to count across the scoped rules.
- Alternate sufficient sets do not require every possible field.
- A partial result triggers a targeted search only within the configured budget.
- Local controller checks and actual replay evidence remain distinguishable in the workbench.

## Implementation

- [x] Prove selection and preservation of required fields with a regression, then connect the typed rules to the existing collection runtime.
- [x] Verify the compiled partial-result path with actual table and gap logic. Show the completion rule and verification in the workflow review.
- [x] Exercise two unrelated task types, including a targeted second round and a budget shortfall. Run the full repository suites.
