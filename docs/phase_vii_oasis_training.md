# Phase VII OASIS supervision for Experiment 001B

001B used the two Phase VI masked paired products as historical drafts and added versioned project requirements, a scoped formula, four episode sidecars, and public examples of evidence interpretation. The private original campaign contains six episodes and 50 nested draft observations. The prepared 001B collection selected two related German campaign episodes with 14 nested rows. The six restaurant rows describe guest, diner, or guest-plus-employee evidence from one bounded event or disjoint groups. Eight lodging rows describe whole-property room counts. Facility aliases, country and broad measurement types remain visible. The public case collection and reviewer observations are stored separately from this adaptation input. [Phase VI preparation](phase_vi_oasis_preparation.md) · [001B preparation receipt](../benchmarks/phase_vii/oasis/training-preparation-receipt.json)

| Selected material | Scientific use | Authority and limits |
| --- | --- | --- |
| Two masked products | Inspect how direct counts and dimensioned room components were historically represented. | Draft exports from one connected campaign. The historical site, exact dates and original evidence stay local. They supply no independent validation. |
| Two measurement constraints | Define event scope, disjointness, identifier and period compatibility, evidence linkage, abstention and partial retention. | Developer summaries of the pinned project profile and the stated experiment scope. |
| Two public evidence contrasts | Interpret a qualified restaurant event count, an opening-date room inventory and planned mixed guestroom/apartment keys. | Primary source reports with developer interpretation. None were adjudicated. These are standalone examples and do not claim to verify the masked rows. |
| Versioned project requirements | Supply the direct method, native hotel night formula 207283 and meanings, authority for arguments, target-driven collection, and scientific review criteria. | Formula transcription from the pinned OASIS project catalog. Empirical defaults, facility-level estimate policy and acceptance thresholds require separate scientist decisions. |

The examples with interpretable periods cover the December 2022 German restaurant event and the August and December 2024 hotel sources from Germany and Switzerland. Masked historical geography is at country grain and dates were withheld. The entire six-episode archive includes source claim associations, later rechecks, historical traces and optional evidence. The induction input omits those private materials along with original facility identities, date/location detail, restricted facility profiles, and the executable OASIS workflow. The earlier rechecks do not establish contemporaneous evidence for the original draft rows. No corrected historical observations, original evidence snapshots or scientist adjudications entered this treatment. [Phase VI curation note](phase_vi_oasis_preparation.md#scientist-review)

The restaurant sidecar uses the organizer's retrospective heading “Weihnachtsfeier 2022.” Its count is a lower bound for that event. The lodging sidecar contrasts the Rooms and Meeting Spaces section of the 29 August 2024 opening announcement with the first page of the 13 December 2024 mixed-inventory announcement. The first is whole-property inventory and the second reports two distinct planned facility components. These dated public excerpts belong to the adaptation partition. [FC Nordkreis news archive](https://www.fc-nordkreis.de/News/) · [Hyatt Mainz opening announcement](https://newsroom.hyatt.com/news-releases?item=124521) · [Hyatt Flims franchise announcement](https://newsroom.hyatt.com/Me-and-All-Hotel-Flims?asPDF=1)

## Reproduce the prepared selection

The private masked corpus must be the exact earlier paired products. The overlay declares the approved task and product fingerprints and binds a public constraint and contrast to each pair. `prepare_episodes` validates each fingerprint and `select_training_episodes` projects the scoped product fields. The reported preparation command produced two selected episodes, 14 stored rows and 3,715 characters in four sidecars. All four passed the character budgets without truncation and no historical evidence packets were imported. Legacy table profiling determines actual representative rows at request generation. A second receipt from the actual reasoning request is required to establish model exposure. [Project requirements and field projection](../benchmarks/phase_vii/oasis/scope.json) · [Bound supervision overlay](../benchmarks/phase_vii/oasis/training-supervision/annotations.json)

```sh
studydir=benchmarks/phase_vii/oasis
python scripts/run_phase_vii_adaptation.py \
  --scope "$studydir/scope.json" \
  --corpus "$MASKED_OASIS_CORPUS" \
  --episode-annotations "$studydir/training-supervision/annotations.json" \
  --annotations-root "$studydir/training-supervision" \
  --output "$PRIVATE_PREPARATION" prepare
```

## Preparation effort

The receipt includes measured processing time for the local prepare call. In this iteration Codex authored the sidecars and roster, checked the public passages and formula provenance, and ran preparation. Historical archive organization and the human time for preparation, evidence recovery, scientific annotation, clarification, approval and review are unavailable. Independent scientist review was pending at capture. Code and analysis effort such as the native runner and its troubleshooting are engineering interventions separate from scientific preparation. Costs and observed reasoning usage belong with the adaptation and execution records. [Preparation receipt](../benchmarks/phase_vii/oasis/training-preparation-receipt.json)
