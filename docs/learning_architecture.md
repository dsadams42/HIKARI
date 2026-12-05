# Learning scientific workflows from episodes

This document specifies episode-based preparation, controlled supervision,
bounded candidate competition, and its experimental evaluation. The preserved baseline is Git commit
`ce73d2392e4fc4eb59596e4876186b6ec628628b`. Its guided default and single-pass
CLI remain selectable at the same entry points. The competition path runs only
when the operator requests it and supplies a development replay. The
[repository audit](induction_architecture_audit.md) records the wider migration.
The [literature mapping](induction_literature.md) gives the methodological basis.

~~~mermaid
flowchart LR
    D["Authorized task episodes and scientific brief"] --> L["Candidate generation and revision"]
    L --> C["Typed compiler"]
    C --> E["Controlled development replay"]
    X["Evaluator-owned development labels"] --> S["Independent local scorer"]
    E --> S
    S -->|Failure categories| L
    S --> A["Candidate archive and selection"]
    A --> H["Scientist review and approval"]
    H --> F["Freeze for independent evaluation"]
~~~

## Learning problem

Let a task episode have specification \(x_i=(p_i,c_i,b_i)\). Here \(p_i\) are
task parameters, \(c_i\) are scientific requirements peculiar to this task, and
\(b_i\) are operating limits. Let \(e_i\) be the external evidence environment.
Its information can change and is only partly observable through authorized
tools. Let \(C\) be the project-wide constraints supplied by scientists,
capability owners or the evaluation protocol.

For a fixed model/backend \(M\) and registered tools \(T\), a run produces

\[
 (\hat y_i,\tau_i) \sim S_\theta(\,\cdot\mid x_i,e_i,M,T).
\]

The trajectory \(\tau_i\) contains observable actions, scientific artifacts,
resource use, tool results, and decisions. The configuration \(\theta\) is a
versioned project package. One useful decomposition is
\(\theta=(G,K,R,P,V,A)\). \(G\) is the typed workflow and control structure,
\(K\) the scope-bound knowledge represented in the package and supporting
ledger, \(R\) the declarative executable rules, \(P\) the evidence,
completion and stopping policies, \(V\) the internal scientific checks,
and \(A\) the task binding and output interface. Runtime state, approval,
model weights, the external environment, and evaluation references are held
outside that configuration.

The admissible hypothesis space \(\Theta_{T,C}\) includes packages expressible
by the current registry, compiler, contracts, and scientist-authorized brief.
The model can propose changes to the typed workflow, bindings, evidence
policy, and supported rules. Application code controls the tool registry,
available rule language, provider authorization, the development rubric, and
the bounds on candidate generation and replay. Scientist decisions supply
authoritative requirements, resolve consequential ambiguity, and control
package approval. A model-authored method has provisional scientific authority.
A missing executable operation is a capability gap.

For a target population \(\mathcal P\), the scientific objective is low expected
scientific loss and appropriate operational cost on tasks from \(\mathcal P\).
The population must be specified by the study, including which episode families
and evidence environments it covers. Several configurations may satisfy the
same historical specifications. Induction can identify an admissible workflow
without identifying the historical implementation.

For this bounded implementation, let \(H\) be the generated configurations
and \(D\) the fixed development suite. Let \(g_j(\theta)\) be the evaluator's
boolean gate for case \(j\). Selection uses

\[
 H_{\rm feasible}=\{\theta\in H\cap\Theta_{T,C}:\forall j\in D,\;g_j(\theta)=1\}.
\]

Within that set, retain the Pareto frontier over observed provider requests,
reasoning calls, compiled operations and rule count. Lower is preferred on
each measure. Equivalent candidates are grouped by behavior digest.
Inconsistent results for equivalent candidates flag instability. A unique
eligible frontier can supply a proposal for scientist review. Ties, cost
trade-offs and scientist decisions can require further supervision. The
algorithm performs bounded search of observed proposals and uses binary
scientific gates and separate costs. No population risk, calibrated posterior,
universal learning threshold, or generalization result is estimated by that step.

## Episode and supervision contract

A prepared episode is \(d_i=(x_i,y_i,E_i,\tau_i,F_i,Q_i)\): historic task,
scientific product, evidence, observed or explicitly reconstructed procedure,
feedback, and reference conditions. One paired task and product count as one episode.
Repeated observations, rows, citations and individual claims are nested
measurements or supervision units. Their quantity does not increase the
workflow-level sample size.

`hikari prepare-episodes` uses the paired table importer, keeps
original bytes in the artifact store, and writes `training-episodes.json`.
The manifest records hashes, statistical episode counts, nested row counts,
parameter diversity, repeated task configurations, shared citation fingerprints,
source snapshot fidelity and explicit missing supervision. Raw citation links
and supporting bytes stay in the governed source collection and artifact
store. The CLI returns a content-based digest, independent of random local
artifact receipt IDs. Dataset manifests should stay local with the data they
describe.

