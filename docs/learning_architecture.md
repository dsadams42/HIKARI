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

Phase V packages place the task and output interface `A` within the typed
graph contract. The configuration is `θ = (G, K, R, P, V)`, where `G` includes
the typed operations and `A`.
The interface declares named observation views, their attributes and projections,
typed downstream bindings, and terminal deliverables. A graph can share one
scoped dataset across several operators or use separate views for distinct
scientific units. The objective and authorized historical profiles inform the
proposed decomposition. The compiler admits expressible configurations.
A prospective replay and human review establish which assumptions and outputs
are ready for scientific use.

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

A prepared episode is \(d_i=(x_i,\mathbf Y_i,L_i,E_i,\tau_i,F_i,Q_i)\).
The task and inputs are \(x_i\), \(\mathbf Y_i\) is a named collection of
typed historical products, and \(L_i\) contains relationships between them.
The remaining terms describe supporting evidence, observed or reconstructed
procedures, scientific feedback, and reference conditions. A paired task
counts as one episode regardless of its number of products, records, citations,
or claims. Those units provide nested measurements or supervision.

`hikari prepare-episodes` imports paired tables or declared product bundles, keeps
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
columns and retain their original bytes. Existing intake pairing still
generates this manifest automatically. A `products.json` declaration supports
multiple tables, geographic datasets and reports in one episode. Use the
[multi-product episode contract](multi_product_episode_contract.md) for the
bundle layout, declarative relationships, exposure limits, and compatibility.
The optional JSON annotations index associates additional artifacts with the
episode, as shown below.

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

## Supervision authority and representation

The version 2 episode manifest preserves the legacy single-output pairing.
The version 3 manifest supports named bundles alongside the legacy pairs and
includes every product hash in the partition audit. Product authority defaults
to a historical draft.
Explicit curator declarations can record verified properties, scientific
adjudication, corrections, rejections, synthetic adjudication, and the
origin of procedures and trajectories. Evidence linkage records the
connection to a source. Scientific adjudication requires a separate
declaration. Rejected products stay in the manifest for review and are
withheld from workflow training. A rejected sidecar is eligible as a
correction or contrast example. Independent evaluator references stay in
evaluator partitions.

The `excerpt` representation takes a prefix of the decoded, redacted
sidecar. `section_aware` can surface relevant material later in a document.
It prioritizes Markdown headings by supervision kind and uses paragraphs
for unheaded text. Both select original text deterministically and preserve
the stored source. A curator can compare representations with the same episode
IDs, modality set and character limits. The default budgets are 1,600
characters per sidecar and 16,000 across all selected sidecars. Allocation
shares the total across artifacts and redistributes unused capacity from
short sources. The receipt reports actual use, which can differ when a
section does not fit.

The local exposure receipt records authority, eligibility, representation,
allowance, original artifact and excerpt fingerprints, and the selected
half-open ranges within the normalized source. It includes the number of
omitted characters. These are text budgets for additional supervision.
Human preparation effort and full request costs require separate measurement.
The version 2 preparation report describes declared supervision, missing
modalities, evidence inventory and ingestion issues. It proposes roles from
sidecar filenames for curator review.

## Task-conditioned candidate formation

The guided build exposes two interchangeable hypothesis strategies. The
predefined treatment retains its three published directions. The task-conditioned
treatment reads the reviewed evidence route, registered compiled capabilities,
conditional requirements, open issues and selected episode metadata. It proposes
separate treatments for local analysis, deterministic derivation, evidence
synthesis and acquisition. Selected corrective or contrastive supervision raises
the priority of a verification direction in a two-family population. Each
proposal records its intended G/K/R/P/V components, supported capabilities and
motivating references. Scientist-approved constraints apply to every direction.

Formation draws on a small set of explicit templates. The learning backend
proposes package configuration within those directions. HIKARI archives the
resulting compiled component snapshots and compares them independently of their
hypothesis labels. Families that converge can produce duplicate behavior.
Differences in repeated outcomes for one behavior fingerprint can make that
behavior ineligible. A fingerprint alone establishes identity of the archived
configuration, leaving observed repeatability to replay.

Use a query-keyed development corpus for discovery or a frozen corpus with the
case's explicit `fixed_source_uris` for local analysis. Fixed-input replay sends
only the listed documents through the registered compiler and executor and
records their corpus fingerprint. Registry-only operator handoffs remain
explicit. Each family has at most one reflective revision. The previous attempts
remain inspectable, including drafts whose development behavior merited further
review. The normal guided review gate binds the exact returned package.

With an evaluator-owned grading contract, integrity and supported completion
are prerequisites. The frontier then compares scientific quality, reliability,
recorded execution cost and configuration size. Run failure, empty acquisition,
incomplete output and reached evidence supporting abstention are distinguished.
Consequential unresolved assumptions or unclassified scientific configuration
changes remain on the scientist's review path. [Experimental scoring](clustered_study_scoring.md)
# Scientific development feedback

The iterative adapter can use an independent scientific review contract for empirical candidate comparison. The contract binds the evaluator, authority, development partition, candidate package, and sealed judgments. Scientific admissibility checks precede Pareto comparison. Bounded feedback can suggest persistent edits to supported configuration components. Holdout evaluations and final adjudications remain outside adaptation.

Scientific search uses typed operations against the exact parent package. It derives identifiers, versions, ledger provenance, and a complete diff from the operation. Archived execution references and the sealed judgment establish the scope of a trial. Independently checked evidence can establish a defect. A plausible hypothesis authorizes only a bounded evaluation against the same frozen development tasks.
