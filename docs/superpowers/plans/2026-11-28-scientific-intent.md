# Scientific intent and knowledge elicitation implementation plan

**Goal** Persist and clarify scientific intent, then use a reviewed task brief to guide the existing adaptation and execution paths.

**Architecture** Store an append-only intake history alongside existing project data. Use bounded, tool-free reasoning to propose questions and resource needs. The existing initialization service consumes the approved brief and registers a versioned package. The compiler remains the authority on executable capabilities.

**Technology** Python, Pydantic, SQLite, Codex CLI, Starlette, and the existing inventory and evidence tools.

## Work and verification

- [x] Audit the current initialization, compiler, registry, and workbench paths. Record reuse decisions and the five-scenario capability matrix.
- [x] Build typed intake state, resource classification, revision history, constrained reasoning, and evidence-aware readiness. Test budgets, restart, and reference isolation.
- [x] Pass the task brief to objective, demonstration, and hybrid initialization. Link the brief and confirmed knowledge to immutable workflow packages and keep execution behind existing approval.
- [x] Connect the CLI and browser to the same backend for clarification, uploads, preflight, candidate generation, pilot approval, and recurring runs.
- [x] Add bounded deterministic boundary comparison and evidence feasibility reports. Keep operator-only tools and compiler gaps visible.
- [x] Prepare fictional inputs for five archetypes. Record actual backend evidence, I0/I4 treatment metrics, and known limitations.
- [ ] Compile the operator deliverables with explicit evidence-role contracts and extend comparative runs.
- [ ] Execute independently authored frozen transfer and comparative scientific evaluation.

Shared engineering constraints include operator-owned authorization, reference isolation, compatibility with existing packages, and no project-name dispatch.