Paired folders use `input.json` and one of `output.csv`, `output.json`,
or `output.parquet` per episode. JSON supports an array of records or a
`records` array in an object. JSON and Parquet products use scalar table
columns and retain their original bytes. The
scientist can use existing intake pairing and the guided build will write this
same episode manifest automatically. An optional JSON annotations index
explicitly associates extra artifacts with an episode. For example:

```json
{
  "episodes": [{
    "source_folder": "example-001",
    "origin": "historical",
    "reference_semantics": "partial",
    "scientific_groups": ["curator-defined-site-family"],
    "supervision": [
      {"path": "review-notes.md", "kind": "correction", "origin": "expert_supplied"},
      {"path": "operator-trace.json", "kind": "trajectory", "origin": "observed"}
    ]
  }]
}
```

The index is a curator declaration. It does not certify the content or assign
scientific approval. Captured traces and reconstructed procedures retain
different origins. A later live recheck retains its fidelity and never becomes
an original snapshot by appearing in an episode. Evidence that has an exact
verified link is marked grounded at that nested level, with semantic
adjudication still subject to scientific review. Unclassified attachments
remain available as task artifacts and are never promoted to expert labels.
Guided experiments can select procedures, trajectories, corrections, contrast,
constraints, and behavioral examples independently. Sidecar declarations bind to
the approved task and product content hashes. The adapter receives bounded and
origin-tagged excerpts. Exposure receipts record the selected artifact and excerpt
fingerprints. The scientist's confirmed requirements remain the governing contract.
Automatic classification of archival sidecars and resolution of ambiguous
joins remain open.

`partial` is the default reference semantics. An unlisted record can be
scientifically valid. An `exact` development replay additionally flags
unlisted populated observations. Local development and independent study
scorers accept evaluator-authored alternatives and inclusive numeric
constraints, including criteria supplied through recorded expert adjudication.
The evaluator determines what to do with unassessed outputs. Individual
labels stay local to the scorer. [Reference contracts](episode_reference_contract.md)

## Strategy and execution

Normal guided initialization still accepts the same authorized intake. The
existing reflective designer and critic use a single candidate lineage.
Competition invokes that same reviewed engine for two or three distinctly
directed families. One methods receipt is shared, the replay bytes and
development suite are frozen, and the current implementation caps each family
at one reflective revision. Each family runs the actual runtime under case
budgets, receives locally scored failure categories without exact labels,
and keeps versions, receipts, archive decisions and unresolved alternatives.
For distinct admissible frontier candidates, the archive can rank questions
about explicit differences in completion, citation, follow-up, or acquisition
policy. Each question records scope, candidate choices, and a proposed probe
with its required evidence. Question rank uses qualitative scientific impact
and expert effort.
The scorer controls its own acceptance criteria. A proposal cannot change
those criteria by revising the package. Experimental replay consumes local
evidence and requires a configured backend. It does not authorize live
discovery on the production workflow.

The archive stays outside the package. Development suite and replay digests
are included in each candidate package and covered by the existing review
binding. The selected package retains the existing approval lifecycle. For a tentative method, approval, selection
for execution, and freezing for evaluation each still require their normal
authority. The ledger already preserves assertions, evidence, scope, conflicts
and confirmation. A generalized knowledge-transfer taxonomy and cross-project
memory remain future work.

The optional episode-selection controls let a guided build take a deterministic
number of whole episodes at a recorded seed. The product exposure removes
historical source packets and citation or quotation columns, and strips inline source URLs in the
demonstration profiles delivered to the adapter. The representative row IDs
match the grounded arm for the same selected episode set. Grounded exposure
keeps the existing bounded linked evidence context. Both carry the same approved
scientific brief and context. An experimental brief must be prepared without
arm-specific evidence for a causal supervision ablation. The established intake
may already expose selected materials while eliciting requirements, so filters at
the adaptation boundary do not make earlier stages equivalent.

## Empirical counterexample discovery

An external evaluator pre-adjudicates small, previously unexamined
development probes and their references from the frozen replay. HIKARI scores
the baseline and probe cases together under the existing ceiling of three
cases. A scoreable scientific failure admits the probe and its existing label
to a new cumulative suite. Missing runtime evidence or an execution failure
can make a probe inconclusive. Subsequent induction reads the same cumulative
development diagnostics and rechecks all retained cases. This is empirical
counterexample-guided refinement of structured configurations. Statistical
validation and formal correctness guarantees require separate methods.
