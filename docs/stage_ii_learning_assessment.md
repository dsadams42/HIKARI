# Stage II learning formalization and experimental readiness

The Stage II review starts at `6199120`, which follows the `755feeb` milestone named in the assignment. The intervening code already provided CSV, JSON and Parquet preparation, separate UTF-8 sidecar inputs at adaptation, replay matrices, open-world references and an evaluator-only fixed-corpus study. Its matrix still inherited a common intake assessment that could summarize withheld examples. It also compared whole-package behavior hashes without a complete component explanation and required externally authored probes. This assessment records the contracts now in use and their limits. [Earlier implementation assessment](episode_induction_assessment.md) and [master audit](induction_architecture_audit.md)

## What HIKARI can learn

Let \(S\) be a fixed scientist-authored authority, \(D\) the authorized historical task episodes, \(m\) a declared modality mask, and \(J_s\) the whole-episode sample chosen with seed \(s\). Let \(M\) be the reasoning backend and \(C\) the implemented capability catalogue. An experimental arm constructs a training view \(T_{m,s}=m(D[J_s])\) and a fresh intake state \(I_{m,s}=\operatorname{Intake}_M(S,T_{m,s})\). The selected strategy proposes a finite set of configurations \(H=\operatorname{Induce}(S,I_{m,s},T_{m,s},M,C)\). A learner that receives the old shared intake measures the effect of changing only direct adaptation inputs. The fresh mode measures treatment changes beginning at intake, conditional on how the scientist prepared \(S\) and divided evidence into modalities.

The executable configuration is \(\theta=(G,K,R,P,V)\). The binding and output interface are tracked in \(G\) in comparative receipts. The execution state, backend, runtime authorization and evaluator's references remain outside \(\theta\).

| Component | Fixed by the engine | Scientist input and approval | What induction can propose, synthesize or revise |
| --- | --- | --- | --- |
| \(G\), structure and binding | Registered capability handlers, operation dependencies, compiler, human review gate, and available control-flow primitives | Task objective, entity and output fields where confirmed, eligible inputs, permitted evidence route, package approval | Select supported discovery, acquisition, parsing, extraction, resolution, derivation and validation operations. Infer scoped task parameters and choose the sequence permitted by the compiler. The registry and compiler determine which graphs can run. |
| \(K\), project knowledge | Versioned status, provenance, scope and conflict representation | Confirmed conventions, applicable scientific interpretations, review decisions | Infer terminology, invariants, conditions and tentative scientific assertions from approved examples. Propose a revision in response to an observed failure. Scientific authority requires an explicit source or scientist decision. |
| \(R\), executable rules | Finite declarative operator grammar, type and unit checks, dependency and evidence requirements | Scope, accepted transformations and approval of consequential inference | Instantiate a supported operator with task-bound terms, dependencies and applicability. Review can propose changed operands or an alternative in the grammar. New code and arbitrary algorithms require a registered capability. |
| \(P\), evidence and completion policies | Existing acquisition and collection engines, replay corpus and maximum resource limits | Source and disclosure authorization, required measures, binding scope and stopping constraints | Select terminology, follow-up and regional policies, complete-row targets and bounded retries where implemented. Research vignettes can revise these values. |
| \(V\), internal validation | Compiler validation, deterministic validators, typed evidence gates and the independent scorer's separate contract | Mandatory scientific validity rules and approval of the supervised configuration | Propose draft measurement checks, quote requirements and source sufficiency from supervision. Evidence can justify revising an internal policy. Evaluation criteria remain fixed in the evaluator. |

Parameter adaptation changes an existing threshold, binding or query. Workflow adaptation changes the compiled operation choices or typed collection behavior within the available graph grammar. Methodological adaptation changes the scientific rule for interpreting, combining or validating evidence. A cheaper search budget alone illustrates a parameter hypothesis. A change to an allowed measurement range or entity-specific completion rule can produce a different scientific hypothesis. The candidate comparison reports typed witnesses for the latter and marks changes whose scientific meaning it cannot classify. [Project package](../src/hikari/projects/models.py), [compiler](../src/hikari/compiler/compiler.py), [rule grammar](../src/hikari/adaptation/induced_rules.py), [candidate components](../src/hikari/initialization/candidate_comparison.py)

For development cases with evaluator gates \(g_j\), the eligible set is \(H_\mathrm{ok}=\{\theta\in H:\theta\text{ compiles within }S,C\text{ and }g_j(\theta)=1\text{ for all }j\}\). The engine records the Pareto frontier of requests, reasoning calls, compiled operations and rules. A typed scientific disagreement among stable admissible alternatives can block selection even if one costs less. Boundaries come from the registered operators, authorized scope and frozen evaluator goals. This implements finite candidate comparison with provisional revision. Statistical risk, a historical workflow's unique identity, and generalization require scientific evidence beyond it.

## Implementation and evidence by requirement

