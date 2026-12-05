# OASIS episode preparation assessment

This assessment covers the six OASIS demonstration bundles supplied for local review. It reports aggregate inventory, provenance and preparation recommendations. The source extracts, scientific record values and execution artifacts stay in the local intake.

## Episodes and nested records

All six bundles contain a readable task configuration and a paired CSV. Each pair agrees on the historical run identifier across the input, run manifest, intake index and CSV. All exported row identifiers also agree with their corresponding structured table. The six episodes are usable for exploratory product supervision with draft, partial-reference semantics. All 50 exported rows passed pipeline QA and still require human approval. The intake therefore provides zero human-approved reference episodes for independent scoring.

| Unit | Count | What it establishes |
| --- | ---: | --- |
| Paired task episodes | 6 | Six distinct runs and six profiles within one national scope, four profile sets, two count methods and a shared target of ten assembled observations per episode. |
| Assembled units | 60 | Twenty direct-observation candidates and forty component-bundle candidates. Forty-eight underlying component leads are nested further inside the component path. |
| Exported candidate observations | 50 | Each episode exports between six and ten rows. Ten assembled units are absent from the QA-approved export. |
| Indexed field claims | 163 | Sixteen field names and 55 distinct source-and-quote pairs. The claim identifiers are unique, and each claim joins to an exported row and a manifest source. One episode contributes 100 claims linked to a single source. |
| Pipeline QA records | 108 | Twenty direct, forty-eight component and forty bundle reviews. These review different levels of the same candidate population. |
| Address and geometry pipeline results | 52 address, 53 geometry | The run index records 49 confirmed points and one geometry review. These are pipeline outcomes across intermediate and export stages. |
| Source entries and later reviews | 45 entries, 45 reviews | Forty later extracts and five failed retrievals. The source entries preserve citations and the records of later acquisition. |
| Execution fragments | 6 logs, 6 distinct transcripts | The two transcript files in each episode have identical bytes. The activity logs contain observable messages and command or action records. |

Rows, claims, sources, QA records and events are nested supervision. Summarize results first at episode level, then show nested counts and per-episode coverage. A pooled claim metric would give one episode most of the weight.

## Supervision and scientific coverage

| Type | Material available and its authority |
| --- | --- |
| Product | The historical CSVs preserve the output of each run. Treat the rows as draft candidate observations from an open-world task. Interpret a missing row as unobserved in this reference, pending retrieval or adjudication. |
| Grounded | The indexed claims preserve the cited source, excerpt, reported value and unit. Every claim remains provisional. Current source extracts can inform a separate recheck condition. |
| Procedural | Historical logs, deduplicated transcripts, stage snapshots, strategy artifacts and QA outputs expose parts of the executed procedure. Preserve observable actions and evidence links with their provenance. Completeness of the action history and causal reasons for choices remain unknown. |
| Contrastive and corrective | The intermediate QA records include omissions, failed checks and cases sent for review. These supply provisional contrasts. The intake has no verified analyst-adjudicated outcomes or correction rationales. |
| Constraint | Inputs and shared project material describe task parameters, review requirements and categories for source-backed, best-effort and analyst-default variables. Confirm which versioned requirements govern each episode and which were advisory before assigning scientific authority. |
| Behavioral and empirical | Stages, target progress and historical stop states can supply observed behavior for development replay. Historical completion leaves the desired abstention, escalation and stopping policy unresolved. The intake contains no new controlled HIKARI executions or independent evaluation outcomes. |

The two count methods cover direct extraction and component-bundle assembly. Intermediate records also exercise pipeline QA, address enrichment, geometry and variable-support review. The latter has 32 rows marked ready by the historical pipeline and covers the component path only. Each episode belongs to a distinct profile, so method comparisons also change profile and output conditions. The single national scope, shared target and formula-catalog version limit what can be inferred about transfer, timing and changes in requirements.

## Evidence timing and fidelity

All 45 source reviews postdate the original runs. Each of the 40 populated source-manifest hashes and retrieval times matches its corresponding later recheck. The intake has no verified contemporaneous source snapshot bytes. Preserve original citation and excerpt records as historical artifacts and represent the newer fetches in their own provenance layer.

The 45 later reviews include 163 claim-level quote results. Across the 40 retrieved extracts, 152 checks explicitly record that the quote was not located. The remaining 11 checks have no match result because their sources could not be retrieved. No result records a located quote. A failed match in a later extract leaves historical support unresolved because source content or extraction fidelity may have changed. A citation, later extract, source-access success and analyst confirmation are distinct measurements.

## Partitioning and leakage checks

- Keep all rows, claims, intermediate products, evidence, logs and transcript fragments from one run together. Split at the episode or a broader leakage group. Apply the split before adaptation reads the artifacts. Restrict reference-bearing materials to the evaluator for selection validation and independent evaluation.
- The exact-overlap audit found 41 distinct normalized output entity names, 45 distinct normalized cited URLs, 38 cited domains and 40 distinct extract hashes. None overlap across episodes. The audit used case and punctuation normalization for entity names and standard URL components for source comparison. Aliases, redirects, near-duplicate source text and upstream derivative datasets still require review.
- Seven of the 15 episode pairs share a task shape after dropping run and profile identifiers. Two pairs share a profile set. Four episodes share an identical empty intermediate harvest artifact. The empty artifact records an unused path and does not by itself establish leakage. Repeated task shapes and correlated profile families must be represented in the split metadata and reported with any transfer estimate.
- Shared project guides and intake indexes need role-level review before partitioning. Versioned requirements can be distributed across experimental conditions after confirmation. Index summaries, artifacts that embed evaluated rows or claims and downstream review results belong inside the relevant partition. Treat intermediate files, recheck excerpts and traces as potential proxies for reference outcomes.
- This inventory examined all six outputs. Use the six as a transparent exploratory pool. Obtain a separately controlled evaluation set whose reference outputs and related evidence stay inaccessible to preparation, design, adaptation and optimization workers.

## Targeted acquisition and experimental use

1. Ask the project owner to adjudicate a sample of exported rows and omitted candidates in both methods. Capture the acceptance, rejection, abstention or correction decision, the applicable rule, its explanation and the authoritative criteria version. Confirm open-world reference coverage and the conditions that make a newly found observation acceptable.
2. Recover authorized contemporaneous source captures and original retrieval metadata for the reviewed claims, prioritizing cases with unavailable rechecks and high concentration in a single source. Record original bytes or a verifiable archived copy, timestamps, content hashes and claim-level provenance. Keep later rechecks with their dates and fidelity.
3. Acquire matched episodes for both methods with verified evidence and complete observable action logs. Record tool or action identifiers and inputs and outputs, failures, retries, stopping and analyst interventions. Include near misses that isolate entity, time, unit, measurement or transformation differences, and adjudicate plausible alternatives.
4. Add episodes that vary one task condition at a time, particularly geography, profile family, target and source availability. Reserve independently collected evaluation episodes with controlled references and check them for entity, source, family and artifact overlap before assignment.

The six pairs can support an exploratory comparison of objective-only and draft-product conditions, conditional on equivalent owner-confirmed requirements. An exploratory evidence arm can add candidate historical citations or later rechecks with that provenance exposed. Fragment-based procedural or pipeline-label contrastive arms can test infrastructure and sensitivity to provisional supervision. A matched comparison of authoritative grounded, procedural, contrastive and full supervision requires the additional material above. Report training episode counts, nested evidence coverage, failed retrievals and analyst effort for each condition. Keep project-specific field names, method semantics and scientific rules in the OASIS project specification or adapter. The episode, provenance and partition contracts remain domain-general.
