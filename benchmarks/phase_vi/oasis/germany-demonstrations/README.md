# OASIS Germany demonstrations

This public teaching and development bundle represents all six paired task and output demonstrations from the original OASIS Germany campaign. It preserves the broad facility profiles, direct-count versus component tasks, and number of draft rows per episode. Each output row contains a fictional facility identifier and illustrative measurements created independently of the individual historical rows.

| Episode | Scientific product | Illustrative rows |
| --- | --- | ---: |
| Stadiums | Attendance associated with a single venue and event | 10 |
| Restaurants | Direct guest or diner counts and disjoint guest plus staff totals | 8 |
| Light manufacturing | Site employee counts | 8 |
| Hotels and motels | Whole-property and partial guest-room inventory | 10 |
| Schools | Enrollment and staffing components | 6 |
| Hospitals | Bed, patient, and staffing components | 8 |
| **Total** | | **50** |

Each episode pairs an `input.json` task with an `output.csv` example. `project_context.md` describes count scope, interpretation, and completion at a level shared across the six tasks. Blank component cells represent unreported values. These counts illustrate the expected output structure. Consult the governed research archive for original evidence and review status.

The original measurements, facility identities, precise locations and dates, source material, formulas, and run artifacts remain in the local research archive. Use this bundle for schema inspection, training preparation, and exploratory workflow induction. Reproducing the historical experiments requires their separate training collections, preparation receipts, and access to the governed materials.

## Prepare with HIKARI

From the repository root with HIKARI installed, choose a fresh workspace and run:

```sh
python -m hikari.cli prepare-episodes \
  --demonstrations benchmarks/phase_vi/oasis/germany-demonstrations \
  --workspace ./oasis-germany-public-workspace \
  --project-id oasis-germany-public-demonstrations \
  --products-only --synthetic --preparation-report
```

HIKARI writes `training-episodes.json` with six episodes and 50 records. Keep `--synthetic` when preparing this bundle so its episode origins are recorded correctly.