| Requirement | Status and evidence | Open dependency or decision |
| --- | --- | --- |
| Learning specification and expressible space | The component table above specifies fixed, proposed, revised and approved dimensions. Candidate archives emit component identities, field differences and scientific ambiguity receipts. The existing single-pass and reflective paths are retained. | Unclassified prose requires scientific inspection. Large-scale evolutionary search stays deferred until comparative evidence warrants it. |
| Whole-process supervision controls | A fresh intake receives one sealed authority and masked episode view per arm. Products are masked before profiles reach the learner, and selected sidecars carry origin. Previous intake summaries and generic context are excluded. Tests inspect intake, feasibility, design and critique requests and confirm runtime extraction receives the learned package and evidence. | A scientist must define authority independently and separate mixed artifacts. Confirmed historical output mappings can project explicit measurement columns before profiling. An arbitrarily named notes field in a product or explanatory prose embedded in a measurement needs local preparation. |
| Scientific data preparation | Versioned episode manifests retain the exact archived table and record counts, SHA-256 digests, missing modalities, duplicate groups, parsed metadata and evidence fidelity. The optional preparation report proposes filename roles for review. | Suggested roles remain proposals. Ambiguous row-level evidence and reference labels need original snapshots and analyst confirmation. |
| Six historical OASIS episodes | Local audit of the exact bundle covers per-episode methods, outputs, review status, traces, provenance and overlap. It found 50 draft outputs, 163 field-level index entries, and substantially dependent evidence and methods. | Separate evaluator-controlled data is required. Historical evidence links and review contrasts should be rehabilitated before treating the supplied archive as grounded or confirmed supervision. [Detailed audit and coverage matrix](oasis_episode_stage_ii_audit.md) |
| Candidate management | Actual independently rehearsed candidate representatives have separate (G,K,R,P,V) snapshots and digests, compilation results, scientific assumptions, cost, lineage and reasons. The scorer can decline selection among scientifically incomparable passing drafts. | Archive and CLI remain the experiment UI. Browser controls for these research surfaces remain deferred. |
| Discriminating cases and expert input | Local generation removes evidence from a scoreable single-source case, freezes a decoy and uses a defensible abstention target. Paired package execution distinguishes unsupported output from failed control or unreached evidence. The candidate archive proposes scientist questions and required probe evidence. | Partial evidence removal, unit, temporal, conflict and entity perturbations need separately validated mutation and adjudication contracts. The archive proposes questions. A scientist supplies answers and confirmation. [Probe protocol](generated_development_probes.md) |
| Experimental workspace | The CLI uses actual prepared configurations and records repeated runs, model receipts, profile masks, sampled episodes and separate adaptation and terminal costs. Direct model and few-shot treatments enter through the study worker. A separate evaluator scores frozen captures. | The development replay and direct lexical agent still use different search mechanics. Run practical discovery comparisons only after defining matched access. Capability grammar and runtime policy ceilings remain bounded by the common repository and compiled package. |
| Scoring and statistical unit | Existing reference contracts cover exact and partial coverage, allowed alternatives, numeric ranges, citations, and private expert authority. The evaluator supports explicitly paired replicates and equal-weight task and cluster contrasts. | The evaluator owns correctness criteria, the epidemiology of missing outcomes, cluster definitions and review effort. Report descriptive contrasts for small sets. A broader study needs independent cases, analyst time and explicit uncertainty design. [Evaluation contract](episode_reference_contract.md) and [paired scoring](clustered_study_scoring.md) |
| Real-model verification | See the bounded fictional replay record below. Runtime, model and scientific conclusions are tracked separately. | Model generation and compilation on a fictional development case measure software behavior. Live evidence discovery and independent scientific transfer remain open. |

## Bounded verification and remaining studies

The full suite passed 1,102 Python tests with 13 opt-in or platform skips.
The browser module suite passed all 43 tests. A focused final run passed 36
tests for source masking, intake, preparation, matrix execution and study
capture and scoring.

The replay script creates two fictional training episodes and uses a different
fictional task as the development control. The first real-model run found a
contract defect. The capability registry offered document parsing, while the
adapter's static vocabulary omitted it. Both designs reported a gap. The
scorer also recorded a missing station binding. The response schema now uses
registry-derived choices. The next induction yielded two frozen drafts. Their
initial replay rejected a surplus task parameter, which was removed from the
fixture without modifying either learned package.

On replay of the frozen single-pass draft, the real model abstained when the
source said only “temperature” and the scientist required water temperature.
A clarified source then produced a supported draft in both arms, but the
literal scorer rejected the normalized spelling `degC`. The final frozen
development criterion explicitly accepts both Celsius spellings in this
fictional context and checks the exact water-temperature quote. These are
documented corrections to a development fixture.

| Frozen draft | Adaptation calls | Final execution calls | Replay provider requests | Result |
| --- | ---: | ---: | ---: | --- |
| Preserved single-pass | 4 | 2 | 2 | One of one cases passed with a cited draft of 12 °C |
| Reviewed reflective path with revisions capped at zero | 6 | 2 | 2 | One of one cases passed with a cited draft of 12 °C |

Codex CLI reported version 0.173.0 and its unpinned default model. Both outputs
remain pending human review. The runs used frozen synthetic evidence. They
measure workflow behavior under that condition. Request/result histories,
frozen packages and local scorer receipts are retained in the verification
directory. The repository includes their measured summary, the
[frozen source](../benchmarks/synthetic/reviewed_induction/stage-ii-station-replay.json)
and the [final reference](../benchmarks/synthetic/reviewed_induction/stage-ii-station-development.json).
[Measured verification](../benchmarks/synthetic/reviewed_induction/stage-ii-model-verification.json)
[Replay entry point](../scripts/run_stage_ii_replay.py)

Reproduce induction and then use the same script's `--frozen-package` mode
to replay a saved draft in a new directory.

```sh
python scripts/run_stage_ii_replay.py WORKSPACE --authorize-synthetic-codex
python scripts/run_stage_ii_replay.py NEW_WORKSPACE --authorize-synthetic-codex \
  --frozen-package WORKSPACE/matrix/single-pass/replicate-01/project-package.json
```

The scientific study should vary supervision only across curated and matched whole episodes. Start with the six conditions in the protocol and measure evidence acquisition, scope validity, appropriate and incorrect abstention, and review effort under matched resource limits. The OASIS archive can inform experiment design, coverage and new curation. Hold out new groups before intake, retain original source snapshots, adjudicate exact claims blindly and freeze the learner before a single independent evaluation. [Stage II experimental protocol](episode_induction_experiment_protocol.md)
