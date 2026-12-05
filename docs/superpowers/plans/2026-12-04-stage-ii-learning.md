# Stage II Learning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Run comparable HIKARI induction treatments with controlled exposure from intake through development replay.

**Architecture:** Keep the established compiler, intake, model backends, and evaluator. Create a fresh intake for each ablation arm using one independent scientific authority input, a selected training view and frozen development evidence. Keep prior intake summaries out of these runs.

**Tech stack:** Pydantic, SQLite, pytest, the existing CLI and Codex reasoning adapter.

## Implementation checkpoints

- [x] Add a regression that places identifiable historical values and artifacts in the source intake and verifies their exposure only in the applicable fresh arms.
- [x] Prepare the approved training corpus once locally. Select and mask a view before any arm's reasoning and start each arm in a separate intake database. Test raw inputs, profile selection, declared modalities, project context and cached assessment boundaries.
- [x] Pin the shared scientist-authored authority and distinguish fresh-intake results from direct-adaptation ablations in the report. Wire the existing research CLI.
- [x] Audit the six OASIS episodes locally and document the observed supervision and potential partition overlaps.
- [x] Archive candidate component changes and explicit disagreements. Add a controlled evidence-removal probe with defensible reference semantics.
- [x] Record the actual hypothesis space, evaluation protocol, successful and failed experimental results, and remaining dependencies. Run the full suite and a bounded real-model replay on synthetic material.
