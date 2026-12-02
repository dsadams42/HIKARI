# Scientific working state and bounded operational planning

## Starting evidence

The audit baseline was `8b37060`, which matched GitHub main on inspection. The baseline replay collected a numerator and denominator in different runs and produced no derived record. A component gap put the requested output into the query while the missing operand appeared only in gap prose. Baseline workflow review gave a preliminary parsing/extraction proposal a `pilot_ready` verdict. Formal induction added a temperature conversion and synthesis stage, and approval accepted the candidate without comparing the compiled graph. Budget probes showed paths without geocoding or query probes could go over their cumulative limits. [Living plan](../PLANS.md)

## State and policy boundaries

- **Project methodology** is the approved package digest, rules, conditions, validation, coverage, and review policies. The planner cannot modify it.
- **Scientific working state** is a view of the existing scientific repository for the collection's approved digest and committed round IDs. Its snapshot stores original observation references, eligible operands, evidence relationships, rule abstentions, and revalidation flags. The application checks the collection, exact task, and package before opening a round.
- **Operational state** keeps prior probes, acquisition and reasoning receipts, budgets, round and workflow checkpoints, planning decisions, and stop reasons. Starting and resuming a collection use the same single-writer lock.

The derivation engine consumes current candidates that pass technical prechecks and eligible observations from earlier rounds. It partitions by entity, refuses ambiguous bindings, checks task applicability and cross-round scope, and applies the approved rule. Where the package lacks an explicit scope check, there must be shared stated scope and no known conflict in the compared fields. A new calculation must include fresh work from the round. Rules are ordered by declared attribute dependencies, cyclic chains block compilation, and derived observations can feed later rules. Identical evidence can share an operand representative. Distinct reports with the same value remain distinct. Computed results and evidence are never overwritten.

Working-state reconciliation conservatively links equal scoped claims as corroborating, incompatible scopes as alternatives, and different values with the same recorded scope and unit as conflicts. Explicit human corrections carry supersession links. Dependent results affected by a conflict or correction reopen review. Their old decisions remain visible, and accepted export is withheld while revalidation is pending. A rejection or correction after collection also flags dependent results in the same review transaction. A fresh semantic rejection of an operand prevents its dependent result from counting as a supported draft.

Extraction sees bounded prior references, known entities, and selected unresolved requirements. Only current evidence may be cited in a new extraction. Derivation and validation can resolve the actual stored fragments from multiple rounds. The planning request sees bounded scientific context, selected gaps, attempted queries, approved rules, and remaining budgets. Its receipt preserves the context and proposed action, with available usage. Original artifacts stay in the evidence store.

## Operational strategies

Deterministic collection remains the default. Missing-component gaps carry the derived output and the actual missing attributes, with an entity and known scope when available. Queries target the missing attributes, and a bounded variant can include known scope. The approved task objective stays fixed.

Opt-in reasoning-assisted collection can propose supplemental search terms for a selected gap, ask for clarification, recommend abstention, or recommend stopping. HIKARI validates action, references, capability, authorization, terms, and budget. Search remains routed through the configured provider. Invalid proposals fall back to deterministic collection. Attempts are reserved before dispatch, so interruption can resume from remaining budget without silently retrying the model.

Acquisition checkpoints count search, retrieval, results, and retained bytes across rounds, including failed attempts. Retrieved bytes are staged before the workflow archive so recovery can continue from them without retrieving them again. Resumption checks the archive's exact scope and the lifecycle-selected package before dispatch. Guided evidence permissions apply across the browser, CLI, and shared application. Workflow dispatch checkpoints retain attempted reasoning and tool calls and provider usage where reported. The system cannot impose a universal dollar or credit cap on providers that lack a common precharge contract. A response can reach the client before a byte limit rejects it. The retained-byte cap bounds accepted artifacts.

## Workflow approval

Guided build retains the preliminary scientific proposal and generates a separate `candidate-workflow-review.json` from the actual compiler. The report identifies dependencies, reviewed inputs and outputs, executable rules, prose requirements, material changes, and operator handoffs. A material change requires acknowledgment of the report digest. Unsatisfied capabilities and a required synthesis stage without an executable rule block guided approval. Preview values are illustrative, so the execution compiler still checks the actual task parameters and provider availability at launch.

## Verification and evidence

| Scenario | Observed in the synthetic diagnostics |
| --- | --- |
| A. Two-round ratio | The query targeted the denominator. Compatible inputs yielded 0.4 with both round references. An incompatible population yielded an abstention. Resuming a completed collection did not duplicate the output. |
| B. Evolving evidence | Both claims persisted. A conflicting numerator reopened review of the accepted rate and its inputs, with the previous decision retained. |
| C. Operational planning | Two arms used the same approved package, fixed fictional corpus, and injected extraction. The actual Codex planner supplied two terms that found the denominator and enabled a supported draft of 0.4. |
| D. Approval | Injected induction added a supported unit conversion and a compiled synthesis stage. An unsupported inventory operation and a synthesis request without a rule both blocked approval. |
| E. Recurring use | Two task instances reused the same approved digest with different strategies. Their observations, operands, and multi-stage derivations remained scoped to their own collections. |

Reproduce the authorized fictional planning comparison on a new run directory:

```powershell
uv run python benchmarks/synthetic/readiness/operational_planning.py .\runs\new-planning-comparison --authorize-synthetic-codex
```

The recorded comparison used Codex CLI 0.147.0 with the unpinned default model, one actual planning call, 12,303 input tokens and 179 output tokens. The deterministic arm used five replay requests and retained 73 bytes, produced one supported draft, and stopped without the denominator. The assisted arm used four replay requests and retained 146 bytes, produced three supported drafts, and satisfied coverage. Its planning call took about 5.6 seconds. Both arms produced zero unsupported observations on this corpus. This result is sensitive to corpus vocabulary and does not measure the value of planning on independently adjudicated data.

Verification returned 731 Python tests passed and 11 opt-in integrations skipped. The focused scientific, collection, planner, workbench, and isolation run passed 59 tests. The browser diagram and upload test suites passed 20 JavaScript tests.

## Study boundaries

The controlled-evidence OASIS study can proceed on supported task families after authorized paired demonstrations, matched evidence access, a matched OASIS capture, predefined scientific metrics, and evaluator isolation are in place. The autonomous acquisition study additionally needs a frozen provider configuration and disjoint discovery corpus, independent source adjudication, representative failure and conflict cases, and matched budgets.

Freeze the generalized implementation, capability registry, approved package digest, provider and model versions, source-capture policy, replay corpus, scoring and abstention rules, resource limits, and evaluator identity before a confirmatory run. Keep holdout references outside adaptation and execution. Method changes remain a versioned scientist decision. Reconciliation does not infer source independence, general equivalence across heterogeneous methods, or authority to supersede a prior result. Workbench preview and review simplify inspection, while richer methodological refinement and scientist usability remain empirical questions.
