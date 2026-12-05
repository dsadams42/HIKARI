# Phase VIII observation and geographic product continuity

Phase V materialized validated observations as typed datasets scoped to a single project, package, task, and run. Phase VI added scientific record assembly and finalization across the retained rounds of a stopped collection. Phase VII added geographic reference resolution. Its Census artifact run used publisher-table rows and a curated geographic layer. The observation and geographic packages ran independently because a composed graph could only bind its generated views. The separate Census experiment also had unresolved scientific observations. [Phase V assessment](phase_v_composition_assessment.md) · [Phase VI assessment](phase_vi_operational_assessment.md) · [Phase VII assessment](phase_vii_scientific_assessment.md)

## Runtime contract

An observation handoff now supports `reference_inputs`, a mapping from port name to artifact type. Its names are distinct from generated view names. Together they form the artifact graph's complete typed input interface. Composed formulation receives the reference port names and types with the reviewed objective. The formulation backend receives abstract port metadata. Source resource bytes are supplied at execution, where the program checks authorization and stores them in the run's scoped artifact store. The deterministic tail records its exact input IDs and policies. References can include a source URI and original source hash when supplying already prepared bytes. The stored content hash fingerprints the supplied bytes.

A local or fixed-evidence run supplies `artifact_resources` to the application or uses `run-local --artifact-input PORT=PATH` through the CLI. Discovery execution accepts the same application argument. Repeated collection accepts resources at startup through `CollectionCoordinator.start` or `run-collection --artifact-input PORT=PATH`. It binds those resources to the terminal artifact run and resumes without re-uploading them. Independent reviewed artifact runs retain their existing input contract.

Only supported validation drafts enter the handoff. The artifact reviewer must verify accepted source observations and valid structural readback. Selected observations flagged for scientific review, unresolved interpretation, or unsupported derivation prevent release until their exclusion is explicitly reviewed or the workflow produces revalidated artifacts. The materialization receipt records omitted observation IDs and their dispositions. Its immutable view records observation and entity IDs, source artifact IDs and SHA-256 values, evidence locators, review status, and derivation dependencies. Record assembly retains field-level links, and the geographic resolver records both input hashes and relationship decisions.

## Census repeat benchmark

A bounded development replay used the original Phase VII extraction response and four original semantic validation responses. The replay verified the frozen passage bytes and remapped newly allocated evidence fragment IDs only when their content, extraction method, and locators matched the archived fragments. It verified 22 identical observation IDs and dispositions. The application ran the composed artifact tail after a persisted resume, using a fresh workspace. It issued no external reasoning calls. The observation policy and responses came from the actual Phase VII model execution. Phase VIII reused the prior model-selected geographic operator graph and authored the record-assembly binding, reference preparation, and empty output types for this benchmark. [Benchmark driver](../benchmarks/phase_viii/displacement/replay_census_continuity.py) · [Run summaries](../benchmarks/phase_viii/displacement/census-continuity-summary.json)

The typed acquired treatment supplied the exact Phase VIII Census TIGERweb GeoJSON response and its acquisition receipt to the same compiled graph as the materialized observations. The preparation operator checked the raw fingerprint and produced the same normalized geometry hash as the separate reference acquisition run. The resolver consumed that prepared artifact and examined all four reference features. The original curated 2024 reference ran separately as a control for the reference input. [Public reference specification](../benchmarks/phase_viii/geography/census-reference-spec.json)

Both replays produced four supported Colorado drafts for the population estimate, sampling standard error, state name, and state code. Sixteen observations required human review, including every non-null proposed New Mexico field. Two link abstentions had insufficient evidence. The Colorado record remained partial because its measure kind, reporting extent, population definition, reference interval fields, and recall basis lacked independent validation. Assembly emitted zero complete records. The resolver emitted zero relationships and zero geographic features, and the typed empty relationship and geometry files passed structural readback. The run reached scientific review and export remained blocked. [Phase VII observation review receipt](../benchmarks/phase_vii/displacement/receipts/observations-for-review.json)

The earlier independent publisher-table control produced two state rows, two associations, and two 2024 state polygons. The Phase VIII controlled study confirms that the original observation lineage reaches the publication graph and that the acquired reference is processed in the same run. The Census repeat leaves populated learned source-to-product publication and scientific release open. [Publisher-table control](../benchmarks/phase_vii/displacement/receipts/geographic-publisher-input.json)

Run the replay from the HIKARI workspace using the archive's `prospective-interpretation` directory and a fresh work directory. Omit `--acquired-reference` for the Phase VII curated layer treatment.

```sh
PYTHONPATH=src python benchmarks/phase_viii/displacement/replay_census_continuity.py \
  --archive "$PHASE_VII_CENSUS_ARCHIVE" \
  --workspace "$FRESH_REPLAY_WORKSPACE" \
  --output "$REPLAY_RECEIPT" \
  --acquired-reference "$PHASE_VIII_REFERENCE_DRAFTS"
```
