# Episode induction experiment protocol

## Question and units

Measure how the type, quantity and diversity of supervision affect the
scientific performance and cost of learning reusable workflows. Report the
number of task episodes, supported entities and nested product records.
Within-episode rows, repeated results from the same source, and stochastic
replicates share dependence. Use episode or family clusters for uncertainty
and paired comparisons on matched tasks. A claim about unseen domains
requires independently prepared projects or domains.

## Freeze before induction

- Record packet and episode digests, capability registry, package contract,
  model configuration, evidence route, tool permissions, guide/brief digest,
  sample seeds, adaptation/replay budgets and evaluator versions.
- Write the target task population, accepted measurement and entity
  compatibility, reference semantics, minimum evidence and abstention
  requirements, and how an evaluator will adjudicate supported novel
  discoveries. Keep these the same between treatments.
- Physically separate adaptation demonstrations, development and probes,
  optional selection validation, and independent evaluation. Curate overlaps
  by entity/site, project, geography, task configuration, source family,
  artifact hash and time as appropriate for the claim. Combine known groups
  and episode fingerprints through the existing experimental manifest.
- Episode preparation rejects linked inputs. The competition and probe paths
  accept shaped development replay files and reject files marked holdout.
  Keep evaluation outputs and references outside the learner's filesystem
  and contexts. The independent evaluator owns them and the isolation
  canary. See the [frozen-framework protocol](independent_transfer_protocol.md).
  Record whether isolation is application-level or enforced by the host.
- Open the holdout only after configuration, thresholds and selection are
  frozen. Treat any change informed by holdout results as a new study.

## Comparisons

| Treatment | Current path |
| --- | --- |
| General-purpose agent with objective and approved tools | Existing study or independently captured comparison arm |
| General-purpose agent with in-context examples | Existing raw few-shot study arm |
| HIKARI objective-only formulation | Existing objective-led guided or initialization path |
| HIKARI single-pass demonstration induction | Guided `--single-pass` |
| HIKARI reflective induction | Current guided default, with matched development replay when selected |
| HIKARI competing candidates | Guided `--candidate-population 2` or `3` |
| Manually engineered workflow | Independent capture with versioned implementation, approvals and costs when available |

Use matched objective-only, product, grounded, procedural, contrastive and
full-supervision datasets wherever the relevant observations exist. Products
and grounded currently have opt-in adapter exposure controls. Treat recorded
procedural or contrastive attachments as a preparation inventory until their
separate experimental inputs and controls are implemented. Hold authoritative
scientific rules fixed when varying supervision. For quantity, subsample
entire episodes with multiple predeclared seeds. For diversity, compare equal
episode counts across predefined variation in source, method and task families.
Log expert time as well as requests during induction and marginal attempts
during execution.

Use controlled replay for matched evidence and separate live trials for
discovery and changing conditions. The guided development replay today
matches recorded queries. It can disadvantage a different but valid search
strategy when fixtures omit its queries. Include neutral fixed evidence arms
or a replay index supporting equivalent retrieval before making general
discovery claims. The research study runner already records model, route,
task, replicate and matched corpus identity. Use it as the independent
comparison surface, with the scientist approving and freezing the selected
package at the ordinary lifecycle boundary.

## Operate the first implementation

Prepare a manifest from paired examples using
`hikari prepare-episodes --workspace MANIFEST_WORKSPACE --project-id PROJECT --demonstrations PAIR_FOLDER`.
Use `--products-only` when a legacy optional evidence packet is incompatible
and retains no trustworthy semantic links. It omits that packet from the local
import. Upgrade source packets separately for grounded studies.

Run `hikari intake --workspace INTAKE build SESSION --project-name PROJECT
--output BUILD --authorize-external-transfer --development-suite CASES.json
--development-replay REPLAY.json --candidate-population 2` with a reviewed
feasibility report. Omit the population flag for the current reflective
baseline. Specify `--episode-supervision products` or `grounded`,
`--max-training-episodes N` and `--episode-seed SEED` as applicable.
Compare `training-episodes.json`, `training-exposure.json`,
`candidate-archive.json`, family trace receipts and approval digests. The
scientist still uses the ordinary approval and execution surfaces. An
ambiguity archive can contain supported alternatives without a selected package.

A pre-adjudicated probe uses the development schema
`{"partition":"development","probes":[{"probe_id":"p1","adjudication_id":"review-1","case":{...}}]}`.
Run `hikari discover-development-counterexample` with a package, local
development suite, probe file and replay. Keep the expanded suite and its
receipt. Run the existing learner against that cumulative suite in a new build.
Until a wider evaluation budget is implemented, the baseline and probes
combined use at most three development cases.

## Interpret the results

Primary scientific gates cover case-specific correctness, evidence and
citations, applicable entity, unit and scope compatibility, abstention and
stopping. For an open-world output, evaluate unsupported output and known
reference recall separately and send supported novel observations for blind
adjudication. Aggregate by the declared independent unit. Report variability
over repeats, scientific costs and limits, failure modes, adaptation latency,
execution costs, and scientist interventions. Report equivalence or failure
to outperform simpler alternatives. The synthetic checks in this repository
verify machinery; measured gain on matched independent tasks is still open.
