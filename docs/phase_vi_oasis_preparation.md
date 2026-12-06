# Phase VI OASIS training preparation

The six original task and output pairs contain 50 draft observations from one Germany campaign. Phase VI reran the existing local curation and episode preparation commands. All six pairs belong to exploratory adaptation and development. The separate generalized Germany folder preserves byte-identical task and output pairs and identical root context. Its later evidence packet is a derivative of the same campaign and offers no independent evaluation cases.

| Local material | Coverage | Scientific authority |
| --- | --- | --- |
| Original products, prepared without optional evidence | Six episodes and 50 rows. Two direct-count tasks and four component tasks. Each original task targeted ten observations. | Historical draft exports. No scientist decisions. |
| Generalized evidence derivative | The same six episodes and 50 rows, with a generic evidence-linking packet. Its prior bounded verification reviewed eight of 45 citations and completed semantic linking for one episode. | Deterministic link checks validate the available passages against the packet. Claim interpretation and acceptance remain for scientific review. |
| Historical scientist curation package | 50 observations, 73 retained claim links, 45 source entries, 95 fingerprinted input files and 90 excluded claim associations. | The curation script repairs a historical association and preserves review state. Its empty decision file validated successfully. |
| Masked product view for exploratory induction | Two episodes and 14 rows. Six direct restaurant rows and eight hotel or motel room-count components. | Provisional draft values with no source or review claim. The review package and row-level mapping remain local. |

The repaired stadium associations retain one matching historical claim for each of ten observations. Of 90 excluded associations, 80 disagreed with the row count and ten referred to a different event with a repeated count. This resolves attribution within the archive. Four school candidates remained withheld at different historical stages. Reconciliation preserves the distinction between internal stage counts, draft export, and scientific approval. The archive includes native task configurations, formula-variable context, draft CSVs, trace and QA artifacts, and citation associations. The 40 hash-matched extracts came from later model-mediated rechecks. The package contains no verified contemporaneous copies of the 45 cited documents. Of the 73 retained links, later extracts did not locate the quoted text for 62. Failed retrievals left 11 unresolved. These recheck outcomes leave open what the source showed at the time of the original run. [Existing curation audit](oasis_episode_stage_ii_audit.md)

## Scientist review

Open `scientist-review.md` beside `review-package.json` and `scientist-decisions.json`. The Markdown index organizes methodology, observations and claim targets. The structured package carries the historical task, claims, QA and harvest, later retrieval outcome, corrections and exact source-file fingerprints. Reviewers can record a disposition for each target with their name and rationale. A correction includes the revised interpretation. Validate the decision file against the unchanged package hash before use.

| Decision | What the reviewer needs to resolve |
| --- | --- |
| Direct counts | Verify bounded time or event, population and facility attribution. Distinguish actual presence, attendance totals, capacity and projected counts. Establish whether reported subgroups overlap. |
| Components | Confirm whole-site or subgroup scope, temporal compatibility, applicable variable and permitted use of defaults. A room count provides a measurement in rooms. Any person estimate requires a separate approved derivation. |
| Identity and geography | Resolve facility aliases, complex-versus-site scope and ambiguities in locality. Establish what positional precision each type of product requires. |
| Evidence and corrections | Recover authorized original or verifiably archived source bytes and precise locations for priority claims. Record later captures, automated flags, reviewer decisions and replacements separately. |
| Completion and abstention | Determine whether partial evidence may remain in a draft. Define when a candidate counts toward the target and when review, further discovery or abstention is appropriate. |

## Public demonstrations

The [portable OASIS Germany bundle](../benchmarks/phase_vi/oasis/germany-demonstrations) represents all six campaign tasks with 50 synthetic output rows. It is available for exploration and training preparation alongside the separate local research collections described below.

## Reproduce the local preparation

Run from the HIKARI checkout with its Python environment active. Keep the full Germany archive in the ignored `benchmarks/phase_vi/oasis/local/` directory. Set `ORIGINAL_ARCHIVE` to the bundle directory inside it. Use a private output directory outside the repository. Each preparation command below uses a separate output directory. The tracked frozen public development cases are under [OASIS development](../benchmarks/phase_vi/oasis/development).

```sh
python scripts/prepare_oasis_curation.py "$ORIGINAL_ARCHIVE" "$PRIVATE/curation-v1"
python scripts/prepare_oasis_curation.py --validate-decisions \
  "$PRIVATE/curation-v1/review-package.json" "$PRIVATE/curation-v1/scientist-decisions.json"
python -m hikari.cli prepare-episodes --demonstrations "$ORIGINAL_ARCHIVE" \
  --workspace "$PRIVATE/historical-products-v1" --project-id oasis-occupancy-phase-vi \
  --products-only --preparation-report
python -m hikari.cli prepare-episodes --demonstrations "$GENERALIZED_DERIVATIVE" \
  --workspace "$PRIVATE/generalized-evidence-v2" --project-id oasis-occupancy-phase-vi \
  --preparation-report
```

The local masked view uses paired JSON and CSV files, an explicit scalar field list, and a separate scope brief. Its projection retained original numeric product values, used anonymous facility labels, restricted type values to a controlled vocabulary, and withheld exact places and dates, citations, subgroups of concern, source passages, formula tables, reviewer labels and workflow traces. Restaurant records were limited to guest, diner and guest-plus-employee summaries with historical single-count or additive-subgroup labels. The hotel rows represent facility-scoped room counts. Two narrower room subgroup counts were excluded. No rows from operationally sensitive facility profiles entered this view. Treat the historical labels and numbers as provisional. The local preparation directory retains the projection script and a private map to the original pair hashes and row positions.

```sh
python "$PRIVATE/make_masked_products.py" "$ORIGINAL_ARCHIVE" "$PRIVATE/masked-scope-v2"
python -m hikari.cli prepare-episodes --demonstrations "$PRIVATE/masked-scope-v2/paired-products" \
  --workspace "$PRIVATE/masked-products-manifest-v2" --project-id oasis-occupancy-phase-vi \
  --products-only --preparation-report
```

The local backend-prompt preflight on this view and its companion study scope selected both episodes. The demonstrated legacy table profiler supplied 12 representative rows across two tabular profiles, compared with 14 rows in the stored pair files. Evidence and supplementary attachments were absent. Count the representative rows and inspect field projection in the actual run's request before reporting model exposure.

The aggregate [preparation receipt](phase_vi_oasis_preparation_receipt.json) supplies the three manifest fingerprints and the curation package hash. Use the separate exposure record to establish the exact subset that reached a reasoning backend. The scientist's approved project rules, later source-acquisition permissions, and independent evaluator partition each require their own records. [Episode induction protocol](episode_induction_experiment_protocol.md) · [Phase VI comparison protocol](phase_vi_oasis_comparison.md)
